import { useEffect, useRef, useState, type ReactNode, type Ref, type RefObject } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { Blocked, useApi, words } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { button } from "./buttons";
import { Failure } from "./Failure";
import { JobLog } from "./JobLog";
import { Progress } from "./Progress";
import { PILL, pillColours, share, statusWords } from "./status";

// The one card a job is shown in, on Your audiobooks and on Queue (the roadmap's JobCard, review I6), and the pieces
// both pages share: the order, Remove with Undo, Try again.

/** How long a removed entry waits, with Undo, before the removal is sent. */
export const UNDO_MS = 6000;

/** Running entries first, then waiting ones by place in line, then ended ones, newest first. */
export function libraryOrder(entries: Entry[]): Entry[] {
  const rank = (e: Entry) => (e.state === "running" ? 0 : e.state === "waiting" ? 1 : 2);
  return [...entries].sort((a, b) =>
    rank(a) - rank(b)
    || (rank(a) === 1 ? (a.position ?? Infinity) - (b.position ?? Infinity) : 0)
    || (rank(a) === 2 ? b.created - a.created : 0));
}

/** A small line under a card's title. */
export const LINE = "text-small text-muted-foreground";

/**
 * One job as a card: its name and lines, the one status word (a pill, red only when it failed), the progress while it
 * runs, why it failed (the cause's words; the owner also reads the raw text under Details), then its actions and
 * whatever the page adds below. While a removal waits, the card is its Undo line.
 */
export function JobCard({ entry, made: shown, cardRef, title, lead, lines = [], pill, progressLine, owner, actions, removing, children }: {
  entry: Entry;
  /** The percent made, when the page follows it closer than the queue's list (the job's events); else the list's. */
  made?: number | null;
  cardRef?: Ref<HTMLLIElement>;
  title: ReactNode;
  /** Before the title (Queue's avatar). */
  lead?: ReactNode;
  /** Small lines under the title; a null one is left out. */
  lines?: ReactNode[];
  /** In place of the status word (a re-make's own pill); null: no pill. */
  pill?: ReactNode;
  /** Under the progress bar while it runs. */
  progressLine?: string | null;
  owner: boolean;
  actions?: ReactNode;
  /** The Undo line, while a removal waits. */
  removing?: ReactNode;
  children?: ReactNode;
}) {
  const made = shown ?? share(entry.job?.done_chars, entry.job?.total_chars);
  return (
    <li ref={cardRef} tabIndex={-1} data-job={entry.id} className="rounded-lg border border-border bg-card p-3.5">
      {removing ?? (
        <>
          <div className="flex items-start gap-2.5">
            {lead}
            <div className="flex min-w-0 flex-1 flex-col">
              <strong data-title="" className="font-serif text-base font-medium">{title}</strong>
              {lines.filter((l) => l !== null && l !== undefined && l !== false && l !== "").map((l, i) => (
                <small key={i} className={`${i > 0 ? "mt-1 " : ""}flex items-center gap-1.5 ${LINE}`}>{l}</small>
              ))}
            </div>
            {pill === undefined ? <span className={`mt-px ${PILL} ${pillColours(entry.state)}`}>{statusWords(entry, made)}</span> : pill}
          </div>
          {entry.state === "running" ? (
            <div className="mt-2.5">
              <Progress label={copy.make.making(null)} value={made ?? undefined} />
              {progressLine ? <p data-progress-line="" className={`m-0 mt-1 ${LINE}`}>{progressLine}</p> : null}
            </div>
          ) : null}
          {entry.state === "error" ? <div className="mt-2.5"><Failure cause={entry.cause} raw={entry.error} owner={owner} /></div> : null}
          {owner && entry.job_id && (entry.kind === "render" || entry.kind === "preview") ? <JobLog entryId={entry.id} /> : null}
          {actions ? <div className="mt-3 flex flex-wrap items-center gap-2">{actions}</div> : null}
          {children}
        </>
      )}
    </li>
  );
}

/**
 * Remove with Undo, for one row: the removal (`send`) goes when the Undo time passes, at once if the row goes while it
 * waits, or when `now()` is called; Undo cancels it and puts the focus back on the row (it was on Undo, so it would drop
 * to the page).
 */
