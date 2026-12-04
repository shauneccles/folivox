import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Blocked, Unauthorized } from "../api/client";
import type { Entry, JobEvent, PlanBody } from "../api/types";
import { copy } from "../copy";
import { COSY, ONLINE, GUEST, OWNER, FREE, entry, problem, fake, POLL, pause, make, button, enabled, SHOT_06, UNDO } from "./makeStep.testkit";

// Your audiobooks: the rows Make it lists, their states, Remove, Try again and downloads.

afterEach(() => { window.location.hash = ""; });

describe("MakeStep, its audiobooks", () => {
  it("queued entry shows position text", async () => {
    const jobs = async () => [
      entry({ id: "e1", label: "Moby", position: 1, status: "Next in line" }),
      entry({ id: "e2", label: "Emma", position: 2, status: "2nd in line" }),
      entry({ id: "p9", kind: "preview", label: "Moby", position: 3, status: "3rd in line" }),
    ];
    const events = vi.fn(() => () => {});
    make(fake({ jobs, events }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(await within(list).findByText("Next in line")).toBeTruthy();
    expect(within(list).getByText("2nd in line")).toBeTruthy();
    expect(within(list).queryByText("3rd in line")).toBeNull(); // a preview is not an audiobook
    expect(events).not.toHaveBeenCalled(); // a waiting entry has no events yet
  });

  it("only this person's entries are listed", async () => {
    const jobs = async () => [
      entry({ id: "e1", label: "Mine", pid: "owner", person: { id: "owner", name: "Olly" } }),
      entry({ id: "e2", label: "Gina's", pid: "g1" }),
    ];
    make(fake({ jobs }), { me: OWNER });
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(await within(list).findByText("Mine")).toBeTruthy();
    expect(within(list).queryByText("Gina's")).toBeNull();
  });

  it("a running entry shows progress from its events, can be cancelled, and closes its events when it ends", async () => {
    let state: Entry = entry({ state: "running", job_id: "j1" });
    let send: (e: JobEvent) => void = () => {};
    const stop = vi.fn();
    const events = vi.fn((_id: string, onEvent: (e: JobEvent) => void) => { send = onEvent; return stop; });
    const cancelJob = vi.fn(async () => { state = entry({ state: "cancelled", error: "Stopped." }); return state; });
    make(fake({ jobs: async () => [state], events, cancelJob }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    await waitFor(() => expect(events).toHaveBeenCalledWith("e1", expect.any(Function)));
    send({ type: "progress", done_chars: 42, total_chars: 100 });
    expect(await within(list).findByText(copy.make.making(42))).toBeTruthy();
    fireEvent.click(within(list).getByRole("button", { name: copy.make.cancel("Moby") }));
    await waitFor(() => expect(cancelJob).toHaveBeenCalledWith("e1"));
    expect(await within(list).findByText(copy.make.stopped)).toBeTruthy();
    expect(copy.make.stopped.endsWith(".")).toBe(false); // a pill has no full stop
    expect(within(list).queryByText("Stopped.")).toBeNull();
    // the stream is closed by the effect's cleanup, a passive effect React runs after the commit that shows the pill:
    // read at once, under load it was not run yet (a flake, 2026-12-04)
    await waitFor(() => expect(stop).toHaveBeenCalled());
    expect(within(list).queryByRole("button", { name: copy.make.cancel("Moby") })).toBeNull();
  });

  it("a running entry shows an indeterminate progress bar", async () => {
    make(fake({ jobs: async () => [entry({ state: "running", job_id: "j1" })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    const bar = await within(list).findByRole("progressbar");
    expect(bar.hasAttribute("aria-valuenow")).toBe(false);
  });

  it("a waiting entry shows its pill and Cancel, with no progress bar", async () => {
    make(fake({ jobs: async () => [entry({ id: "e1", label: "Moby", status: "2nd in line" }), entry({ id: "e2", label: "Emma", state: "running", job_id: "j2" })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    const waiting = (await within(list).findByText("2nd in line")).closest("li")!;
    expect(within(waiting).queryByRole("progressbar")).toBeNull();
    expect(within(waiting).getByRole("button", { name: copy.make.cancel("Moby") })).toBeTruthy();
    expect(within(within(list).getByText("Emma").closest("li")!).getByRole("progressbar")).toBeTruthy();
  });

  it("the bar and the pill share one value, from the job's counts when no event came", async () => {
    const job = { done_chars: 30, total_chars: 120 } as Entry["job"];
    make(fake({ jobs: async () => [entry({ state: "running", job_id: "j1", job })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(await within(list).findByText(copy.make.making(25))).toBeTruthy();
    expect(within(list).getByRole("progressbar").getAttribute("aria-valuenow")).toBe("25");
  });

  it("an ended audiobook can be removed; a live one cannot", async () => {
    let gone = false;
    const done = entry({ id: "e1", state: "done", job_id: "j1" });
    const waiting = entry({ id: "e2", label: "Emma" });
    const removeJob = vi.fn(async () => { gone = true; });
    make(fake({ jobs: async () => (gone ? [waiting] : [done, waiting]), removeJob }), { undoMs: 50 });
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    await within(list).findByText("Moby");
    expect(within(list).queryByRole("button", { name: copy.make.moreFor("Emma") })).toBeNull();
    fireEvent.click(within(list).getByRole("button", { name: copy.make.moreFor("Moby") }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.make.removeText, hidden: true }));
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("e1"), { timeout: 1000 });
    await waitFor(() => expect(within(list).queryByText("Moby")).toBeNull());
    await pause(POLL * 3);
    expect(within(list).queryByText("Moby")).toBeNull();
  });

  it("each audiobook says when it was made", async () => {
    const at = new Date();
    at.setHours(20, 41, 0, 0);
    make(fake({ jobs: async () => [entry({ created: at.getTime() / 1000 })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(await within(list).findByText("today 20:41")).toBeTruthy();
  });

  it("when a job was made reads as today or as a date", () => {
    const now = new Date(2026, 10, 29, 22, 0).getTime();
    expect(copy.make.madeAt(new Date(2026, 10, 29, 20, 41).getTime() / 1000, now)).toBe("today 20:41");
    expect(copy.make.madeAt(new Date(2026, 10, 28, 9, 5).getTime() / 1000, now)).toBe("28 Nov, 09:05");
    expect(copy.make.madeAt(new Date(2025, 0, 3, 9, 5).getTime() / 1000, now)).toBe("3 Jan 2025, 09:05");
  });

  it("after Make the new row is scrolled into view and takes the focus; after Preview the player does", async () => {
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    const made: Entry[] = []; // the queue lists what was submitted, as the server's does
    make(fake({
      submitJob: async (p: PlanBody) => { const e = entry({ id: p.kind === "preview" ? "p1" : "e1", kind: p.kind ?? "render" }); made.push(e); return e; },
      jobs: async () => made,
    }));
    await enabled();
    fireEvent.click(button(copy.make.render));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    await waitFor(() => expect(document.activeElement?.closest("li")?.textContent).toContain("Moby"));
    expect(within(list).getByRole("listitem").contains(document.activeElement)).toBe(true);
    expect(scrolled).toHaveBeenCalled();
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    await waitFor(() => expect(document.activeElement).toBe(player));
  });

  it("a finished audiobook offers its download", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1" })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    const link = await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    expect(link.getAttribute("href")).toBe("/api/v2/jobs/e1/download"); // this job's own audio, not the book's newest
    expect(link.textContent).toBe(copy.make.downloadText);
  });

  it("events close when the list goes away, and when the session ends", async () => {
    const running = entry({ state: "running", job_id: "j1" });
    const stop = vi.fn();
    const events = vi.fn(() => stop);
    const view = make(fake({ jobs: async () => [running], events }));
    await waitFor(() => expect(events).toHaveBeenCalledTimes(1));
    view.unmount();
    expect(stop).toHaveBeenCalledTimes(1);

    let calls = 0;
    const stop2 = vi.fn();
    const jobs = vi.fn(async () => { calls += 1; if (calls >= 3) throw new Unauthorized(); return [running]; });
    make(fake({ jobs, events: vi.fn(() => stop2) }));
    await waitFor(() => expect(stop2).toHaveBeenCalledTimes(1)); // the session ended: the stream is closed
  });

  it("the queue is no longer asked once the step goes, or once the session ends", async () => {
    const jobs = vi.fn(async () => []);
    const view = make(fake({ jobs }));
    await waitFor(() => expect(jobs.mock.calls.length).toBeGreaterThanOrEqual(2));
    view.unmount();
    const atUnmount = jobs.mock.calls.length;
    await pause(POLL * 5);
    expect(jobs.mock.calls.length).toBe(atUnmount);

    const ending = vi.fn(async () => { throw new Unauthorized(); });
    make(fake({ jobs: ending }));
    await waitFor(() => expect(ending).toHaveBeenCalledTimes(1));
    await pause(POLL * 5);
    expect(ending).toHaveBeenCalledTimes(1);
  });

  it("failed and stopped audiobooks can be tried again", async () => {
    const failed = entry({ id: "e1", state: "error", error: "Something went wrong making this audio." });
    const stopped = entry({ id: "e2", label: "Emma", state: "cancelled", error: "Stopped." });
    const listed: Entry[] = [failed, stopped];
    const againJob = vi.fn(async (id: string) => { const e = entry({ id: "e3", label: id === "e1" ? "Moby" : "Emma" }); listed.push(e); return e; });
    const removeJob = vi.fn(async (id: string) => { listed.splice(listed.findIndex((e) => e.id === id), 1); });
    make(fake({ jobs: async () => listed, againJob, removeJob }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(await within(list).findByRole("button", { name: copy.make.again("Emma") })).toBeTruthy();
    fireEvent.click(await within(list).findByRole("button", { name: copy.make.again("Moby") }));
    await waitFor(() => expect(againJob).toHaveBeenCalledWith("e1", false));
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("e1")); // the old row goes, so retries don't pile up
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(2));
    expect(within(list).queryByRole("button", { name: copy.make.moreFor("Moby") })).toBeNull(); // the new one is live
    expect(within(list).getByRole("button", { name: copy.make.cancel("Moby") })).toBeTruthy();
  });

  it("Try again on a paid audiobook asks first, with the cost checked now; a free one does not", async () => {
    const plan = { chapters: [1, 2], engine: "openai", voice: "alloy", options: {} };
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: { seconds: 60, usd: 0.5 } }));
    const againJob = vi.fn(async (_id: string, _ok?: boolean) => entry({ id: "e3" }));
    make(fake({ jobs: async () => [entry({ state: "error", error: "Failed.", plan })], againJob, preflight }), {
      me: { ...GUEST, engines: [COSY, ONLINE] },
    });
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    fireEvent.click(await within(list).findByRole("button", { name: copy.make.again("Moby") }));
    const ask = await screen.findByText(copy.make.againAsk(0.5));
    expect(ask.textContent).toBe("This costs about $0.50. Make it again?");
    expect(preflight).toHaveBeenCalledWith({ book_id: "b1", kind: "render", ...plan, confirm_cost: true });
    expect(againJob).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: copy.make.againNo, hidden: true }));
    await waitFor(() => expect(screen.queryByText(copy.make.againAsk(0.5))).toBeNull());
    expect(againJob).not.toHaveBeenCalled();
    fireEvent.click(within(list).getByRole("button", { name: copy.make.again("Moby") }));
    fireEvent.click(await screen.findByRole("button", { name: copy.make.againYes, hidden: true }));
    await waitFor(() => expect(againJob).toHaveBeenCalledWith("e1", true));
  });

  it("a free audiobook is tried again at once, with no cost agreed", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const againJob = vi.fn(async (_id: string, _ok?: boolean) => entry({ id: "e3" }));
    const plan = { chapters: [1], engine: "cosyvoice3", voice: "bella", options: {} };
    make(fake({ jobs: async () => [entry({ state: "cancelled", error: "Stopped.", plan })], againJob, preflight }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    const before = preflight.mock.calls.length;
    fireEvent.click(await within(list).findByRole("button", { name: copy.make.again("Moby") }));
    await waitFor(() => expect(againJob).toHaveBeenCalledWith("e1", false));
    expect(screen.queryByText(/Make it again\?/)).toBeNull();
    expect(preflight.mock.calls.slice(before).some(([p]) => p.engine === "cosyvoice3" && p.confirm_cost)).toBe(false);
  });

  it("a try again the server refuses says why in the row", async () => {
    const over = problem("over_allowance", "This would cost about $3.00, and you have $1.00 left.", null);
    const againJob = vi.fn(async () => { throw new Blocked([over]); });
    make(fake({ jobs: async () => [entry({ state: "error", error: "Failed." })], againJob }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    fireEvent.click(await within(list).findByRole("button", { name: copy.make.again("Moby") }));
    expect(await within(list).findByText(over.message)).toBeTruthy();
  });

  it("a finished MP3 audiobook says its download is MP3 files", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1", mp3: true })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    const link = await within(list).findByRole("link", { name: copy.make.download("Moby", true) });
    expect(link.textContent).toBe("Download (MP3 files)");
  });

  it("a job that ends is told, so the allowance can be read again", async () => {
    let state: Entry = entry({ state: "running", job_id: "j1" });
    const onJobEnded = vi.fn();
    make(fake({ jobs: async () => [state] }), { onJobEnded });
    await screen.findByRole("region", { name: copy.make.audiobooks });
    await pause(POLL * 3);
    expect(onJobEnded).not.toHaveBeenCalled();
    state = { ...state, state: "done" };
    await waitFor(() => expect(onJobEnded).toHaveBeenCalledTimes(1));
    await pause(POLL * 3);
    expect(onJobEnded).toHaveBeenCalledTimes(1);
  });
});

describe("Your audiobooks", () => {
  const library = async () => screen.findByRole("region", { name: copy.make.audiobooks });
  const rows = (list: HTMLElement) => within(list).getAllByRole("listitem").map((li) => li.querySelector("strong")?.textContent);
  /** Opens a row's More menu and chooses Remove. */
  async function removeFromMore(label: string) {
    fireEvent.click(screen.getByRole("button", { name: copy.make.moreFor(label) }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.make.removeText, hidden: true }));
  }

  it("newest first, with live rows on top", async () => {
    make(fake({ jobs: async () => [
      entry({ id: "a", label: "Old", state: "done", created: 10 }),
      entry({ id: "b", label: "New", state: "done", created: 30 }),
      entry({ id: "c", label: "Second", position: 2 }),
      entry({ id: "d", label: "Now", state: "running", job_id: "j" }),
      entry({ id: "f", label: "Next", position: 1 }),
    ] }), { undoMs: UNDO });
    const list = await library();
    await waitFor(() => expect(rows(list)).toEqual(["Now", "Next", "Second", "New", "Old"]));
  });

  it("a finished audiobook whose file is gone says so and offers only Remove", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1", missing: true })] }), { undoMs: UNDO });
    const list = await library();
    expect(await within(list).findByText(copy.make.fileGone)).toBeTruthy();
    expect(within(list).queryByRole("link")).toBeNull();
    expect(within(list).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([copy.make.remove("Moby")]);
  });

  it("Remove waits with Undo, and Undo keeps it", async () => {
    const removeJob = vi.fn(async () => {});
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1" })], removeJob }), { undoMs: UNDO });
    const list = await library();
    await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    await removeFromMore("Moby");
    expect(await within(list).findByText(copy.make.removed("Moby"))).toBeTruthy();
    expect(removeJob).not.toHaveBeenCalled();
    fireEvent.click(within(list).getByRole("button", { name: copy.make.undoFor("Moby") }));
    await pause(UNDO * 2);
    expect(within(list).getByRole("link", { name: copy.make.download("Moby", false) })).toBeTruthy();
    expect(removeJob).not.toHaveBeenCalled();
  });

  it("Remove is carried out once the Undo time passes", async () => {
    let gone = false;
    const removeJob = vi.fn(async () => { gone = true; });
    make(fake({ jobs: async () => (gone ? [] : [entry({ state: "done", job_id: "j1" })]), removeJob }), { undoMs: UNDO });
    const list = await library();
    await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    await removeFromMore("Moby");
    await waitFor(() => expect(removeJob).toHaveBeenCalledTimes(1));
    expect(removeJob).toHaveBeenCalledWith("e1");
    await waitFor(() => expect(within(list).queryByText("Moby")).toBeNull());
  });

  it("leaving during the Undo time still removes it", async () => {
    const removeJob = vi.fn(async () => {});
    const view = make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1" })], removeJob }), { undoMs: 60_000 });
    const list = await library();
    await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    await removeFromMore("Moby");
    await within(list).findByText(copy.make.removed("Moby"));
    view.unmount();
    expect(removeJob).toHaveBeenCalledWith("e1");
  });

  it("the pill is not a live region; one polite line says only what changed", async () => {
    let state: Entry = entry({ state: "running", job_id: "j1" });
    let send: (e: JobEvent) => void = () => {};
    make(fake({ jobs: async () => [state], events: (_id: string, on: (e: JobEvent) => void) => { send = on; return () => {}; } }), { undoMs: UNDO });
    const list = await library();
    const announcer = within(list).getByRole("status");
    expect(announcer.textContent).toBe("");
    await within(list).findByText(copy.make.making(null));
    for (const done of [10, 20, 30]) send({ type: "progress", done_chars: done, total_chars: 100 });
    await within(list).findByText(copy.make.making(30));
    expect(within(list).getAllByRole("status")).toEqual([announcer]);
    expect(announcer.textContent).toBe("");
    state = { ...state, state: "done" };
    await waitFor(() => expect(announcer.textContent).toBe(copy.make.announce.ready("Moby")));
  });

  it("an owner's failed row is in plain words, with Details, and only its pill is red", async () => {
    make(fake({ jobs: async () => [entry({ pid: "owner", state: "error", error: SHOT_06, cause: "native_missing" })] }), { me: OWNER, undoMs: UNDO });
    const list = await library();
    expect(await within(list).findByText(copy.failure.causes.native_missing!)).toBeTruthy();
    const row = within(list).getByRole("listitem");
    expect(row.className).not.toContain("destructive");
    expect(within(row).getByText(copy.make.failed).className).toContain("text-destructive");
    expect([...row.querySelectorAll("*")].filter((el) => String(el.getAttribute("class")).includes("text-destructive"))
      .map((el) => el.textContent)).toEqual([copy.make.failed]);
  });

  it("after Download the row says it started, with the phone hint for an m4b", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1" })] }), { undoMs: UNDO });
    const list = await library();
    const link = await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    link.addEventListener("click", (e) => e.preventDefault());
    expect(within(list).queryByText(copy.make.downloadStarted)).toBeNull();
    fireEvent.click(link);
    expect(within(list).getByText(copy.make.downloadStarted).getAttribute("role")).toBe("status");
    expect(within(list).getByText(copy.make.phoneHint)).toBeTruthy();
  });

  it("an MP3 download has no phone hint", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1", mp3: true })] }), { undoMs: UNDO });
    const list = await library();
    const link = await within(list).findByRole("link", { name: copy.make.download("Moby", true) });
    link.addEventListener("click", (e) => e.preventDefault());
    fireEvent.click(link);
    expect(within(list).getByText(copy.make.downloadStarted)).toBeTruthy();
    expect(within(list).queryByText(copy.make.phoneHint)).toBeNull();
  });

  it("with nothing made yet the list says where audiobooks will appear", async () => {
    make(fake({ jobs: async () => [] }), { undoMs: UNDO });
    const list = await library();
    expect(within(list).getByRole("heading", { name: copy.make.audiobooks })).toBeTruthy();
    expect(within(list).getByText(copy.make.empty)).toBeTruthy();
  });
});


describe("MakeStep, its audiobooks: the owner's Log", () => {
  const logButton = () => screen.queryByRole("button", { name: copy.log.heading });

  it("an ended owner's entry with a job has a Log", async () => {
    make(fake({ jobs: async () => [entry({ pid: "owner", state: "done", job_id: "j1" })] }), { me: OWNER });
    await screen.findByRole("region", { name: copy.make.audiobooks });
    await waitFor(() => expect(logButton()).toBeTruthy());
  });

  it("a guest's card has no Log", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1" })] }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    await within(list).findByText("Moby");
    expect(logButton()).toBeNull();
  });

  it("a waiting entry has no Log", async () => {
    make(fake({ jobs: async () => [entry({ pid: "owner", state: "waiting", job_id: null, position: 1, status: "Next in line" })] }), { me: OWNER });
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    await within(list).findByText("Next in line");
    expect(logButton()).toBeNull();
  });
});
