import { useEffect, useId, useRef, useState, type KeyboardEvent, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { ApiFailure, useApi } from "../api/client";
import type { Remake, WordItem, WordSaved } from "../api/types";
import { copy } from "../copy";
import { input } from "../shell/fields";
import { EAR_SMALL } from "./Marked";
import { RemakeStrip } from "./RemakeStrip";
import { useClip, type Clip } from "./useClip";

const CAPITALS = /[A-Z]{2}/;

/** An open book, before a word that opens Hear it in the book. */
const BOOK_ICON = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5 flex-none text-primary" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 5.5c3-1 6-1 9 1 3-2 6-2 9-1v13c-3-1-6-1-9 1-3-2-6-2-9-1z" /><path d="M12 6.5v13" />
  </svg>
);

/**
 * A round play button: ■ while its sound plays, a spinner while it is made or waits (a second press then cancels).
 * Disabled is aria-disabled, so the reason can be read and the button still found.
 */
/** A clip's sound while it plays: no control of its own (a menu item or a ClipButton starts and stops it). */
export function ClipAudio({ clip }: { clip: Clip }) {
  const on = clip.phase === "playing";
  const audio = useRef<HTMLAudioElement>(null);
  useEffect(() => {
    if (!on) return;
    let current = true;
    audio.current?.play()?.catch(() => { if (current) clip.broke(); });
    return () => { current = false; };
  }, [on]); // eslint-disable-line react-hooks/exhaustive-deps
  return on && clip.url ? <audio ref={audio} src={clip.url} onEnded={clip.stop} onError={clip.broke} /> : null;
}

