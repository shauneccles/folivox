import { useEffect, useState } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Textarea } from "@ui-sdk/react/textarea";
import { ApiFailure, useApi } from "../api/client";
import { copy } from "../copy";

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

export function Pronunciations({ bookId }: { bookId: string }) {
  const api = useApi();
  const [lines, setLines] = useState<Line[]>([]);
  const [advanced, setAdvanced] = useState(false);
  const [raw, setRaw] = useState("");
  const [status, setStatus] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setLines([]);
    setStatus([]);
    setError(null);
    api.getPronounce(bookId).then(
      (p) => { if (live) { setLines(parse(p.text)); setStatus(p.warnings); } },
      () => { if (live) setError(copy.somethingWentWrong); },
    );
    return () => { live = false; };
  }, [api, bookId]);

  const rows = lines.flatMap((l, i) => (l.row ? [{ i, word: l.word, say: l.say }] : []));
  /** Any edit makes "Saved." stale; the server's other notes stay until the next save. */
  const edited = () => setStatus((s) => s.filter((x) => x !== copy.pron.saved));
  const change = (next: Line[]) => { setLines(next); edited(); };
  const edit = (i: number, to: { word?: string; say?: string }) =>
    change(lines.map((l, k) => (k === i && l.row ? { ...l, ...to } : l)));

  function toggle() {
    if (!advanced) setRaw(serialize(lines));
    else setLines(parse(raw));
    setAdvanced(!advanced);
  }

  async function save() {
    setError(null);
    setStatus([]);
    const mine = advanced ? parse(raw) : lines;
    try {
      const out = await api.putPronounce(bookId, serialize(mine));
      setLines(parse(out.text));
      if (advanced) setRaw(out.text);
      setStatus([copy.pron.saved, ...out.warnings]);
    } catch (e) {
      setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    }
  }

  return (
    <div>
      {advanced ? (
        <Field>
          <FieldLabel>{copy.pron.raw}</FieldLabel>
          <Textarea value={raw} onChange={(e) => { setRaw(e.currentTarget.value); edited(); }} onBlur={() => setLines(parse(raw))} />
          <p>{copy.pron.rawHint}</p>
        </Field>
      ) : (
        <>
          {rows.map((r, n) => (
            <div key={r.i} className="pron-row">
              <Field>
                <FieldLabel className="sr-only">{copy.pron.rowWord(n + 1)}</FieldLabel>
                <Input placeholder={copy.pron.word} value={r.word} onChange={(e) => edit(r.i, { word: e.currentTarget.value })} />
              </Field>
              <span aria-hidden="true">→</span>
              <Field>
                <FieldLabel className="sr-only">{copy.pron.rowSay(n + 1)}</FieldLabel>
                <Input placeholder={copy.pron.say} value={r.say} onChange={(e) => edit(r.i, { say: e.currentTarget.value })} />
              </Field>
              <button type="button" aria-label={copy.pron.remove(n + 1)} onClick={() => change(lines.filter((_, k) => k !== r.i))}>×</button>
            </div>
          ))}
        </>
      )}
      <div className="pron-actions">
        {advanced ? null : <button type="button" onClick={() => change([...lines, { row: true, word: "", say: "" }])}>{copy.pron.add}</button>}
        <button type="button" onClick={save}>{copy.pron.save}</button>
        <button type="button" aria-pressed={advanced} onClick={toggle}>{copy.pron.advanced}</button>
      </div>
      {status.map((s) => <p key={s} role="status">{s}</p>)}
      {error ? <p role="alert">{error}</p> : null}
    </div>
  );
}
