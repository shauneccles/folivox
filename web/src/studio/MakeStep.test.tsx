import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiFailure, ApiProvider, Blocked, Unauthorized, type Api } from "../api/client";
import type { Book, EngineCaps, Entry, JobEvent, Me, PlanBody, Problem, Voice } from "../api/types";
import { copy } from "../copy";
import { MakeStep } from "./MakeStep";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded", "designed", "public"],
  speed: true, device: true, quality_check: true,
};
const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", voice_kinds: ["recorded", "designed"], speed: false, device: false };
const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false, device: false, quality_check: false,
};

const GUEST: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [COSY], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 5 },
};
const OWNER: Me = { ...GUEST, id: "owner", name: "Olly", role: "owner", engines: [COSY, ONLINE], allowance: { usd: 0, period: "once", left: null } };

const FREE = { seconds: 2040, usd: 0 };

const entry = (over: Partial<Entry> = {}): Entry => ({
  id: "e1", pid: "g1", kind: "render", label: "Moby", book_id: "b1", created: 0, state: "waiting", job_id: null, error: null,
  person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, ...over,
});

const problem = (code: string, message: string, fix: string | null, blocking = true): Problem => ({ code, message, blocking, fix });

function fake(extra: Partial<Api> = {}): Api {
  return {
    preflight: async () => ({ problems: [], estimate: FREE }),
    submitJob: async (p: PlanBody) => entry({ id: p.kind === "preview" ? "p1" : "e1", kind: p.kind ?? "render" }),
    jobs: async () => [],
    events: () => () => {},
    cancelJob: async (id: string) => entry({ id, state: "cancelled", error: "Stopped." }),
    jobChapter: (id: string, n: number) => `/api/v2/jobs/${id}/chapters/${n}`,
    bookAudio: (id: string) => `/api/v2/books/${id}/audio`,
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    ...extra,
  } as unknown as Api;
}

type Props = Parameters<typeof MakeStep>[0];
/** The queue is asked this often in these tests (ms), so nothing waits on the page's own 2 s. */
const POLL = 20;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

function make(api: Api, over: Partial<Props> = {}) {
  const props: Props = {
    me: GUEST, bookId: "b1", chapters: [1, 2], engine: "cosyvoice3", voice: "bella", voiceName: "Bella", onFix: () => {}, pollMs: POLL, ...over,
  };
  const view = render(<ApiProvider api={api}><MakeStep {...props} /></ApiProvider>);
  return { ...view, again: (more: Partial<Props>) => view.rerender(<ApiProvider api={api}><MakeStep {...props} {...more} /></ApiProvider>) };
}

const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const enabled = () => waitFor(() => expect(button(copy.make.render).disabled).toBe(false));

afterEach(() => { window.location.hash = ""; });

