import { useEffect, useState } from "react";
import { copy } from "./copy";
import { PEOPLE, QUEUE } from "./routes";
import { Ended } from "./shell/Ended";
import { Header } from "./shell/Header";
import { useMe } from "./shell/useMe";

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

export function App() {
  const { me, ended, failed } = useMe();
  const hash = useHash();
  if (ended) return <Ended />;
  if (failed) return <main><p role="alert">{copy.somethingWentWrong}</p></main>;
  if (!me) return <main><p>{copy.loading}</p></main>;

  const ownerPage = hash === PEOPLE ? copy.menu.people : hash === QUEUE ? copy.menu.queue : null;
  return (
    <>
      <Header me={me} />
      <main>
        {ownerPage === null ? (
          <>
            <h1>{copy.title}</h1>
            <p>{copy.tagline}</p>
          </>
        ) : me.role === "owner" ? (
          <h1>{ownerPage}</h1>
        ) : (
          <p role="alert">{copy.ownerOnly}</p>
        )}
      </main>
    </>
  );
}
