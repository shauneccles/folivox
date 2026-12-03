import { useEffect, useRef, useState } from "react";
import { ApiFailure, useApi } from "./api/client";
import type { Book, Me, ReaderPick } from "./api/types";
import { copy } from "./copy";
import { BookStep, type BookStepHandle } from "./studio/BookStep";
import { MakeStep } from "./studio/MakeStep";
import type { Fix } from "./studio/Problems";
import type { StepId, StepView } from "./studio/StepCard";
import { VoiceStep, type VoiceArea, type VoiceStepHandle } from "./studio/VoiceStep";
import { People } from "./owner/People";
import { Queue } from "./owner/Queue";
import { VoiceCheck } from "./owner/VoiceCheck";
import { PEOPLE, QUEUE, VOICE_CHECK } from "./routes";
import { Ended } from "./shell/Ended";
import { Header } from "./shell/Header";
import { JOBS_POLL_MS, JobsProvider } from "./shell/useJobs";
import { MeContext, useMe } from "./shell/useMe";

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

/** The book a person last had open, kept in this browser per person; a browser that keeps nothing forgets it. */
const lastBook = {
  key: (personId: string) => `folivox.book.${personId}`,
  get(personId: string): string | null {
    try { return localStorage.getItem(this.key(personId)); } catch { return null; }
  },
  set(personId: string, bookId: string) {
    try { localStorage.setItem(this.key(personId), bookId); } catch { /* not kept: it opens empty next time */ }
  },
  /** The language of the last book opened; it outlives the book, which may be gone. */
  langKey: (personId: string) => `folivox.lang.${personId}`,
  getLang(personId: string): string | undefined {
    try { return localStorage.getItem(this.langKey(personId)) ?? undefined; } catch { return undefined; }
  },
  setLang(personId: string, lang: string) {
    try { localStorage.setItem(this.langKey(personId), lang); } catch { /* not kept: the dialog starts in English */ }
  },
  forget(personId: string) {
    try { localStorage.removeItem(this.key(personId)); } catch { /* nothing kept */ }
  },
};

/** The reader a guest chose for a book (a card of Try another reader), kept in this browser per person and book. */
const readerKept = {
  key: (personId: string, bookId: string) => `folivox.reader.${personId}.${bookId}`,
  get(personId: string, bookId: string): string | null {
    try { return localStorage.getItem(this.key(personId, bookId)); } catch { return null; }
  },
  set(personId: string, bookId: string, engine: string) {
    try { localStorage.setItem(this.key(personId, bookId), engine); } catch { /* not kept: the studio picks next time */ }
  },
};

/** The steps a fix carries out in, opened first; the others are done in Make it. */
const FIX_STEP: Partial<Record<Fix, StepId>> = { pick_all_chapters: "book", pick_engine: "voice", pick_voice: "voice" };

/** The three steps: the book, the voice, and making it, one open at a time. A book opening folds Book and opens Voice;
 *  a voice pressed opens Make it; a folded step's summary opens it. A fix the check offers opens the step that owns it,
 *  then is carried out there. The book open last time opens again, while it is still there. */
