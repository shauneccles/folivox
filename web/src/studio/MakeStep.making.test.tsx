import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Entry, JobEvent, PlanBody } from "../api/types";
import { copy } from "../copy";
import { button as styles } from "../shell/buttons";
import { samePlan } from "./MakeStep";
import { entry, fake, POLL, pause, make, button, enabled, audioStarted } from "./makeStep.testkit";

// Making: the preview player, a render while it runs and once it is done, and warm readers.

afterEach(() => { window.location.hash = ""; });

describe("MakeStep, the preview", () => {
  it("preview player labels the voice it was made with after the voice changed", async () => {
    let preview: Entry = entry({ id: "p1", kind: "preview", status: "Next in line", position: 1 });
    let answer: (e: Entry) => void = () => {};
    const submitJob = vi.fn((_p: PlanBody) => new Promise<Entry>((r) => { answer = r; }));
    const listed: Entry[] = [];
    const view = make(fake({ submitJob, jobs: async () => listed.map(() => preview) }));
    await enabled();
    fireEvent.click(button(copy.make.preview));
    expect(submitJob).toHaveBeenCalledWith(expect.objectContaining({ kind: "preview", voice: "bella", engine: "cosyvoice3" }));
    // the voice changes while the submit is still on its way
    view.again({ voice: "adam", voiceName: "Adam" });
    listed.push(preview);
    answer(preview);
    const player = await screen.findByRole("region", { name: copy.make.previewHeading }, { timeout: 3000 });
    expect(within(player).getByText(copy.make.previewOf("Bella", "Clear and steady"))).toBeTruthy();
    preview = { ...preview, state: "done", job_id: "j1", position: null, status: null };
    // the next list says it is done: on a loaded machine that list and its render can take past findBy's 1 s default
    const play = await within(player).findByRole("button", { name: copy.make.playPreview("Bella") }, { timeout: 3000 });
    expect(within(player).getByText(copy.make.previewOf("Bella", "Clear and steady"))).toBeTruthy();
    expect(within(player).queryByText(/Adam/)).toBeNull();
    expect(document.querySelector("audio")).toBeNull(); // nothing plays before the click
    fireEvent.click(play);
    expect((await audioStarted()).getAttribute("src")).toBe("/api/v2/jobs/p1/chapters/1");
  });

  it("a press on ▶ the moment it appears is heard", async () => {
    // the flake behind MakeStep.test.tsx:427 (round 5): ▶ appears in a commit outside act, and a press before React
    // runs that commit's effects finds the button not yet listening to what plays; the clip starts once they run
    let preview: Entry = entry({ id: "p1", kind: "preview", status: "Next in line", position: 1 });
    make(fake({ submitJob: async () => preview, jobs: async () => [preview] }));
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    preview = { ...preview, state: "done", job_id: "j1", position: null, status: null };
    const play = await new Promise<HTMLElement>((resolve) => {
      const seen = new MutationObserver(() => {
        const found = within(player).queryByRole("button", { name: copy.make.playPreview("Bella") });
        if (found) { seen.disconnect(); resolve(found); }
      });
      seen.observe(player, { childList: true, subtree: true });
    });
    fireEvent.click(play);
    expect((await audioStarted()).getAttribute("src")).toBe("/api/v2/jobs/p1/chapters/1");
  });

  it("a preview always asks for its own first chapter file, whichever book chapters were chosen", async () => {
    const preview = entry({ id: "p1", kind: "preview", state: "done", job_id: "j1" });
    make(fake({ submitJob: async () => preview, jobs: async () => [preview] }), { chapters: [3, 4] });
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    fireEvent.click(await within(player).findByRole("button", { name: copy.make.playPreview("Bella") }));
    expect((await audioStarted()).getAttribute("src")).toBe("/api/v2/jobs/p1/chapters/1");
  });

  it("a preview clip that cannot be played says so and the button works again", async () => {
    const preview = entry({ id: "p1", kind: "preview", state: "done", job_id: "j1" });
    make(fake({ submitJob: async () => preview, jobs: async () => [preview] }));
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    const play = await within(player).findByRole("button", { name: copy.make.playPreview("Bella") });
    fireEvent.click(play);
    fireEvent.error(await audioStarted());
    expect(await within(player).findByText(copy.make.clipFailed)).toBeTruthy();
    expect(document.querySelector("audio")).toBeNull();
    expect(play.getAttribute("aria-pressed")).toBe("false");
  });

  it("a cancelled preview says it stopped", async () => {
    const preview = entry({ id: "p1", kind: "preview", state: "cancelled", error: "Stopped." });
    make(fake({ submitJob: async () => preview, jobs: async () => [preview] }));
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    expect(await within(player).findByText(copy.make.stoppedLine)).toBeTruthy();
    expect(within(player).queryByText(copy.somethingWentWrong)).toBeNull();
  });

  it("a preview the queue no longer lists has ended, not waiting", async () => {
    let listed = true;
    const preview = entry({ id: "p1", kind: "preview", state: "running", job_id: "j1" });
    make(fake({ submitJob: async () => preview, jobs: async () => (listed ? [preview] : []) }));
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    expect(await within(player).findByText(copy.make.previewMaking)).toBeTruthy();
    listed = false;
    expect(await within(player).findByText(copy.make.previewGone)).toBeTruthy();
    expect(within(player).queryByText(copy.make.waiting)).toBeNull();
  });
});

