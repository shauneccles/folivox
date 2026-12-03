import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Dialog, DialogBackdrop, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { Entry, Place, Places, WordSaved } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { useReaderInSentence } from "../shell/readers";
import { ListenNote, Marked, Rich } from "./Marked";
import { ClipButton, SayBox } from "./WordRow";
import { usePart } from "./useClip";

const CHEVRON = (d: string) => (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
);
const TICK = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-7 text-primary" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" /><path d="m8 12.5 2.8 2.8L16.5 9.5" />
  </svg>
);

/** What the studio found at a place, in a listen note's words. */
function noteOf(p: Place): string {
  if (p.kind === "name") {
    if (p.stored === undefined) return p.say ? copy.listen.name(p.word, p.say) : copy.listen.nameAsWritten(p.word); // an older server
    return p.stored_plain ? copy.listen.name(p.word, p.stored_plain) : p.stored ? copy.listen.nameSet(p.word) : copy.listen.nameAsWritten(p.word);
  }
  return p.heard && p.book_word ? copy.listen.word(p.heard, p.book_word, p.tries) : copy.listen.wordUnsure(p.tries);
}

/** What the sheet reads of a render's entry: Words to check opens it knowing only these. */
export type ListenEntry = Pick<Entry, "id" | "label" | "book_id" | "plan">;

/** One place: where it is, its sentence with the word marked, the note, ▶ the part, the fix and Sounds right. */
function PlaceView({ entry, place, details, where, onRight, onRetake, onSaved, announce, pollMs }: {
  entry: ListenEntry; place: Place; details: string | null; where: (el: HTMLParagraphElement | null) => void;
  onRight: () => void; onRetake: (confirm: boolean) => Promise<boolean>; onSaved: (saved: WordSaved) => void;
  announce: (text: string) => void; pollMs: number;
}) {
  const api = useApi();
  const part = usePart(`listen:${entry.id}:${place.key}`, api.listenAudio(entry.id, place.key));
  const [again, setAgain] = useState<"idle" | "asking" | "queued" | "after">("idle");
  /** A paid reader's price (null: it can't be known), asked before the part is made again (review I1). */
  const [ask, setAsk] = useState<{ usd: number | null; engine: string } | null>(null);
  const readerSaid = useReaderInSentence();
  const [error, setError] = useState<string | null>(null);
  async function retake(confirm = false) {
    setAgain("asking");
    setError(null);
    try {
      const waits = await onRetake(confirm);
      setAsk(null);
      setAgain(waits ? "after" : "queued");
    } catch (e) {
      setAgain("idle");
      if (e instanceof Blocked && e.problems.some((p) => p.code === "confirm_cost")) {
        setAsk({ usd: typeof e.detail.usd === "number" ? e.detail.usd : null, engine: String(e.detail.engine ?? "") });
        return;
      }
      setError(e instanceof Blocked ? e.problems.map((p) => p.message).join(" ")
        : e instanceof ApiFailure && e.said ? e.message : copy.somethingWentWrong);
    }
  }
  const againButton = (
    <button type="button" className={button.secondarySmall} disabled={again !== "idle" || ask !== null} onClick={() => void retake()}>{copy.listen.again}</button>
  );
  return (
    <section role="group" aria-label={copy.listen.group(place.chapter, place.word)} className="grid gap-3">
      <p ref={where} tabIndex={-1} className="m-0 text-[0.8125rem] text-muted-foreground outline-none">{copy.listen.where(place.chapter, place.minute)}</p>
      <Marked before={place.before} word={place.word} after={place.after} />
      {place.gone ? (
        <p className="m-0 text-sm">{copy.listen.gone}</p>
      ) : (
        <>
          <ListenNote><Rich text={noteOf(place)} /></ListenNote>
          <div className="flex items-center gap-2.5 text-sm">
            <ClipButton clip={part} label={copy.listen.hear} stopLabel={copy.listen.stop} onStart={() => part.start(null)} />
            <span aria-hidden="true">{copy.listen.hear}</span>
            {part.phase === "failed" ? <span className="text-destructive">{part.status}</span> : null}
          </div>
        </>
      )}
      {place.kind === "name" && !place.gone && entry.plan ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <SayBox bookId={entry.book_id} word={place.word} say={place.stored ?? ""} from={place.from ?? null}
            engine={entry.plan.engine} voice={entry.plan.voice}
            pollMs={pollMs} onSaved={onSaved} announce={announce} label={copy.listen.sayAnother}
            note={place.parts ? copy.listen.parts(place.word, place.parts) : undefined} />
        </div>
      ) : null}
      {again === "queued" || again === "after" ? (
        <p role="status" className="m-0 text-sm text-muted-foreground">{again === "after" ? copy.listen.againAfter : copy.listen.againQueued}</p>
      ) : null}
      {ask ? (
        <div className="grid gap-2 rounded-xl border border-border p-3 text-sm">
          <p className="m-0">{ask.usd ? copy.listen.againPaid(ask.usd, readerSaid(ask.engine)) : copy.listen.againPaidUnknown(readerSaid(ask.engine))}</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={button.primarySmall} disabled={again !== "idle"} onClick={() => void retake(true)}>{copy.listen.againConfirm(ask.usd)}</button>
            <button type="button" className={button.quiet} onClick={() => setAsk(null)}>{copy.listen.notNow}</button>
          </div>
        </div>
      ) : null}
      {error ? <p role="alert" className="m-0 text-sm text-destructive">{error}</p> : null}
      <div className="flex flex-wrap items-center gap-2">
        {place.kind === "word" || place.gone ? againButton : null}
        {place.gone ? null : <button type="button" className={button.quiet} onClick={onRight}>{copy.listen.soundsRight}</button>}
      </div>
      {details ? (
        <details className="text-sm">
          <summary className="cursor-pointer">{copy.listen.details}</summary>
          <p className="m-0 mt-1 font-mono text-xs text-muted-foreground">{details}</p>
        </details>
      ) : null}
    </section>
  );
}

