import { useEffect, useRef } from "react";
import { useEnded } from "../api/client";

/** Runs `fn` now and every `ms` after, while `on`, until the component goes or the session ends. A slow run is never
 *  overlapped. Every page poll goes through here, so none outlives the session (review I4). */
export function usePoll(fn: () => unknown, ms: number, on = true): void {
  const ended = useEnded();
  const latest = useRef(fn);
  latest.current = fn;
  useEffect(() => {
    if (ended || !on) return;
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
  }, [ended, ms, on]);
}
