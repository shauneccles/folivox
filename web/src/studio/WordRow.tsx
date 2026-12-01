import { useEffect, useId, useRef, useState, type KeyboardEvent, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { ApiFailure, useApi } from "../api/client";
import type { WordItem, WordSaved } from "../api/types";
import { copy } from "../copy";
import { input } from "../shell/fields";
import { useClip, type Clip } from "./useClip";

const CAPITALS = /[A-Z]{2}/;

/**
 * A round play button: ■ while its sound plays, a spinner while it is made or waits (a second press then cancels).
 * Disabled is aria-disabled, so the reason can be read and the button still found.
 */
export function ClipButton({ clip, label, stopLabel, onStart, disabled, reason }: {
  clip: Clip; label: string; stopLabel: string; onStart: () => void; disabled?: boolean; reason?: string;
}) {
  const on = clip.phase === "playing";
  const busy = clip.phase === "making" || clip.phase === "waiting";
  const audio = useRef<HTMLAudioElement>(null);
  const hint = useId();
  useEffect(() => {
    if (!on) return;
    let current = true;
    audio.current?.play()?.catch(() => { if (current) clip.broke(); });
    return () => { current = false; };
  }, [on]); // eslint-disable-line react-hooks/exhaustive-deps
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
      {on && clip.url ? <audio ref={audio} src={clip.url} onEnded={clip.stop} onError={clip.broke} /> : null}
    </>
  );
}

export function WordRow({ item, bookId, engine, voice, pollMs, onSaved, announce, boxRef, whose, canListen }: {
  item: WordItem; bookId: string; engine: string; voice: string; pollMs: number;
  onSaved: (saved: WordSaved) => void; announce: (text: string) => void; boxRef?: Ref<HTMLInputElement>;
  /** The name of the person whose list "yours" is, when that isn't the reader (the owner on a guest's book). */
  whose?: string;
  /** The reader may open a render's fragments (the owner): each flagged fragment links to its take. */
  canListen?: boolean;
}) {
  const api = useApi();
  const id = useId();
  const [draft, setDraft] = useState(item.say);
  const [notes, setNotes] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  /** What the server holds, so leaving a box that did not change sends nothing. */
  const stored = useRef(item.say);
  const latest = useRef(item.say);
  const from = useRef(item.from);
  from.current = item.from;
  /** Saves go one after another, so the server keeps the last one made. */
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  const base = { book_id: bookId, word: item.word, engine, voice };
  const written = useClip(`clip:${item.word}:written`, base, pollMs);
  const mine = useClip(`clip:${item.word}:mine`, base, pollMs);

  const failure = [written, mine].find((c) => c.phase === "failed")?.status ?? error;
  const progress = [written, mine].find((c) => c.phase === "making" || c.phase === "waiting")?.status ?? "";
  const spoken = failure ?? progress;
  useEffect(() => { if (spoken) announce(spoken); }, [spoken]); // eslint-disable-line react-hooks/exhaustive-deps

  function change(say: string) {
    setDraft(say);
    latest.current = say;
    setNotes([]);
    setError(null);
  }

  /** Keeps the box's text when it changed; true when nothing is left unsaved. */
  function save(): Promise<boolean> {
    const run = async () => {
      const say = latest.current.trim();
      if (say === stored.current) return true;
      const scope = from.current ?? "yours";
      setError(null);
      try {
        const out = await api.putWord(bookId, item.word, say, scope);
        stored.current = out.say;
        onSaved(out);
        const books = whose ? copy.words.savedFor(whose) : copy.words.allBooks;
        const words = [scope === "yours" ? `${copy.words.saved} ${books}` : copy.words.saved, ...out.warnings];
        setNotes(words);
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
    const say = latest.current.trim();
    if (say === "") return;
    if (await save()) mine.start(say);
  }

  function keys(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    void hearMine().then(() => { if (latest.current.trim() === "") void save(); });
  }

  const empty = draft.trim() === "";
  return (
    <li role="group" aria-labelledby={id} data-word={item.word}
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border py-3 last:border-b-0">
      <div className="flex min-w-0 max-w-full basis-full items-center gap-3 sm:basis-auto">
        <ClipButton clip={written} label={copy.words.hear(item.word)} stopLabel={copy.words.stop(item.word)}
          onStart={() => written.start(null)} />
        <span id={id} className="min-w-0 break-words font-serif text-lg">{item.word}</span>
        {item.count > 0 ? <span className="flex-none text-sm text-muted-foreground">{copy.words.count(item.count)}</span> : null}
      </div>
      <div className="flex min-w-0 basis-full items-center gap-3 sm:min-w-64 sm:basis-auto sm:flex-1">
        <Field className="min-w-0 flex-1">
          <FieldLabel className="sr-only">{copy.words.sayLabel(item.word)}</FieldLabel>
          <Input ref={boxRef} className={input} value={draft} placeholder={copy.words.sayPlaceholder} maxLength={60}
            inputMode="text" autoCapitalize="off" autoComplete="off" spellCheck={false}
            onChange={(e) => change(e.currentTarget.value)} onKeyDown={keys} onBlur={() => { void save(); }} />
        </Field>
        <ClipButton clip={mine} label={copy.words.hearMine(item.word)} stopLabel={copy.words.stop(item.word)}
          onStart={() => { void hearMine(); }} disabled={empty} reason={copy.words.sayFirst} />
      </div>
      {spoken || notes.length > 0 ? (
        <p className={`m-0 basis-full text-sm ${failure ? "text-destructive" : "text-muted-foreground"}`}>
          {spoken ? <span>{spoken}</span> : notes.map((n, i) => <span key={n}>{i > 0 ? " " : ""}{n}</span>)}
        </p>
      ) : null}
      {CAPITALS.test(draft) ? <p className="m-0 basis-full text-sm text-muted-foreground">{copy.words.capsNote}</p> : null}
      {item.listen?.map((l) => (
        <p key={`${l.job}:${l.key}`} data-listen="" className="m-0 basis-full text-sm text-foreground">
          <span>{copy.words.listen(l.chapter, l.fragment)}</span>
          {canListen ? (
            <>
              {" "}
              <a href={`/api/v2/books/${encodeURIComponent(bookId)}/words/takes/${l.key}`} target="_blank" rel="noopener"
                aria-label={copy.words.listenPlay(item.word, l.chapter, l.fragment)} className="text-primary underline">
                {copy.words.listenLink}
              </a>
            </>
          ) : null}
        </p>
      ))}
    </li>
  );
}