describe("MakeStep", () => {
  it("buttons disabled with blocking problems, all listed", async () => {
    const problems = [
      problem("no_chapters", "Pick at least one chapter.", "pick_all_chapters"),
      problem("engine_not_installed", "This engine isn't set up on the server yet. Ask the studio's owner.", null),
      problem("language", "This engine can't read German; those parts will be read in English.", "pick_engine", false),
    ];
    make(fake({ preflight: async () => ({ problems, estimate: FREE }) }));
    for (const p of problems) expect(await screen.findByText(p.message)).toBeTruthy();
    expect(button(copy.make.preview).disabled).toBe(true);
    expect(button(copy.make.render).disabled).toBe(true);
  });

  it("a note alone leaves the buttons on", async () => {
    const note = problem("language", "This engine can't read German; those parts will be read in English.", "pick_engine", false);
    make(fake({ preflight: async () => ({ problems: [note], estimate: FREE }) }));
    expect(await screen.findByText(note.message)).toBeTruthy();
    await enabled();
    expect(button(copy.make.preview).disabled).toBe(false);
  });

  it("each fix button triggers its action", async () => {
    const problems = [
      problem("no_chapters", "No chapters.", "pick_all_chapters"),
      problem("engine_not_allowed", "No engine.", "pick_engine"),
      problem("voice_unknown", "No voice.", "pick_voice"),
      problem("cost_unconfirmed", "This costs about $0.40. Tick to confirm.", "confirm_cost"),
      problem("cap_below_estimate", "The spending cap is below the estimate of $0.40.", "raise_cap"),
      problem("no_key", "Add the key in the classic studio.", "open_classic_keys"),
      problem("engine_not_installed", "Set it up in the classic studio.", "open_classic"),
      problem("future", "Something new.", "do_something_new"),
    ];
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems, estimate: { seconds: 2040, usd: 0.4 } }));
    const onFix = vi.fn();
    make(fake({ preflight }), { me: OWNER, engine: "openai", voice: "alloy", voiceName: "Alloy", onFix });
    await screen.findByText("No chapters.");
    for (const code of ["pick_all_chapters", "pick_engine", "pick_voice"] as const) {
      fireEvent.click(button(copy.make.fixes[code]));
      expect(onFix).toHaveBeenLastCalledWith(code);
    }
    // the cost tick is this step's own
    const tick = screen.getByRole("checkbox", { name: copy.make.confirmCost(0.4, 0.4) });
    expect(tick.getAttribute("aria-checked")).toBe("false");
    fireEvent.click(button(copy.make.fixes.confirm_cost));
    expect(tick.getAttribute("aria-checked")).toBe("true");
    await waitFor(() => expect(preflight).toHaveBeenLastCalledWith(expect.objectContaining({ confirm_cost: true })));
    // so is the spending cap, behind More options
    fireEvent.click(button(copy.make.fixes.raise_cap));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(copy.make.cap)));
    // the keys live in the classic studio
    const keys = screen.getByText("Add the key in the classic studio.").closest("li")!;
    expect(within(keys).getByRole("link", { name: copy.make.fixes.open_classic_keys }).getAttribute("href")).toBe("/classic");
    // so does setting up an engine
    const setUp = screen.getByText("Set it up in the classic studio.").closest("li")!;
    expect(within(setUp).getByRole("link", { name: copy.make.fixes.open_classic }).getAttribute("href")).toBe("/classic");
    // a fix this page doesn't know is a plain note
    const unknown = screen.getByText("Something new.").closest("li")!;
    expect(within(unknown).queryByRole("button")).toBeNull();
    expect(onFix).toHaveBeenCalledTimes(3);
  });

  it("with no chapters chosen the summary says so", async () => {
    make(fake(), { chapters: [] });
    expect(await screen.findByText(copy.make.noChaptersChosen)).toBeTruthy();
  });

  it("free local summary shows \"free\"; paid shows \"$\" and cost tick problem", async () => {
    const view = make(fake());
    expect(await screen.findByText("2 chapters · about 34 min · free")).toBeTruthy();
    expect(screen.queryByRole("checkbox", { name: /pay/ })).toBeNull();
    view.unmount();

    const tick = problem("cost_unconfirmed", "This costs about $0.40. Tick to confirm.", "confirm_cost");
    const paid = make(fake({ preflight: async () => ({ problems: [tick], estimate: { seconds: 2040, usd: 0.4 } }) }), {
      me: { ...GUEST, engines: [ONLINE] }, engine: "openai", voice: "alloy", voiceName: "Alloy",
    });
    expect(await screen.findByText("2 chapters · about 34 min · about $0.40")).toBeTruthy();
    expect(screen.getByText(tick.message)).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: copy.make.confirmCost(0.4, 0.4) }).getAttribute("aria-checked")).toBe("false");
    expect(button(copy.make.render).disabled).toBe(true);
    paid.unmount();

    const unknown = problem("price_unknown", "The price of this service isn't known.", null);
    make(fake({ preflight: async () => ({ problems: [unknown], estimate: { seconds: 2040, usd: null } }) }), {
      me: { ...GUEST, engines: [ONLINE] }, engine: "openai", voice: "alloy", voiceName: "Alloy",
    });
    expect(await screen.findByText("2 chapters · about 34 min · price unknown")).toBeTruthy();
    expect(screen.queryByText(/\$0\.00/)).toBeNull();
  });

  it("More options hides Speed for fish-s2", async () => {
    const me = { ...GUEST, engines: [COSY, FISH] };
    const view = make(fake(), { me });
    fireEvent.click(await screen.findByRole("button", { name: copy.make.more }));
    expect(await screen.findByRole("combobox", { name: copy.make.speed })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: copy.make.quality })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: copy.make.mp3 })).toBeTruthy();
    view.again({ engine: "fish-s2" });
    await waitFor(() => expect(screen.queryByRole("combobox", { name: copy.make.speed })).toBeNull());
    expect(screen.getByRole("checkbox", { name: copy.make.quality })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: copy.make.mp3 })).toBeTruthy();
    // a guest never sees the owner's spending cap
    expect(screen.queryByLabelText(copy.make.cap)).toBeNull();
  });

  it("the owner gets the spending cap on a paid engine, and no Device choice anywhere", async () => {
    const view = make(fake(), { me: OWNER });
    fireEvent.click(await screen.findByRole("button", { name: copy.make.more }));
    expect(await screen.findByRole("combobox", { name: copy.make.speed })).toBeTruthy();
    expect(screen.queryByLabelText(copy.make.cap)).toBeNull();
    expect(screen.queryByLabelText("Device")).toBeNull();
    view.again({ engine: "openai", voice: "alloy" });
    expect(await screen.findByLabelText(copy.make.cap)).toBeTruthy();
    expect(screen.queryByLabelText("Device")).toBeNull();
    expect(screen.queryByRole("checkbox", { name: copy.make.quality })).toBeNull();
  });

  it("an option changes the plan that is checked and sent", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const submitJob = vi.fn(async (_p: PlanBody) => entry());
    make(fake({ preflight, submitJob }));
    fireEvent.click(await screen.findByRole("button", { name: copy.make.more }));
    fireEvent.click(await screen.findByRole("checkbox", { name: copy.make.mp3 }));
    await waitFor(() => expect(preflight).toHaveBeenLastCalledWith(expect.objectContaining({ options: { mp3: true } })));
    await enabled();
    fireEvent.click(button(copy.make.render));
    await waitFor(() => expect(submitJob).toHaveBeenCalledWith(expect.objectContaining({
      kind: "render", book_id: "b1", chapters: [1, 2], engine: "cosyvoice3", voice: "bella", options: { mp3: true },
    })));
  });

  it("a guest on a paid reader sees what is left beside the cost tick; the owner does not", async () => {
    const paid = { ...GUEST, engines: [COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 2.5 } };
    const view = make(fake(), { me: paid, engine: "openai", voice: "alloy" });
    const tick = await screen.findByRole("checkbox", { name: /I agree to pay/ });
    expect(tick).toBeTruthy();
    expect(screen.getByText(copy.voice.left(2.5))).toBeTruthy();
    view.unmount();
    make(fake(), { me: { ...OWNER, engines: [COSY, ONLINE] }, engine: "openai", voice: "alloy" });
    await screen.findByRole("checkbox", { name: /I agree to pay/ });
    expect(screen.queryByText(/left/)).toBeNull();
  });

  it("while a new check is pending the chapter count stays with the estimate it was asked for", async () => {
    const releases: ((r: { problems: Problem[]; estimate: typeof FREE }) => void)[] = [];
    let calls = 0;
    const preflight = vi.fn((_p: PlanBody) => (++calls <= 2
      ? Promise.resolve({ problems: [], estimate: FREE })
      : new Promise<{ problems: Problem[]; estimate: typeof FREE }>((r) => { releases.push(r); })));
    const view = make(fake({ preflight }), { chapters: [1, 2] });
    expect(await screen.findByText("2 chapters · about 34 min · free")).toBeTruthy();
    view.again({ chapters: [1] });
    await waitFor(() => expect(calls).toBeGreaterThan(2));
    expect(screen.queryByText(/^1 chapter ·/)).toBeNull();
    expect(screen.getByText("2 chapters · about 34 min · free")).toBeTruthy();
    for (const release of releases) release({ problems: [], estimate: { seconds: 1000, usd: 0 } });
    expect(await screen.findByText("1 chapter · about 17 min · free")).toBeTruthy();
  });

  it("queued entry shows position text", async () => {
    const jobs = async () => [
      entry({ id: "e1", label: "Moby", position: 1, status: "Waiting for another job" }),
      entry({ id: "e2", label: "Emma", position: 2, status: "2nd in line" }),
      entry({ id: "p9", kind: "preview", label: "Moby", position: 3, status: "3rd in line" }),
    ];
    const events = vi.fn(() => () => {});
    make(fake({ jobs, events }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(await within(list).findByText("Waiting for another job")).toBeTruthy();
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
    expect(await within(list).findByText("Stopped.")).toBeTruthy();
    expect(stop).toHaveBeenCalled();
    expect(within(list).queryByRole("button", { name: copy.make.cancel("Moby") })).toBeNull();
  });

  it("an ended audiobook can be removed; a live one cannot", async () => {
    let gone = false;
    const done = entry({ id: "e1", state: "done", job_id: "j1" });
    const waiting = entry({ id: "e2", label: "Emma" });
    const removeJob = vi.fn(async () => { gone = true; });
    make(fake({ jobs: async () => (gone ? [waiting] : [done, waiting]), removeJob }));
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    expect(within(list).queryByRole("button", { name: copy.make.remove("Emma") })).toBeNull();
    fireEvent.click(await within(list).findByRole("button", { name: copy.make.remove("Moby") }));
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("e1"));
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
    const link = await within(list).findByRole("link", { name: copy.make.download("Moby") });
    expect(link.getAttribute("href")).toBe("/api/v2/books/b1/audio");
  });

  it("preview player labels the voice it was made with after the voice changed", async () => {
    let preview: Entry = entry({ id: "p1", kind: "preview", status: "Waiting for another job", position: 1 });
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
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    expect(within(player).getByText(copy.make.previewOf("Bella", "CosyVoice 3"))).toBeTruthy();
    preview = { ...preview, state: "done", job_id: "j1", position: null, status: null };
    const play = await within(player).findByRole("button", { name: copy.make.playPreview("Bella") });
    expect(within(player).getByText(copy.make.previewOf("Bella", "CosyVoice 3"))).toBeTruthy();
    expect(within(player).queryByText(/Adam/)).toBeNull();
    expect(document.querySelector("audio")).toBeNull(); // nothing plays before the click
    fireEvent.click(play);
    expect(document.querySelector("audio")!.getAttribute("src")).toBe("/api/v2/jobs/p1/chapters/1");
  });

  it("a preview always asks for its own first chapter file, whichever book chapters were chosen", async () => {
    const preview = entry({ id: "p1", kind: "preview", state: "done", job_id: "j1" });
    make(fake({ submitJob: async () => preview, jobs: async () => [preview] }), { chapters: [3, 4] });
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    fireEvent.click(await within(player).findByRole("button", { name: copy.make.playPreview("Bella") }));
    expect(document.querySelector("audio")!.getAttribute("src")).toBe("/api/v2/jobs/p1/chapters/1");
  });

  it("a preview clip that cannot be played says so and the button works again", async () => {
    const preview = entry({ id: "p1", kind: "preview", state: "done", job_id: "j1" });
    make(fake({ submitJob: async () => preview, jobs: async () => [preview] }));
    await enabled();
    fireEvent.click(button(copy.make.preview));
    const player = await screen.findByRole("region", { name: copy.make.previewHeading });
    const play = await within(player).findByRole("button", { name: copy.make.playPreview("Bella") });
    fireEvent.click(play);
    fireEvent.error(document.querySelector("audio")!);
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
    expect(await within(player).findByText(copy.make.stopped)).toBeTruthy();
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

  it("a paid job takes the tick with it: Make waits for a new tick", async () => {
    const tick = problem("cost_unconfirmed", "This costs about $3.00. Tick to confirm.", "confirm_cost");
    const preflight = vi.fn(async (p: PlanBody) => ({
      problems: p.confirm_cost ? [] : [tick], estimate: p.kind === "render" ? { seconds: 2040, usd: 3 } : { seconds: 60, usd: 0.05 },
    }));
    const submitJob = vi.fn(async (_p: PlanBody) => entry());
    make(fake({ preflight, submitJob }), { me: { ...GUEST, engines: [ONLINE] }, engine: "openai", voice: "alloy", voiceName: "Alloy" });
    const box = await screen.findByRole("checkbox", { name: "I agree to pay about $0.05 to preview · about $3.00 for the audiobook" });
    fireEvent.click(box);
    await enabled();
    fireEvent.click(button(copy.make.render));
    await waitFor(() => expect(submitJob).toHaveBeenCalledWith(expect.objectContaining({ confirm_cost: true })));
    await waitFor(() => expect(box.getAttribute("aria-checked")).toBe("false"));
    await waitFor(() => expect(button(copy.make.render).disabled).toBe(true));
    await pause(300); // the next check has answered: still off without a tick
    expect(button(copy.make.render).disabled).toBe(true);
    fireEvent.click(box);
    await enabled();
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

  it("Blocked on submit shows the returned problems", async () => {
    const refused = problem("over_allowance", "This would cost about $3.00, and you have $1.00 left.", null);
    const submitJob = vi.fn(async () => { throw new Blocked([refused]); });
    make(fake({ submitJob }));
    await enabled();
    fireEvent.click(button(copy.make.render));
    expect(await screen.findByText(refused.message)).toBeTruthy();
    expect(button(copy.make.render).disabled).toBe(true);
    expect(button(copy.make.preview).disabled).toBe(false); // the refusal was the render's; the preview's check is clean
  });

  it("an over_allowance on render with a clean preview leaves Preview on and Make off", async () => {
    const over = problem("over_allowance", "This would cost about $3.00, and you have $1.00 left.", null);
    const preflight = vi.fn(async (p: PlanBody) => ({
      problems: p.kind === "render" ? [over] : [], estimate: p.kind === "render" ? { seconds: 2040, usd: 3 } : { seconds: 60, usd: 0.1 },
    }));
    make(fake({ preflight }), { me: { ...GUEST, engines: [ONLINE] }, engine: "openai", voice: "alloy", voiceName: "Alloy" });
    expect(await screen.findByText(over.message)).toBeTruthy();
    await waitFor(() => expect(button(copy.make.preview).disabled).toBe(false));
    expect(button(copy.make.render).disabled).toBe(true);
    expect(preflight.mock.calls.map(([p]) => p.kind).sort()).toEqual(["preview", "render"]); // one each, after one change
    expect(screen.getByText("2 chapters · about 34 min · about $3.00")).toBeTruthy(); // the summary is the render's
  });

  it("a preview's blocking problem is never shown as the render's note", async () => {
    const note = problem("language", "German parts will be read in English.", "pick_engine", false);
    const stop = problem("language", "A preview can't read German.", null, true);
    make(fake({ preflight: async (p: PlanBody) => ({ problems: [p.kind === "render" ? note : stop], estimate: FREE }) }));
    const blocking = (await screen.findByText(stop.message)).closest("li")!;
    expect(blocking.hasAttribute("data-blocking")).toBe(true);
    expect(within(blocking).queryByText(copy.make.note)).toBeNull();
    expect(screen.getByText(note.message)).toBeTruthy();
    expect(button(copy.make.preview).disabled).toBe(true);
  });

  it("a problem both checks report is listed once", async () => {
    const voiceGone = problem("voice_unknown", "Pick a voice.", "pick_voice");
    make(fake({ preflight: async () => ({ problems: [voiceGone], estimate: FREE }) }));
    await screen.findByText(voiceGone.message);
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getAllByText(voiceGone.message)).toHaveLength(1);
  });

  it("Pronunciations sit under More options, once a book is open", async () => {
    const view = make(fake(), { bookId: null, chapters: [] });
    fireEvent.click(screen.getByRole("button", { name: copy.make.more }));
    expect(screen.queryByRole("button", { name: copy.pron.heading })).toBeNull();
    view.again({ bookId: "b1", chapters: [1, 2] });
    expect(await screen.findByRole("button", { name: copy.pron.heading })).toBeTruthy();
  });

  it("pronunciation rows round-trip to word = respelling lines", async () => {
    const putPronounce = vi.fn(async (_b: string, text: string) => ({ text, count: 2, warnings: [] }));
    const getPronounce = async () => ({ text: "tomato = toh-may-toh\n# my note\n", count: 1, warnings: [] });
    make(fake({ getPronounce, putPronounce }));
    fireEvent.click(screen.getByRole("button", { name: copy.make.more }));
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.heading }));
    expect((await screen.findByLabelText(copy.pron.rowWord(1)) as HTMLInputElement).value).toBe("tomato");
    expect((screen.getByLabelText(copy.pron.rowSay(1)) as HTMLInputElement).value).toBe("toh-may-toh");
    fireEvent.click(screen.getByRole("button", { name: copy.pron.add }));
    fireEvent.change(screen.getByLabelText(copy.pron.rowWord(2)), { target: { value: "neigh" } });
    fireEvent.change(screen.getByLabelText(copy.pron.rowSay(2)), { target: { value: "nay" } });
    fireEvent.click(screen.getByRole("button", { name: copy.pron.save }));
    await waitFor(() => expect(putPronounce).toHaveBeenCalledWith("b1", "tomato = toh-may-toh\n# my note\nneigh = nay"));
    // Advanced shows the raw text
    fireEvent.click(screen.getByRole("button", { name: copy.pron.advanced }));
    expect((screen.getByLabelText(copy.pron.raw) as HTMLTextAreaElement).value).toBe("tomato = toh-may-toh\n# my note\nneigh = nay");
  });

  it("Saved. goes with the next edit", async () => {
    const putPronounce = vi.fn(async (_b: string, text: string) => ({ text, count: 1, warnings: [] }));
    make(fake({ getPronounce: async () => ({ text: "tomato = toh-may-toh", count: 1, warnings: [] }), putPronounce }));
    fireEvent.click(screen.getByRole("button", { name: copy.make.more }));
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.heading }));
    await screen.findByLabelText(copy.pron.rowWord(1));
    fireEvent.click(screen.getByRole("button", { name: copy.pron.save }));
    expect(await screen.findByText(copy.pron.saved)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(copy.pron.rowSay(1)), { target: { value: "tuh-mah-toh" } });
    expect(screen.queryByText(copy.pron.saved)).toBeNull();
  });

  it("a failed pronunciation save says so in the server's words", async () => {
    const putPronounce = vi.fn(async () => { throw new ApiFailure("That word is too long", 400); });
    make(fake({ putPronounce }));
    fireEvent.click(screen.getByRole("button", { name: copy.make.more }));
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.heading }));
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.save }));
    const alert = await screen.findAllByRole("alert");
    expect(within(alert.at(-1)!).getByText("That word is too long")).toBeTruthy();
  });

  it("without a book there is nothing to check yet", async () => {
    const preflight = vi.fn(async () => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { bookId: null, chapters: [] });
    expect(screen.getByText(copy.make.noBook)).toBeTruthy();
    expect(button(copy.make.render).disabled).toBe(true);
    await new Promise((r) => setTimeout(r, 300));
    expect(preflight).not.toHaveBeenCalled();
  });
});

