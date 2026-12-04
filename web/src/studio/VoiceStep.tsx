import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { ApiFailure, useApi } from "../api/client";
import type { BookVoices, ReaderPick, Voice } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { readerInSentence, readerName } from "../shell/readers";
import { useMe } from "../shell/useMe";
import { Characters, charactersFor, type CharactersHandle } from "./Characters";
import { EngineChange, otherChoices, type EngineChangeHandle } from "./EngineChange";
import { MakeVoice } from "./MakeVoice";
import { ReaderChoice, type ReaderChoiceHandle } from "./ReaderChoice";
import { OPEN_STEP, StepCard, type StepView } from "./StepCard";
import { Tones } from "./Tones";
import { WordsToCheck } from "./WordsToCheck";
import { languageName, VoiceList, voiceLabels } from "./VoiceList";
import { ProposalNote } from "./VoiceProposal";

/** What the voice step shows about the plan (see Props.onShown). */
export interface VoiceArea {
  messages: string[];
  failed: boolean;
}

/** What the make step's fixes ask of this step. */
export interface VoiceStepHandle {
  /** Opens the choice of reader (when there is one to make). */
  pickEngine(): void;
  /** Puts the focus on the chosen voice, or the first one that can be picked. */
  pickVoice(): void;
  /** Opens Characters, at the character a fix names. */
  openCast(speaker: number | null): void;
}

interface Props {
  ref?: Ref<VoiceStepHandle>;
  engine: string;
  voice: string;
  onEngine: (engine: string) => void;
  /** The voice the person pressed or made, or the page picked. */
  onVoice: (voice: string) => void;
  /** The voice the person pressed or made (not the page's picks): saved with the book. */
  onPicked?: (voice: string) => void;
  /** The voice saved with the open book (null: none): kept when the book opens, while the reader can use it. */
  bookVoice?: string | null;
  /** The book's saved reader is still on its way (a guest's, until the studio's readers answer): its saved voice waits
   *  for that reader's list instead of being replaced from another's. */
  savedReaderComing?: boolean;
  /** The chosen voice's name as the list shows it, reported as it becomes known; empty while it isn't, or while the
   *  reader can't use it. */
  onVoiceName?: (name: string) => void;
  /** What this step shows, so the make step need not say it again: its messages (a voice list that failed, why the
   *  chosen voice can't be used), and `failed` while the voice list couldn't be loaded (no voice can be picked). */
  onShown?: (shown: VoiceArea) => void;
  /** Whether the reader has no voice it can use (true), once its list is in. */
  onNoVoices?: (none: boolean) => void;
  /** The open book's language; undefined while no book is open. */
  lang?: string;
  /** The open book, whose names the reader might say wrong are listed in this step; null or absent: none. */
  bookId?: string | null;
  /** The language the last book was in, for the dialog's Language while no book is open. */
  lastLang?: string;
  card?: StepView;
  /** A guest's: the studio's pick of reader for the book and the readers to compare (null: none, the old line). */
  pick?: ReaderPick | null;
  /** The reader in use is the studio's pick. */
  studioPicked?: boolean;
  /** A guest chose a reader by ear. */
  onChosen?: (engine: string) => void;
  /** The catalog voice the guest's readers are compared in: the voice, or the last one while an online reader (with
   *  its own voices) reads. */
  compareVoice?: string;
  /** A guest accepted a reader's terms. */
  onTermsAccepted?: () => void;
  /** The chosen chapters, which Characters marks. */
  chapters?: number[];
  /** The open book is the person's own (the owner on a guest's book only looks at its cast). */
  ownBook?: boolean;
  /** The open book is read by one voice or by its cast; Characters changes it. */
  bookVoices?: BookVoices;
  onBookVoices?: (voices: BookVoices) => void;
  /** How many voices the cast reads with. */
  onCastVoices?: (n: number) => void;
}

/** Whether no usable voice reads the book's language (false while no book is open). */
function noneIn(voices: Voice[], lang: string | undefined): boolean {
  return lang !== undefined && !voices.some((v) => v.usable && v.lang === lang);
}

/**
 * The voice the page picks for the person: their start voice when it is usable and reads the book's language, else
 * their own voice in it, else any usable voice in it. When no usable voice reads that language: their start voice,
 * else an English one, else any usable voice. Null: the reader can use none.
 */
