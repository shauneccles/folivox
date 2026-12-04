import type { JobEvent } from "../api/types";
import { copy } from "../copy";
import { clock, hhmm } from "./format";

/** The most lines the Log keeps: the older ones are cut, and it says so. */
export const LOG_LINES = 300;

const text = (v: unknown) => (typeof v === "string" ? v : "");
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : 0);

/** What a job event says in the owner's Log, after its time of day; null: an event the Log leaves out (the server's
 *  ?log=1 stream sends only these, ui/v2/jobs.LOG_TYPES, but an older one sends every event). */
function words(ev: JobEvent): string | null {
  switch (ev.type) {
    case "stage": return text(ev.detail) || text(ev.name) || null;
    case "warning": return copy.log.warning(text(ev.message));
    case "plan": return copy.log.plan(num(ev.total_chunks), num(ev.pending_chunks));
    case "download": return num(ev.total) > 0 && num(ev.done) >= num(ev.total) ? copy.log.downloaded(text(ev.name)) : null;
    case "chapter": return copy.log.chapter(text(ev.title), clock(num(ev.duration)));
    case "done": return copy.log.done;
    case "cancelled": return text(ev.message) || copy.log.stopped;
    case "error": return copy.log.failed(text(ev.message));
    default: return null;
  }
}

/** One line of the owner's Log: "09:05 Loading CosyVoice 3". */
export function logLine(ev: JobEvent): string | null {
  const said = words(ev);
  return said === null ? null : `${hhmm(new Date(num(ev.t) * 1000))} ${said}`;
}
