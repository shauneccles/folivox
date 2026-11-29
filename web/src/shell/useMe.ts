import { createContext, useContext, useEffect, useState } from "react";
import { Unauthorized, useApi, useEnded } from "../api/client";
import type { Me } from "../api/types";

/** The signed-in person once the page has them, so the parts below ask the server once, not each on their own. */
export const MeContext = createContext<Me | null>(null);

/** The signed-in person, fetched once (or read from MeContext). `ended` is true once any call has found the session over. */
export function useMe(): { me: Me | null; ended: boolean; failed: boolean } {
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
  return { me: known ?? me, ended, failed };
}
