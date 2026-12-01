import { useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { useApi } from "../api/client";
import type { Entry, KeptReader } from "../api/types";
import { copy } from "../copy";
import { shortReader } from "../shell/readers";
import { useMe } from "../shell/useMe";
import { usePoll } from "../shell/usePoll";
import { button } from "../shell/buttons";
import { Progress } from "../shell/Progress";
import { Avatar, PILL, pillColours, share } from "../shell/status";
import { Failure } from "../shell/Failure";
import { failureText, libraryOrder, TryAgain, UNDO_MS, UndoRemove, useUndoRemove } from "../studio/Audiobooks";

/** Everyone's jobs, asked for every couple of seconds. The owner may try their own failed or stopped entries again.
 *  Removing an ended entry waits with Undo, as Your audiobooks does; a design nobody kept asks first instead. */
export function Queue({ pollMs = 2000, undoMs = UNDO_MS }: { pollMs?: number; undoMs?: number }) {
  const api = useApi();
  const { me } = useMe();
  const paid = (name: string) => !!me?.engines.find((e) => e.name === name)?.paid;
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** A finished voice design nobody kept, waiting for the owner to confirm its takes go too. */
  const [unkept, setUnkept] = useState<Entry | null>(null);

  usePoll(async () => {
    setEntries(await api.queue());
  }, pollMs);
  /** The readers kept ready on the card (Wave 2, Q6): one line above the cards, with Free it now. */
  const [kept, setKept] = useState<KeptReader[]>([]);
  const [said, setSaid] = useState("");
  usePoll(async () => {
    setKept(await api.warm());
  }, pollMs);
  const free = () => act(async () => {
    await api.freeWarm();
    setKept([]);
    setSaid(copy.queue.freed);
  });

  async function act(work: () => Promise<void>) {
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(failureText(e));
    }
  }

  const cancel = (id: string) => act(async () => {
    const done = await api.cancelJob(id);
    setEntries((list) => (list ? list.map((e) => (e.id === id ? done : e)) : list));
  });
  const dropRow = (id: string) => setEntries((list) => (list ? list.filter((e) => e.id !== id) : list));
  const remove = (id: string) => act(async () => {
    await api.removeJob(id);
    dropRow(id);
  });

  const reader = (e: Entry) => {
    const name = e.plan?.engine;
    const label = name ? me?.engines.find((x) => x.name === name)?.label : undefined;
    return label ? shortReader(label) : null;
  };

  return (
    <div className="mx-auto max-w-[1040px] px-4 pb-10">
      <h1 className="mb-5 mt-0 font-serif text-3xl font-medium">{copy.menu.queue}</h1>
      {error ? <p role="alert" className="text-destructive">{error}</p> : null}
      {kept.map((k) => {
        const line = copy.queue.kept(k.label, Math.max(1, Math.ceil(k.frees_in_s / 60)));
        return (
          <div key={k.engine} data-kept="" className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl bg-card-elevated px-4 py-3 text-sm shadow-elevated">
            <p className="m-0 min-w-0 flex-1"><strong>{k.label}</strong>{line.slice(k.label.length)}</p>
            <button type="button" className={button.secondarySmall} onClick={() => void free()}>{copy.queue.free}</button>
          </div>
        );
      })}
      <p role="status" className="sr-only">{said}</p>
      {entries === null ? (
        <p>{copy.loading}</p>
      ) : entries.length === 0 ? (
        <p>{copy.queue.empty}</p>
      ) : (
        <div role="region" aria-label={copy.queue.heading} tabIndex={0} className="rounded-xl">
          {/* the roles keep table semantics under the display overrides */}
          <table role="table" className="block w-full">
            <thead role="rowgroup" className="sr-only">
              <tr role="row">
                <th role="columnheader" scope="col">{copy.queue.job}</th>
                <th role="columnheader" scope="col">{copy.queue.state}</th>
                <th role="columnheader" scope="col">{copy.queue.actions}</th>
              </tr>
            </thead>
            <tbody role="rowgroup" className="grid gap-3">
              {libraryOrder(entries).map((e) => (
                <QueueRow key={e.id} entry={e} reader={reader(e)} mine={!!me && e.pid === me.id} paid={paid} act={act} undoMs={undoMs}
                  onCancel={(id) => void cancel(id)} onRemove={(id) => setUnkept(entries.find((x) => x.id === id) ?? null)}
                  onRemoved={dropRow} onFailed={setError} onAgain={(made) => setEntries((list) => (list ? [...list, made] : list))} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Dialog open={unkept !== null} onOpenChange={(open) => { if (!open) setUnkept(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{copy.queue.removeHeading}</DialogTitle>
          <p className="mb-4 mt-2">{copy.queue.takesLost}</p>
          <DialogClose className={button.destructive} action={() => { if (unkept) void remove(unkept.id); }}>{copy.queue.removeText}</DialogClose>
          <DialogClose className={`${button.quiet} ml-2`}>{copy.queue.cancelText}</DialogClose>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function QueueRow({ entry: e, reader, mine, paid, act, undoMs, onCancel, onRemove, onRemoved, onFailed, onAgain }: {
  entry: Entry;
  reader: string | null;
  /** The owner's own entry: a failed or stopped one can be tried again. */
  mine: boolean;
  paid: (engine: string) => boolean;
  act: (work: () => Promise<void>) => Promise<void>;
  undoMs: number;
  onCancel: (id: string) => void;
  /** Remove asked for a design nobody kept: the page asks first. */
  onRemove: (id: string) => void;
  onRemoved: (id: string) => void;
  onFailed: (words: string) => void;
  onAgain: (made: Entry) => void;
}) {
  const row = useRef<HTMLTableRowElement>(null);
  const { removing, remove, undo, undoButton } = useUndoRemove(e.id, { undoMs, onRemoved, onFailed, row });
  const live = e.state === "waiting" || e.state === "running";
  const named = `${e.person.name}: ${e.label}`;
  const why = e.state === "error" && e.error ? e.error : null;
  const gone = e.state === "done" && !!e.missing;
  const more = why !== null || e.state === "running"; // the state takes a line of its own, under the job
  if (removing) {
    return (
      <tr role="row" ref={row} tabIndex={-1} className="flex rounded-xl bg-card-elevated p-4 shadow-elevated">
        <td role="cell" className="min-w-0 flex-1"><UndoRemove label={named} undo={undo} buttonRef={undoButton} /></td>
      </tr>
    );
  }
  return (
    /* the roles keep table semantics under the display overrides */
    <tr role="row" ref={row} tabIndex={-1} className="flex flex-wrap items-center gap-x-3 gap-y-2.5 rounded-xl bg-card-elevated p-4 shadow-elevated">
      <th role="rowheader" scope="row" className="flex min-w-0 flex-1 basis-48 items-center gap-3 text-left font-normal">
        <Avatar name={e.person.name} />
        <span className="flex min-w-0 flex-col">
          <span className="font-serif text-base font-medium">{e.label}</span>
          <small className="text-[0.8125rem] text-muted-foreground">
            {[e.person.name, reader, copy.make.madeAt(e.created), e.status].filter(Boolean).join(" · ")}
          </small>
        </span>
      </th>
      <td role="cell" className={more ? "order-last flex basis-full flex-wrap items-center gap-x-3 gap-y-2" : "flex"}>
        {gone ? <span className="text-sm text-muted-foreground">{copy.make.fileGone}</span>
          : <span className={`${PILL} ${pillColours(e.state)}`}>{e.state === "waiting" && e.prestarted ? copy.make.startingSoon : copy.queue.states[e.state]}</span>}
        {why !== null ? <div className="min-w-0 flex-1 text-sm"><Failure raw={why} owner /></div> : null}
        {e.state === "running" ? (
          <div className="min-w-40 flex-1">
            <Progress label={copy.make.making(null)} value={share(e.job?.done_chars, e.job?.total_chars) ?? undefined} />
            {e.finishing ? <p className="m-0 mt-1 text-[0.8125rem] text-muted-foreground">{copy.make.finishing}</p> : null}
          </div>
        ) : null}
      </td>
      <td role="cell" className="flex flex-wrap items-center gap-2">
        {(e.state === "error" || e.state === "cancelled") && mine ? (
          <TryAgain entry={e} label={named} paid={paid} act={act} onAgain={onAgain} onRemoved={onRemoved} />
        ) : null}
        {live ? (
          <button type="button" className={button.secondarySmall} aria-label={copy.queue.cancel(named)} onClick={() => onCancel(e.id)}>
            {copy.queue.cancelText}
          </button>
        ) : (
          <button type="button" className={button.quiet} aria-label={copy.queue.remove(named)}
            onClick={() => (e.kind === "voice" && e.state === "done" && e.kept === null ? onRemove(e.id) : remove())}>
            {copy.queue.removeText}
          </button>
        )}
      </td>
    </tr>
  );
}
