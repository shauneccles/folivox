import { useEffect, useRef, useState, type FocusEvent } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Textarea } from "@ui-sdk/react/textarea";
import { ApiFailure, useApi } from "../api/client";
import { copy } from "../copy";
import { button } from "../shell/buttons";

/** A line of the stored text: a "word = respelling" row, or any other line (a note) kept as it was. */
type Line = { row: true; word: string; say: string } | { row: false; text: string };

export function parse(text: string): Line[] {
  return text.split("\n").filter((l) => l.trim() !== "").map((l): Line => {
    const eq = l.indexOf("=");
    if (eq < 0 || l.trim().startsWith("#")) return { row: false, text: l };
    return { row: true, word: l.slice(0, eq).trim(), say: l.slice(eq + 1).trim() };
  });
}

export function serialize(lines: Line[]): string {
  return lines
    .flatMap((l) => (l.row ? (l.word || l.say ? [`${l.word} = ${l.say}`] : []) : [l.text]))
    .join("\n");
}

/**
 * The book's pronunciations as rows of word and respelling (or, under Advanced, the text itself). A row is saved when
 * the focus leaves it and when it is removed; the Advanced text when it loses the focus. "Saved." stays until the next
 * edit.
 */
export function Pronunciations({ bookId }: { bookId: string }) {
  const api = useApi();
  const [lines, setLines] = useState<Line[]>([]);
  const [advanced, setAdvanced] = useState(false);
  const [raw, setRaw] = useState("");
  const [status, setStatus] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  /** The text the server last holds, so leaving a row that did not change sends nothing. */
  const stored = useRef("");
  /** Bumped by every edit: a save's answer replaces the rows only when nothing was edited while it was on its way. */
  const edits = useRef(0);
  /** Saves go one after another, so the server keeps the last one made. */
  const saving = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    let live = true;
    setLines([]);
    setStatus([]);
    setError(null);
    stored.current = "";
    api.getPronounce(bookId).then(
      (p) => { if (live) { stored.current = serialize(parse(p.text)); setLines(parse(p.text)); setStatus(p.warnings); } },
      () => { if (live) setError(copy.somethingWentWrong); },
    );
    return () => { live = false; };
  }, [api, bookId]);

  const rows = lines.flatMap((l, i) => (l.row ? [{ i, word: l.word, say: l.say }] : []));
  /** Any edit makes "Saved." stale; the server's other notes stay until the next save. */
  const edited = () => {
    edits.current += 1;
    setStatus((s) => s.filter((x) => x !== copy.words.saved));
  };
  const change = (next: Line[]) => { setLines(next); edited(); };
  const edit = (i: number, to: { word?: string; say?: string }) =>
    change(lines.map((l, k) => (k === i && l.row ? { ...l, ...to } : l)));

  function toggle() {
    if (!advanced) setRaw(serialize(lines));
    else setLines(parse(raw));
    setAdvanced(!advanced);
  }

  function save(mine: Line[]) {
    saving.current = saving.current.then(() => send(mine));
  }

  async function send(mine: Line[]) {
    const text = serialize(mine);
    if (text === stored.current) return;
    const at = edits.current;
    setError(null);
    try {
      const out = await api.putPronounce(bookId, text);
      stored.current = serialize(parse(out.text));
      if (edits.current === at) {
        setLines(parse(out.text));
        if (advanced) setRaw(out.text);
      }
      setStatus([copy.words.saved, ...out.warnings]);
    } catch (e) {
      setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    }
  }

  /** The focus left a row (not for another field of the same row): what it holds is saved. */
  function left(e: FocusEvent<HTMLDivElement>) {
    if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
    save(lines);
  }

  return (
    <div>
      {advanced ? (
        <Field>
          <FieldLabel>{copy.pron.raw}</FieldLabel>
          <Textarea value={raw} onChange={(e) => { setRaw(e.currentTarget.value); edited(); }}
            onBlur={() => { const mine = parse(raw); setLines(mine); save(mine); }} />
          <p>{copy.pron.rawHint}</p>
        </Field>
      ) : (
        <>
          {rows.map((r, n) => (
            <div key={r.i} className="mb-2 grid grid-cols-[1fr_auto_1fr_auto] items-center gap-2" onBlur={left}>
              <Field>
                <FieldLabel className="sr-only">{copy.pron.rowWord(n + 1)}</FieldLabel>
                <Input placeholder={copy.pron.word} value={r.word} onChange={(e) => edit(r.i, { word: e.currentTarget.value })} />
              </Field>
              <span aria-hidden="true">→</span>
              <Field>
                <FieldLabel className="sr-only">{copy.pron.rowSay(n + 1)}</FieldLabel>
                <Input placeholder={copy.pron.say} value={r.say} onChange={(e) => edit(r.i, { say: e.currentTarget.value })} />
              </Field>
              <button type="button" aria-label={copy.pron.remove(n + 1)} className={button.quiet} onClick={() => {
                const next = lines.filter((_, k) => k !== r.i);
                change(next);
                save(next);
              }}>×</button>
            </div>
          ))}
        </>
      )}
      <div className="flex flex-wrap gap-2">
        {advanced ? null : <button type="button" className={button.secondarySmall} onClick={() => change([...lines, { row: true, word: "", say: "" }])}>{copy.pron.add}</button>}
        <button type="button" aria-pressed={advanced} className={`${button.secondarySmall} aria-pressed:bg-accent-soft`} onClick={toggle}>{copy.pron.advanced}</button>
      </div>
      {status.map((s) => <p key={s} role="status" className="mb-0 mt-2 text-sm text-muted-foreground">{s}</p>)}
      {error ? <p role="alert" className="mb-0 mt-2 text-destructive">{error}</p> : null}
    </div>
  );
}
