import { useEffect, useRef, useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { useApi } from "../api/client";
import { copy } from "../copy";
import { LOG_LINES, logLine } from "./logLine";

/**
 * The owner's Log on a job card: the job's events as lines (the events stream with ?log=1), while it is open. It keeps
 * the last LOG_LINES and stays at the bottom unless scrolled up. The events live in the studio's memory, so a job from
 * before a restart has none: an empty stream says so.
 */
export function JobLog({ entryId }: { entryId: string }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [cut, setCut] = useState(false);
  const [ended, setEnded] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);

  useEffect(() => {
    if (!open) return;
    // the stream sends the job's events from its start, so each opening starts afresh
    setLines([]);
    setCut(false);
    setEnded(false);
    atBottom.current = true;
    // an ended job's stream closes at its last event, and a browser would open it again every few seconds: the Log
    // closes it at the job's end itself
    let stop = () => {};
    let over = false;
    stop = api.events(entryId, (ev) => {
      if (ev.type === "done" || ev.type === "cancelled" || ev.type === "error") over = true;
      const line = logLine(ev);
      if (line === null) return;
      setLines((now) => {
        const next = [...now, line];
        if (next.length <= LOG_LINES) return next;
        setCut(true);
        return next.slice(next.length - LOG_LINES);
      });
      if (over) stop();
    }, () => setEnded(true), { log: true });
    if (over) stop();
    return () => stop();
  }, [api, entryId, open]);

  useEffect(() => {
    const el = panel.current;
    if (el && atBottom.current) el.scrollTop = el.scrollHeight;
  }, [lines]);

  return (
    <Collapsible open={open} onOpenChange={(next) => setOpen(next)} className="mt-2">
      <CollapsibleTrigger className="flex min-h-11 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">
        {copy.log.heading}
      </CollapsibleTrigger>
      <CollapsiblePanel>
        {cut ? <p className="m-0 text-sm text-muted-foreground">{copy.log.capped(LOG_LINES)}</p> : null}
        {ended && lines.length === 0 ? <p className="m-0 text-sm text-muted-foreground">{copy.log.gone}</p> : (
          <div ref={panel} role="log" aria-live="off" aria-label={copy.log.heading} tabIndex={0}
            className="max-h-60 overflow-auto rounded-lg bg-muted p-2 font-mono text-sm"
            onScroll={(e) => {
              const el = e.currentTarget;
              atBottom.current = el.scrollTop + el.clientHeight >= el.scrollHeight - 8;
            }}>
            {lines.map((l, i) => <p key={i} data-line="" className="m-0 break-words">{l}</p>)}
          </div>
        )}
      </CollapsiblePanel>
    </Collapsible>
  );
}
