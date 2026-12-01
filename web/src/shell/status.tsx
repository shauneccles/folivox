import type { EntryState } from "../api/types";

/** Whole percent done, or null when either count is missing or the total is not above zero. */
export function share(done: unknown, total: unknown): number | null {
  const d = Number(done);
  const t = Number(total);
  return Number.isFinite(d) && Number.isFinite(t) && t > 0 ? Math.min(100, Math.round((100 * d) / t)) : null;
}

/** The colours of a status pill: red when failed, the accent while live or done, muted otherwise. */
export function pillColours(state: EntryState): string {
  return state === "error" ? "bg-destructive-soft text-destructive"
    : state === "waiting" || state === "running" || state === "done" ? "bg-accent-soft text-primary"
    : "bg-muted text-muted-foreground";
}

export const PILL = "flex-none rounded-full px-2.5 py-0.5 text-[0.8125rem] font-semibold";
