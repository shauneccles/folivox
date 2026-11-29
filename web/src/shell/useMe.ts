import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Unauthorized, useApi, useEnded } from "../api/client";
import type { Me } from "../api/types";

/** The signed-in person once the page has them, so the parts below ask the server once, not each on their own. */
export const MeContext = createContext<Me | null>(null);

/** How the page starts over; an object so tests can stand in for the browser's reload. */
export const page = { reload: () => window.location.reload() };

/**
 * The signed-in person, fetched once (or read from MeContext), and again whenever the window takes the focus or
 * refresh() is called (a job ended: the allowance changed). A session another tab changed (someone else signed in in
 * this browser) reloads the page, so no page acts for the person it was opened for while the server hears someone
 * else. `ended` is true once any call has found the session over.
 */
export function useMe(): { me: Me | null; ended: boolean; failed: boolean; refresh: () => void } {
  const api = useApi();
  const ended = useEnded();
  const known = useContext(MeContext);
  const [me, setMe] = useState<Me | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (known) return;
    let current = true;
    api.me().then(
      (m) => { if (current) setMe(m); },
      (e: unknown) => { if (current && !(e instanceof Unauthorized)) setFailed(true); },
    );
    return () => { current = false; };
  }, [api, known]);
  const id = me?.id ?? null;
  const refresh = useCallback(() => {
    if (known || id === null || ended) return;
    api.me().then((m) => { if (m.id !== id) page.reload(); else setMe(m); }, () => {}); // an ended session shows its own screen
  }, [api, known, id, ended]);
  useEffect(() => {
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [refresh]);
  return { me: known ?? me, ended, failed, refresh };
}
