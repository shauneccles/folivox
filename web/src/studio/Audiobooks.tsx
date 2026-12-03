import { useEffect, useRef, useState, type Ref, type RefObject } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { ApiFailure, Blocked, useApi, useEnded } from "../api/client";
import type { Entry, Remake } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { Failure } from "../shell/Failure";
import { useReaderInSentence } from "../shell/readers";
import { useTabTitle } from "../shell/useTabTitle";
import { Progress } from "../shell/Progress";
import { PILL, pillColours, share } from "../shell/status";
import { ListenSheet } from "./ListenSheet";
import { EAR_SMALL } from "./Marked";
import { RemakeStrip } from "./RemakeStrip";
import { remakeStore, useRemakeActions, useRemakes } from "./useRemakes";

/** How long a removed audiobook waits, with Undo, before the removal is sent. */
export const UNDO_MS = 6000;

/** A row to scroll into view and focus: asking again with a larger `n` does it again for the same row. */
export interface RowFocus {
  id: string;
  n: number;
}

interface Props {
  /** This person's entries, as the queue last listed them. */
  entries: Entry[];
  /** An entry changed here (cancelled). */
  onEntry: (entry: Entry) => void;
  /** An ended entry was removed here. */
  onRemoved: (entryId: string) => void;
  /** The row to bring into view and focus (the entry just made here). */
  focus?: RowFocus | null;
  /** A failed or stopped render was tried again: the new entry. */
  onAgain: (entry: Entry) => void;
  /** Whether a reader costs money: trying a paid render again asks first. */
  paid: (engine: string) => boolean;
  /** The line a reader's licence asks to show with what it made ("Built with Fish Audio"); null for most readers. */
  attribution?: (engine: string) => string | null;
  /** The owner reads a failure's raw text under Details. */
  owner: boolean;
  /** How long Undo is offered after Remove (ms). */
  undoMs?: number;
}

const LIVE = new Set(["waiting", "running"]);

/** Running entries first, then waiting ones by place in line, then ended ones, newest first. */
const NO_ATTRIBUTION = () => null;

export function libraryOrder(entries: Entry[]): Entry[] {
  const rank = (e: Entry) => (e.state === "running" ? 0 : e.state === "waiting" ? 1 : 2);
  return [...entries].sort((a, b) =>
    rank(a) - rank(b)
    || (rank(a) === 1 ? (a.position ?? Infinity) - (b.position ?? Infinity) : 0)
    || (rank(a) === 2 ? b.created - a.created : 0));
}

/** The words for a change of state seen on this page, or null when it isn't one worth saying. */
function announcement(was: string, entry: Entry): string | null {
  if (was === entry.state) return null;
  if (entry.state === "running") return was === "waiting" ? copy.make.announce.started(entry.label) : null;
  if (entry.state === "done") return LIVE.has(was) ? copy.make.announce.ready(entry.label) : null;
  if (entry.state === "error") return copy.make.announce.failed(entry.label);
  if (entry.state === "cancelled") return copy.make.announce.stopped(entry.label);
  return null;
}

/** The person's audiobooks: live ones first, then the newest. Each row has at most two controls and a More menu:
 *  Cancel while it can; Download once made; Try again once failed or stopped; Remove from More, with Undo. */
