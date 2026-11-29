import { useEffect, useRef, useState } from "react";
import { ApiFailure, useApi } from "./api/client";
import type { Book, Me } from "./api/types";
import { copy } from "./copy";
import { BookStep, type BookStepHandle } from "./studio/BookStep";
import { MakeStep } from "./studio/MakeStep";
import type { Fix } from "./studio/Problems";
import { VoiceStep, type VoiceArea, type VoiceStepHandle } from "./studio/VoiceStep";
import { People } from "./owner/People";
import { Queue } from "./owner/Queue";
import { PEOPLE, QUEUE } from "./routes";
import { Ended } from "./shell/Ended";
import { Header } from "./shell/Header";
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
  forget(personId: string) {
    try { localStorage.removeItem(this.key(personId)); } catch { /* nothing kept */ }
  },
};

/** The three steps: the book, the voice, and making it. A fix the check offers goes to the step that owns it. The book
 *  open last time opens again, while it is still there. */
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
    setBook(next);
    lastBook.set(me.id, next.book_id);
  }

  function fix(code: Fix) {
    if (code === "pick_all_chapters") bookStep.current?.selectAll();
    else if (code === "pick_engine") voiceStep.current?.pickEngine();
    else if (code === "pick_voice") voiceStep.current?.pickVoice();
  }

  return (
    <>
      <BookStep ref={bookStep} book={book} onBook={open} onChapters={setChapters} owner={me.role === "owner"} />
      <VoiceStep ref={voiceStep} engine={engine} voice={voice} onEngine={setEngine} onVoice={setVoice} onVoiceName={setVoiceName}
        onNoVoices={setNoVoices} onShown={setVoiceArea} lang={book?.lang} />
      <MakeStep me={me} bookId={bookId} chapters={chapters} engine={engine} voice={voice} voiceName={voiceName} onFix={fix}
        noVoices={noVoices} voiceArea={voiceArea} onJobEnded={onJobEnded} />
    </>
  );
}

export function App() {
  const { me, ended, failed, refresh } = useMe();
  const hash = useHash();
  if (ended) return <Ended />;
  if (failed) return <main><p role="alert">{copy.somethingWentWrong}</p></main>;
  if (!me) return <main><p>{copy.loading}</p></main>;

  const OwnerPage = hash === PEOPLE ? People : hash === QUEUE ? Queue : null;
  return (
    <MeContext.Provider value={me}>
      <Header me={me} brand={OwnerPage !== null} />
      <main>
        {OwnerPage === null ? (
          <>
            <h1>{copy.title}</h1>
            <p>{copy.tagline}</p>
            <Studio me={me} onJobEnded={refresh} />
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
