import { useEffect, useId, useRef, useState } from "react";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { useApi, words } from "../api/client";
import type { BookChapters } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { chapterTitle } from "../shell/format";
import { LanguageField } from "./voiceFields";

const SPLITS = [1, 2, 3] as const;

interface Props {
  bookId: string;
  /** The book's chapters as the server last sent them, with its split, language and what they leave stale. */
  info: BookChapters;
  /** A change was saved: the book's chapters at its new split or in its new language. */
  onChanged: (next: BookChapters) => void;
  /** The chapters chosen now, sent with a change so the answer carries them to the new split. */
  chosen: number[];
  /** Asks, each time it grows, for the panel open with the focus on the language ("Choose the language"). */
  ask?: number;
}

/**
 * "Chapters look wrong?": one quiet control until it opens, then the split and the book's language, each saved for the
 * book at once (the preflight and the render read them). A split that would leave marked chapters without their cast and
 * tags asks first, saying how many.
 */
export function ChapterFix({ bookId, info, onChanged, chosen, ask = 0 }: Props) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const panel = useId();
  const box = useRef<HTMLDivElement>(null);
  const focusLanguage = useRef(false);

  useEffect(() => {
    if (ask === 0) return;
    focusLanguage.current = true;
    setOpen(true);
  }, [ask]);

  useEffect(() => {
    if (!open || !focusLanguage.current) return;
    focusLanguage.current = false;
    box.current?.querySelector<HTMLElement>("[role=combobox]")?.focus();
  });
  // an answer from before the server kept a split has none of these: the book's own, nothing stale, no notes. A split
  // deeper than 3 (set on the classic page) shows no choice, so any of the three moves it (review m3).
  const current = info.depth ?? 2;
  const stale = (depth: number) => info.marked_stale?.[String(depth)] ?? 0;

  async function save(changes: { depth?: number; lang?: string }) {
    setError(null);
    setAsking(null);
    setBusy(true);
    try {
      onChanged(await api.putBookSettings(bookId, { ...changes, chosen }));
    } catch (e) {
      setError(words(e, copy.somethingWentWrong));
    } finally {
      setBusy(false);
    }
  }

  function split(depth: number) {
    if (depth === current) return;
    if (stale(depth) > 0) setAsking(depth);
    else void save({ depth });
  }

  const notes = (info.warnings ?? []).map((w) => copy.book.warnings[w]).filter((w): w is string => !!w);
  return (
    <div className="mt-3">
      <button type="button" className={button.quiet} aria-expanded={open} aria-controls={panel} onClick={() => setOpen((o) => !o)}>
        {copy.book.chaptersWrong}
      </button>
      {open ? (
        <div id={panel} ref={box} className="mt-2 grid gap-3">
          <RadioGroup value={String(current)} onValueChange={(v) => split(Number(v))} aria-label={copy.book.split} disabled={busy}
            className="flex flex-wrap gap-x-4 gap-y-2">
            {SPLITS.map((d) => (
              <label key={d} className="flex items-center gap-2"><Radio value={String(d)}><RadioIndicator /></Radio>{copy.book.splits[d]}</label>
            ))}
          </RadioGroup>
          {asking !== null ? (
            <div className="grid gap-2 rounded-lg border-l-[3px] border-input bg-muted p-3">
              <p className="m-0">{copy.book.staleAsk(stale(asking), (info.marked_stale_names?.[String(asking)] ?? []).map(chapterTitle))}</p>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={button.secondarySmall} onClick={() => void save({ depth: asking })}>{copy.book.staleYes}</button>
                <button type="button" className={button.quiet} onClick={() => setAsking(null)}>{copy.book.staleNo}</button>
              </div>
            </div>
          ) : null}
          <LanguageField value={info.lang} first={[info.detected, info.lang]} onChange={(lang) => { if (lang !== info.lang) void save({ lang }); }} />
          {notes.map((n) => <p key={n} className="m-0 text-sm text-muted-foreground">{n}</p>)}
          {error ? <p role="alert" className="m-0 text-sm text-destructive">{error}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