export function autoPick(voices: Voice[], lang: string | undefined, preferred: string): string | null {
  const usable = voices.filter((v) => v.usable);
  if (noneIn(voices, lang)) {
    return (usable.find((v) => v.id === preferred) ?? usable.find((v) => v.lang === "en") ?? usable[0])?.id ?? null;
  }
  const inLang = usable.filter((v) => !lang || v.lang === lang);
  return (inLang.find((v) => v.id === preferred) ?? inLang.find((v) => v.mine) ?? inLang[0])?.id ?? null;
}

/** A failed voice list in the server's own words (status null: no answer from it). */
interface Failure {
  message: string;
  status: number | null;
}

export function VoiceStep({ ref, engine, voice, onEngine, onVoice, onPicked, bookVoice = null, savedReaderComing = false, onVoiceName, onShown, onNoVoices, lang, bookId, lastLang, card = OPEN_STEP,
  pick = null, studioPicked = true, onChosen, onTermsAccepted, compareVoice, chapters = [], ownBook = true, bookVoices = "one",
  onBookVoices = () => {}, onCastVoices = () => {} }: Props) {
  const api = useApi();
  const { me } = useMe();
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [failed, setFailed] = useState<Failure | null>(null);
  const [reload, setReload] = useState(0);
  /** The tile's box, to put the focus back on it when making a voice moved the trigger into it. */
  const tileBox = useRef<HTMLDivElement>(null);
  /** A voice was made from the button below the list: once the list has a tile, the focus goes there. */
  const focusTile = useRef(false);
  /** The tile's dialog is open: the tile stays while it is, even when its last usable voice was deleted in it. */
  const [tileOpen, setTileOpen] = useState(false);
  /** The box of the button below the list, to put the focus there when the tile it replaced has gone. */
  const buttonBox = useRef<HTMLDivElement>(null);
  const focusButton = useRef(false);
  /** The reader the voices in hand are for: a reload for the same reader keeps them, so the dialog and its trigger stay put. */
  const listed = useRef(engine);
  /** The reader whose voices `voices` holds: the page picks only from the chosen reader's own list. */
  const listFor = useRef<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  /** What the page last did to the choice by itself, for the live line. */
  const [announced, setAnnounced] = useState("");
  /** The design whose takes wait to be kept, held here so closing the dialog does not lose them. */
  const [design, setDesign] = useState<string | null>(null);
  /** A voice the page chose for the person (null: none). */
  const autoPicked = useRef<string | null>(null);
  /** The person has picked, or made, a voice themselves, so a new book leaves the choice alone. */
  const picked = useRef(false);
  /** The book language the page last picked for (undefined: no book). */
  const pickedFor = useRef<string | undefined>(undefined);
  const owner = me?.role === "owner";
  const guest = !owner;

  useEffect(() => {
    let live = true;
    setFailed(null);
    if (listed.current !== engine) setVoices(null); // the old reader's answers must not be shown for the new one
    listed.current = engine;
    api.voices(engine).then(
      (v) => { if (live) { listFor.current = engine; setVoices(v); } },
      (e: unknown) => {
        if (!live) return;
        setFailed(e instanceof ApiFailure && e.said ? { message: e.message, status: e.status } : { message: copy.voice.loadFailed, status: null });
      },
    );
    return () => { live = false; };
  }, [api, engine, reload]);

  // No voice is picked before a book is open. Once its language is known the page picks one (see autoPick), and
  // picks again for a new book while the choice is still its own. A voice the reader cannot use, or does not list,
  // is replaced whoever chose it, and the live line says so.
  useEffect(() => {
    if (voices === null || listFor.current !== engine) return; // the last reader's list: wait for this one's
    // the book's saved voice waits for the book's saved reader (a guest's comes once the studio's readers answer):
    // another reader's list must not replace a voice only the saved reader reads (review H1). Once they have
    // answered without it, the voice is replaced as any other is, for this visit only: the book keeps it (N1)
    if (bookVoice && voice === bookVoice && savedReaderComing && !voices.find((v) => v.id === voice)?.usable) return;
    const bookChanged = lang !== pickedFor.current;
    const before = pickedFor.current;
    pickedFor.current = lang;
    const current = voices.find((v) => v.id === voice);
    const firstBook = bookChanged && lang !== undefined && before === undefined;
    const next = autoPick(voices, lang, me?.default_voice ?? "");
    const elsewhere = noneIn(voices, lang); // the pick is in another language: the line says why
    const say = (words: (name: string) => string) => {
      const name = voiceLabels(voices, lang, next!).get(next!)!;
      setAnnounced(elsewhere ? copy.voice.noneInLanguage(languageName(lang!), name) : words(name));
    };
    setAnnounced(""); // a line about the last reader or book is stale now
    if (voice && !current?.usable) {
      if (next === null) return; // nothing to change to: the step says no voice is ready
      autoPicked.current = next;
      picked.current = false;
      say(copy.voice.changedFor);
      onVoice(next);
      return;
    }
    // the voice saved with the book stays, as if picked by hand (the settings rule, 2026-12-04)
    if (bookChanged && bookVoice && voice === bookVoice) {
      picked.current = true;
      return;
    }
    // a voice made before any book stays when it reads the book; otherwise the page picks as it would have
    if (firstBook && voice) {
      if (current?.lang === lang) return;
      autoPicked.current = voice;
      picked.current = false;
    }
    // a voice that still reads stays: the page picks only for no voice yet, or for a book in another language
    const own = voice === "" || (bookChanged && voice === autoPicked.current);
    if (lang === undefined || picked.current || !own || next === null || next === voice) return;
    autoPicked.current = next;
    if (voice || elsewhere) say(copy.voice.changedForBook);
    onVoice(next);
  }, [voices, lang, savedReaderComing]); // eslint-disable-line react-hooks/exhaustive-deps

  const usable = voices?.filter((v) => v.usable) ?? [];
  const none = voices !== null && usable.length === 0;
  const withTile = usable.length > 0 || tileOpen;
  useEffect(() => {
    if (focusTile.current && usable.length > 0) {
      focusTile.current = false;
      tileBox.current?.querySelector("button")?.focus();
    }
    if (focusButton.current && !withTile) {
      focusButton.current = false;
      buttonBox.current?.querySelector("button")?.focus();
    }
  }, [usable.length, voices, withTile]);
  useEffect(() => { if (voices !== null) onNoVoices?.(none); }, [voices, none]); // eslint-disable-line react-hooks/exhaustive-deps

  const chosen = voices?.find((v) => v.id === voice);
  const chosenName = chosen && voices ? voiceLabels(voices, lang, voice).get(chosen.id) ?? chosen.name : "";
  // the summary's "read by" names only a voice this reader can use
  const voiceShown = chosen?.usable ? chosenName : "";
  useEffect(() => { onVoiceName?.(voiceShown); }, [voiceShown]); // eslint-disable-line react-hooks/exhaustive-deps

  const cantUse = chosen && !chosen.usable && chosen.reason && !none && lang !== undefined ? chosen.reason : null;
  const shownKey = JSON.stringify({ messages: [failed?.message ?? null, cantUse].filter((m) => m !== null), failed: !!failed });
  useEffect(() => { onShown?.(JSON.parse(shownKey) as VoiceArea); }, [shownKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const body = useRef<HTMLDivElement>(null);
  const ownHeading = useRef<HTMLHeadingElement>(null);
  const heading = card.headingRef ?? ownHeading;
  const engineChange = useRef<EngineChangeHandle>(null);
  const readerChoice = useRef<ReaderChoiceHandle>(null);
  const characters = useRef<CharactersHandle>(null);
  // every guest's reader line names readers by what they are good at, and compares them by ear, online ones included
  // with their cost (reader choice, owner decision 2026-12-03); the owner keeps the Select with the model names
  const byEar = guest;
  const toCompare = pick?.readers.length ?? 0;
  useImperativeHandle(ref, () => ({
    pickEngine: () => (byEar ? (toCompare > 1 ? readerChoice.current?.open() : undefined) : engineChange.current?.open()),
    pickVoice: () => {
      const radios = Array.from(body.current?.querySelectorAll<HTMLElement>('[role="radio"]') ?? []).filter(
        (r) => !r.hasAttribute("disabled") && r.getAttribute("aria-disabled") !== "true" && !r.closest("[hidden]"));
      (radios.find((r) => r.getAttribute("aria-checked") === "true") ?? radios[0] ?? heading.current)?.focus();
    },
    openCast: (speaker) => characters.current?.open(speaker),
  }));

  const caps = me?.engines.find((e) => e.name === engine);
  const another = byEar ? toCompare > 1 : me ? otherChoices(me.engines, engine).length > 0 : false;
  const ownOnly = caps !== undefined && caps.local !== false && !caps.voice_kinds.includes("bundled");
  const summary = lang === undefined
    ? copy.voice.noBook
    : [voiceShown, chosen?.usable ? languageName(chosen.lang) : "", readerName(engine, caps, owner)]
      .filter(Boolean).join(" · ");
  const makeVoice = (trigger: "button" | "tile") => me && caps?.local !== false ? (
    <MakeVoice
      trigger={trigger}
      onOpenChange={trigger === "tile" ? (open) => { setTileOpen(open); focusButton.current = !open && usable.length === 0; } : undefined}
      me={me}
      engine={engine}
      design={design}
      onDesign={setDesign}
      defaultLang={lastLang}
      mine={(voices ?? []).filter((v) => v.mine)}
      onChanged={(gone) => {
        if (gone !== null && gone === voice) onVoice("");
        setReload((n) => n + 1);
      }}
      onMade={(v, w) => {
        setWarnings(w);
        setReload((n) => n + 1);
        picked.current = true;
        focusTile.current = usable.length === 0;
        onVoice(v.id); // the dialog gives the focus back to Make your own voice, so the step stays open
        onPicked?.(v.id);
      }}
    />
  ) : null;
  return (
    <StepCard id="voice" n={2} title={copy.voice.heading} summary={summary} {...card}
      state={lang === undefined ? "waiting" : card.state} headingRef={heading}
      waitingAction={lang === undefined ? makeVoice("button") : undefined}>
      <div ref={body}>
        {me && byEar ? (
          <ReaderChoice ref={readerChoice} me={me} bookId={bookId ?? null} voice={compareVoice ?? voice} lang={lang} engine={engine} pick={pick} studioPicked={studioPicked}
            onEngine={(e) => (onChosen ?? onEngine)(e)} onTermsAccepted={onTermsAccepted} />
        ) : me ? <EngineChange ref={engineChange} engines={me.engines} engine={engine} onEngine={onEngine} /> : null}
        <p role="status" aria-live="polite" className="my-2 text-sm text-muted-foreground">{announced}</p>
        {failed ? (
          <p role="alert" className="my-2 text-sm text-destructive">
            {failed.message}
            {owner && failed.status === 412 ? <>{" "}{copy.voice.keysByPlay}</> : null}
          </p>
        ) : null}
        {none && lang !== undefined ? (
          <p className="my-2 text-sm">
            {ownOnly ? copy.voice.noneOwnOnly(readerInSentence(engine, caps, owner)) : copy.voice.none}
            {another ? <>{" "}<button type="button" className={button.quiet} onClick={() => (byEar ? readerChoice.current?.open() : engineChange.current?.open())}>{byEar ? copy.readers.tryAnother : copy.make.fixes.pick_engine}</button></> : null}
          </p>
        ) : null}
        {cantUse ? <p role="alert" className="my-2 text-sm text-destructive">{copy.voice.cantUse(chosenName, cantUse)}</p> : null}
        {lang === undefined ? null : voices === null ? (
          failed ? null : <p role="status" className="my-2 text-sm text-muted-foreground">{copy.voice.loading}</p>
        ) : (
          <VoiceList voices={voices} voice={voice} lang={lang} viewerId={me?.id} guest={guest}
            tile={withTile ? <div ref={tileBox}>{makeVoice("tile")}</div> : undefined}
            note={<ProposalNote voices={voices} onChanged={() => setReload((n) => n + 1)} />}
            onVoice={(id) => { picked.current = true; setAnnounced(""); onVoice(id); onPicked?.(id); }} />
        )}
        {warnings.map((w) => <p key={w} role="status" className="my-2 text-sm text-muted-foreground">{w}</p>)}
        {/* neither while the list loads, so the trigger doesn't jump */}
        {lang === undefined || (voices === null ? !failed : withTile) ? null : <div ref={buttonBox}>{makeVoice("button")}</div>}
        {lang !== undefined && bookId && me && charactersFor(me) ? (
          <Characters ref={characters} me={me} bookId={bookId} ownBook={ownBook} engine={engine} voice={voice} chapters={chapters}
            bookVoices={bookVoices} onBookVoices={onBookVoices} onCastVoices={onCastVoices} />
        ) : null}
        {lang !== undefined && bookId && me ? <WordsToCheck bookId={bookId} engine={engine} voice={voice} me={me} /> : null}
        {lang !== undefined && bookId && me ? <Tones bookId={bookId} engine={engine} voice={voice} me={me} /> : null}
      </div>
    </StepCard>
  );
}