// ---- the whole Studio: the three steps together ----------------------------------------------------------------
const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [],
  person: { id: "g1", name: "Gina" },
};
const voice = (id: string, name: string): Voice => ({
  id, name, gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null, peaks: [], seconds: 3,
});
const VOICES = [voice("bella", "Bella"), voice("adam", "Adam"), voice("clara", "Clara"), voice("dora", "Dora"), voice("emil", "Emil")];

function studio(me: Me, preflight: Api["preflight"] = async () => ({ problems: [], estimate: FREE })): Api {
  return fake({
    me: async () => me,
    books: async () => [BOOK],
    chapters: async (id: string) => ({
      book_id: id, chapters: [{ n: 1, title: "One", chars: 500, seconds: 1000 }, { n: 2, title: "Two", chars: 500, seconds: 1040 }],
    }),
    voices: async () => VOICES,
    voiceSample: (id: string) => `/api/v2/voices/${id}/sample`,
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    preflight,
  } as unknown as Partial<Api>);
}

async function openStudio(api: Api) {
  render(<ApiProvider api={api}><App /></ApiProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
  await screen.findByText(copy.book.selected(2, 2));
  await screen.findByRole("radio", { name: /Bella/ });
}

describe("Studio", () => {
  it("a guest with no default voice starts with the first usable voice in the book's language, visibly chosen", async () => {
    const seen: PlanBody[] = [];
    const preflight = vi.fn(async (p: PlanBody) => {
      seen.push(p);
      return { problems: p.voice ? [] : [problem("voice_unknown", "Pick a voice.", "pick_voice")], estimate: FREE };
    });
    const api = studio({ ...GUEST, default_voice: "" }, preflight);
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => [
      { ...voice("hans", "Hans"), lang: "de" }, voice("bella", "Bella"), voice("adam", "Adam"),
    ];
    render(<ApiProvider api={api}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await screen.findByText(copy.book.selected(2, 2));
    await waitFor(() => expect(screen.getByRole("radio", { name: /Bella/ }).getAttribute("aria-checked")).toBe("true"));
    await waitFor(() => expect(seen.at(-1)?.voice).toBe("bella"));
    await enabled();
    expect(screen.queryByText("Pick a voice.")).toBeNull();
  });

  it("a guest with no allowance left sees no design tab and no paid reader to change to", async () => {
    const broke = { ...GUEST, may_design: true, can_describe: false, engines: [COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 0 } };
    await openStudio(studio(broke));
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    await screen.findByRole("dialog", { hidden: true });
    expect(screen.queryByRole("tab", { name: copy.voice.describe, hidden: true })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.voice.change })).toBeNull(); // the only reader left is the free one
  });

  it("a guest with something left sees the design tab and the paid reader", async () => {
    const some = { ...GUEST, may_design: true, can_describe: true, engines: [COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 1 } };
    await openStudio(studio(some));
    expect(screen.getByRole("button", { name: copy.voice.change })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    expect(await screen.findByRole("tab", { name: copy.voice.describe, hidden: true })).toBeTruthy();
  });

  it("with no voice the reader can use, Pick a voice becomes Change the reader", async () => {
    const onFix = vi.fn();
    const preflight = async () => ({ problems: [problem("voice_unusable", "Pick another voice.", "pick_voice")], estimate: FREE });
    make(fake({ preflight }), { me: { ...GUEST, engines: [COSY, FISH] }, engine: "fish-s2", noVoices: true, onFix });
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.pick_engine }));
    expect(onFix).toHaveBeenCalledWith("pick_engine");
    expect(screen.queryByRole("button", { name: copy.make.fixes.pick_voice })).toBeNull();
  });

  it("no voice is chosen before a book is open", async () => {
    render(<ApiProvider api={studio(GUEST)}><App /></ApiProvider>);
    await screen.findByRole("radio", { name: /Bella/ });
    await pause(50);
    expect(screen.getAllByRole("radio").filter((r) => r.getAttribute("aria-checked") === "true")).toEqual([]);
  });

  it("a guest with nothing left on a paid reader still gets Change and the pick_engine fix", async () => {
    const broke = { ...GUEST, engines: [COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 0 } };
    const onFix = vi.fn();
    const preflight = async () => ({ problems: [problem("language", "This engine can't read German.", "pick_engine", false)], estimate: FREE });
    make(fake({ preflight }), { me: broke, engine: "openai", voice: "alloy", voiceName: "Alloy", onFix });
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.pick_engine }));
    expect(onFix).toHaveBeenCalledWith("pick_engine");
  });

  it("the fixes reach the step that owns them", async () => {
    const preflight = vi.fn(async (p: PlanBody) => ({
      problems: [
        ...(p.chapters.length ? [] : [problem("no_chapters", "Pick at least one chapter.", "pick_all_chapters")]),
        problem("language", "This engine can't read German.", "pick_engine", false),
        problem("voice_unusable", "Pick another voice.", "pick_voice"),
      ],
      estimate: FREE,
    }));
    await openStudio(studio({ ...GUEST, engines: [COSY, FISH] }, preflight));
    fireEvent.click(screen.getByRole("checkbox", { name: copy.book.allChapters }));
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.pick_all_chapters }));
    expect(await screen.findByText(copy.book.selected(2, 2))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.make.fixes.pick_engine }));
    const reader = await screen.findByRole("combobox", { name: copy.voice.readerField });
    await waitFor(() => expect(document.activeElement).toBe(reader));
    fireEvent.click(screen.getByRole("button", { name: copy.make.fixes.pick_voice }));
    expect(document.activeElement).toBe(screen.getByRole("radio", { name: /Bella/ }));
  });

  it("default guest view has at most 10 interactive controls", async () => {
    const api = studio(GUEST);
    // a voice in another language puts "More voices…" in the default view too
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => [...VOICES, { ...voice("hans", "Hans"), lang: "de" }];
    await openStudio(api);
    expect(screen.getByRole("button", { name: copy.voice.more })).toBeTruthy();
    await enabled();
    const roles = ["button", "checkbox", "radio", "combobox", "textbox", "link"];
    const named = (el: HTMLElement) => el.getAttribute("aria-label") || el.textContent || el.closest("label")?.textContent || "";
    const controls = roles.flatMap((role) => screen.queryAllByRole(role).map((el) => ({ role, name: named(el) })));
    // a radio group is one control, one tab stop (the Task 7 ruling), as the chapter listbox is (its rows are options)
    const counted = [...controls.filter((c) => c.role !== "radio"), ...(controls.some((c) => c.role === "radio") ? [{ role: "radiogroup", name: copy.voice.heading }] : [])];
    const names = counted.map((c) => `${c.role} "${c.name.trim()}"`);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    // Change book, Rename, All chapters, the voices, Hear, More voices…, Make your own voice, More options, Preview, Make
    expect(names, names.join("\n")).toHaveLength(10);
  });
});