describe("MakeStep, once the render is done", () => {
  const quietStyle = styles.quiet;
  const primaryStyle = styles.primary;
  const plan = { chapters: [1, 2], engine: "cosyvoice3", voice: "bella", options: {} };
  const rendered = (over: Partial<Entry> = {}) => entry({ state: "done", job_id: "j1", plan, ...over });

  it("says it is done and turns the button quiet and relabelled, with the same buttons", async () => {
    const other = make(fake({ jobs: async () => [rendered({ plan: { ...plan, voice: "adam" } })] }));
    await enabled();
    await pause(POLL * 4);
    const before = screen.getAllByRole("button").length;
    other.unmount();
    make(fake({ jobs: async () => [rendered()] }));
    expect(await screen.findByText(copy.make.done)).toBeTruthy();
    expect(copy.make.done).toBe("Done. It's in Your audiobooks below.");
    expect(copy.make.makeAgain).toBe("Make it again");
    expect(screen.queryByRole("button", { name: copy.make.render })).toBeNull();
    const again = button(copy.make.makeAgain);
    expect(again.className).toContain(quietStyle);
    expect(again.className).not.toContain(primaryStyle);
    expect(screen.getAllByRole("button").length).toBe(before);
  });

  it("switching the book to its cast brings back Make the audiobook", async () => {
    const view = make(fake({ jobs: async () => [rendered({ plan: { ...plan, voices: "one" } })] }));
    await screen.findByText(copy.make.done);
    view.again({ bookVoices: "cast" });
    expect(await screen.findByRole("button", { name: copy.make.render })).toBeTruthy();
    expect(screen.queryByText(copy.make.done)).toBeNull();
  });

  it("changing the voice, reader or chapters brings back Make the audiobook", async () => {
    const view = make(fake({ jobs: async () => [rendered()] }));
    await screen.findByText(copy.make.done);
    view.again({ voice: "adam" });
    expect(await screen.findByRole("button", { name: copy.make.render })).toBeTruthy();
    expect(screen.queryByText(copy.make.done)).toBeNull();
    view.again({ voice: "bella", chapters: [1] });
    expect(await screen.findByRole("button", { name: copy.make.render })).toBeTruthy();
    view.again({ chapters: [1, 2], engine: "fish-s2" });
    expect(await screen.findByRole("button", { name: copy.make.render })).toBeTruthy();
    view.again({ engine: "cosyvoice3" });
    expect(await screen.findByText(copy.make.done)).toBeTruthy();
  });

  it("a waiting, running, preview, other-book or other-plan job leaves it as it was", async () => {
    for (const other of [
      rendered({ state: "waiting", job_id: null }), rendered({ state: "running" }), rendered({ kind: "preview" }),
      rendered({ book_id: "b2" }), rendered({ plan: { ...plan, voice: "adam" } }),
      rendered({ plan: { ...plan, options: { speed: 1.2 } } }), // made at another speed: Make makes a new one (review M12)
    ]) {
      const view = make(fake({ jobs: async () => [other] }));
      await enabled();
      await pause(POLL * 4);
      expect(screen.queryByText(copy.make.done)).toBeNull();
      expect(screen.getByRole("button", { name: copy.make.render })).toBeTruthy();
      view.unmount();
    }
  });

  it("only the most recent render counts", async () => {
    make(fake({ jobs: async () => [rendered({ id: "old", created: 1 }), rendered({ id: "new", created: 2, state: "running" })] }));
    await enabled();
    await pause(POLL * 4);
    expect(screen.queryByText(copy.make.done)).toBeNull();
    expect(screen.getByRole("button", { name: copy.make.render })).toBeTruthy();
  });

  it("Make it again starts another render", async () => {
    const submitJob = vi.fn(async (p: PlanBody) => entry({ id: "e2", kind: p.kind ?? "render", state: "waiting" }));
    make(fake({ jobs: async () => [rendered()], submitJob }));
    await screen.findByText(copy.make.done);
    await waitFor(() => expect(button(copy.make.makeAgain).disabled).toBe(false));
    fireEvent.click(button(copy.make.makeAgain));
    await waitFor(() => expect(submitJob).toHaveBeenCalledWith(expect.objectContaining({ kind: "render" })));
  });
});