function Studio({ me, onJobEnded }: { me: Me; onJobEnded: () => void }) {
  const api = useApi();
  const [book, setBook] = useState<Book | null>(null);
  const [chapters, setChapters] = useState<number[]>([]);
  const [engine, setEngine] = useState(me.default_engine);
  /** A guest's: the studio's pick of reader for the open book in the chosen voice, and the readers to compare. */
  const [pick, setPick] = useState<ReaderPick | null>(null);
  /** The reader in use is the studio's pick, not one the guest chose: a new voice picks again. */
  const [studioPicked, setStudioPicked] = useState(true);
  const [voice, setVoice] = useState(""); // none before a book is open: the voice step picks one for its language
  /** The last catalog voice: a guest's readers are compared in it, also while an online reader reads in its own. */
  const [localVoice, setLocalVoice] = useState("");
  /** A guest's pick is being asked for: Make waits for the reader it will use. */
  const [picking, setPicking] = useState(false);
  const [voiceName, setVoiceName] = useState("");
  const [noVoices, setNoVoices] = useState(false);
  const [voiceArea, setVoiceArea] = useState<VoiceArea>({ messages: [], failed: false });
  const bookStep = useRef<BookStepHandle>(null);
  const voiceStep = useRef<VoiceStepHandle>(null);
  const bookId = book?.book_id ?? null;
  const [openStep, setOpenStep] = useState<StepId>("book");
  /** Asks for the open step's heading to take the focus, once per ask. */
  const [focusAsk, setFocusAsk] = useState(0);
  const headings = { book: useRef<HTMLHeadingElement>(null), voice: useRef<HTMLHeadingElement>(null), make: useRef<HTMLHeadingElement>(null) };
  /** The book whose chapters last moved the page on to Voice. */
  const movedOnFor = useRef<string | null>(null);
  /** The person opened a book (not the page, with the remembered one): Voice's heading takes the focus when it opens. */
  const openedByPerson = useRef(false);

  useEffect(() => { if (focusAsk > 0) headings[openStep].current?.focus(); }, [focusAsk]); // eslint-disable-line react-hooks/exhaustive-deps

  function show(step: StepId) {
    setOpenStep(step);
    setFocusAsk((n) => n + 1);
  }

  useEffect(() => {
    const kept = lastBook.get(me.id);
    if (!kept) return;
    let live = true;
    api.book(kept).then(
      (b) => { if (live) setBook((open) => open ?? b); }, // a book picked meanwhile wins
      (e: unknown) => { if (e instanceof ApiFailure && e.status === 404) lastBook.forget(me.id); }, // gone
    );
    return () => { live = false; };
  }, [api, me.id]);

  function open(next: Book) {
    if (next.book_id !== bookId) openedByPerson.current = true;
    setBook(next);
    lastBook.set(me.id, next.book_id);
    lastBook.setLang(me.id, next.lang);
  }

  // A guest's reader is picked for the book once its voice is known (reader choice, owner decision 2026-12-03), unless
  // they chose one for this book. The owner picks by name, as before. An older server without the pick: the old line.
  const guest = me.role !== "owner";
  const local = me.engines.find((e) => e.name === engine)?.local !== false;
  useEffect(() => { if (local && voice) setLocalVoice(voice); }, [local, voice]);
  const compareVoice = local ? voice : localVoice;
  // a guest who starts on an online reader has no studio voice yet: their readers are compared in their start voice
  // when it is a studio one, else the first studio voice that can be used for the book's language
  const lang = book?.lang;
  useEffect(() => {
    if (!guest || !bookId || local || localVoice) return;
    const studioReader = me.engines.find((e) => e.local !== false && e.ready);
    if (!studioReader) return;
    let live = true;
    api.voices(studioReader.name).then((list) => {
      if (!live) return;
      const usable = list.filter((v) => v.usable);
      const first = usable.find((v) => v.id === me.default_voice) ?? usable.find((v) => v.lang === lang) ?? usable[0];
      if (first) setLocalVoice(first.id);
    }, () => {});
    return () => { live = false; };
  }, [api, guest, bookId, local, localVoice, lang, me.engines, me.default_voice]);
  useEffect(() => {
    if (!guest || !bookId || !compareVoice) { setPick(null); setPicking(false); return; }
    let live = true;
    setPicking(true);
    Promise.resolve().then(() => api.readers(bookId, compareVoice)).then(
      (p) => {
        if (!live) return;
        setPicking(false);
        setPick(p);
        const kept = readerKept.get(me.id, bookId);
        if (kept && p.readers.some((r) => r.engine === kept)) {
          setEngine(kept);
          setStudioPicked(false);
        } else if (p.pick) {
          setEngine(p.pick.engine);
          setStudioPicked(true);
        } else setStudioPicked(true); // nothing chosen for this book: the next pick is the studio's
      },
      () => { if (live) { setPick(null); setPicking(false); } },
    );
    return () => { live = false; };
  }, [api, guest, bookId, compareVoice, me.id]);

  function chosen(next: string) {
    setEngine(next);
    setStudioPicked(false);
    if (bookId) readerKept.set(me.id, bookId, next);
  }

  // The chapters arrive once per book opened: the first time a book has some chosen, Book folds and Voice opens.
  function chaptersChosen(next: number[]) {
    setChapters(next);
    if (next.length === 0 || bookId === null || movedOnFor.current === bookId) return;
    movedOnFor.current = bookId;
    setOpenStep("voice");
    if (openedByPerson.current) setFocusAsk((n) => n + 1);
    openedByPerson.current = false;
  }

  // Voice stays open after any pick: the person may still change it, and Make it's header says Next.
  function voicePicked(id: string) {
    setVoice(id);
  }

  // The step opens first, so the fix runs once its content is no longer inert.
  function fix(code: Fix) {
    const step = FIX_STEP[code];
    if (step) show(step);
    requestAnimationFrame(() => {
      if (code === "pick_all_chapters") bookStep.current?.selectAll();
      else if (code === "pick_engine") voiceStep.current?.pickEngine();
      else if (code === "pick_voice") voiceStep.current?.pickVoice();
    });
  }

  const card = (step: StepId): StepView => ({ state: step === openStep ? "open" : "folded", onOpen: () => show(step), headingRef: headings[step] });
  return (
    <div className="mx-auto grid max-w-[712px] grid-cols-[minmax(0,1fr)] gap-3 px-4 pb-10">
      <BookStep ref={bookStep} book={book} onBook={open} onChapters={chaptersChosen} owner={me.role === "owner"} card={card("book")} />
      <VoiceStep ref={voiceStep} engine={engine} voice={voice} onEngine={setEngine} onVoice={voicePicked} onVoiceName={setVoiceName}
        pick={pick} studioPicked={studioPicked} onChosen={chosen} onTermsAccepted={onJobEnded} compareVoice={compareVoice}
        onNoVoices={setNoVoices} onShown={setVoiceArea} lang={book?.lang} bookId={bookId} lastLang={lastBook.getLang(me.id)} card={card("voice")} />
      <MakeStep me={me} bookId={bookId} chapters={chapters} engine={engine} voice={voice} voiceName={voiceName} onFix={fix}
        noVoices={noVoices} voiceArea={voiceArea} onJobEnded={onJobEnded} onTermsAccepted={onJobEnded} card={card("make")}
        toCompare={guest ? pick?.readers.length ?? 0 : undefined} picking={guest && picking} />
    </div>
  );
}

export function App() {
  const { me, ended, failed, refresh } = useMe();
  const hash = useHash();
  if (ended) return <Ended />;
  if (failed) return <main><p role="alert">{copy.somethingWentWrong}</p></main>;
  if (!me) return <main><p>{copy.loading}</p></main>;

  const OwnerPage = hash === PEOPLE ? People : hash === QUEUE ? Queue : hash === VOICE_CHECK ? VoiceCheck : null;
  return (
    <MeContext.Provider value={me}>
      <Header me={me} page={hash === PEOPLE ? "people" : hash === QUEUE ? "queue" : hash === VOICE_CHECK ? "voices" : "studio"} />
      <main>
        {OwnerPage === null ? (
          <>
            <JobsProvider pollMs={JOBS_POLL_MS}><Studio me={me} onJobEnded={refresh} /></JobsProvider>
          </>
        ) : me.role === "owner" ? (
          <OwnerPage />
        ) : (
          <p role="alert">{copy.ownerOnly}</p>
        )}
      </main>
    </MeContext.Provider>
  );
}
