import { useEffect, useRef } from "react";
import { useEnded } from "../api/client";

/** Runs `fn` now and every `ms` after, until the component goes or the session ends. A slow run is never overlapped. */
export function usePoll(fn: () => unknown, ms: number): void {
  const ended = useEnded();
  const latest = useRef(fn);
  latest.current = fn;
  useEffect(() => {
    if (ended) return;
    let stopped = false;
    let running = false;
    const tick = async () => {
      if (running) return;
      running = true;
      try {
        await latest.current();
      } catch {
        /* a failed run is tried again on the next tick; a finished session stops the poll through `ended` */
      } finally {
        running = false;
      }
    };
    void tick();
    const timer = setInterval(() => { if (!stopped) void tick(); }, ms);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [ended, ms]);
}
