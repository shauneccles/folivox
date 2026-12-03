import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Dialog, DialogBackdrop, DialogContent, DialogTitle, DialogTrigger } from "@ui-sdk/react/dialog";
import { ApiFailure, useApi } from "../api/client";
import type { TagLine, TagVocabulary } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { input } from "../shell/fields";
import { ClipButton } from "./WordRow";
import { useClip } from "./useClip";

export const MAX_TAG_CHARS = 80;
const SEARCH_MS = 300;

const PLUS = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round">
    <path d="M12 5v14M5 12h14" />
  </svg>
);

/**
 * A radio group whose arrow keys move the choice and the focus, as a native one does (Space or a click picks too).
 */
function Radios<T>({ label, items, keyOf, picked, onPick, children, className, itemClass }: {
  label: string; items: T[]; keyOf: (item: T) => string; picked: string | null; onPick: (item: T) => void;
  children: (item: T, checked: boolean) => ReactNode; className?: string; itemClass: (checked: boolean) => string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const at = items.findIndex((i) => keyOf(i) === picked);
  function key(e: KeyboardEvent, i: number) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step || !items.length) return;
    e.preventDefault();
    const next = (i + step + items.length) % items.length;
    onPick(items[next]!);
    refs.current[next]?.focus();
  }
  return (
    <div role="radiogroup" aria-label={label} className={className}>
      {items.map((item, i) => {
        const checked = keyOf(item) === picked;
        return (
          <button key={keyOf(item)} ref={(el) => { refs.current[i] = el; }} type="button" role="radio" aria-checked={checked}
            tabIndex={checked || (at < 0 && i === 0) ? 0 : -1} onClick={() => onPick(item)} onKeyDown={(e) => key(e, i)}
            className={itemClass(checked)}>
            {children(item, checked)}
          </button>
        );
      })}
    </div>
  );
}

