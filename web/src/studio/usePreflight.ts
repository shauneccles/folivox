import { useCallback, useEffect, useRef, useState } from "react";
import { Unauthorized, useApi } from "../api/client";
import type { Estimate, PlanBody, Problem } from "../api/types";
import { copy } from "../copy";

/** How long the plan must stay unchanged before it is checked. */
export const DEBOUNCE_MS = 250;

export interface Preflight {
  problems: Problem[];
  /** The last answer's estimate; null before the first. */
  estimate: Estimate | null;
  /** The plan that answer was asked for; null before the first. */
  asked: PlanBody | null;
  /** The plan has changed since the answer shown, or its answer has not come yet. */
  pending: boolean;
  /** Asks again for the same plan (the studio may have changed: a reader set up, a busy studio freed). */
  recheck: () => void;
}

/**
 * The server's check of a plan, asked 250 ms after the plan last changed, and again when the window takes the focus or
 * recheck() is called. Every ask takes a new number, and an answer is shown only while its number is the latest, so a
 * slow answer for an earlier plan never replaces the answer for the current one.
 */
export function usePreflight(plan: PlanBody | null, stamp = ""): Preflight {
  const api = useApi();
  // `stamp`: what the server reads beside the plan (the book's language and split): a change asks again, unsent
  const body = plan ? JSON.stringify(plan) : "";
  const key = body && `${body}\n${stamp}`;
  const latest = useRef(0);
  const [round, setRound] = useState(0);
  const recheck = useCallback(() => setRound((n) => n + 1), []);
  useEffect(() => {
    window.addEventListener("focus", recheck);
    return () => window.removeEventListener("focus", recheck);
  }, [recheck]);
  const [answer, setAnswer] = useState<{ key: string; problems: Problem[]; estimate: Estimate | null; asked: PlanBody | null }>({
    key: "", problems: [], estimate: null, asked: null,
  });

  useEffect(() => {
    const ask = ++latest.current;
    if (!key) return;
    const timer = setTimeout(() => {
      api.preflight(JSON.parse(body) as PlanBody).then(
        (r) => { if (ask === latest.current) setAnswer({ key, problems: r.problems, estimate: r.estimate, asked: JSON.parse(body) as PlanBody }); },
        (e: unknown) => {
          if (ask !== latest.current || e instanceof Unauthorized) return; // the ended screen says that one
          const failed: Problem = { code: "preflight_failed", message: copy.make.checkFailed, blocking: true, fix: null };
          setAnswer({ key, problems: [failed], estimate: null, asked: null });
        },
      );
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [api, key, round]);

  if (!key) return { problems: [], estimate: null, asked: null, pending: false, recheck };
  return { problems: answer.problems, estimate: answer.estimate, asked: answer.asked, pending: answer.key !== key, recheck };
}
