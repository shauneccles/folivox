import { useEffect, useRef, useState } from "react";
import { ApiFailure, useApi } from "./api/client";
import type { Book, Me } from "./api/types";
import { copy } from "./copy";
import { BookStep, type BookStepHandle } from "./studio/BookStep";
import { MakeStep } from "./studio/MakeStep";
import type { Fix } from "./studio/Problems";
import type { StepId, StepView } from "./studio/StepCard";
import { VoiceStep, type VoiceArea, type VoiceStepHandle } from "./studio/VoiceStep";
import { Ended } from "./shell/Ended";
import { Header } from "./shell/Header";
import { MeContext, useMe } from "./shell/useMe";

/** The book last open, kept in this browser; a browser that keeps nothing forgets it. */
const lastBook = {
  key: "folivox.book",
  get(): string | null {
    try { return localStorage.getItem(this.key); } catch { return null; }
  },
  set(bookId: string) {
    try { localStorage.setItem(this.key, bookId); } catch { /* not kept: it opens empty next time */ }
  },
  /** The language of the last book opened; it outlives the book, which may be gone. */
  langKey: "folivox.lang",
  getLang(): string | undefined {
    try { return localStorage.getItem(this.langKey) ?? undefined; } catch { return undefined; }
  },
  setLang(lang: string) {
    try { localStorage.setItem(this.langKey, lang); } catch { /* not kept: the dialog starts in English */ }
  },
  forget() {
    try { localStorage.removeItem(this.key); } catch { /* nothing kept */ }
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
  const [voice, setVoice] = useState(""); // none before a book is open: the voice step picks one for its language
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
  /** A book was opened by hand (not the remembered one, by the page): Voice's heading takes the focus when it opens. */
  const openedByHand = useRef(false);

  useEffect(() => { if (focusAsk > 0) headings[openStep].current?.focus(); }, [focusAsk]); // eslint-disable-line react-hooks/exhaustive-deps

  function show(step: StepId) {
    setOpenStep(step);
    setFocusAsk((n) => n + 1);
  }

  useEffect(() => {
    const kept = lastBook.get();
    if (!kept) return;
    let live = true;
    api.book(kept).then(
      (b) => { if (live) setBook((open) => open ?? b); }, // a book picked meanwhile wins
      (e: unknown) => { if (e instanceof ApiFailure && e.status === 404) lastBook.forget(); }, // gone
    );
    return () => { live = false; };
  }, [api]);

  function open(next: Book) {
    if (next.book_id !== bookId) openedByHand.current = true;
    setBook(next);
    lastBook.set(next.book_id);
    lastBook.setLang(next.lang);
  }

  // The chapters arrive once per book opened: the first time a book has some chosen, Book folds and Voice opens.
  function chaptersChosen(next: number[]) {
    setChapters(next);
    if (next.length === 0 || bookId === null || movedOnFor.current === bookId) return;
    movedOnFor.current = bookId;
    setOpenStep("voice");
    if (openedByHand.current) setFocusAsk((n) => n + 1);
    openedByHand.current = false;
  }

  // Voice stays open after any pick: it may still change, and Make it's header says Next.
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
      <BookStep ref={bookStep} book={book} onBook={open} onChapters={chaptersChosen} card={card("book")} />
      <VoiceStep ref={voiceStep} engine={engine} voice={voice} onEngine={setEngine} onVoice={voicePicked} onVoiceName={setVoiceName}
        onNoVoices={setNoVoices} onShown={setVoiceArea} lang={book?.lang} bookId={bookId} lastLang={lastBook.getLang()} card={card("voice")} />
      <MakeStep me={me} bookId={bookId} chapters={chapters} engine={engine} voice={voice} voiceName={voiceName} onFix={fix}
        noVoices={noVoices} voiceArea={voiceArea} onJobEnded={onJobEnded} card={card("make")} />
    </div>
  );
}

export function App() {
  const { me, ended, failed, refresh } = useMe();
  if (ended) return <Ended />;
  if (failed) return <main><p role="alert">{copy.somethingWentWrong}</p></main>;
  if (!me) return <main><p>{copy.loading}</p></main>;
  return (
    <MeContext.Provider value={me}>
      <Header />
      <main>
        <Studio me={me} onJobEnded={refresh} />
      </main>
    </MeContext.Provider>
  );
}