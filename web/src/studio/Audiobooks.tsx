import { useEffect, useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { ApiFailure, Blocked, useApi, useEnded } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";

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
    <section aria-labelledby="audiobooks">
      <h2 id="audiobooks">{copy.make.audiobooks}</h2>
      <ul>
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

  const status =
    entry.state === "waiting" ? entry.status ?? copy.make.waiting
    : entry.state === "running" ? copy.make.making(progress ?? share(entry.job?.done_chars, entry.job?.total_chars))
    : entry.state === "done" ? copy.make.ready
    : entry.state === "cancelled" ? copy.make.stopped
    : entry.error ?? copy.somethingWentWrong;
  return (
    <li ref={row} tabIndex={-1}>
      <strong>{entry.label}</strong> <small>{copy.make.madeAt(entry.created)}</small>{" "}
      <span role={entry.state === "error" ? "alert" : "status"}>{status}</span>{" "}
      {live ? (
        <button type="button" aria-label={copy.make.cancel(entry.label)} onClick={() => act(async () => onEntry(await api.cancelJob(entry.id)))}>
          {copy.make.cancelText}
        </button>
      ) : null}
      {entry.state === "done" ? (
        <a href={api.jobDownload(entry.id)} download aria-label={copy.make.download(entry.label, !!entry.mp3)}>
          {entry.mp3 ? copy.make.downloadMp3Text : copy.make.downloadText}
        </a>
      ) : null}{" "}
      {entry.state === "error" || entry.state === "cancelled" ? (
        <TryAgain entry={entry} label={entry.label} paid={paid} act={act} onAgain={onAgain} onRemoved={onRemoved} />
      ) : null}{" "}
      {live ? null : (
        <button type="button" aria-label={copy.make.remove(entry.label)} onClick={() => act(async () => { await api.removeJob(entry.id); onRemoved(entry.id); })}>
          {copy.make.removeText}
        </button>
      )}
      {error ? <p role="alert">{error}</p> : null}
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
      <button type="button" aria-label={copy.make.again(label)} onClick={() => act(again)}>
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