describe("MakeStep, making and its status", () => {
  const plan = { chapters: [1, 2], engine: "cosyvoice3", voice: "bella", options: {} };
  const waiting = (over: Partial<Entry> = {}) => entry({ plan, status: "Next in line", position: 1, ...over });
  const library = async () => screen.findByRole("region", { name: copy.make.audiobooks });

  function stubScroll() {
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = vi.fn();
    return () => { Element.prototype.scrollIntoView = original; };
  }

  it("a second Make while the same plan waits brings its row into view instead of queuing it", async () => {
    const restore = stubScroll();
    let listed: Entry[] = [];
    const submitJob = vi.fn(async () => { listed = [waiting()]; return waiting(); });
    make(fake({ submitJob, jobs: async () => listed }));
    await enabled();
    fireEvent.click(button(copy.make.render));
    await waitFor(() => expect(submitJob).toHaveBeenCalledTimes(1));
    const list = await library();
    const row = (await within(list).findByText("Moby")).closest("li")!;
    await waitFor(() => expect(document.activeElement).toBe(row));
    await pause(POLL * 3);
    button(copy.make.render).focus();
    expect(document.activeElement).not.toBe(row);
    fireEvent.click(button(copy.make.render));
    expect(document.activeElement).toBe(row);
    expect(submitJob).toHaveBeenCalledTimes(1);
    restore();
  });

  it("another plan is queued as usual", async () => {
    const restore = stubScroll();
    const submitJob = vi.fn(async () => waiting());
    const view = make(fake({ submitJob, jobs: async () => [waiting()] }));
    await within(await library()).findByText("Moby");
    await enabled();
    view.again({ voice: "adam", voiceName: "Adam" });
    await enabled();
    fireEvent.click(button(copy.make.render));
    await waitFor(() => expect(submitJob).toHaveBeenCalledTimes(1));
    restore();
  });

  it("a done render with the same plan is made again, not skipped", async () => {
    const submitJob = vi.fn(async () => waiting({ id: "e2" }));
    make(fake({ submitJob, jobs: async () => [waiting({ state: "done", job_id: "j1" })] }));
    await screen.findByText(copy.make.done);
    await waitFor(() => expect(button(copy.make.makeAgain).disabled).toBe(false));
    fireEvent.click(button(copy.make.makeAgain));
    await waitFor(() => expect(submitJob).toHaveBeenCalledTimes(1));
  });

  it("the plan line says how long the audiobook will be", async () => {
    expect(copy.make.about(2040)).toBe("about 34 min long");
    expect(copy.make.about(3900)).toBe("about 1 h 5 min long");
    make(fake());
    expect(await screen.findByText("2 chapters · about 34 min long · free · read by Bella")).toBeTruthy();
  });

  it("samePlan compares reader, voice, sorted chapters and key-sorted options", () => {
    const now = { chapters: [2, 1], engine: "cosyvoice3", voice: "bella", options: { b: 1, a: 2 } };
    expect(samePlan({ ...plan, options: { a: 2, b: 1 } }, now)).toBe(true);
    expect(samePlan({ ...plan, options: { a: 2 } }, now)).toBe(false);
    expect(samePlan({ ...plan, voice: "adam", options: { a: 2, b: 1 } }, now)).toBe(false);
    expect(samePlan(null, now)).toBe(false);
    expect(samePlan(undefined, now)).toBe(false);
  });

  it("samePlan tells one voice from the cast, a plan without voices being one voice", () => {
    const now = { chapters: [1, 2], engine: "cosyvoice3", voice: "bella", options: {} };
    expect(samePlan({ ...plan, voices: "one" }, { ...now, voices: "cast" })).toBe(false);
    expect(samePlan({ ...plan, voices: "cast" }, now)).toBe(false);
    expect(samePlan({ ...plan, voices: "cast" }, { ...now, voices: "cast" })).toBe(true);
    expect(samePlan(plan, { ...now, voices: "one" })).toBe(true);
  });

  it("while a book is being made, the page says it can be closed", async () => {
    let listed: Entry[] = [waiting()];
    make(fake({ jobs: async () => listed }));
    expect(await screen.findByText(copy.make.keepsGoing)).toBeTruthy();
    listed = [waiting({ state: "done", job_id: "j1" })];
    await waitFor(() => expect(screen.queryByText(copy.make.keepsGoing)).toBeNull());
  });

  it("a running row says which chapter, from the layout and progress events", async () => {
    let send: (e: JobEvent) => void = () => {};
    make(fake({ jobs: async () => [entry({ state: "running", job_id: "j1" })], events: (_id: string, on: (e: JobEvent) => void) => { send = on; return () => {}; } }));
    const list = await library();
    await within(list).findByText(copy.make.making(null));
    expect(within(list).queryByText(/^Chapter /)).toBeNull();
    send({ type: "layout", chapters: [{ index: 0 }, { index: 3 }, { index: 4 }, { index: 7 }] });
    expect(within(list).queryByText(/^Chapter /)).toBeNull(); // not until progress names the chapter
    send({ type: "progress", chapter: 4, done_chars: 10, total_chars: 40 });
    expect(await within(list).findByText(copy.make.chapterOf(2, 4))).toBeTruthy();
  });

  describe("the tab title", () => {
    afterEach(() => { document.title = copy.title; });

    function running() {
      let state: Entry = entry({ state: "running", job_id: "j1" });
      let send: (e: JobEvent) => void = () => {};
      const view = make(fake({ jobs: async () => [state], events: (_id: string, on: (e: JobEvent) => void) => { send = on; return () => {}; } }));
      return { view, send: (e: JobEvent) => send(e), end: (next: Partial<Entry>) => { state = { ...state, ...next }; } };
    }

    it("shows progress while a book is made, and goes back after it", async () => {
      const r = running();
      await waitFor(() => expect(document.title).toBe(copy.make.tabTitle(null, "Moby")));
      r.send({ type: "progress", done_chars: 42, total_chars: 100 });
      await waitFor(() => expect(document.title).toBe(copy.make.tabTitle(42, "Moby")));
      r.end({ state: "done" });
      await waitFor(() => expect(document.title).toBe(copy.title));
    });

    it("goes back when the render fails", async () => {
      const r = running();
      await waitFor(() => expect(document.title).toBe(copy.make.tabTitle(null, "Moby")));
      r.end({ state: "error", error: "boom" });
      await waitFor(() => expect(document.title).toBe(copy.title));
    });

    it("goes back when the page goes while it is running", async () => {
      const r = running();
      await waitFor(() => expect(document.title).toBe(copy.make.tabTitle(null, "Moby")));
      r.send({ type: "progress", done_chars: 42, total_chars: 100 });
      await waitFor(() => expect(document.title).toBe(copy.make.tabTitle(42, "Moby")));
      r.view.unmount();
      expect(document.title).toBe(copy.title);
    });

    it("is left alone when nothing is running", async () => {
      document.title = "Somewhere else";
      make(fake({ jobs: async () => [waiting({ state: "done", job_id: "j1" })] }));
      await screen.findByText(copy.make.done);
      await pause(POLL * 3);
      expect(document.title).toBe("Somewhere else");
    });
  });

  it("after Undo the focus returns to the row", async () => {
    make(fake({ jobs: async () => [entry({ state: "done", job_id: "j1" })] }), { undoMs: 60_000 });
    const list = await library();
    await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    fireEvent.click(screen.getByRole("button", { name: copy.make.moreFor("Moby") }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.make.removeText, hidden: true }));
    const undo = await within(list).findByRole("button", { name: copy.make.undoFor("Moby") });
    await waitFor(() => expect(document.activeElement).toBe(undo));
    fireEvent.click(undo);
    await within(list).findByRole("link", { name: copy.make.download("Moby", false) });
    expect(document.activeElement).toBe(within(list).getByRole("listitem"));
  });
});

