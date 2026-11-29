import { useState } from "react";
import { useApi } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { usePoll } from "../shell/usePoll";

/** Everyone's jobs, asked for every couple of seconds. */
export function Queue({ pollMs = 2000 }: { pollMs?: number }) {
  const api = useApi();
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  usePoll(async () => {
    setEntries(await api.queue());
  }, pollMs);

  async function cancel(id: string) {
    setError(null);
    try {
      const done = await api.cancelJob(id);
      setEntries((list) => (list ? list.map((e) => (e.id === id ? done : e)) : list));
    } catch {
      setError(copy.somethingWentWrong);
    }
  }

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
                <th scope="col">{copy.queue.state}</th>
                <th scope="col">{copy.queue.actions}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.id}>
                  <th scope="row">{e.person.name}</th>
                  <td>{e.label}</td>
                  <td>{copy.queue.states[e.state]}</td>
                  <td>
                    {e.state === "waiting" || e.state === "running" ? (
                      <button type="button" aria-label={copy.queue.cancel(`${e.person.name}: ${e.label}`)} onClick={() => void cancel(e.id)}>
                        {copy.queue.cancelText}
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