export function Audiobooks({ entries, onEntry, onRemoved, focus = null, onAgain, paid, attribution = NO_ATTRIBUTION, owner, undoMs = UNDO_MS }: Props) {
  // a re-make (or a part made again) shows inside its book's row, never as a row of its own
  const books = libraryOrder(entries.filter((e) => e.kind === "render" && !e.remake_of));
  const { items: remakes } = useRemakes();
  const before = useRef(new Map<string, string>());
  const [said, setSaid] = useState("");
  // one polite line for the latest change seen since this page opened; the first list and progress say nothing
  useEffect(() => {
    let latest: string | null = null;
    for (const e of books) {
      const was = before.current.get(e.id);
      const words = was === undefined ? null : announcement(was, e);
      if (words) latest = words;
    }
    before.current = new Map(books.map((e) => [e.id, e.state]));
    if (latest) setSaid(latest);
  }, [entries]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section aria-labelledby="audiobooks" className="mt-5">
      <h2 id="audiobooks" className="mb-3 mt-0 px-1 font-serif text-[1.3125rem] font-medium leading-tight">{copy.make.audiobooks}</h2>
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {books.length === 0 ? <p className="m-0 px-1 text-muted-foreground">{copy.make.empty}</p> : (
        <ul className="m-0 grid list-none gap-2.5 p-0">
          {books.map((e) => (
            <Audiobook key={e.id} entry={e} onEntry={onEntry} onRemoved={onRemoved} onAgain={onAgain} paid={paid} owner={owner}
              builtWith={e.plan ? attribution(e.plan.engine) : null} undoMs={undoMs} focus={focus} child={entries.find((c) => c.remake_of === e.id && LIVE.has(c.state)) ?? null}
              remakes={remakes.filter((r) => r.books.some((b) => b.entry_id === e.id))} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Audiobook({ entry, onEntry, onRemoved, onAgain, paid, owner, builtWith = null, undoMs, focus, child = null, remakes = [] }: {
  entry: Entry; onEntry: (entry: Entry) => void; onRemoved: (entryId: string) => void; onAgain: (entry: Entry) => void;
  paid: (engine: string) => boolean; owner: boolean; undoMs: number; focus: RowFocus | null;
  /** The reader's attribution, shown under the date ("Built with Fish Audio"). */
  builtWith?: string | null;
  /** Its live re-make (or part made again): the row says "Re-making", keeps Download and offers Cancel re-making. */
  child?: Entry | null;
  /** The automatic re-makes that touch this book, for the review sheet's footer. */
  remakes?: Remake[];
}) {
  const api = useApi();
  const ended = useEnded();
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** The chapters being made (0-based indexes, from the layout event) and the one being read now (1-based). */
  const [layout, setLayout] = useState<number[] | null>(null);
  const [chapter, setChapter] = useState<number | null>(null);
  const [started, setStarted] = useState(false);
  const row = useRef<HTMLLIElement>(null);
  const { removing, remove: removeLater, undo, undoButton } = useUndoRemove(entry.id, { undoMs, onRemoved, onFailed: setError, row });
  const running = entry.state === "running";
  const live = LIVE.has(entry.state);
  const gone = entry.state === "done" && !!entry.missing;
  const asked = focus?.id === entry.id ? focus.n : 0;
  const places = entry.listen ?? 0;
  const [listening, setListening] = useState(false);
  const remaking = entry.state === "done" && child !== null;
  const strip = remakes.find((r) => child !== null && r.entries.includes(child.id)) ?? remakes.at(-1) ?? null;
  const childMade = child ? share(child.job?.done_chars, child.job?.total_chars) : null;
  const what = child?.remake ?? null;
  const remakeLine = !remaking || !what ? null
    // the whole book again with a voice's better recording: its place in line, then how far it is
    : !("word" in what) ? (child!.state === "waiting" ? child!.status ?? copy.make.waiting : copy.make.making(childMade))
    : what.word === "" ? copy.listen.remaking(Math.floor(((childMade ?? 0) / 100) * what.parts), what.parts)
    : child!.state === "waiting" ? copy.remake.waiting(what.word, what.parts)
    : copy.remake.running(what.word, what.say, strip && strip.entries.includes(child!.id) ? strip.done : 0, what.parts);
  // the re-make's status line on the row when no render of it is live: settling, asking a paid reader, done, stopped
  // or failed. Its own Undo only; its other choices are in the row's More (owner ruling, 2026-12-02)
  // a re-make waiting with no render of this book is held behind another change of the book (re-review N2)
  const rowStrip = !remaking && strip && strip.state !== "running" ? strip : null;
  const last = entry.state === "done" && !remaking ? entry.last_remake ?? null : null;
  /** Try again on a paid reader: its price, asked before it is spent (re-review m1). */
  const [retry, setRetry] = useState<{ usd: number | null; engine: string } | null>(null);
  const readerSaid = useReaderInSentence();
  const lastLine = !last ? null
    : retry ? (retry.usd ? copy.listen.againPaid(retry.usd, readerSaid(retry.engine)) : copy.listen.againPaidUnknown(readerSaid(retry.engine)))
    : last.voice ? copy.listen.failedVoice
    : last.state === "dropped" ? (last.word ? copy.listen.droppedRemake(last.word) : copy.listen.droppedRetake)
    : last.word ? copy.listen.failedRemake(last.word)
    : last.state === "unpaid" ? copy.listen.unpaidRetake
    : last.state === "cancelled" ? copy.listen.stoppedRetake : copy.listen.failedRetake;
  const remakeActions = useRemakeActions();
  const choices: { label: string; run: () => Promise<unknown> }[] = [];
  if (rowStrip?.state === "ask") {
    choices.push({ label: rowStrip.usd != null ? copy.remake.confirm(rowStrip.usd) : copy.remake.confirmUnknown, run: () => remakeActions.confirm(rowStrip.id) });
    choices.push({ label: copy.remake.notNow, run: () => remakeActions.cancel(rowStrip.id) });
  } else if (rowStrip?.state === "error" || rowStrip?.state === "cancelled") {
    choices.push({ label: copy.remake.tryAgain, run: () => remakeActions.confirm(rowStrip.id) });
  } else if (rowStrip?.state === "waiting") {
    choices.push({ label: copy.remake.cancel, run: () => remakeActions.cancel(rowStrip.id) });
  } else if (rowStrip?.state === "done") {
    choices.push({ label: copy.remake.putBack, run: async () => {
      remakeActions.add((await api.putWord(rowStrip.book_id, rowStrip.word, rowStrip.before, rowStrip.scope)).remake);
    } });
  }
  if (last && !last.word && !last.voice && last.keys.length && !rowStrip) {
    if (retry) {
      choices.push({ label: copy.listen.againConfirm(retry.usd), run: async () => {
        setRetry(null);
        onEntry(await api.retake(entry.id, last.keys, true));
      } });
      choices.push({ label: copy.listen.notNow, run: async () => setRetry(null) });
    } else {
      choices.push({ label: copy.remake.tryAgain, run: async () => {
        try {
          onEntry(await api.retake(entry.id, last.keys));
        } catch (e) {
          if (!(e instanceof Blocked && e.problems.some((p) => p.code === "confirm_cost"))) throw e;
          setRetry({ usd: typeof e.detail.usd === "number" ? e.detail.usd : null, engine: String(e.detail.engine ?? "") });
        }
      } });
    }
  }

  useEffect(() => {
    if (asked === 0) return;
    row.current?.scrollIntoView?.({ block: "nearest" });
    row.current?.focus();
  }, [asked]);

  // A waiting entry's events answer 409, so the stream is opened only while it runs, and closed when it stops.
  useEffect(() => {
    if (!running || ended) return;
    return api.events(entry.id, (ev) => {
      if (ev.type === "layout") {
        const list = Array.isArray(ev.chapters) ? (ev.chapters as { index?: unknown }[]).map((c) => Number(c.index)) : [];
        if (list.length > 0 && list.every(Number.isFinite)) setLayout(list);
        return;
      }
      if (ev.type !== "progress") return;
      if (Number.isFinite(Number(ev.chapter))) setChapter(Number(ev.chapter));
      const p = share(ev.done_chars, ev.total_chars);
      if (p !== null) setProgress(p);
    });
  }, [api, entry.id, running, ended]);

  function remove() {
    setError(null);
    removeLater();
  }

  async function act(work: () => Promise<void>) {
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(failureText(e));
    }
  }

  const made = progress ?? share(entry.job?.done_chars, entry.job?.total_chars);
  const position = layout && chapter !== null ? layout.findIndex((i) => i + 1 === chapter) + 1 : 0;
  useTabTitle(running ? copy.make.tabTitle(made, entry.label) : null);
  const soon = entry.state === "waiting" && !!entry.prestarted;
  const status =
    soon ? copy.make.startingSoon
    : entry.state === "waiting" ? entry.status ?? copy.make.waiting
    : entry.state === "running" ? copy.make.making(made)
    : entry.state === "done" ? copy.make.ready
    : entry.state === "cancelled" ? copy.make.stopped
    : copy.make.failed;
  return (
    <li ref={row} tabIndex={-1} className="rounded-lg border border-border bg-card p-3.5">
      {removing ? (
        <UndoRemove label={entry.label} undo={undo} buttonRef={undoButton} />
      ) : (
        <>
          <div className="flex items-start gap-2.5">
            <div className="flex min-w-0 flex-1 flex-col">
              <strong className="font-serif text-base font-medium">{entry.label}</strong>
              <small className="text-[0.8125rem] text-muted-foreground">{copy.make.madeAt(entry.created)}</small>
              {builtWith ? <small className="text-[0.8125rem] text-muted-foreground">{builtWith}</small> : null}
              {remakeLine ? <small className="mt-1 text-[0.8125rem] text-muted-foreground">{remakeLine}</small> : null}
              {soon ? <small className="mt-1 text-[0.8125rem] text-muted-foreground">{copy.make.gettingReady}</small> : null}
              {entry.state === "done" && !gone && places > 0 && !remaking ? (
                <small className="mt-1 flex items-center gap-1.5 text-[0.8125rem] text-muted-foreground">{EAR_SMALL}{copy.listen.rowLine(places)}</small>
              ) : null}
            </div>
            {gone ? null : remaking ? (
              <span className={`mt-px ${PILL} ${pillColours("running")}`}>{child!.state === "waiting" && child!.position ? copy.remake.pillLine(child!.position) : copy.remake.pill}</span>
            ) : <span className={`mt-px ${PILL} ${pillColours(entry.state)}`}>{status}</span>}
          </div>
          {live ? (
            <div className="mt-2.5 flex flex-wrap items-center justify-end gap-2.5">
              {running ? (
                <div className="min-w-40 flex-1">
                  <Progress label={copy.make.making(null)} value={made ?? undefined} />
                  {entry.finishing || position > 0 || places > 0 ? (
                    <p data-progress-line="" className="m-0 mt-1 text-[0.8125rem] text-muted-foreground">
                      {[entry.finishing ? copy.make.finishing : position > 0 ? copy.make.chapterOf(position, layout!.length) : null,
                        places > 0 ? copy.listen.soFar(places) : null].filter(Boolean).join(" · ")}
                    </p>
                  ) : null}
                </div>
              ) : null}
              <button type="button" aria-label={copy.make.cancel(entry.label)} className={button.secondarySmall}
                onClick={() => act(async () => onEntry(await api.cancelJob(entry.id)))}>
                {copy.make.cancelText}
              </button>
            </div>
          ) : null}
          {entry.state === "error" ? <div className="mt-2.5"><Failure raw={entry.error} owner={owner} /></div> : null}
          {gone ? <p className="mb-0 mt-2.5 text-muted-foreground">{copy.make.fileGone}</p> : null}
          {!live ? (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {gone ? (
                <button type="button" aria-label={copy.make.remove(entry.label)} className={button.quiet} onClick={remove}>
                  {copy.make.removeText}
                </button>
              ) : (
                <>
                  {entry.state === "done" ? (
                    <a href={api.jobDownload(entry.id)} download aria-label={copy.make.download(entry.label, !!entry.mp3)}
                      className={`${button.primarySmall} no-underline`} onClick={() => setStarted(true)}>
                      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="size-4 flex-none">
                        <path d="M12 4v11M7 11l5 5 5-5M5 20h14" />
                      </svg>
                      {entry.mp3 ? copy.make.downloadMp3Text : copy.make.downloadText}
                    </a>
                  ) : (
                    <TryAgain entry={entry} label={entry.label} paid={paid} act={act} onAgain={onAgain} onRemoved={onRemoved} />
                  )}
                  {remaking ? (
                    <button type="button" aria-label={copy.remake.cancel} className={button.secondarySmall}
                      onClick={() => act(async () => onEntry(await api.cancelJob(child!.id)))}>
                      {copy.remake.cancel}
                    </button>
                  ) : entry.state === "done" && places > 0 ? (
                    <button type="button" className={button.secondarySmall} onClick={() => setListening(true)}>
                      {EAR_SMALL}{copy.listen.rowButton(places)}
                    </button>
                  ) : null}
                  <Menu>
                    <MenuTrigger className={button.quiet} aria-label={copy.make.moreFor(entry.label)}>{copy.make.moreText}</MenuTrigger>
                    <MenuContent align="end">
                      {choices.map((c) => (
                        <MenuItem key={c.label} value={c.label} onSelect={() => void act(async () => { await c.run(); })}>{c.label}</MenuItem>
                      ))}
                      <MenuItem value="remove" onSelect={remove}>{copy.make.removeText}</MenuItem>
                    </MenuContent>
                  </Menu>
                </>
              )}
            </div>
          ) : null}
          {started ? (
            <>
              <p role="status" className="mb-0 mt-2 text-muted-foreground">{copy.make.downloadStarted}</p>
              {!entry.mp3 ? <p className="mb-0 mt-1 hidden text-[0.8125rem] text-muted-foreground pointer-coarse:block">{copy.make.phoneHint}</p> : null}
            </>
          ) : null}
          {error ? <p role="alert" className="mb-0 mt-2 text-destructive">{error}</p> : null}
          {rowStrip ? <div className="mt-2.5"><RemakeStrip item={rowStrip} compact /></div> : null}
          {entry.finishing_remake ? <p role="status" className="mb-0 mt-2.5 text-sm text-muted-foreground">{copy.remake.finishing}</p> : null}
          {lastLine && !rowStrip ? <p className="mb-0 mt-2.5 text-sm text-muted-foreground">{lastLine}</p> : null}
          {/* kept while open: the last Sounds right leaves "Nothing left to listen to" on screen (review I8) */}
          {places > 0 || listening ? (
            <ListenSheet entry={entry} open={listening} onOpenChange={setListening} onSaved={(s) => remakeStore.add(s.remake)}
              footer={strip ? <RemakeStrip item={strip} /> : undefined} />
          ) : null}
        </>
      )}
    </li>
  );
}

/**
 * Remove with Undo, for one row: the removal is sent when the Undo time passes, or at once if the row goes while it
 * waits; Undo cancels it and puts the focus back on the row (it was on Undo, so it would drop to the page).
 */
export function useUndoRemove(entryId: string, { undoMs, onRemoved, onFailed, row }: {
  undoMs: number;
  onRemoved: (entryId: string) => void;
  /** The removal was refused: what went wrong, in words for the person. */
  onFailed: (words: string) => void;
  /** The row, focusable (tabIndex -1). */
  row: RefObject<HTMLElement | null>;
}) {
  const api = useApi();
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
      api.removeJob(entryId).then(() => onRemoved(entryId), (e) => { onFailed(failureText(e)); setRemoving(false); });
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

/** What went wrong, in words for the person: a blocked check's own messages, the server's, or a general line. */
export function failureText(e: unknown): string {
  return e instanceof Blocked ? e.problems.map((p) => p.message).join(" ")
    : e instanceof ApiFailure ? e.message : copy.somethingWentWrong;
}