/** The sentence with the searched words in bold. */
function Bold({ text, q }: { text: string; q: string }) {
  const words = q.toLowerCase().split(/\s+/).map((w) => w.replace(/^[.,;:!?"“”‘’()]+|[.,;:!?"“”‘’()]+$/g, "")).filter((w) => w.length >= 2);
  if (!words.length) return <>{text}</>;
  const phrase = words.join(" "); // the words as typed together first, so "very sleepy" is one bold run
  const rx = new RegExp(`(${[...(words.length > 1 ? [phrase] : []), ...words].map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return <>{text.split(rx).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part))}</>;
}

/**
 * Add a tag (Wave 2): find the line, tap the word the tag goes before, pick how it should sound, hear it, add it. The
 * chips are the reader's own list; free words only for Fish S2 and Fish online (owner decision Q5). A bottom sheet on a
 * phone.
 */
export function AddTag({ bookId, chapter, engine, voice, onAdded, disabled, pollMs = 1000, guest = false }: {
  /** A guest reads no model's name. */
  guest?: boolean;
  bookId: string; chapter: number; engine: string; voice: string; onAdded: (tag: string, word: string) => void;
  disabled?: boolean; pollMs?: number;
}) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [lines, setLines] = useState<TagLine[] | null>(null);
  const [line, setLine] = useState<TagLine | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const [chip, setChip] = useState<string | null>(null);
  const [own, setOwn] = useState("");
  const [vocab, setVocab] = useState<TagVocabulary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const countId = useId();
  const needsId = useId();

  function reset() {
    setQ(""); setLines(null); setLine(null); setAt(null); setChip(null); setOwn(""); setError(null); setBusy(false);
  }

  useEffect(() => {
    if (!open) return;
    let live = true;
    api.tagVocabulary(engine).then((v) => { if (live) setVocab(v); }, () => { if (live) setVocab({ groups: [], free: false }); });
    return () => { live = false; };
  }, [api, engine, open]);

  useEffect(() => {
    if (!open) return;
    const words = q.trim();
    if (words.length < 2) { setLines(null); return; }
    let live = true;
    const timer = window.setTimeout(() => {
      api.tagLines(bookId, chapter, words).then(
        (r) => { if (live) setLines(r.lines); },
        (e: unknown) => { if (live) setError(e instanceof ApiFailure && e.said ? e.message : copy.tones.failed); },
      );
    }, SEARCH_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [api, bookId, chapter, q, open]);

  const tag = own.trim() || chip || "";
  const word = line?.words.find((w) => w.at === at)?.word ?? "";
  const ready = Boolean(line && at !== null && tag);
  const place = line && at !== null && tag ? { chapter, b: line.b, at, tag } : null;
  const clipKey = place ? `addtag:${place.chapter}:${place.b}:${place.at}:${place.tag}` : "addtag:none";
  const clip = useClip(clipKey, { book_id: bookId, word: "", engine, voice, ...(place ? { tone: { ...place, with: true } } : {}) }, pollMs);

  async function add() {
    if (!place) return;
    setBusy(true);
    setError(null);
    try {
      await api.toneAction(bookId, "add", { ...place, engine });
      setOpen(false);
      onAdded(place.tag, word);
      reset();
    } catch (e) {
      setError(e instanceof ApiFailure && e.said ? e.message : copy.tones.failed);
    } finally {
      setBusy(false);
    }
  }

  const chipClass = (on: boolean) => `inline-flex min-h-9 cursor-pointer items-center rounded-full border px-3.5 font-sans text-sm max-sm:min-h-11 ${on ? "border-primary bg-primary text-primary-foreground" : "border-input bg-card text-foreground hover:bg-muted"}`;
  const missing = !line ? copy.tones.needLine : at === null ? copy.tones.needWord : !tag ? copy.tones.needTag : null;
  return (
    <Dialog open={open} onOpenChange={(next) => { setOpen(next); if (!next) reset(); }}>
      <DialogTrigger className={button.quiet} disabled={disabled}>{PLUS}{copy.tones.addTag}</DialogTrigger>
      <DialogBackdrop />
      <DialogContent className="sm:max-w-[560px] max-sm:gap-0 max-sm:overflow-hidden max-sm:p-0">
        <div className="max-sm:flex max-sm:min-h-0 max-sm:flex-1 max-sm:flex-col max-sm:overflow-y-auto max-sm:p-6 sm:contents">
          <DialogTitle>{copy.tones.addHeading}</DialogTitle>
          <section className="mt-3">
            <label className="flex flex-col gap-1 text-sm font-medium">
              {copy.tones.findLine}
              <input className={input} value={q} aria-label={copy.tones.searchLabel} placeholder={copy.tones.searchPlaceholder}
                onChange={(e) => { setQ(e.currentTarget.value); setLine(null); setAt(null); }} />
            </label>
            {lines && lines.length === 0 ? <p className="my-2 text-sm text-muted-foreground">{copy.tones.noLines}</p> : null}
            {lines && lines.length > 0 ? (
              <Radios label={copy.tones.linesLabel} items={lines} keyOf={(l) => `${l.b}:${l.start}`} picked={line ? `${line.b}:${line.start}` : null}
                onPick={(l) => { setLine(l); setAt(null); }} className="mt-2 grid gap-2"
                itemClass={(on) => `flex w-full cursor-pointer items-start gap-2.5 rounded-xl border px-3 py-2.5 text-left font-sans text-sm ${on ? "border-primary bg-accent-soft" : "border-border bg-card hover:bg-muted"}`}>
                {(l, on) => (
                  <>
                    <span aria-hidden="true" className={`mt-1 size-3.5 flex-none rounded-full border ${on ? "border-[5px] border-primary" : "border-input"}`} />
                    <span><Bold text={l.text} q={q} /></span>
                  </>
                )}
              </Radios>
            ) : null}
          </section>
          {line ? (
            <section className="mt-4">
              <h3 className="m-0 text-sm font-medium">{copy.tones.pickWord}</h3>
              <Radios label={copy.tones.pickWord} items={line.words} keyOf={(w) => String(w.at)} picked={at === null ? null : String(at)}
                onPick={(w) => setAt(w.at)} className="mt-2 flex flex-wrap gap-1"
                itemClass={(on) => `min-h-8 cursor-pointer rounded-md border px-1.5 font-serif text-base ${on ? "border-primary bg-accent-soft ring-2 ring-primary/40" : "border-transparent bg-transparent hover:bg-muted"}`}>
                {(w) => w.word}
              </Radios>
            </section>
          ) : null}
          <section className="mt-4">
            <h3 className="m-0 text-sm font-medium">{copy.tones.howSound}</h3>
            {vocab && vocab.groups.length === 0 && !vocab.free ? <p className="my-2 text-sm text-muted-foreground">{guest ? copy.tones.noTagsHereGuest : copy.tones.noTagsHere}</p> : null}
            {vocab?.groups.map((g) => (
              <div key={g.name} role="group" aria-label={copy.tones.groups[g.name] ?? g.name} className="mt-2">
                <p className="m-0 mb-1.5 text-sm text-muted-foreground">{copy.tones.groups[g.name] ?? g.name}</p>
                <div className="flex flex-wrap gap-2">
                  {g.tags.map((t) => (
                    <button key={t} type="button" aria-pressed={chip === t && !own.trim()} className={chipClass(chip === t && !own.trim())}
                      onClick={() => { setChip(chip === t && !own.trim() ? null : t); setOwn(""); }}>{t}</button>
                  ))}
                </div>
              </div>
            ))}
            {vocab?.free ? (
              <div className="mt-3">
                <label className="flex flex-col gap-1 text-sm text-muted-foreground">
                  <span>{copy.tones.ownWords} <span className="ml-1 rounded-full border border-border px-2 text-small">{guest ? copy.tones.fishOnlyGuest : copy.tones.fishOnly}</span></span>
                  <span className="flex items-center gap-2">
                    <input className={`${input} grow`} value={own} maxLength={MAX_TAG_CHARS} placeholder={copy.tones.ownPlaceholder}
                      aria-describedby={countId} onChange={(e) => { setOwn(e.currentTarget.value); setChip(null); }} />
                    <span id={countId} className="flex-none text-small">{copy.tones.ownCount(own.length, MAX_TAG_CHARS)}</span>
                  </span>
                </label>
              </div>
            ) : null}
            <div className="mt-4 flex items-center gap-2 text-sm">
              <ClipButton clip={clip} label={copy.tones.hearTag} stopLabel={copy.tones.stop} onStart={() => clip.start(null)}
                disabled={!ready} reason={missing ?? undefined} />
              <span aria-hidden="true">{copy.tones.hearTag}</span>
              {clip.phase === "failed" ? <span className="text-destructive">{clip.status}</span> : null}
            </div>
          </section>
        </div>
        <div className="mt-5 border-t border-border pt-4 max-sm:mt-0 max-sm:flex-none max-sm:bg-background max-sm:px-6 max-sm:pb-4 max-sm:pt-3">
          {error ? <p role="alert" className="m-0 mb-2 text-sm text-destructive">{error}</p> : null}
          <button type="button" className={`${button.primary} max-sm:w-full`} aria-disabled={!ready || busy || undefined}
            aria-describedby={missing ? needsId : undefined} onClick={() => { if (ready && !busy) void add(); }}>
            {ready ? copy.tones.addThis(tag, word) : copy.tones.addPick}
          </button>
          {missing ? <p id={needsId} className="m-0 mt-2 text-sm text-muted-foreground">{missing}</p> : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}
