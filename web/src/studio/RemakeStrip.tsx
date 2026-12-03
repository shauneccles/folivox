import { useEffect, useMemo, useState } from "react";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { Remake } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { useReaderInSentence } from "../shell/readers";
import { Rich } from "./Marked";
import { useRemakeActions } from "./useRemakes";

const SPIN = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="mt-0.5 size-4 flex-none text-primary motion-safe:animate-spin" fill="none" stroke="currentColor" strokeWidth="3">
    <circle cx="12" cy="12" r="9" opacity="0.25" /><path d="M21 12a9 9 0 0 0-9-9" strokeLinecap="round" />
  </svg>
);
const TICK = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="mt-0.5 size-4 flex-none text-primary" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" /><path d="m8 12.5 2.8 2.8L16.5 9.5" />
  </svg>
);

/** Seconds of the settle left, counted on this browser's clock from what the server said was left when the list was
 *  read (review M2: a phone's clock may be far off the server's); ticks while the settle runs. */
function useSettleLeft(item: Remake): number {
  const end = useMemo(() => Date.now() / 1000 + (item.left ?? item.due - Date.now() / 1000), [item.left, item.due]);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const settling = item.state === "soon";
  useEffect(() => {
    if (!settling) return;
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 250);
    return () => clearInterval(timer);
  }, [settling]);
  return Math.max(0, end - now);
}

/** The settle's draining bar: full when saved, empty when the re-make is queued. */
function Draining({ left: seconds, settle }: { left: number; settle: number }) {
  const left = Math.max(0, Math.min(1, seconds / Math.max(1, settle)));
  return (
    <span aria-hidden="true" className="mt-1.5 block h-1 w-full overflow-hidden rounded-full bg-muted">
      <span className="block h-full rounded-full bg-primary motion-safe:transition-[width]" style={{ width: `${Math.round(left * 100)}%` }} />
    </span>
  );
}

function Bar({ done, total }: { done: number; total: number }) {
  return (
    <span aria-hidden="true" className="mt-1.5 block h-1 w-full overflow-hidden rounded-full bg-muted">
      <span className="block h-full rounded-full bg-primary" style={{ width: `${total ? Math.round((100 * done) / total) : 0}%` }} />
    </span>
  );
}

/**
 * The automatic re-make's strip, wherever a re-make shows (the review sheet's footer, under a Words to check row): just
 * saved with Undo, a paid reader's ask, waiting, running with Cancel re-making, changed again, done with Put back the
 * old way, stopped, or failed with Try again. One polite live region; only a failure is an alert.
 */
export function RemakeStrip({ item, compact = false }: { item: Remake; compact?: boolean }) {
  const api = useApi();
  const remakes = useRemakeActions();
  const settleLeft = useSettleLeft(item);
  const readerSaid = useReaderInSentence();
  const [error, setError] = useState<string | null>(null);
  const parts = item.total || item.books.reduce((n, b) => n + b.parts, 0);
  async function run(work: () => Promise<unknown>) {
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(e instanceof Blocked ? e.problems.map((p) => p.message).join(" ") : e instanceof ApiFailure && e.said ? e.message : copy.somethingWentWrong);
    }
  }
  const putBack = () => run(async () => {
    const out = await api.putWord(item.book_id, item.word, item.before, item.scope);
    remakes.add(out.remake);
  });

  let icon = SPIN;
  let words: string;
  let extra: string | null = null;
  let bar: "drain" | "progress" | null = null;
  let actions: { label: string; kind: "primary" | "secondary" | "quiet"; run: () => void }[] = [];
  switch (item.state) {
    case "soon":
      words = item.again ? copy.remake.again(item.word, item.say)
        : item.books.length > 1 ? copy.remake.books(item.word, item.books) : copy.remake.soon(item.word, parts);
      extra = item.again && item.set_aside ? copy.remake.setAside(item.set_aside) : compact ? null : copy.remake.only;
      bar = "drain";
      // Undo only while the settle runs: once it has fired the re-make is queued (review M14)
      actions = settleLeft > 0 ? [{ label: copy.remake.undo, kind: "secondary", run: () => void run(() => remakes.undo(item.id)) }] : [];
      break;
    case "ask":
      icon = TICK;
      words = item.usd != null ? copy.remake.paid(item.word, parts, item.usd, readerSaid(item.engine)) : copy.remake.paidUnknown(item.word, parts, readerSaid(item.engine));
      actions = [
        { label: item.usd != null ? copy.remake.confirm(item.usd) : copy.remake.confirmUnknown, kind: "primary", run: () => void run(() => remakes.confirm(item.id)) },
        { label: copy.remake.notNow, kind: "quiet", run: () => void run(() => remakes.cancel(item.id)) },
      ];
      break;
    case "waiting":
      words = item.position ? copy.remake.pillLine(item.position) : copy.remake.pill;
      extra = copy.remake.waiting(item.word, parts);
      actions = [{ label: copy.remake.cancel, kind: "secondary", run: () => void run(() => remakes.cancel(item.id)) }];
      break;
    case "running":
      words = item.books.length > 1 ? copy.remake.books(item.word, item.books) : copy.remake.running(item.word, item.say, item.done, parts);
      bar = "progress";
      actions = [{ label: copy.remake.cancel, kind: "secondary", run: () => void run(() => remakes.cancel(item.id)) }];
      break;
    case "done":
      icon = TICK;
      words = copy.remake.done(parts, item.say);
      actions = [{ label: copy.remake.putBack, kind: "quiet", run: () => void putBack() }];
      break;
    case "cancelled":
      icon = TICK;
      words = copy.remake.cancelled(item.word, item.say);
      break;
    default:
      icon = TICK;
      words = copy.remake.failed(item.word);
      actions = [{ label: copy.remake.tryAgain, kind: "secondary", run: () => void run(() => remakes.confirm(item.id)) }];
  }
  const failed = item.state === "error";
  const style = { primary: button.primarySmall, secondary: button.secondarySmall, quiet: button.quiet };
  // a status line under a row: its own Undo only; the rest is in the book row's More or the sheet (owner ruling)
  if (compact) actions = actions.filter((a) => a.label === copy.remake.undo);
  return (
    <div data-remake={item.state} className="flex flex-wrap items-start gap-x-3 gap-y-2 text-sm">
      {failed ? null : icon}
      <div className="min-w-0 flex-1">
        <p role={failed ? "alert" : "status"} aria-live={failed ? undefined : "polite"} className={`m-0 ${failed ? "text-destructive" : ""}`}>
          <Rich text={words} />
        </p>
        {bar === "drain" ? <Draining left={settleLeft} settle={item.settle} /> : bar === "progress" ? <Bar done={item.done} total={parts} /> : null}
        {extra ? <p className="m-0 mt-1 text-[0.8125rem] text-muted-foreground">{extra}</p> : null}
        {failed && item.why && !error ? <p className="m-0 mt-1 text-[0.8125rem] text-muted-foreground">{item.why}</p> : null}
        {error ? <p role="alert" className="m-0 mt-1 text-destructive">{error}</p> : null}
      </div>
      {actions.length ? (
        <div className="flex flex-none flex-wrap items-center gap-2">
          {actions.map((a) => <button key={a.label} type="button" className={style[a.kind]} onClick={a.run}>{a.label}</button>)}
        </div>
      ) : null}
    </div>
  );
}
