import { useEffect, useRef, useState } from "react";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { useApi, useEnded, words } from "../api/client";
import type { Entry, Remake } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { JobCard, libraryOrder, TryAgain, UNDO_MS, UndoRemove, useUndoRemove } from "../shell/jobs";
import { useTabTitle } from "../shell/useTabTitle";
import { PILL, pillColours, share } from "../shell/status";
import { ListenSheet } from "./ListenSheet";
import { EAR_SMALL } from "./Marked";
import { RemakeStrip } from "./RemakeStrip";
import { remakeStore, useRemakes } from "./useRemakes";
import { useRowRemake } from "./useRowRemake";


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

const NO_ATTRIBUTION = () => null;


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
  const { removing, remove: removeLater, undo, undoButton } = useUndoRemove(entry.id, {
    undoMs, send: () => api.removeJob(entry.id), onRemoved, onFailed: setError, row,
  });
  const running = entry.state === "running";
  const live = LIVE.has(entry.state);
  const gone = entry.state === "done" && !!entry.missing;
  const asked = focus?.id === entry.id ? focus.n : 0;
  const places = entry.listen ?? 0;
  const [listening, setListening] = useState(false);
  const { remaking, strip, rowStrip, remakeLine, lastLine, choices } = useRowRemake(entry, child, remakes, onEntry);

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
      setError(words(e, copy.somethingWentWrong));
    }
  }

  const made = progress ?? share(entry.job?.done_chars, entry.job?.total_chars);
  const position = layout && chapter !== null ? layout.findIndex((i) => i + 1 === chapter) + 1 : 0;
  useTabTitle(running ? copy.make.tabTitle(made, entry.label) : null);
  const soon = entry.state === "waiting" && !!entry.prestarted;
  const progressLine = [entry.finishing ? copy.make.finishing : position > 0 ? copy.make.chapterOf(position, layout!.length) : null,
    places > 0 ? copy.listen.soFar(places) : null].filter(Boolean).join(" · ") || null;
  const pill = gone ? null : remaking ? (
    <span className={`mt-px ${PILL} ${pillColours("running")}`}>{child!.state === "waiting" && child!.position ? copy.remake.pillLine(child!.position) : copy.remake.pill}</span>
  ) : undefined;
  const actions = live ? (
    <button type="button" aria-label={copy.make.cancel(entry.label)} className={`${button.secondarySmall} ml-auto`}
      onClick={() => act(async () => onEntry(await api.cancelJob(entry.id)))}>
      {copy.make.cancelText}
    </button>
  ) : gone ? (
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
  );
  return (
    <JobCard entry={entry} made={made} cardRef={row} title={entry.label} owner={owner} pill={pill} progressLine={progressLine}
      removing={removing ? <UndoRemove label={entry.label} undo={undo} buttonRef={undoButton} /> : undefined}
      lines={[copy.make.madeAt(entry.created), builtWith, remakeLine, soon ? copy.make.gettingReady : null,
        entry.state === "done" && !gone && places > 0 && !remaking ? <>{EAR_SMALL}{copy.listen.rowLine(places)}</> : null]}
      actions={actions}>
      {gone ? <p className="mb-0 mt-2.5 text-muted-foreground">{copy.make.fileGone}</p> : null}
      {started ? (
        <>
          <p role="status" className="mb-0 mt-2 text-muted-foreground">{copy.make.downloadStarted}</p>
          {!entry.mp3 ? <p className="mb-0 mt-1 hidden text-small text-muted-foreground pointer-coarse:block">{copy.make.phoneHint}</p> : null}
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
    </JobCard>
  );
}
