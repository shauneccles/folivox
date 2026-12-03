import { useEffect, useRef, useState } from "react";
import { useApi } from "../api/client";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { shortReader } from "../shell/readers";

/**
 * The order the studio picks a guest's reader in (reader choice, owner decision 2026-12-03), by the readers' names:
 * the owner's own order first, then the local readers it doesn't name. Each move is saved at once. A server without
 * the setting shows nothing.
 */
export function ReaderOrder({ engines }: { engines: EngineCaps[] }) {
  const api = useApi();
  const [order, setOrder] = useState<string[] | null>(null);
  const [said, setSaid] = useState("");
  const list = useRef<HTMLOListElement>(null);
  const local = engines.filter((e) => e.local).map((e) => e.name);

  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.readerOrder()).then((o) => { if (live) setOrder(o); }, () => {});
    return () => { live = false; };
  }, [api]);

  if (order === null || local.length < 2) return null;
  const shown = [...order.filter((n) => local.includes(n)), ...local.filter((n) => !order.includes(n))];
  const label = (name: string) => shortReader(engines.find((e) => e.name === name)?.label ?? name);

  async function move(at: number, by: -1 | 1) {
    const next = [...shown];
    [next[at], next[at + by]] = [next[at + by]!, next[at]!];
    setOrder(next);
    setSaid("");
    const to = at + by;
    requestAnimationFrame(() => {
      const row = list.current?.children[to];
      const buttons = Array.from(row?.querySelectorAll("button") ?? []);
      const same = buttons[by < 0 ? 0 : 1];
      (same && !same.disabled ? same : buttons.find((b) => !b.disabled))?.focus();
    });
    try {
      setOrder(await api.putReaderOrder(next));
      setSaid(copy.people.orderSaved);
    } catch {
      setSaid(copy.somethingWentWrong);
    }
  }

  return (
    <section aria-labelledby="order-heading" className="mt-6 rounded-xl border border-border bg-card p-4">
      <h2 id="order-heading" className="m-0 font-serif text-lg font-medium">{copy.people.orderHeading}</h2>
      <p className="mb-3 mt-1 text-sm text-muted-foreground">{copy.people.orderNote}</p>
      <ol ref={list} className="m-0 grid list-none gap-2 p-0">
        {shown.map((name, i) => (
          <li key={name} className="flex flex-wrap items-center gap-2 rounded-lg bg-card-elevated px-3 py-2 shadow-elevated">
            <span className="w-6 text-sm text-muted-foreground">{i + 1}.</span>
            <span className="min-w-0 flex-1">
              <span data-name="" className="font-medium">{label(name)}</span>
              {copy.readers.trait[name] ? <span className="text-sm text-muted-foreground"> — {copy.readers.trait[name]}</span> : null}
            </span>
            <button type="button" className={button.secondarySmall} disabled={i === 0} aria-label={copy.people.moveUp(label(name))}
              onClick={() => void move(i, -1)}>↑</button>
            <button type="button" className={button.secondarySmall} disabled={i === shown.length - 1} aria-label={copy.people.moveDown(label(name))}
              onClick={() => void move(i, 1)}>↓</button>
          </li>
        ))}
      </ol>
      <p role="status" className="m-0 mt-2 min-h-5 text-sm text-muted-foreground">{said}</p>
    </section>
  );
}
