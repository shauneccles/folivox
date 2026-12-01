import { useEffect, useId, useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { ApiFailure, useApi } from "../api/client";
import type { SayChips, SayChoice, WordItem, WordSaved, WordUse, WordUses } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { EAR_SMALL, Marked } from "./Marked";
import { ClipButton } from "./WordRow";
import { useClip, type Clip } from "./useClip";

/** A way to say the word: as written (no entry), as saved now, a choice by ear, or the person's own tuning. */
interface Way {
  key: string;
  label: string;
  say: string | null;
  phonemes?: string;
  hint?: string;
  /** The loud part, shown when another row has the same respelling. */
  loud?: string;
}

const said = (e: unknown) => (e instanceof ApiFailure && e.said ? e.message : copy.somethingWentWrong);

/** ▶ with the line that says what it is waiting for or why it failed; the line is spoken through `announce`. */
function Hear({ clip, label, stopLabel, onStart, announce }: {
  clip: Clip; label: string; stopLabel: string; onStart: () => void; announce: (text: string) => void;
}) {
  const line = clip.phase === "failed" || clip.phase === "making" || clip.phase === "waiting" ? clip.status : "";
  useEffect(() => { if (line) announce(line); }, [line]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <ClipButton clip={clip} label={label} stopLabel={stopLabel} onStart={onStart} />
      {line ? <span className={`text-sm ${clip.phase === "failed" ? "text-destructive" : "text-muted-foreground"}`}>{line}</span> : null}
    </>
  );
}

/** One sentence of the book with the word marked: made ahead when the sheet opens, played the way picked. */
function Sentence({ n, use, bookId, word, engine, voice, pollMs, first, way, announce, folded }: {
  n: number; use: WordUse; bookId: string; word: string; engine: string; voice: string; pollMs: number;
  first: Way; way: Way; announce: (text: string) => void;
  /** Hidden on a phone until asked for, so "Which sounds right?" is in view (made ahead all the same). */
  folded: boolean;
}) {
  const clip = useClip(`inbook:${word}:${use.id}`, { book_id: bookId, word, engine, voice, use: use.id }, pollMs);
  useEffect(() => { clip.prefetch(first.say, first.phonemes); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <li className={`grid gap-2 border-b border-border py-3 last:border-b-0${folded ? " max-sm:hidden" : ""}`}>
      {use.lead ? <p className="m-0 font-serif text-base text-muted-foreground">{use.lead}</p> : null}
      <Marked before={use.before} word={use.word} after={use.after} />
      <div className="flex items-center gap-2.5">
        <Hear clip={clip} label={copy.words.inBook.hearSentence(n)} stopLabel={copy.words.inBook.stopSentence(n)}
          onStart={() => clip.start(way.say, way.phonemes)} announce={announce} />
      </div>
    </li>
  );
}

/** A way to choose: ▶ plays the first sentence (or the word alone) that way; the radio picks it. */
function WayRow({ way, name, picked, onPick, bookId, word, engine, voice, pollMs, use, announce, showLoud }: {
  showLoud: boolean; way: Way; name: string; picked: boolean; onPick: () => void; bookId: string; word: string; engine: string; voice: string;
  pollMs: number; use?: string; announce: (text: string) => void;
}) {
  const id = useId();
  const clip = useClip(`inbook:${word}:way:${way.key}`, { book_id: bookId, word, engine, voice, ...(use ? { use } : {}) }, pollMs);
  const loud = showLoud && way.loud ? copy.words.inBook.loudOn(way.loud) : "";
  const named = loud ? `${way.label}, ${loud}` : way.label;
  return (
    <li className="flex items-center gap-3 py-2">
      <Hear clip={clip} label={copy.words.inBook.hearWay(named)} stopLabel={copy.words.inBook.stopWay(named)}
        onStart={() => clip.start(way.say, way.phonemes)} announce={announce} />
      <label htmlFor={id} className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-center gap-3">
        <input id={id} type="radio" name={name} checked={picked} onChange={onPick} className="size-5 flex-none accent-primary" />
        <span className="min-w-0">
          <span className="block break-words font-serif text-lg">{way.label}</span>
          {loud ? <span className="block text-sm font-medium text-foreground">{loud}</span> : null}
          {way.hint ? <span className="block text-sm text-muted-foreground">{way.hint}</span> : null}
        </span>
      </label>
    </li>
  );
}

/** Fine-tune: the syllables of the way picked, the loud one pressed, and a sound to choose for each. */
function FineTune({ chips, onLoud, onSound, hear }: {
  chips: SayChips; onLoud: (k: number) => void; onSound: (k: number, value: string) => void;
  /** ▶ for the tuning, here where the person tapped (none until a part is changed). */
  hear: React.ReactNode;
}) {
  return (
    <div className="grid gap-3">
      <p className="m-0 text-sm text-muted-foreground">{copy.words.inBook.fineTuneHelp}</p>
      {hear ? <div className="flex items-center gap-2.5">{hear}<span className="text-sm">{copy.words.inBook.hearTuning}</span></div> : null}
      <div className="flex flex-wrap gap-2">
        {chips.syllables.map((s, k) => (
          <button key={k} type="button" aria-pressed={k === chips.stress} aria-label={copy.words.inBook.makeLoud(s.text)}
            onClick={() => onLoud(k)}
            className={`min-h-11 cursor-pointer rounded-full border px-4 font-serif text-lg ${k === chips.stress ? "border-primary bg-primary text-primary-foreground font-semibold" : "border-border bg-card text-foreground"}`}>
            {s.text}
          </button>
        ))}
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {chips.syllables.map((s, k) => (
          <label key={k} className="grid gap-1 text-sm">
            <span>{copy.words.inBook.soundOf(s.text)}</span>
            <select value={s.vowel} onChange={(e) => onSound(k, e.currentTarget.value)}
              className="h-11 rounded-lg border border-input bg-card-elevated px-2 font-sans text-sm text-foreground">
              {s.sounds.some((o) => o.value === s.vowel) ? null : <option value={s.vowel}>{s.text}</option>}
              {s.sounds.map((o) => <option key={o.value} value={o.value}>{copy.words.inBook.soundAs(o.say, o.as_in)}</option>)}
            </select>
          </label>
        ))}
      </div>
    </div>
  );
}

/**
 * Hear it in the book: a name in up to three of the book's own sentences (made ahead when it opens), and choosing how
 * it sounds by ear: "Which sounds right?" always starts with "as written", More like this widens around the pick, and
 * Fine-tune (folded) moves the loud part or changes a sound. Use this saves the respelling with how it sounds, hidden.
 */
export function InBookSheet({ bookId, item, engine, voice, pollMs, onSaved, announce, onClose, listen }: {
  bookId: string; item: WordItem; engine: string; voice: string; pollMs: number;
  onSaved: (saved: WordSaved) => void; announce: (text: string) => void; onClose: () => void;
  /** A flagged word: the places of its latest render to listen to (the Listen pill, here rather than in the row). */
  listen?: { places: number; open: () => void };
}) {
  const api = useApi();
  const word = item.word;
  const name = useId();
  const [uses, setUses] = useState<WordUses | null>(null);
  const [usesError, setUsesError] = useState<string | null>(null);
  const [choices, setChoices] = useState<SayChoice[] | null>(null);
  const [choiceError, setChoiceError] = useState<string | null>(null);
  const heard = useRef<string[]>([]);
  const [tuned, setTuned] = useState<SayChoice | null>(null);
  const [noMore, setNoMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fine, setFine] = useState(false);
  const [chips, setChips] = useState<SayChips | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [savedLine, setSavedLine] = useState<string | null>(null);
  const [allSentences, setAllSentences] = useState(false);

  const written: Way = { key: "written", label: copy.words.inBook.asWritten, say: null };
  // a word set by sound alone has no respelling to show: never its sounds
  const now: Way | null = item.say || (item.by_sound && item.phonemes)
    ? { key: "now", label: copy.words.inBook.yourWay(item.say || copy.words.setBySound), say: item.say || null, loud: item.loud,
        ...(item.phonemes ? { phonemes: item.phonemes } : {}) }
    : null;
  /** The way the sheet opens with: the word as the book is read now. */
  const first = useRef<Way>(now ?? written).current;
  const [picked, setPicked] = useState(first.key);
  const all: Way[] = [
    written,
    ...(now ? [now] : []),
    ...(choices ?? []).map((c) => ({ key: `c:${c.phonemes}`, label: c.say, say: c.say, phonemes: c.phonemes, hint: c.hint, loud: c.loud })),
    ...(tuned ? [{ key: "tuned", label: copy.words.inBook.yourTuning(tuned.say), say: tuned.say, phonemes: tuned.phonemes, hint: tuned.hint, loud: tuned.loud }] : []),
  ];
  // never two rows alike: the same respelling twice is told apart by its loud part, or shown once
  // never two rows alike: rows with the same respelling (Your way now among them) say their loud part, and a choice
  // that sounds like a row before it is shown once
  const twice = (w: Way) => w.say !== null && all.some((o) => o !== w && o.say === w.say);
  const ways = all.filter((w, i) => !w.key.startsWith("c:")
    || !all.slice(0, i).some((o) => o.say === w.say && (!twice(w) || o.loud === w.loud)));
  const way = ways.find((w) => w.key === picked) ?? written;
  const alone = useClip(`clip:${word}:written`, { book_id: bookId, word, engine, voice }, pollMs);
  /** The sentence the choices play in (one the saved entry changes), or "say" for a short built one. */
  const chooseIn = uses ? (uses.choose_in ?? uses.uses[0]?.id) : undefined;
  const tuning = useClip(`inbook:${word}:fine`, { book_id: bookId, word, engine, voice, ...(chooseIn ? { use: chooseIn } : {}) }, pollMs);

  useEffect(() => {
    let live = true;
    api.wordUses(bookId, word).then((u) => { if (live) setUses(u); }, (e) => { if (live) setUsesError(said(e)); });
    api.wordChoices(bookId, word, item.phonemes).then((c) => {
      if (!live) return;
      heard.current = c.choices.map((x) => x.phonemes);
      setChoices(c.choices);
    }, (e) => { if (live) setChoiceError(said(e)); });
    return () => { live = false; };
  }, [api, bookId, word]);

  async function more() {
    setBusy(true);
    setError(null);
    try {
      const got = await api.wordMore(bookId, word, way.phonemes ?? null, heard.current);
      heard.current = [...heard.current, ...got.choices.map((c) => c.phonemes)];
      setNoMore(got.choices.length === 0);
      const keep = (choices ?? []).filter((c) => `c:${c.phonemes}` === picked);
      if (got.choices.length) setChoices([...keep, ...got.choices]);
    } catch (e) {
      setError(said(e));
    } finally {
      setBusy(false);
    }
  }

  async function use() {
    setBusy(true);
    setError(null);
    try {
      const scope = item.from ?? "yours";
      const out = way.say === null
        ? await api.putWord(bookId, word, "", scope)
        : await api.putWord(bookId, word, way.say, scope, way.phonemes);
      onSaved(out);
      const line = way.say === null ? copy.words.inBook.savedWritten(word) : copy.words.inBook.saved(word, way.say);
      setSavedLine(line); // on screen too: the radio moves to the way now saved
      announce(line);
      setPicked(way.say === null ? "written" : "now");
    } catch (e) {
      setError(said(e));
    } finally {
      setBusy(false);
    }
  }

  async function openFine() {
    const opening = !fine;
    setFine(opening);
    if (!opening) return;
    try {
      setChips(await api.wordChips(bookId, word, way.phonemes ?? null));
    } catch (e) {
      setError(said(e));
    }
  }

  async function build(stress: number, vowels: Record<number, string>) {
    if (!chips) return;
    try {
      const next = await api.wordBuild(bookId, word, chips.phonemes, stress, vowels);
      setChips(next);
      setTuned({ say: next.say, phonemes: next.phonemes, hint: next.hint, loud: next.syllables[next.stress]?.text });
      setPicked("tuned");
    } catch (e) {
      setError(said(e));
    }
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogBackdrop />
      <DialogContent className="sm:max-w-[600px] max-sm:gap-0 max-sm:overflow-hidden max-sm:p-0">
        <div className="max-sm:flex max-sm:min-h-0 max-sm:flex-1 max-sm:flex-col max-sm:overflow-y-auto max-sm:p-6 sm:contents">
          <div aria-hidden="true" className="mx-auto -mt-3 mb-3 h-1 w-10 rounded-full bg-border sm:hidden" />
          <div className="flex items-center gap-3 border-b border-border pb-3">
            <div className="flex flex-none flex-col items-center">
              <Hear clip={alone} label={copy.words.hear(word)} stopLabel={copy.words.stop(word)} onStart={() => alone.start(null)} announce={announce} />
              <span aria-hidden="true" className="text-xs text-muted-foreground">{copy.words.inBook.asWritten}</span>
            </div>
            <div className="min-w-0 flex-1">
              <DialogTitle className="break-words font-serif">{word}</DialogTitle>
              <p className="m-0 mt-0.5 text-[0.8125rem] text-muted-foreground">{copy.words.inBook.heading}</p>
            </div>
            {listen ? (
              <button type="button" aria-label={copy.listen.pillLabel(word, listen.places)} onClick={listen.open}
                className="inline-flex min-h-8 flex-none cursor-pointer items-center gap-1.5 rounded-full border border-primary bg-transparent px-3 font-sans text-[0.8125rem] font-medium text-primary max-sm:min-h-11">
                {EAR_SMALL}{copy.listen.pill(listen.places)}
              </button>
            ) : null}
          </div>

          <section aria-label={copy.words.inBook.heading} className="mt-3">
            {usesError ? <p className="m-0 text-sm text-destructive">{usesError}</p>
              : uses === null ? <p role="status" className="m-0 text-sm text-muted-foreground">{copy.words.inBook.loading}</p>
              : uses.uses.length === 0 ? <p className="m-0 text-sm">{copy.words.inBook.notUsed}</p>
              : (
                <>
                  <p className="m-0 text-sm text-muted-foreground">{copy.words.inBook.used(uses.total)} {copy.words.inBook.saying(way.label)}</p>
                  <ol className="m-0 list-none p-0">
                    {uses.uses.map((u, i) => (
                      <Sentence key={u.id} n={i + 1} use={u} bookId={bookId} word={word} engine={engine} voice={voice} pollMs={pollMs}
                        first={first} way={way} announce={announce} folded={i > 0 && !allSentences} />
                    ))}
                  </ol>
                  {uses.uses.length > 1 && !allSentences ? (
                    <button type="button" className={`${button.quiet} sm:hidden`} onClick={() => setAllSentences(true)}>
                      {copy.words.inBook.moreSentences(uses.uses.length - 1)}
                    </button>
                  ) : null}
                </>
              )}
          </section>

          <section aria-labelledby={`${name}-which`} className="mt-4 border-t border-border pt-3">
            <h3 id={`${name}-which`} className="m-0 text-base font-semibold">{copy.words.inBook.which}</h3>
            {choiceError ? <p className="m-0 mt-1 text-sm">{choiceError}</p> : (
              <>
                <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.words.inBook.whichHelp}</p>
                <ul role="radiogroup" aria-labelledby={`${name}-which`} className="m-0 mt-1 list-none p-0">
                  {ways.map((w) => (
                    <WayRow key={w.key} way={w} name={name} picked={w.key === way.key} onPick={() => { setPicked(w.key); setSavedLine(null); }} bookId={bookId}
                      word={word} engine={engine} voice={voice} pollMs={pollMs} use={chooseIn} announce={announce} showLoud={twice(w)} />
                  ))}
                </ul>
                {noMore ? <p className="m-0 text-sm text-muted-foreground">{copy.words.inBook.noMore}</p> : null}
                {savedLine ? <p className="m-0 mt-1 text-sm font-medium text-foreground">{savedLine}</p> : null}
                <div className="mt-2 flex flex-wrap gap-2">
                  <button type="button" className={button.primarySmall} disabled={busy || way.key === "now"} onClick={() => void use()}>
                    {copy.words.inBook.useThis}
                  </button>
                  <button type="button" className={button.secondarySmall} disabled={busy || choices === null} onClick={() => void more()}>
                    {copy.words.inBook.moreLike}
                  </button>
                  <button type="button" aria-expanded={fine} className={button.quiet} disabled={choices === null} onClick={() => void openFine()}>
                    {copy.words.inBook.fineTune}
                  </button>
                </div>
                {fine && chips ? <div className="mt-3"><FineTune chips={chips} onLoud={(k) => void build(k, {})}
                  onSound={(k, v) => void build(chips.stress, { [k]: v })}
                  hear={tuned ? <Hear clip={tuning} label={copy.words.inBook.hearTuning} stopLabel={copy.words.inBook.stopWay(copy.words.inBook.yourTuning(tuned.say))}
                    onStart={() => tuning.start(tuned.say, tuned.phonemes)} announce={announce} /> : null} /></div> : null}
              </>
            )}
            {error ? <p role="alert" className="m-0 mt-2 text-sm text-destructive">{error}</p> : null}
          </section>
        </div>
        <div className="mt-4 border-t border-border pt-3 max-sm:mt-0 max-sm:flex-none max-sm:bg-background max-sm:px-6 max-sm:pb-4">
          <button type="button" className={button.secondarySmall} onClick={onClose}>{copy.words.inBook.close}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
