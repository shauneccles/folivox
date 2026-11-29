import { useEffect, useRef, useState } from "react";
import type { Book, Me } from "./api/types";
import { copy } from "./copy";
import { BookStep, type BookStepHandle } from "./studio/BookStep";
import { MakeStep } from "./studio/MakeStep";
import type { Fix } from "./studio/Problems";
import { VoiceStep, type VoiceStepHandle } from "./studio/VoiceStep";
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

/** The three steps: the book, the voice, and making it. A fix the check offers goes to the step that owns it. */
function Studio({ me }: { me: Me }) {
  const [book, setBook] = useState<Book | null>(null);
  const [chapters, setChapters] = useState<number[]>([]);
  const [engine, setEngine] = useState(me.default_engine);
  const [voice, setVoice] = useState(me.default_voice);
  const [voiceName, setVoiceName] = useState("");
  const bookStep = useRef<BookStepHandle>(null);
  const voiceStep = useRef<VoiceStepHandle>(null);
  const bookId = book?.book_id ?? null;

  function fix(code: Fix) {
    if (code === "pick_all_chapters") bookStep.current?.selectAll();
    else if (code === "pick_engine") voiceStep.current?.pickEngine();
    else if (code === "pick_voice") voiceStep.current?.pickVoice();
  }

  return (
    <>
      <BookStep ref={bookStep} book={book} onBook={setBook} onChapters={setChapters} owner={me.role === "owner"} />
      <VoiceStep ref={voiceStep} engine={engine} voice={voice} onEngine={setEngine} onVoice={setVoice}
        onVoiceName={setVoiceName} bookId={bookId} />
      <MakeStep me={me} bookId={bookId} chapters={chapters} engine={engine} voice={voice} voiceName={voiceName} onFix={fix} />
    </>
  );
}

export function App() {
  const { me, ended, failed } = useMe();
  const hash = useHash();
  if (ended) return <Ended />;
  if (failed) return <main><p role="alert">{copy.somethingWentWrong}</p></main>;
  if (!me) return <main><p>{copy.loading}</p></main>;

  const ownerPage = hash === PEOPLE ? copy.menu.people : hash === QUEUE ? copy.menu.queue : null;
  return (
    <MeContext.Provider value={me}>
      <Header me={me} />
      <main>
        {ownerPage === null ? (
          <>
            <h1>{copy.title}</h1>
            <p>{copy.tagline}</p>
            <Studio me={me} />
          </>
        ) : me.role === "owner" ? (
          <h1>{ownerPage}</h1>
        ) : (
          <p role="alert">{copy.ownerOnly}</p>
        )}
      </main>
    </MeContext.Provider>
  );
}
