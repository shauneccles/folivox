import { createContext, useContext, useState, type ReactNode } from "react";
import { useApi } from "../api/client";
import type { Entry } from "../api/types";
import { usePoll } from "./usePoll";

/** The queue as /jobs last listed it, and the mark taken when that list was asked for (see mark). */
export interface JobsFeed {
  entries: Entry[];
  askedAt: number;
}

/** How often the studio page asks for the queue. */
export const JOBS_POLL_MS = 2000;

let marks = 0;
/** A point in the page's time: a change made here after a list was asked for has a later mark than the list. */
export function mark(): number {
  marks += 1;
  return marks;
}

const JobsContext = createContext<JobsFeed | null | undefined>(undefined);

/** One /jobs poll for the studio page, which every part that follows jobs reads (review M17: a voice design waiting
 *  and Make it each polled on their own). */
export function JobsProvider({ pollMs, children }: { pollMs: number; children: ReactNode }) {
  const feed = useJobsPoll(pollMs, true);
  return <JobsContext.Provider value={feed}>{children}</JobsContext.Provider>;
}

function useJobsPoll(pollMs: number, on: boolean): JobsFeed | null {
  const api = useApi();
  const [feed, setFeed] = useState<JobsFeed | null>(null);
  usePoll(async () => {
    const askedAt = mark();
    setFeed({ entries: await api.jobs(), askedAt });
  }, pollMs, on);
  return feed;
}

/** The queue, from the page's one poll; a part shown on its own (no JobsProvider) polls for itself. */
export function useJobs(pollMs: number): JobsFeed | null {
  const shared = useContext(JobsContext);
  const own = useJobsPoll(pollMs, shared === undefined);
  return shared === undefined ? own : shared;
}
