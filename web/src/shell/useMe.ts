import { useEffect, useState } from "react";
import { Unauthorized, useApi, useEnded } from "../api/client";
import type { Me } from "../api/types";

/** The signed-in person, fetched once. `ended` is true once any call has found the session over. */
export function useMe(): { me: Me | null; ended: boolean; failed: boolean } {
  const api = useApi();
  const ended = useEnded();
  const [me, setMe] = useState<Me | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    api.me().then(
      (m) => { if (current) setMe(m); },
      (e: unknown) => { if (current && !(e instanceof Unauthorized)) setFailed(true); },
    );
    return () => { current = false; };
  }, [api]);
  return { me, ended, failed };
}