/**
 * Places to listen to (Wave 2): one sheet that steps through a finished render's flagged parts, "1 of 2". A centred
 * card on a computer, a bottom sheet on a phone. `word` keeps only that word's places (from Words to check). The
 * footer holds the re-make strip, when one is given.
 */
export function ListenSheet({ entry, word, open, onOpenChange, footer, onSaved, pollMs = 1000 }: {
  entry: ListenEntry; word?: string; open: boolean; onOpenChange: (open: boolean) => void;
  footer?: ReactNode; onSaved?: (saved: WordSaved) => void; pollMs?: number;
}) {
  const api = useApi();
  const [list, setList] = useState<Places | null>(null);
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [at, setAt] = useState(0);
  const [said, setSaid] = useState("");
  const where = useRef<HTMLParagraphElement | null>(null);
  const moved = useRef(false);
  const speak = useRef<number | undefined>(undefined);
  const announce = useCallback((text: string) => {
    clearTimeout(speak.current);
    setSaid("");
    speak.current = window.setTimeout(() => setSaid(text), 50);
  }, []);
  useEffect(() => () => clearTimeout(speak.current), []);

  useEffect(() => {
    if (!open) return;
    let live = true;
    setFailed(false);
    api.listen(entry.id).then(
      (l) => { if (live) { setList(l); setAt(0); } },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [api, entry.id, open, reload]);

  const all = list?.places.map((p, i) => ({ p, d: list.owner_details?.[i] ?? null })) ?? [];
  const shown = word ? all.filter((x) => x.p.word.toLowerCase() === word.toLowerCase()) : all;
  const i = Math.min(at, Math.max(0, shown.length - 1));
  const current = shown[i];

  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    where.current?.focus();
  }, [i, current?.p.key]);

  function step(by: number) {
    const next = i + by;
    if (next < 0 || next >= shown.length) return;
    moved.current = true;
    setAt(next);
  }

  function keys(e: KeyboardEvent) {
    if (!e.altKey) return;
    if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
  }

  async function right(p: Place) {
    try {
      await api.soundsRight(entry.id, p.key, p.word);
    } catch (e) {
      announce(e instanceof ApiFailure && e.said ? e.message : copy.somethingWentWrong);
      return;
    }
    setList((l) => (l ? { places: l.places.filter((x) => x !== p), owner_details: l.owner_details?.filter((_, k) => l.places[k] !== p) ?? null } : l));
    moved.current = true;
    announce(shown.length <= 1 ? copy.listen.done : copy.listen.saved);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogBackdrop />
      <DialogContent className="sm:max-w-[560px] max-sm:gap-0 max-sm:overflow-hidden max-sm:p-0">
        <div onKeyDown={keys} className="max-sm:flex max-sm:min-h-0 max-sm:flex-1 max-sm:flex-col max-sm:overflow-y-auto max-sm:p-6 sm:contents">
          <div aria-hidden="true" className="mx-auto -mt-3 mb-3 h-1 w-10 rounded-full bg-border sm:hidden" />
          <div className="flex items-start gap-3 border-b border-border pb-3">
            <div className="min-w-0 flex-1">
              <DialogTitle>{copy.listen.heading}</DialogTitle>
              <p className="m-0 mt-0.5 text-[0.8125rem] text-muted-foreground">{entry.label}</p>
            </div>
            {shown.length > 1 ? (
              <div className="flex flex-none items-center gap-1 text-sm">
                <button type="button" aria-label={copy.listen.previous} className={`${button.quiet} size-9 rounded-full border-border px-0 max-sm:size-11`}
                  disabled={i === 0} onClick={() => step(-1)}>{CHEVRON("m15 6-6 6 6 6")}</button>
                <span aria-hidden="true">{copy.listen.of(i + 1, shown.length)}</span>
                <span className="sr-only">{copy.listen.placeOf(i + 1, shown.length)}</span>
                <button type="button" aria-label={copy.listen.next} className={`${button.quiet} size-9 rounded-full border-border px-0 max-sm:size-11`}
                  disabled={i >= shown.length - 1} onClick={() => step(1)}>{CHEVRON("m9 6 6 6-6 6")}</button>
              </div>
            ) : null}
          </div>
          <div className="mt-4">
            {failed ? (
              <div className="grid gap-2">
                <p className="m-0 text-sm text-destructive">{copy.listen.loadFailed}</p>
                <button type="button" className={`${button.secondarySmall} w-fit`} onClick={() => setReload((n) => n + 1)}>{copy.listen.tryAgain}</button>
              </div>
            ) : list === null ? (
              <div role="status" className="grid gap-2.5">
                <span className="sr-only">{copy.listen.loading}</span>
                <span aria-hidden="true" className="h-3 w-2/5 rounded bg-muted motion-safe:animate-pulse" />
                <span aria-hidden="true" className="h-3 w-full rounded bg-muted motion-safe:animate-pulse" />
                <span aria-hidden="true" className="h-3 w-3/4 rounded bg-muted motion-safe:animate-pulse" />
              </div>
            ) : current ? (
              <PlaceView key={current.p.key + current.p.word} entry={entry} place={current.p} details={current.d}
                where={(el) => { where.current = el; }} onRight={() => void right(current.p)}
                onRetake={async (confirm) => {
                  const out = confirm ? await api.retake(entry.id, [current.p.key], true) : await api.retake(entry.id, [current.p.key]);
                  announce(out.after_remake ? copy.listen.againAfter : copy.words.making);
                  return !!out.after_remake;
                }}
                onSaved={(s) => onSaved?.(s)} announce={announce} pollMs={pollMs} />
            ) : (
              <div className="grid justify-items-center gap-1.5 py-4 text-center">
                {TICK}
                <p className="m-0 font-semibold">{copy.listen.done}</p>
                <p className="m-0 text-sm text-muted-foreground">{copy.listen.doneShare}</p>
                <button type="button" className={`${button.secondarySmall} mt-2`} onClick={() => onOpenChange(false)}>{copy.listen.doneButton}</button>
              </div>
            )}
          </div>
        </div>
        {footer ? (
          <div className="mt-4 border-t border-border pt-3 max-sm:mt-0 max-sm:flex-none max-sm:bg-background max-sm:px-6 max-sm:pb-4">{footer}</div>
        ) : null}
        <p aria-live="polite" className="sr-only">{said}</p>
      </DialogContent>
    </Dialog>
  );
}
