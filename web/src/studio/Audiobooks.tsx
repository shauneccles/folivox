import { useEffect, useRef, useState } from "react";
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
}

/** The person's audiobooks: each render's place in line, its progress, Cancel while it can, Download once made,
 *  Try again once failed or stopped, Remove once ended, and when it was made. */
export function Audiobooks({ entries, onEntry, onRemoved, focus = null, onAgain }: Props) {
  const books = entries.filter((e) => e.kind === "render");
  if (books.length === 0) return null;
  return (
    <section aria-labelledby="audiobooks">
      <h2 id="audiobooks">{copy.make.audiobooks}</h2>
      <ul>
        {books.map((e) => <Audiobook key={e.id} entry={e} onEntry={onEntry} onRemoved={onRemoved} onAgain={onAgain} focus={focus === e.id} />)}
      </ul>
    </section>
  );
}

function share(done: unknown, total: unknown): number | null {
  const d = Number(done);
  const t = Number(total);
  return Number.isFinite(d) && Number.isFinite(t) && t > 0 ? Math.min(100, Math.round((100 * d) / t)) : null;
}

function Audiobook({ entry, onEntry, onRemoved, onAgain, focus }: {
  entry: Entry; onEntry: (entry: Entry) => void; onRemoved: (entryId: string) => void; onAgain: (entry: Entry) => void;
  focus: boolean;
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
      setError(e instanceof Blocked ? e.problems.map((p) => p.message).join(" ")
        : e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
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
        <button type="button" aria-label={copy.make.again(entry.label)} onClick={() => act(async () => onAgain(await api.againJob(entry.id)))}>
          {copy.make.againText}
        </button>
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