export function useUndoRemove(entryId: string, { undoMs, send: removal, onRemoved, onFailed, row }: {
  undoMs: number;
  /** What removing it is: a job's entry, a book. */
  send: () => Promise<unknown>;
  onRemoved: (entryId: string) => void;
  /** The removal was refused: what went wrong, in words for the person. */
  onFailed: (words: string) => void;
  /** The row, focusable (tabIndex -1). */
  row: RefObject<HTMLElement | null>;
}) {
  const [removing, setRemoving] = useState(false);
  const undone = useRef(false);
  const undoButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!removing) return;
    undoButton.current?.focus();
    let sent = false;
    const send = () => {
      if (sent) return;
      sent = true;
      // removed or refused, the hook is ready again: a row that stays mounted (Book's) can remove the next one
      removal().then(() => { onRemoved(entryId); setRemoving(false); }, (e) => { onFailed(words(e, copy.somethingWentWrong)); setRemoving(false); });
    };
    const timer = setTimeout(send, undoMs);
    return () => {
      clearTimeout(timer);
      if (!undone.current) send();
    };
  }, [removing]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (removing || !undone.current) return;
    undone.current = false;
    row.current?.focus();
  }, [removing]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    removing,
    undoButton,
    remove: () => { undone.current = false; setRemoving(true); },
    undo: () => { undone.current = true; setRemoving(false); },
    /** Sends the removal now instead of when the Undo time passes. */
    now: () => { undone.current = false; setRemoving(false); },
  };
}

/** What a row says while its removal waits, with Undo. */
export function UndoRemove({ label, undo, buttonRef }: { label: string; undo: () => void; buttonRef: Ref<HTMLButtonElement> }) {
  return (
    <div className="flex flex-wrap items-center gap-2.5">
      <p className="m-0 min-w-0 flex-1">{copy.make.removed(label)}</p>
      <button ref={buttonRef} type="button" aria-label={copy.make.undoFor(label)} className={button.secondarySmall} onClick={undo}>
        {copy.make.undo}
      </button>
    </div>
  );
}

/**
 * Try again for a failed or stopped entry. Consent to spend is per action: a paid render's cost is checked now and
 * agreed to again; a free one just goes. Once the new entry is accepted the old row is removed, so retries don't pile up.
 */
export function TryAgain({ entry, label, paid, act, onAgain, onRemoved }: {
  entry: Entry;
  /** The row's name, for the button's label. */
  label: string;
  paid: (engine: string) => boolean;
  /** Runs the work and shows what went wrong (the row's own error line). */
  act: (work: () => Promise<void>) => Promise<void>;
  onAgain: (entry: Entry) => void;
  onRemoved: (entryId: string) => void;
}) {
  const api = useApi();
  /** A paid render waits for this answer before it is made again: what it costs now (null: no price published). */
  const [asking, setAsking] = useState<{ usd: number | null } | null>(null);

  async function make(confirmCost: boolean) {
    onAgain(await api.againJob(entry.id, confirmCost));
    await api.removeJob(entry.id);
    onRemoved(entry.id);
  }

  async function again() {
    const plan = entry.plan;
    if (!plan || !paid(plan.engine)) {
      await make(false);
      return;
    }
    const kind = entry.kind === "preview" ? "preview" : "render";
    const checked = await api.preflight({ book_id: entry.book_id, kind, ...plan, confirm_cost: true });
    const stops = checked.problems.filter((p) => p.blocking);
    if (stops.length) throw new Blocked(stops);
    setAsking({ usd: checked.estimate.usd });
  }

  return (
    <>
      <button type="button" aria-label={copy.make.again(label)} className={button.secondarySmall} onClick={() => act(again)}>
        {copy.make.againText}
      </button>
      <Dialog open={asking !== null} onOpenChange={(open) => { if (!open) setAsking(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{asking ? copy.make.againAsk(asking.usd) : ""}</DialogTitle>
          <DialogClose className={`${button.primary} mt-4 w-full`} action={() => act(() => make(true))}>{copy.make.againYes}</DialogClose>
          <DialogClose className={`${button.quiet} mt-2 w-full`}>{copy.make.againNo}</DialogClose>
        </DialogContent>
      </Dialog>
    </>
  );
}

