import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { JobEvent } from "../api/types";
import { copy } from "../copy";
import { clock, hhmm } from "./format";
import { JobLog } from "./JobLog";
import { logLine, LOG_LINES } from "./logLine";

// The owner's Log on a job card (owner render controls design, 2026-12-04): the job's events, as lines, while open.

const T = 1764835200; // a fixed second
const at = hhmm(new Date(T * 1000));
const ev = (type: string, more: Record<string, unknown> = {}): JobEvent => ({ type, t: T, ...more });

describe("logLine", () => {
  it.each<[string, JobEvent, string]>([
    ["stage", ev("stage", { name: "model", detail: "Loading CosyVoice 3" }), "Loading CosyVoice 3"],
    ["warning", ev("warning", { message: "Chapter 3 is empty" }), copy.log.warning("Chapter 3 is empty")],
    ["plan", ev("plan", { total_chunks: 1240, pending_chunks: 312 }), copy.log.plan(1240, 312)],
    ["finished download", ev("download", { name: "CosyVoice 3", done: 10, total: 10 }), copy.log.downloaded("CosyVoice 3")],
    ["chapter", ev("chapter", { index: 2, title: "Loomings", duration: 724 }), copy.log.chapter("Loomings", clock(724))],
    ["done", ev("done"), copy.log.done],
    ["cancelled with words", ev("cancelled", { message: "Stopped by the owner." }), "Stopped by the owner."],
    ["cancelled", ev("cancelled"), copy.log.stopped],
    ["error", ev("error", { message: "server gone" }), copy.log.failed("server gone")],
  ])("%s", (_label, event, text) => {
    expect(logLine(event)).toBe(`${at} ${text}`);
  });

  it("words for the owner, in the shared formats", () => {
    expect(copy.log.plan(1240, 312)).toBe("1,240 fragments, 312 to make");
    expect(copy.log.chapter("Loomings", "12:04")).toBe("Chapter done: Loomings (12:04)");
    expect(copy.log.warning("x")).toBe("Warning: x");
  });

  it.each(["progress", "fragment", "step", "layout", "spend", "timings"])("no line for %s", (type) => {
    expect(logLine(ev(type, { done_chars: 1, total_chars: 2 }))).toBeNull();
  });

  it("no line for a download still going", () => {
    expect(logLine(ev("download", { name: "x", done: 3, total: 10 }))).toBeNull();
  });
});

/** A fake events stream: what JobLog subscribed with, a way to push events and end it, and the unsubscribe. */
function stream() {
  let push: (e: JobEvent) => void = () => {};
  let end: () => void = () => {};
  const off = vi.fn();
  const events = vi.fn((_id: string, onEvent: (e: JobEvent) => void, onEnd?: () => void, _opts?: { log?: boolean }) => {
    push = onEvent;
    end = onEnd ?? (() => {});
    return off;
  });
  return { events, off, push: (e: JobEvent) => act(() => push(e)), end: () => act(() => end()) };
}

const show = (api: Partial<Api>) => render(<ApiProvider api={api as Api}><JobLog entryId="e1" /></ApiProvider>);
const trigger = () => screen.getByRole("button", { name: copy.log.heading });

describe("JobLog", () => {
  it("the owner opens the Log and reads it live", async () => {
    const s = stream();
    show({ events: s.events });
    expect(s.events).not.toHaveBeenCalled();
    fireEvent.click(trigger());
    await waitFor(() => expect(s.events).toHaveBeenCalledWith("e1", expect.any(Function), expect.any(Function), { log: true }));
    s.push(ev("stage", { detail: "Loading CosyVoice 3" }));
    s.push(ev("progress", { done_chars: 1, total_chars: 2 }));
    const log = screen.getByRole("log");
    expect(log.getAttribute("aria-live")).toBe("off");
    expect(log.textContent).toContain("Loading CosyVoice 3");
    expect(log.querySelectorAll("[data-line]")).toHaveLength(1);
    fireEvent.click(trigger());
    await waitFor(() => expect(s.off).toHaveBeenCalled());
  });

  it("keeps the last 300 lines", async () => {
    const s = stream();
    show({ events: s.events });
    fireEvent.click(trigger());
    await waitFor(() => expect(s.events).toHaveBeenCalled());
    await act(async () => {
      for (let i = 0; i < 350; i++) s.push(ev("stage", { detail: `step ${i}` }));
    });
    const lines = screen.getByRole("log").querySelectorAll("[data-line]");
    expect(LOG_LINES).toBe(300);
    expect(lines).toHaveLength(300);
    expect(lines[0]!.textContent).toBe(`${at} step 50`);
    expect(screen.getByText(copy.log.capped(300))).toBeTruthy();
  });

  it("says the log is gone when the stream ends empty", async () => {
    const s = stream();
    show({ events: s.events });
    fireEvent.click(trigger());
    await waitFor(() => expect(s.events).toHaveBeenCalled());
    s.end();
    expect(await screen.findByText(copy.log.gone)).toBeTruthy();
  });

  it("a stream that ends after lines keeps them", async () => {
    const s = stream();
    show({ events: s.events });
    fireEvent.click(trigger());
    await waitFor(() => expect(s.events).toHaveBeenCalled());
    s.push(ev("done"));
    expect(s.off).toHaveBeenCalled(); // an ended job's stream is closed at its end, not opened again by the browser
    s.end();
    expect(screen.getByRole("log").textContent).toContain(copy.log.done);
    expect(screen.queryByText(copy.log.gone)).toBeNull();
  });
});
