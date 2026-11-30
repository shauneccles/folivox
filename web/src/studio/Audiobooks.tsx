import { useEffect, useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { ApiFailure, Blocked, useApi, useEnded } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { Progress } from "../shell/Progress";

interface Props {
  /** This person's entries, as the queue last listed them. */
  entries: Entry[];
  /** An entry changed here (cancelled). */
  onEntry: (entry: Entry) => void;
  /** An ended entry was removed here. */
  onRemoved: (entryId: string) => void;
  /** The entry just made here: its row is scrolled into view and takes the focus. */
  focus?: string | null;
  /** A failed or stopped render was tried again: the new entry. */
  onAgain: (entry: Entry) => void;
  /** Whether a reader costs money: trying a paid render again asks first. */
  paid: (engine: string) => boolean;
}

/** The person's audiobooks: each render's place in line, its progress, Cancel while it can, Download once made,
 *  Try again once failed or stopped, Remove once ended, and when it was made. */
export function Audiobooks({ entries, onEntry, onRemoved, focus = null, onAgain, paid }: Props) {
  const books = entries.filter((e) => e.kind === "render");
  if (books.length === 0) return null;
  return (
    <section aria-labelledby="audiobooks" className="mt-6 border-t border-border pt-4">
      <h2 id="audiobooks" className="mb-2.5 mt-0 text-[1.0625rem] font-medium">{copy.make.audiobooks}</h2>
      <ul className="m-0 grid list-none gap-2.5 p-0">
        {books.map((e) => <Audiobook key={e.id} entry={e} onEntry={onEntry} onRemoved={onRemoved} onAgain={onAgain} paid={paid} focus={focus === e.id} />)}
      </ul>
    </section>
  );
}

function share(done: unknown, total: unknown): number | null {
  const d = Number(done);
  const t = Number(total);
  return Number.isFinite(d) && Number.isFinite(t) && t > 0 ? Math.min(100, Math.round((100 * d) / t)) : null;
}

function Audiobook({ entry, onEntry, onRemoved, onAgain, paid, focus }: {
  entry: Entry; onEntry: (entry: Entry) => void; onRemoved: (entryId: string) => void; onAgain: (entry: Entry) => void;
  paid: (engine: string) => boolean; focus: boolean;
}) {
  const api = useApi();
  const ended = useEnded();
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const row = useRef<HTMLLIElement>(null);
  const running = entry.state === "running";
  const live = entry.state === "waiting" || running;

  useEffect(() => {
    if (!focus) return;
    row.current?.scrollIntoView?.({ block: "nearest" });
    row.current?.focus();
  }, [focus]);

  // A waiting entry's events answer 409, so the stream is opened only while it runs, and closed when it stops.
  useEffect(() => {
    if (!running || ended) return;
    return api.events(entry.id, (ev) => {
      if (ev.type !== "progress") return;
      const p = share(ev.done_chars, ev.total_chars);
      if (p !== null) setProgress(p);
    });
  }, [api, entry.id, running, ended]);

  async function act(work: () => Promise<void>) {
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(failureText(e));
    }
  }

  const made = progress ?? share(entry.job?.done_chars, entry.job?.total_chars);
  const status =
    entry.state === "waiting" ? entry.status ?? copy.make.waiting
    : entry.state === "running" ? copy.make.making(made)
    : entry.state === "done" ? copy.make.ready
    : entry.state === "cancelled" ? copy.make.stopped
    : entry.error ?? copy.somethingWentWrong;
  const failed = entry.state === "error";
  const pill = failed ? "bg-destructive-soft text-destructive" : live || entry.state === "done" ? "bg-accent-soft text-primary" : "bg-muted text-muted-foreground";
  return (
    <li ref={row} tabIndex={-1}
      className={`rounded-lg border bg-card p-3.5 ${failed ? "border-destructive/40" : "border-border"}`}>
      <div className="flex items-start gap-2.5">
        <div className="flex min-w-0 flex-1 flex-col">
          <strong className="font-serif text-base font-medium">{entry.label}</strong>
          <small className="text-[0.8125rem] text-muted-foreground">{copy.make.madeAt(entry.created)}</small>
        </div>
        <span role={failed ? undefined : "status"} className={`mt-px flex-none rounded-full px-2.5 py-0.5 text-xs font-semibold ${pill}`}>
          {failed ? copy.make.failed : status}
        </span>
      </div>
      {live ? (
        <div className="mt-2.5 flex flex-wrap items-center gap-2.5">
          <div className="min-w-40 flex-1">
            <Progress label={copy.make.making(null)} value={made ?? undefined} />
          </div>
          <button type="button" aria-label={copy.make.cancel(entry.label)} className={button.secondarySmall}
            onClick={() => act(async () => onEntry(await api.cancelJob(entry.id)))}>
            {copy.make.cancelText}
          </button>
        </div>
      ) : null}
      {failed ? (
        <p role="alert" className="mb-0 mt-2.5 flex items-start gap-2.5">
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"
            className="mt-0.5 size-[18px] flex-none text-destructive">
            <circle cx="12" cy="12" r="9" /><path d="M12 7.5v5M12 16h.01" />
          </svg>
          <span>{status}</span>
        </p>
      ) : null}
      {!live ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {entry.state === "done" ? (
            <a href={api.jobDownload(entry.id)} download aria-label={copy.make.download(entry.label, !!entry.mp3)}
              className={`${button.primarySmall} no-underline`}>
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="size-4 flex-none">
                <path d="M12 4v11M7 11l5 5 5-5M5 20h14" />
              </svg>
              {entry.mp3 ? copy.make.downloadMp3Text : copy.make.downloadText}
            </a>
          ) : null}
          {entry.state === "error" || entry.state === "cancelled" ? (
            <TryAgain entry={entry} label={entry.label} paid={paid} act={act} onAgain={onAgain} onRemoved={onRemoved} />
          ) : null}
          <button type="button" aria-label={copy.make.remove(entry.label)} className={button.quiet}
            onClick={() => act(async () => { await api.removeJob(entry.id); onRemoved(entry.id); })}>
            {copy.make.removeText}
          </button>
        </div>
      ) : null}
      {error ? <p role="alert" className="mb-0 mt-2 text-destructive">{error}</p> : null}
    </li>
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
          <DialogClose action={() => act(() => make(true))}>{copy.make.againYes}</DialogClose>
          <DialogClose>{copy.make.againNo}</DialogClose>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** What went wrong, in words for the person: a blocked check's own messages, the server's, or a general line. */
export function failureText(e: unknown): string {
  return e instanceof Blocked ? e.problems.map((p) => p.message).join(" ")
    : e instanceof ApiFailure ? e.message : copy.somethingWentWrong;
}
