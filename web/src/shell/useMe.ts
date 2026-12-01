import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Unauthorized, useApi, useEnded } from "../api/client";
import type { Me } from "../api/types";

/** What the studio offers once the page has it, so the parts below ask the server once, not each on their own. */
export const MeContext = createContext<Me | null>(null);

/**
 * What the studio offers, fetched once (or read from MeContext), and again whenever the window takes the focus or
 * refresh() is called (a job ended: a reader may be ready now). `ended` is true once any call has found the session
 * over.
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
  const loaded = me !== null;
  const refresh = useCallback(() => {
    if (known || !loaded || ended) return;
    api.me().then(setMe, () => {}); // an ended session shows its own screen
  }, [api, known, loaded, ended]);
  useEffect(() => {
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [refresh]);
  return { me: known ?? me, ended, failed, refresh };
}
