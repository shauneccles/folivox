import { useEffect, useRef, useState } from "react";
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
}

/**
 * The server's check of a plan, asked 250 ms after the plan last changed. Every change takes a new number, and an
 * answer is shown only while its number is the latest, so a slow answer for an earlier plan never replaces the
 * answer for the current one.
 */
export function usePreflight(plan: PlanBody | null): Preflight {
  const api = useApi();
  const key = plan ? JSON.stringify(plan) : "";
  const latest = useRef(0);
  const [answer, setAnswer] = useState<{ key: string; problems: Problem[]; estimate: Estimate | null; asked: PlanBody | null }>({
    key: "", problems: [], estimate: null, asked: null,
  });

  useEffect(() => {
    const ask = ++latest.current;
    if (!key) return;
    const timer = setTimeout(() => {
      api.preflight(JSON.parse(key) as PlanBody).then(
        (r) => { if (ask === latest.current) setAnswer({ key, problems: r.problems, estimate: r.estimate, asked: JSON.parse(key) as PlanBody }); },
        (e: unknown) => {
          if (ask !== latest.current || e instanceof Unauthorized) return; // the ended screen says that one
          const failed: Problem = { code: "preflight_failed", message: copy.make.checkFailed, blocking: true, fix: null };
          setAnswer({ key, problems: [failed], estimate: null, asked: null });
        },
      );
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [api, key]);

  if (!key) return { problems: [], estimate: null, asked: null, pending: false };
  return { problems: answer.problems, estimate: answer.estimate, asked: answer.asked, pending: answer.key !== key };
}