describe("warm readers (Wave 2)", () => {
  it("a prestarted entry says Starting soon", async () => {
    make(fake({ jobs: async () => [entry({ id: "e1", label: "Moby", status: "Next in line", prestarted: true })] }));
    const row = (await screen.findByText("Moby")).closest("li")!;
    expect(within(row).getByText(copy.make.startingSoon)).toBeTruthy();
    expect(within(row).getByText(copy.make.gettingReady)).toBeTruthy();
    expect(within(row).queryByText("Next in line")).toBeNull();
  });

  it("a finishing entry says Putting the chapters together", async () => {
    const job = { id: "j1", kind: "render", book_id: "b1", state: "running", result: null, error: null, done_chars: 2000, total_chars: 2000 } as Entry["job"];
    make(fake({ jobs: async () => [entry({ state: "running", job_id: "j1", job, finishing: true })] }));
    const row = (await screen.findByText("Moby")).closest("li")!;
    expect(await within(row).findByText(copy.make.finishing)).toBeTruthy();
  });

  it("no stage timings anywhere", async () => {
    const job = { id: "j1", kind: "render", book_id: "b1", state: "running", result: null, error: null, done_chars: 2000, total_chars: 2000,
      timings: { synth: 12.5, whisper: 3.1, encode: 4 } } as unknown as Entry["job"];
    make(fake({ jobs: async () => [entry({ state: "running", job_id: "j1", job, finishing: true,
      timings: { synth: 12.5 } } as Partial<Entry>)] }));
    const row = (await screen.findByText("Moby")).closest("li")!;
    await within(row).findByText(copy.make.finishing);
    const lines = [...row.querySelectorAll("p, small, span")].map((el) => el.textContent ?? "");
    for (const line of lines) expect(line).not.toMatch(/\d+(\.\d+)? ?s\b/);
  });
});
