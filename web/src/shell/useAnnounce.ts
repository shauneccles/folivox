import { useCallback, useEffect, useRef, useState } from "react";

/** A polite announcement: `said` goes in an aria-live region, `announce` puts words there. It is cleared first, so the
 *  same words said twice in a row are announced twice (review M5: one hook, not three copies). */
export function useAnnounce(): [said: string, announce: (text: string) => void] {
  const [said, setSaid] = useState("");
  const speak = useRef<number | undefined>(undefined);
  const announce = useCallback((text: string) => {
    clearTimeout(speak.current);
    setSaid("");
    speak.current = window.setTimeout(() => setSaid(text), 50);
  }, []);
  useEffect(() => () => clearTimeout(speak.current), []);
  return [said, announce];
}
