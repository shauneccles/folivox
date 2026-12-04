import { useEffect, useRef, useState } from "react";
import { ApiFailure, useApi } from "./api/client";
import type { Book, Me, Problem } from "./api/types";
import { copy } from "./copy";
import { BookStep, type BookStepHandle } from "./studio/BookStep";
import { MakeStep } from "./studio/MakeStep";
import type { Fix } from "./studio/Problems";
import type { StepId, StepView } from "./studio/StepCard";
import { useReaderPick } from "./studio/useReaderPick";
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

/** The steps a fix carries out in, opened first; the others are done in Make it. */
const FIX_STEP: Partial<Record<Fix, StepId>> = {
  pick_all_chapters: "book", pick_language: "book", pick_engine: "voice", pick_voice: "voice", open_cast: "voice",
};

/** The three steps: the book, the voice, and making it, one open at a time. A book opening folds Book and opens Voice;
 *  a voice pressed opens Make it; a folded step's summary opens it. A fix the check offers opens the step that owns it,
 *  then is carried out there. The book open last time opens again, while it is still there. */
function Studio({ me, onJobEnded }: { me: Me; onJobEnded: () => void }) {
  const api = useApi();
  const [book, setBook] = useState<Book | null>(null);
  const [chapters, setChapters] = useState<number[]>([]);
  /** Said on Make it when a new split made the chosen chapters hold more (review N1); gone with the next choice. */
  const [chapterNote, setChapterNote] = useState<string | null>(null);
  const [engine, setEngine] = useState(me.default_engine);
  const [voice, setVoice] = useState(""); // none before a book is open: the voice step picks one for its language
  const [voiceName, setVoiceName] = useState("");
  const [noVoices, setNoVoices] = useState(false);
  const [voiceArea, setVoiceArea] = useState<VoiceArea>({ messages: [], failed: false });
  /** How many voices the open book's cast reads with (Make with N voices). */
  const [castVoices, setCastVoices] = useState(0);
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

  /** The book's saved voice, and for the owner its saved reader, taken as it opens (the settings rule, 2026-12-04); a
   *  guest's reader is taken by useReaderPick, over the studio's pick. Nothing saved: the page's own ways, as before. */
  function adopt(b: Book) {
    if (b.voice) setVoice(b.voice);
    if (me.role === "owner" && b.engine && me.engines.some((e) => e.name === b.engine)) setEngine(b.engine);
  }
  const openId = useRef<string | null>(null);
  /** The reader, voice and speed saved with each book in this visit, by book. */
  const savedHere = useRef<Record<string, Partial<Book>>>({});
  openId.current = bookId;

  useEffect(() => {
    const kept = lastBook.get(me.id);
    if (!kept) return;
    let live = true;
    api.book(kept).then(
      (b) => { if (live && openId.current === null) { adopt(b); setBook(b); } }, // a book picked meanwhile wins
      (e: unknown) => { if (e instanceof ApiFailure && e.status === 404) lastBook.forget(me.id); }, // gone
    );
    return () => { live = false; };
  }, [api, me.id]);

  /** The open book was removed: nothing is open, and it isn't opened again on the next visit (Undo opens it). */
  function closeBook() {
    setBook(null);
    lastBook.forget(me.id);
  }

  function open(listed: Book) {
    const next = { ...listed, ...savedHere.current[listed.book_id] };
    if (next.book_id !== bookId) {
      openedByPerson.current = true;
      adopt(next);
    }
    setBook(next);
    // a list can be older than the book's saved checks and reading aids (changed in Make it since): they are read
    // again from the book as it opens (re-review N2)
    api.book(next.book_id).then(
      (fresh) => setBook((b) => (b?.book_id === fresh.book_id
        ? { ...b, takes: fresh.takes, qa_level: fresh.qa_level, stress: fresh.stress } : b)),
      () => { /* the list's values stay */ },
    );
    lastBook.set(me.id, next.book_id);
    lastBook.setLang(me.id, next.lang);
  }

  const guest = me.role !== "owner";
  /** The open book is the person's own: what they pick is saved with it. On another person's book (the owner's All
   *  books) its saved values are read and nothing is saved to it. */
  const ownBook = !book?.person || book.person.id === me.id;
  /** Saves a reader, voice or speed the person picked with their book, as its split is. What was saved in this visit is
   *  kept too, so the book opened again from a list read before still has it (review L4). */
  function saveBook(changes: { engine?: string; voice?: string; speed?: number }) {
    if (!bookId || !ownBook) return;
    savedHere.current[bookId] = { ...savedHere.current[bookId], ...changes };
    setBook((b) => (b ? { ...b, ...changes } : b));
    api.putBookSettings(bookId, changes).catch(() => { /* not kept: the book opens as before next time */ });
  }
  const { pick, studioPicked, picking, compareVoice, chosen, settledFor } = useReaderPick({ me, bookId, lang: book?.lang, engine, voice, setEngine,
    bookEngine: book?.engine ?? null, onSave: (e) => saveBook({ engine: e }) });

  // The chapters arrive once per book opened: the first time a book has some chosen, Book folds and Voice opens.
  function chaptersChosen(next: number[], note?: string) {
    setChapters(next);
    setChapterNote(note ?? null);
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
  function fix(code: Fix, problem?: Problem) {
    if (code === "set_language") { // done where it is: Book saves the language and the check runs again
      if (problem?.lang) bookStep.current?.setLanguage(problem.lang);
      return;
    }
    const step = FIX_STEP[code];
    if (step) show(step);
    requestAnimationFrame(() => {
      if (code === "pick_all_chapters") bookStep.current?.selectAll();
      else if (code === "pick_language") bookStep.current?.chooseLanguage();
      else if (code === "pick_engine") voiceStep.current?.pickEngine();
      else if (code === "pick_voice") voiceStep.current?.pickVoice();
      else if (code === "open_cast") voiceStep.current?.openCast(problem?.speaker ?? null);
    });
  }

  const card = (step: StepId): StepView => ({ state: step === openStep ? "open" : "folded", onOpen: () => show(step), headingRef: headings[step] });
  return (
    <div className="mx-auto grid max-w-[712px] grid-cols-[minmax(0,1fr)] gap-3 px-4 pb-10">
      <BookStep ref={bookStep} book={book} onBook={open} onClose={closeBook} onChapters={chaptersChosen} owner={me.role === "owner"} card={card("book")} />
      <VoiceStep ref={voiceStep} engine={engine} voice={voice} onEngine={(e) => { setEngine(e); saveBook({ engine: e }); }} onVoice={voicePicked}
        onPicked={(v) => saveBook({ voice: v })} bookVoice={book?.voice ?? null}
        savedReaderComing={guest && !!book?.engine && book.engine !== engine && settledFor !== bookId} onVoiceName={setVoiceName}
        pick={pick} studioPicked={studioPicked} onChosen={chosen} onTermsAccepted={onJobEnded} compareVoice={compareVoice}
        onNoVoices={setNoVoices} onShown={setVoiceArea} lang={book?.lang} bookId={bookId} lastLang={lastBook.getLang(me.id)} card={card("voice")}
        chapters={chapters} ownBook={ownBook} bookVoices={book?.voices ?? "one"}
        onBookVoices={(voices) => setBook((b) => (b ? { ...b, voices } : b))} onCastVoices={setCastVoices} />
      <MakeStep me={me} bookId={bookId} chapters={chapters} engine={engine} voice={voice} voiceName={voiceName} onFix={fix}
        bookStamp={book ? `${book.lang}:${book.depth}:${book.voices}` : ""} bookVoices={book?.voices}
        bookChecks={book ? { takes: book.takes ?? null, qa_level: book.qa_level ?? null } : undefined} castVoices={castVoices}
        lang={book?.lang} bookStress={book?.stress ?? null} bookSpeed={book?.speed ?? null} onSpeed={(s) => saveBook({ speed: s })} ownBook={ownBook} chapterNote={chapterNote ?? undefined}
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
