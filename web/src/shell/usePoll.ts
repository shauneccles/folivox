import { useEffect, useRef } from "react";
import { Unauthorized, useEnded } from "../api/client";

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
    let timer: ReturnType<typeof setInterval> | undefined;
    const tick = async () => {
      if (running) return;
      running = true;
      try {
        await latest.current();
      } catch (e) {
        // a failed run is tried again on the next tick; an ended session stops it now, before `ended` re-renders
        if (e instanceof Unauthorized) {
          stopped = true;
          clearInterval(timer);
        }
      } finally {
        running = false;
      }
    };
    void tick();
    timer = setInterval(() => { if (!stopped) void tick(); }, ms);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [ended, ms, on]);
}
