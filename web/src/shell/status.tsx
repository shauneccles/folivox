import type { Entry, EntryState } from "../api/types";
import { copy } from "../copy";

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

/** A job's state in one word, the same on every page (review I6): Waiting (or its place in line), Starting soon,
 *  Making: n%, Ready, Stopped, Failed. `made`: the percent made, when known. */
export function statusWords(e: Pick<Entry, "state" | "status" | "prestarted">, made: number | null = null): string {
  if (e.state === "waiting") return e.prestarted ? copy.make.startingSoon : e.status ?? copy.make.waiting;
  if (e.state === "running") return copy.make.making(made);
  if (e.state === "done") return copy.make.ready;
  if (e.state === "cancelled") return copy.make.stopped;
  return copy.make.failed;
}

export const PILL = "flex-none rounded-full px-2.5 py-0.5 text-[0.8125rem] font-semibold";

/** The first letter of the first two words that start with one: "Gwen (G1)" is "G", "[A1] Guest" is "G". */
export function initials(name: string): string {
  return name.trim().split(/\s+/).filter((w) => /^\p{L}/u.test(w)).slice(0, 2)
    .map((w) => Array.from(w)[0]!.toLocaleUpperCase()).join("");
}

/** A round badge with the initials of a name; decoration only, so screen readers skip it. */
export function Avatar({ name }: { name: string }) {
  return (
    <span aria-hidden="true" className="inline-flex size-9 flex-none items-center justify-center rounded-full bg-accent-soft text-[0.8125rem] font-semibold text-primary">
      {initials(name)}
    </span>
  );
}
