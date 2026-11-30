import { useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { useApi } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { useMe } from "../shell/useMe";
import { usePoll } from "../shell/usePoll";
import { failureText, TryAgain } from "../studio/Audiobooks";

/** Everyone's jobs, asked for every couple of seconds. The owner may try their own failed or stopped entries again. */
export function Queue({ pollMs = 2000 }: { pollMs?: number }) {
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
  const remove = (id: string) => act(async () => {
    await api.removeJob(id);
    setEntries((list) => (list ? list.filter((e) => e.id !== id) : list));
  });

  return (
    <>
      <h1>{copy.menu.queue}</h1>
      {error ? <p role="alert">{error}</p> : null}
      {entries === null ? (
        <p>{copy.loading}</p>
      ) : entries.length === 0 ? (
        <p>{copy.queue.empty}</p>
      ) : (
        <div className="table-scroll" role="region" aria-label={copy.queue.heading} tabIndex={0}>
          <table>
            <thead>
              <tr>
                <th scope="col">{copy.queue.person}</th>
                <th scope="col">{copy.queue.job}</th>
                <th scope="col">{copy.queue.made}</th>
                <th scope="col">{copy.queue.state}</th>
                <th scope="col">{copy.queue.actions}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => {
                const live = e.state === "waiting" || e.state === "running";
                const named = `${e.person.name}: ${e.label}`;
                return (
                  <tr key={e.id}>
                    <th scope="row">{e.person.name}</th>
                    <td>{e.label}</td>
                    <td>{copy.make.madeAt(e.created)}</td>
                    <td>
                      {copy.queue.states[e.state]}
                      {e.state === "error" && e.error ? <><br /><span>{e.error}</span></> : null}
                    </td>
                    <td>
                      {(e.state === "error" || e.state === "cancelled") && me && e.pid === me.id ? (
                        <TryAgain entry={e} label={named} paid={paid} act={act}
                          onAgain={(made) => setEntries((list) => (list ? [...list, made] : list))}
                          onRemoved={(id) => setEntries((list) => (list ? list.filter((x) => x.id !== id) : list))} />
                      ) : null}{" "}
                      {live ? (
                        <button type="button" aria-label={copy.queue.cancel(named)} onClick={() => void cancel(e.id)}>
                          {copy.queue.cancelText}
                        </button>
                      ) : (
                        <button type="button" aria-label={copy.queue.remove(named)}
                          onClick={() => (e.kind === "voice" && e.state === "done" && e.kept === null ? setUnkept(e) : void remove(e.id))}>
                          {copy.queue.removeText}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <Dialog open={unkept !== null} onOpenChange={(open) => { if (!open) setUnkept(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{copy.queue.removeHeading}</DialogTitle>
          <p>{copy.queue.takesLost}</p>
          <DialogClose action={() => { if (unkept) void remove(unkept.id); }}>{copy.queue.removeText}</DialogClose>
          <DialogClose>{copy.queue.cancelText}</DialogClose>
        </DialogContent>
      </Dialog>
    </>
  );
}