export function ClipButton({ clip, label, stopLabel, onStart, disabled, reason }: {
  clip: Clip; label: string; stopLabel: string; onStart: () => void; disabled?: boolean; reason?: string;
}) {
  const on = clip.phase === "playing";
  const busy = clip.phase === "making" || clip.phase === "waiting";
  const hint = useId();
  return (
    <>
      <button type="button" aria-label={on ? stopLabel : label} aria-pressed={on} aria-busy={busy || undefined}
        aria-disabled={disabled || undefined} aria-describedby={disabled ? hint : undefined} title={disabled ? reason : undefined}
        onClick={() => { if (disabled) return; if (on || busy) clip.stop(); else onStart(); }}
        className={`flex size-11 flex-none cursor-pointer items-center justify-center rounded-full border border-border font-sans text-sm font-medium aria-disabled:cursor-not-allowed aria-disabled:opacity-(--disabled-opacity) aria-disabled:text-(--ui-disabled-foreground) ${on ? "border-primary bg-primary text-primary-foreground" : "bg-card text-primary"}`}>
        {busy ? (
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none motion-safe:animate-spin" fill="none" stroke="currentColor" strokeWidth="3">
            <circle cx="12" cy="12" r="9" opacity="0.25" />
            <path d="M21 12a9 9 0 0 0-9-9" strokeLinecap="round" />
          </svg>
        ) : (
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="currentColor">
            {on ? <path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" /> : <path d="M8 5.5v13l11-6.5z" />}
          </svg>
        )}
      </button>
      {disabled && reason ? <span id={hint} className="sr-only">{reason}</span> : null}
      <ClipAudio clip={clip} />
    </>
  );
}

/**
 * How a word is said: the box (its text saved when it changes, on leaving it or on Enter) and ▶ your way, with the
 * line that says what happened. Used by a Words to check row and by a place to listen to (Wave 2). `others`: the
 * row's other sounds, whose progress and failures share the line.
 */
export function SayBox({ bookId, word, say, from, engine, voice, pollMs, onSaved, announce, boxRef, whose, others = [], label, note, phonemes, bySound }: {
  bookId: string; word: string; say: string; from: "yours" | "book" | null; engine: string; voice: string; pollMs: number;
  /** How the saved way sounds, hidden (a pick by ear): ▶ plays by it while the box holds what was saved. */
  phonemes?: string;
  /** Set by sound alone: the empty box says so, and ▶ plays by its sound. */
  bySound?: boolean;
  onSaved: (saved: WordSaved) => void; announce: (text: string) => void; boxRef?: Ref<HTMLInputElement>;
  /** The name of the person whose list "yours" is, when that isn't the reader (the owner on a guest's book). */
  whose?: string;
  others?: Clip[];
  /** A visible label over the box (the sheet's "If it sounds wrong, say it another way"); none: a hidden one. */
  label?: string;
  /** A line after what was saved (how many parts read the word). */
  note?: string;
}) {
  const api = useApi();
  const [draft, setDraft] = useState(say);
  const [notes, setNotes] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  /** What the server holds, so leaving a box that did not change sends nothing. */
  const stored = useRef(say);
  const latest = useRef(say);
  const scopeOf = useRef(from);
  scopeOf.current = from;
  /** Saves go one after another, so the server keeps the last one made. */
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  const mine = useClip(`clip:${word}:mine`, { book_id: bookId, word, engine, voice }, pollMs);
  // a save made elsewhere (a pick by ear in Hear it in the book): the box follows it unless it is being edited
  useEffect(() => {
    if (latest.current.trim() !== stored.current || say === stored.current) return;
    stored.current = say;
    latest.current = say;
    setDraft(say);
  }, [say]);

  const failure = [...others, mine].find((c) => c.phase === "failed")?.status ?? error;
  const progress = [...others, mine].find((c) => c.phase === "making" || c.phase === "waiting")?.status ?? "";
  const spoken = failure ?? progress;
  useEffect(() => { if (spoken) announce(spoken); }, [spoken]); // eslint-disable-line react-hooks/exhaustive-deps

  function change(next: string) {
    setDraft(next);
    latest.current = next;
    setNotes([]);
    setError(null);
  }

  /** Keeps the box's text when it changed; true when nothing is left unsaved. */
  function save(): Promise<boolean> {
    const run = async () => {
      const text = latest.current.trim();
      if (text === stored.current) return true;
      const scope = scopeOf.current ?? "yours";
      setError(null);
      try {
        const out = await api.putWord(bookId, word, text, scope);
        stored.current = out.say;
        onSaved(out);
        const books = whose ? copy.words.savedFor(whose) : copy.words.allBooks;
        const words = [scope === "yours" ? `${copy.words.saved} ${books}` : copy.words.saved, ...out.warnings];
        setNotes(note ? [...words, note] : words);
        announce(words[0]!);
        return true;
      } catch (e) {
        const message = e instanceof ApiFailure ? e.message : copy.somethingWentWrong;
        setError(message);
        announce(message);
        return false;
      }
    };
    const next = saving.current.then(run);
    saving.current = next;
    return next;
  }

  async function hearMine() {
    const text = latest.current.trim();
    const sounds = text === stored.current ? phonemes : undefined; // the saved way, as it sounds when it is made
    if (text === "" && !sounds) return;
    if (await save()) mine.start(text === "" ? null : text, sounds);
  }

  function keys(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    void hearMine().then(() => { if (latest.current.trim() === "") void save(); });
  }

  const empty = draft.trim() === "" && !(phonemes && stored.current === "");
  return (
    <>
      <div className="flex min-w-0 basis-full items-center gap-3 sm:min-w-64 sm:basis-auto sm:flex-1">
        <Field className="min-w-0 flex-1">
          <FieldLabel className={label ? "text-sm font-medium" : "sr-only"}>{label ?? copy.words.sayLabel(word)}</FieldLabel>
          <Input ref={boxRef} className={input} value={draft} placeholder={bySound && draft === "" ? copy.words.setBySound : copy.words.sayPlaceholder} maxLength={60}
            aria-label={label ? copy.words.sayLabel(word) : undefined}
            inputMode="text" autoCapitalize="off" autoComplete="off" spellCheck={false}
            onChange={(e) => change(e.currentTarget.value)} onKeyDown={keys} onBlur={() => { void save(); }} />
        </Field>
        <ClipButton clip={mine} label={copy.words.hearMine(word)} stopLabel={copy.words.stop(word)}
          onStart={() => { void hearMine(); }} disabled={empty} reason={copy.words.sayFirst} />
      </div>
      {spoken || notes.length > 0 ? (
        <p className={`m-0 basis-full text-sm ${failure ? "text-destructive" : "text-muted-foreground"}`}>
          {spoken ? <span>{spoken}</span> : notes.map((n, i) => <span key={n}>{i > 0 ? " " : ""}{n}</span>)}
        </p>
      ) : null}
      {CAPITALS.test(draft) ? <p className="m-0 basis-full text-sm text-muted-foreground">{copy.words.capsNote}</p> : null}
    </>
  );
}

export function WordRow({ item, bookId, engine, voice, pollMs, onSaved, announce, boxRef, whose, onListen, onOpen, remake = null }: {
  item: WordItem; bookId: string; engine: string; voice: string; pollMs: number;
  onSaved: (saved: WordSaved) => void; announce: (text: string) => void; boxRef?: Ref<HTMLInputElement>;
  /** The name of the person whose list "yours" is, when that isn't the reader (the owner on a guest's book). */
  whose?: string;
  /** Opens the places to listen to of the word's latest render (its entry and title), from the row's Listen pill. */
  onListen?: (entry: string, title: string) => void;
  /** Opens Hear it in the book for this word: the word itself is the door (▶ as written is at the sheet's top). */
  onOpen?: () => void;
  /** The automatic re-make of this word, shown under the row (Wave 2). */
  remake?: Remake | null;
}) {
  const id = useId();
  // the latest render's places where the name check heard the word otherwise (the server lists it first)
  const first = item.listen?.find((l) => l.entry);
  const places = first ? item.listen!.filter((l) => l.entry === first.entry).length : 0;
  return (
    <li role="group" aria-labelledby={id} data-word={item.word}
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border py-3 last:border-b-0">
      <div className="flex min-w-0 max-w-full basis-full items-center gap-3 sm:basis-auto">
        {/* at most three controls a row (owner ruling): the word is the door to Hear it in the book, where ▶ as written
            and, on a flagged row, the Listen pill now are */}
        {onOpen ? (
          <button type="button" aria-label={copy.words.inBook.open(item.word)} onClick={onOpen}
            className="inline-flex min-h-11 min-w-0 cursor-pointer items-center gap-2 rounded-lg border-0 bg-transparent px-0 text-left text-foreground">
            {BOOK_ICON}
            <span id={id} className="min-w-0 break-words font-serif text-lg underline decoration-dotted decoration-1 underline-offset-4">{item.word}</span>
          </button>
        ) : <span id={id} className="min-w-0 break-words font-serif text-lg">{item.word}</span>}
        {item.count > 0 ? <span className="flex-none text-sm text-muted-foreground">{copy.words.count(item.count)}</span> : null}
        {places > 0 && onListen && !onOpen ? (
          <button type="button" aria-label={copy.listen.pillLabel(item.word, places)} onClick={() => onListen(first!.entry!, first!.title ?? "")}
            className="inline-flex min-h-8 flex-none cursor-pointer items-center gap-1.5 rounded-full border border-primary bg-transparent px-3 font-sans text-[0.8125rem] font-medium text-primary max-sm:min-h-11">
            {EAR_SMALL}{copy.listen.pill(places)}
          </button>
        ) : null}
      </div>
      <SayBox bookId={bookId} word={item.word} say={item.say} from={item.from} engine={engine} voice={voice} pollMs={pollMs}
        onSaved={onSaved} announce={announce} boxRef={boxRef} whose={whose} phonemes={item.phonemes} bySound={item.by_sound} />
      {remake ? <div className="basis-full"><RemakeStrip item={remake} compact /></div> : null}
      {places > 0 && first?.title ? <p data-listen="" className="m-0 basis-full text-sm text-muted-foreground">{copy.listen.pillLine(first.title, places)}</p> : null}
    </li>
  );
}
