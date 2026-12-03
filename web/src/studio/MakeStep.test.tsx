import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiFailure, ApiProvider, Blocked, Unauthorized, type Api } from "../api/client";
import type { Book, EngineCaps, Entry, JobEvent, Me, PlanBody, Problem, Voice } from "../api/types";
import { copy } from "../copy";
import { button as styles } from "../shell/buttons";
import { MakeStep, samePlan } from "./MakeStep";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded", "designed", "public"],
  speed: true, device: true, quality_check: true, ready: true, why: null,
};
const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", voice_kinds: ["recorded", "designed"], speed: false, device: false };
const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false, device: false, quality_check: false, ready: true, why: null,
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
    jobDownload: (id: string) => `/api/v2/jobs/${id}/download`,
    removeJob: async () => {},
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }),
    tones: async () => ({ chapter: 0, chapters: 1, title: "", stale: false, items: [] }),
    wordsExport: () => "/api/v2/words/export?format=csv",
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

const moreButton = () => screen.getByRole("button", { name: /^More options/ });
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const enabled = () => waitFor(() => expect(button(copy.make.render).disabled).toBe(false));
/** The <audio> a press of ▶ starts. A press that lands right after the button appeared (a commit outside act whose
 * effects have not run yet, so the button is not yet listening to what plays) is heard once they run: wait for that. */
const audioStarted = () => waitFor(() => {
  const audio = document.querySelector("audio");
  if (!audio) throw new Error("no <audio> yet");
  return audio;
});

afterEach(() => { window.location.hash = ""; });

const S2: EngineCaps = { ...FISH, attribution: "Built with Fish Audio", guests: "guest-with-terms", terms: { id: "fish-research", accepted: false } };

describe("MakeStep and a reader's licence", () => {
  it("a guest reads and accepts the licence from the check, which then runs again", async () => {
    let accepted = false;
    const terms = problem("terms_needed", "Before your first book with this reader, read its terms and accept them.", "read_terms");
    const preflight = vi.fn(async () => ({ problems: accepted ? [] : [terms], estimate: FREE }));
    const acceptTerms = vi.fn(async () => { accepted = true; return { id: "fish-research", accepted: true, accepted_at: "2026-12-02T09:00:00Z" }; });
    const onTermsAccepted = vi.fn();
    make(fake({
      preflight, acceptTerms,
      terms: async () => ({ id: "fish-research", name: "Fish Audio Research License", version: "2026-03-07", sha256: "aa7d92",
        text: "LICENCE TEXT", notice: null, attribution: "Built with Fish Audio", page: "", accepted: false, accepted_at: null }),
    }), { me: { ...GUEST, engines: [COSY, S2] }, engine: "fish-s2", voice: "mine", onTermsAccepted });
    expect(await screen.findByText(terms.message)).toBeTruthy();
    expect(button(copy.make.render).disabled).toBe(true);
    fireEvent.click(button(copy.make.fixes.read_terms));
    expect(await screen.findByText("LICENCE TEXT")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.terms.accept, hidden: true }));
    await waitFor(() => expect(onTermsAccepted).toHaveBeenCalled());
    expect(acceptTerms).toHaveBeenCalledWith("fish-research", "aa7d92");
    await enabled();
  });

  it("no licence to read on a reader without one: the fix is a plain note", async () => {
    const terms = problem("terms_needed", "Before your first book with this reader, read its terms and accept them.", "read_terms");
    make(fake({ preflight: async () => ({ problems: [terms], estimate: FREE }) }));
    expect(await screen.findByText(terms.message)).toBeTruthy();
    expect(screen.queryByRole("button", { name: copy.make.fixes.read_terms })).toBeNull();
  });

  it("a book made with Fish S2 Pro says Built with Fish Audio on its row and when it is done", async () => {
    const plan = (engine: string, voice: string) => ({ chapters: [1], engine, voice, options: {} });
    const s2 = entry({ state: "done", job_id: "j1", plan: plan("fish-s2", "mine") });
    const cosy = entry({ id: "e2", label: "Alice", book_id: "b2", state: "done", job_id: "j2", plan: plan("cosyvoice3", "bella") });
    make(fake({ jobs: async () => [s2, cosy] }), { me: { ...GUEST, engines: [COSY, S2] }, engine: "fish-s2", voice: "mine", chapters: [1] });
    const row = (await screen.findByText("Moby")).closest("li")!;
    expect(within(row).getByText("Built with Fish Audio")).toBeTruthy();
    expect(within(screen.getByText("Alice").closest("li")!).queryByText("Built with Fish Audio")).toBeNull();
    expect(await screen.findByText(copy.make.done)).toBeTruthy();
    expect(screen.getAllByText("Built with Fish Audio")).toHaveLength(1); // on the row only, never twice (review M18)
  });
});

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

  it("the Preview button's name has no symbol", async () => {
    make(fake());
    expect(await screen.findByRole("button", { name: "Preview a minute" })).toBeTruthy();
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
    // the cost tick is the fix for an unconfirmed cost: no second line, no Agree button
    const tick = screen.getByRole("checkbox", { name: copy.make.confirmCost(0.4, 0.4) });
    expect(tick.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText("This costs about $0.40. Tick to confirm.")).toBeTruthy(); // every blocker is listed
    expect(screen.queryByRole("button", { name: copy.make.fixes.confirm_cost })).toBeNull(); // the tick is its fix
    fireEvent.click(tick);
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
    expect(await screen.findByText("2 chapters · about 34 min long · free · read by Bella")).toBeTruthy();
    expect(screen.queryByRole("checkbox", { name: /pay/ })).toBeNull();
    view.unmount();

    const tick = problem("cost_unconfirmed", "This costs about $0.40. Tick to confirm.", "confirm_cost");
    const paid = make(fake({ preflight: async () => ({ problems: [tick], estimate: { seconds: 2040, usd: 0.4 } }) }), {
      me: { ...GUEST, engines: [ONLINE] }, engine: "openai", voice: "alloy", voiceName: "Alloy",
    });
    expect(await screen.findByText("2 chapters · about 34 min long · about $0.40 · read by Alloy")).toBeTruthy();
    expect(screen.getByText(tick.message)).toBeTruthy(); // a blocker, listed with the rest
    expect(screen.getByRole("checkbox", { name: copy.make.confirmCost(0.4, 0.4) }).getAttribute("aria-checked")).toBe("false");
    expect(button(copy.make.render).disabled).toBe(true);
    paid.unmount();

    const unknown = problem("price_unknown", "The price of this service isn't known.", null);
    make(fake({ preflight: async () => ({ problems: [unknown], estimate: { seconds: 2040, usd: null } }) }), {
      me: { ...GUEST, engines: [ONLINE] }, engine: "openai", voice: "alloy", voiceName: "Alloy",
    });
    expect(await screen.findByText("2 chapters · about 34 min long · price unknown · read by Alloy")).toBeTruthy();
    expect(screen.queryByText(/\$0\.00/)).toBeNull();
  });

  it("More options hides Speed for fish-s2", async () => {
    const me = { ...GUEST, engines: [COSY, FISH] };
    const view = make(fake(), { me });
    fireEvent.click(moreButton());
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
    fireEvent.click(moreButton());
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
    fireEvent.click(moreButton());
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
    expect(await screen.findByText("2 chapters · about 34 min long · free · read by Bella")).toBeTruthy();
    view.again({ chapters: [1] });
    await waitFor(() => expect(calls).toBeGreaterThan(2));
    expect(screen.queryByText(/^1 chapter ·/)).toBeNull();
    expect(screen.getByText("2 chapters · about 34 min long · free · read by Bella")).toBeTruthy();
    for (const release of releases) release({ problems: [], estimate: { seconds: 1000, usd: 0 } });
    expect(await screen.findByText("1 chapter · about 17 min long · free · read by Bella")).toBeTruthy();
  });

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
    expect(stop).toHaveBeenCalled();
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

  it("only a blocker's fix is tinted; a note's fix is neutral", async () => {
    const stop = problem("no_chapters", "Pick at least one chapter.", "pick_all_chapters");
    const note = problem("language", "This reader can't read German.", "pick_engine", false);
    make(fake({ preflight: async () => ({ problems: [stop, note], estimate: FREE }) }), { me: { ...GUEST, engines: [COSY, FISH] }, toCompare: 2 });
    const blocker = (await screen.findByText(stop.message)).closest("li")!;
    const noted = screen.getByText(note.message).closest("li")!;
    expect(within(blocker).getByRole("button").className).toContain("text-destructive");
    expect(within(noted).getByRole("button").className).not.toContain("destructive");
  });

  it("the closed More options panel hides its controls", async () => {
    make(fake());
    await screen.findByText(/2 chapters/);
    const panel = document.querySelector('[data-slot="collapsible-panel"]') as HTMLElement;
    expect(panel.hasAttribute("data-closed")).toBe(true);
    expect(screen.queryByRole("checkbox", { name: copy.make.mp3 })).toBeNull();
    fireEvent.click(moreButton());
    expect(await screen.findByRole("checkbox", { name: copy.make.mp3 })).toBeTruthy();
    expect(panel.hasAttribute("data-closed")).toBe(false);
  });

  it("a disabled Make keeps its button shape", async () => {
    const stop = problem("no_chapters", "Pick at least one chapter.", "pick_all_chapters");
    make(fake({ preflight: async () => ({ problems: [stop], estimate: FREE }) }));
    await screen.findByText(stop.message);
    const make_ = button(copy.make.render);
    expect(make_.disabled).toBe(true);
    expect(make_.className).not.toContain("border-dashed");
    expect(make_.className).toContain("disabled:opacity-(--disabled-opacity)");
  });

  it("a blocker shows its fix inside its box", async () => {
    const stop = problem("no_chapters", "Pick at least one chapter.", "pick_all_chapters");
    make(fake({ preflight: async () => ({ problems: [stop], estimate: FREE }) }));
    const box = (await screen.findByText(stop.message)).closest("li")!;
    expect(within(box).getByRole("button", { name: copy.make.fixes.pick_all_chapters })).toBeTruthy();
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

  it("a submit failure in no words of the studio's says the one sentence, never the raw text (review M4)", async () => {
    const submitJob = vi.fn(async () => { throw new ApiFailure("<html>502 Bad Gateway</html>", 502, false); });
    make(fake({ submitJob }));
    await enabled();
    fireEvent.click(button(copy.make.render));
    expect(await screen.findByText(copy.somethingWentWrong)).toBeTruthy();
    expect(screen.queryByText(/Bad Gateway/)).toBeNull();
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
    expect(screen.getByText("2 chapters · about 34 min long · about $3.00 · read by Alloy")).toBeTruthy(); // the render's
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

  it("More options holds no pronunciations", async () => {
    make(fake(), { bookId: "b1", chapters: [1, 2] });
    fireEvent.click(moreButton());
    expect(screen.queryByRole("textbox", { name: copy.pron.raw })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Words to check/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Pronunciations" })).toBeNull();
  });

  it("More options names what this reader offers there", async () => {
    const view = make(fake(), { me: { ...GUEST, engines: [COSY, FISH] } });
    expect(moreButton().textContent).toBe("More options: speed");
    view.again({ engine: "fish-s2" });
    expect(moreButton().textContent).toBe("More options");
    view.again({ engine: "cosyvoice3", bookId: null, chapters: [] });
    expect(moreButton().textContent).toBe("More options: speed");
  });

  it("the tick names a preview only when it costs something", () => {
    expect(copy.make.confirmCost(0, 3)).toBe("I agree to pay about $3.00 for the audiobook");
    expect(copy.make.confirmCost(0.05, 3)).toBe("I agree to pay about $0.05 to preview · about $3.00 for the audiobook");
    expect(copy.make.confirmCost(null, 3)).toBe("I agree to pay an unknown amount to preview · about $3.00 for the audiobook");
  });

  it("typing a spending cap leaves the tick alone; a new estimate asks again", async () => {
    let usd = 0.4;
    const preflight = vi.fn(async (p: PlanBody) => ({ problems: [], estimate: { seconds: 2040, usd: p.kind === "render" ? usd : 0 } }));
    const view = make(fake({ preflight }), { me: OWNER, engine: "openai", voice: "alloy", voiceName: "Alloy" });
    const tick = await screen.findByRole("checkbox", { name: copy.make.confirmCost(0, 0.4) });
    fireEvent.click(tick);
    fireEvent.click(moreButton());
    fireEvent.change(await screen.findByLabelText(copy.make.cap), { target: { value: "2" } });
    await waitFor(() => expect(preflight).toHaveBeenLastCalledWith(expect.objectContaining({ options: { max_cost: 2 }, confirm_cost: true })));
    await pause(300);
    expect(screen.getByRole("checkbox", { name: /I agree to pay/ }).getAttribute("aria-checked")).toBe("true");
    usd = 0.9; // another chapter choice costs more
    view.again({ chapters: [1] });
    await waitFor(() => expect(screen.getByRole("checkbox", { name: copy.make.confirmCost(0, 0.9) }).getAttribute("aria-checked")).toBe("false"));
  });

  it("both checks run again when the window takes the focus", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }));
    await waitFor(() => expect(preflight).toHaveBeenCalledTimes(2));
    fireEvent.focus(window);
    await waitFor(() => expect(preflight).toHaveBeenCalledTimes(4));
    expect(preflight.mock.calls.slice(2).map(([p]) => p.kind).sort()).toEqual(["preview", "render"]);
  });

  it("a check that couldn't run, and a busy studio, offer Check again", async () => {
    let fail = true;
    const busy = problem("memory", "The studio is busy right now. Try again in a few minutes.", null);
    const preflight = vi.fn(async (_p: PlanBody) => {
      if (fail) throw new Error("down");
      return { problems: [busy], estimate: FREE };
    });
    make(fake({ preflight }));
    const failed = (await screen.findByText(copy.make.checkFailed)).closest("li")!;
    fail = false;
    fireEvent.click(within(failed).getByRole("button", { name: copy.make.fixes.check_again }));
    const line = (await screen.findByText(busy.message)).closest("li")!;
    const calls = preflight.mock.calls.length;
    fireEvent.click(within(line).getByRole("button", { name: copy.make.fixes.check_again }));
    await waitFor(() => expect(preflight.mock.calls.length).toBe(calls + 2));
  });

  it("every blocker is listed even when the voice card says it too; only a note it shows is left out", async () => {
    const key = problem("no_key", "The online service isn't connected yet. Ask the studio's owner.", null);
    const local = problem("voice_unusable", "Online engines use their own voices.", "pick_voice");
    const note = problem("voice_language", "This voice speaks German; your book is in English.", "pick_voice", false);
    const other = problem("language", "This engine can't read Dutch.", null, false);
    make(fake({ preflight: async () => ({ problems: [key, local, note, other], estimate: FREE }) }), {
      voiceArea: { messages: [key.message, note.message], failed: true },
    });
    const list = await screen.findByRole("list", { name: copy.make.problems });
    expect(await within(list).findByText(key.message)).toBeTruthy();
    expect(within(list).getByText(local.message)).toBeTruthy();
    expect(within(list).getByText(other.message)).toBeTruthy();
    expect(within(list).queryByText(note.message)).toBeNull();
    expect(button(copy.make.render).disabled).toBe(true);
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
  id, name, gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null,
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

const SHOT_06 = "The native runtime was requested but the native engine is not installed. Install it with folivox runtime install, or use --runtime pytorch.";
const UNDO = 50;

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
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull(); // the only reader left is the free one
  });

  it("a guest with something left sees the design tab, and the paid reader only in the comparison", async () => {
    const some = { ...GUEST, may_design: true, can_describe: true, engines: [COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 1 } };
    await openStudio(studio(some));
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull(); // no Select for a guest
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    expect(await screen.findByRole("tab", { name: copy.voice.describe, hidden: true })).toBeTruthy();
  });

  it("with no voice the reader can use, Pick a voice becomes Try another reader, as a guest's reader line says (review M11)", async () => {
    const onFix = vi.fn();
    const preflight = async () => ({ problems: [problem("voice_unusable", "Pick another voice.", "pick_voice")], estimate: FREE });
    make(fake({ preflight }), { me: { ...GUEST, engines: [COSY, FISH] }, engine: "fish-s2", noVoices: true, onFix, toCompare: 2 });
    fireEvent.click(await screen.findByRole("button", { name: copy.readers.tryAnother }));
    expect(screen.queryByRole("button", { name: copy.make.fixes.pick_engine })).toBeNull();
    expect(onFix).toHaveBeenCalledWith("pick_engine");
    expect(screen.queryByRole("button", { name: copy.make.fixes.pick_voice })).toBeNull();
  });

  it("before a book is open the voice card asks for one, and keeps Make your own voice", async () => {
    render(<ApiProvider api={studio(GUEST)}><App /></ApiProvider>);
    const card = (await screen.findByRole("heading", { name: copy.voice.heading })).closest("section")!;
    expect(await within(card).findByText(copy.voice.noBook)).toBeTruthy();
    expect(within(card).getByRole("button", { name: copy.voice.make })).toBeTruthy();
    await pause(50);
    expect(within(card).queryAllByRole("radio")).toEqual([]);
    expect(within(card).queryByRole("button", { name: /^▶/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: copy.voice.more })).toBeNull();
  });

  it("the summary names no voice the reader can't use: Bella, chosen on CosyVoice, on Fish", async () => {
    // the owner's Select changes the reader here; a guest compares readers by ear (ReaderChoice)
    const api = studio({ ...GUEST, role: "owner", engines: [COSY, FISH], default_voice: "bella" });
    (api as unknown as { voices: (e: string) => Promise<Voice[]> }).voices = async (engine: string) => (engine === "fish-s2"
      ? [{ ...voice("bella", "Bella"), usable: false, reason: "These built-in voices are recordings of real readers." }]
      : [voice("bella", "Bella")]);
    render(<ApiProvider api={api}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    expect(await screen.findByRole("button", { name: copy.step.onward(copy.make.heading, "2 chapters · about 34 min long · free · read by Bella") })).toBeTruthy();
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "Fish S2 Pro — free, on the studio's computer", hidden: true }));
    await screen.findByText(copy.voice.noneOwnOnly("Fish S2 Pro")); // Fish's list is in: none of its voices can be used
    await pause(100);
    expect(screen.getByRole("button", { name: copy.step.onward(copy.make.heading, "2 chapters · about 34 min long · free") })).toBeTruthy();
    expect(screen.queryByText(/read by/)).toBeNull();
  });

  it("the summary names the voice as the list shows it", async () => {
    const api = studio({ ...GUEST, default_voice: "k" });
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => [voice("k", "English female · Kalynda (LibriVox)")];
    render(<ApiProvider api={api}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    expect(await screen.findByRole("button", { name: copy.step.onward(copy.make.heading, "2 chapters · about 34 min long · free · read by Kalynda") })).toBeTruthy();
  });

  it("the open book is remembered for this person and opened again on load", async () => {
    const book = vi.fn(async (_id: string) => BOOK);
    const api = { ...studio(GUEST), book } as unknown as Api;
    const first = render(<ApiProvider api={api}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await screen.findByText(copy.book.selected(2, 2));
    first.unmount();
    render(<ApiProvider api={api}><App /></ApiProvider>);
    expect(await screen.findByText(copy.book.selected(2, 2))).toBeTruthy(); // no click: it reopened
    expect(book).toHaveBeenCalledWith("b1");
  });

  it("a remembered book that is gone is forgotten", async () => {
    localStorage.setItem(`folivox.book.${GUEST.id}`, "gone");
    localStorage.setItem("folivox.book.someone-else", "b1"); // another person's is not this person's
    const book = vi.fn(async (_id: string) => { throw new ApiFailure("Not found", 404); });
    render(<ApiProvider api={{ ...studio(GUEST), book } as unknown as Api}><App /></ApiProvider>);
    await waitFor(() => expect(book).toHaveBeenCalledWith("gone"));
    await waitFor(() => expect(localStorage.getItem(`folivox.book.${GUEST.id}`)).toBeNull());
    expect(screen.getByRole("button", { name: "Moby" })).toBeTruthy(); // the choice is still on the page
    expect(book).toHaveBeenCalledTimes(1);
  });

  it("the allowance is read again when a job ends", async () => {
    let state: Entry = entry({ state: "running", job_id: "j1" });
    const me = vi.fn(async () => GUEST);
    let calls = 0; // the first list arrives late, as on a busy server (the flake the re-review saw)
    const jobs = async () => { if (calls++ === 0) await new Promise((r) => setTimeout(r, 300)); return [state]; };
    const api = { ...studio(GUEST), me, jobs } as unknown as Api;
    render(<ApiProvider api={api}><App /></ApiProvider>);
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    // the region shows before the first list of jobs: the job must be seen running before it ends, or no end is seen
    await within(list).findByRole("listitem", {}, { timeout: 3000 });
    const before = me.mock.calls.length;
    state = { ...state, state: "done" };
    await waitFor(() => expect(me.mock.calls.length).toBeGreaterThan(before), { timeout: 3000 });
  });

  it("an owner on a keyless paid reader with a cap below the estimate sees both blockers in the list", async () => {
    const said = "Add the key in the classic studio, under Advanced settings, API keys.";
    const cap = "The spending cap is below the estimate of $0.10.";
    const api = studio({ ...OWNER, default_engine: "openai" }, async () => ({
      problems: [problem("no_key", said, "open_classic_keys"), problem("cap_below_estimate", cap, "raise_cap")],
      estimate: { seconds: 60, usd: 0.1 },
    }));
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => { throw new ApiFailure(said, 412); };
    render(<ApiProvider api={api}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    const list = await screen.findByRole("list", { name: copy.make.problems });
    expect(await within(list).findByText(said)).toBeTruthy();
    expect(within(list).getByText(cap)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain(said); // and in the voice card
  });

  it("a guest with nothing left on a paid reader still gets Change and the pick_engine fix", async () => {
    const broke = { ...GUEST, engines: [COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 0 } };
    const onFix = vi.fn();
    const preflight = async () => ({ problems: [problem("language", "This reader can't read German.", "pick_engine", false)], estimate: FREE });
    make(fake({ preflight }), { me: broke, engine: "openai", voice: "alloy", voiceName: "Alloy", onFix, toCompare: 2 });
    fireEvent.click(await screen.findByRole("button", { name: copy.readers.tryAnother }));
    expect(onFix).toHaveBeenCalledWith("pick_engine");
  });

  it("the fixes reach the step that owns them", async () => {
    const preflight = vi.fn(async (p: PlanBody) => ({
      problems: [
        ...(p.chapters.length ? [] : [problem("no_chapters", "Pick at least one chapter.", "pick_all_chapters")]),
        problem("language", "This reader can't read German.", "pick_engine", false),
        problem("voice_unusable", "Pick another voice.", "pick_voice"),
      ],
      estimate: FREE,
    }));
    // the owner's Change the reader focuses the Select; a guest's opens Try another reader (ReaderChoice's tests)
    await openStudio(studio({ ...GUEST, role: "owner", engines: [COSY, FISH] }, preflight));
    const openMake = async () => fireEvent.click(await screen.findByRole("button", { name: /^Make it: / }));
    fireEvent.click(screen.getByRole("button", { name: /^Your book: / }));
    fireEvent.click(screen.getByRole("checkbox", { name: copy.book.allChapters }));
    await openMake();
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.pick_all_chapters }));
    expect(await screen.findByText(copy.book.selected(2, 2))).toBeTruthy();
    await openMake();
    fireEvent.click(screen.getByRole("button", { name: copy.make.fixes.pick_engine }));
    const reader = await screen.findByRole("combobox", { name: copy.voice.readerField });
    await waitFor(() => expect(document.activeElement).toBe(reader));
    await openMake();
    fireEvent.click(screen.getByRole("button", { name: copy.make.fixes.pick_voice }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("radio", { name: /Bella/ })));
  });

  /** The controls a guest can reach: a radio group and the sample buttons in it are one control, the voice group, and
   *  nothing inside a folded step (inert) counts. */
  function reachable(): string[] {
    // Your audiobooks is a library, not the guest's controls (owner decision D10): its rows are capped on their own
    const library = (el: Element) => el.closest('section[aria-labelledby="audiobooks"]') !== null;
    // Words to check's open panel is a list with its own caps, not the guest's controls (owner decision Q2, ruling F3): its
    // trigger still counts, and each row is capped at 3 and what follows the list at 3 by the tests below
    const wordsPanel = (el: Element) => {
      const panel = document.querySelector("ul[data-words]")?.parentElement;
      return !!panel && !panel.hasAttribute("hidden") && panel.contains(el);
    };
    const roles = ["button", "checkbox", "radio", "combobox", "textbox", "link", "listbox"];
    const named = (el: HTMLElement) => el.getAttribute("aria-label") || el.textContent || el.closest("label")?.textContent || "";
    const around = (say: (name: string) => string) => say("\u0000").split("\u0000") as [string, string];
    const sample = [around(copy.voice.sample), around(copy.voice.stopSample)];
    const inVoices = (role: string, name: string) =>
      role === "radio" || (role === "button" && sample.some(([lead, tail]) => name.startsWith(lead) && name.endsWith(tail)));
    const controls = roles.flatMap((role) => screen.queryAllByRole(role)
      .filter((el) => !el.closest("[inert]") && !library(el) && !wordsPanel(el))
      .map((el) => ({ role, name: named(el).trim() })));
    const voices = controls.some((c) => inVoices(c.role, c.name)) ? [{ role: "radiogroup", name: copy.voice.heading }] : [];
    return [...controls.filter((c) => !inVoices(c.role, c.name)), ...voices].map((c) => `${c.role} "${c.name}"`);
  }

  const wordItems = (n: number) => Array.from({ length: n }, (_, i) => ({ word: `Name${i}`, count: 5, say: "", from: null, heard: false }));
  const readers = (n: number, more = 0): Api["words"] => (async () => ({ words: wordItems(n), more, lang: "en", clip_usd: 0 })) as Api["words"];

  async function guestStudio(words: Api["words"] = readers(3), me: Me = GUEST) {
    const api = studio(me);
    // a voice in another language puts "More voices…" in the default view too
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => [...VOICES, { ...voice("hans", "Hans"), lang: "de" }];
    Object.assign(api, { words });
    await openStudio(api);
    expect(screen.getByRole("button", { name: copy.voice.more })).toBeTruthy();
    await enabled();
  }

  it("a guest with a book open, in the default view, has at most 10 controls", async () => {
    await guestStudio();
    // the theme, Book's summary, the voices with their samples, More voices…, Make your own voice, Make it's summary,
    // and Words to check folded: one control
    const names = reachable();
    expect(names, names.join("\n")).toContain(`button "${copy.words.headingCount(3)}"`);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    expect(names, names.join("\n")).toContain(`button "${copy.make.heading}: 2 chapters · about 34 min long · free · read by Bella. Next"`);
    expect(screen.queryByRole("button", { name: copy.book.renameItem })).toBeNull(); // in the Book menu
  });

  it.each([
    ["one reader", GUEST, 8],
    ["several readers", { ...GUEST, engines: [COSY, FISH] }, 9],
  ])("a guest with a book open, Words to check and Tone tags folded, has at most 10 controls (%s)", async (_label, me, most) => {
    await guestStudio(readers(3), me as Me);
    const names = reachable();
    expect(names, names.join("\n")).toContain(`button "${copy.words.headingCount(3)}"`);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(most as number);
  });

  it("a guest with a voice proposal waiting has at most 10 controls", async () => {
    const api = studio(GUEST);
    const sam: Voice = { ...voice("g1-sam", "Sam"), kind: "recorded", mine: true, check: { state: "done", lights: null, open: 2 } };
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => [...VOICES, sam, { ...voice("hans", "Hans"), lang: "de" }];
    Object.assign(api, { words: readers(3), voiceCheck: async () => ({ state: "done", progress: null, report: null }) });
    await openStudio(api);
    await enabled();
    expect(await screen.findByRole("button", { name: copy.check.lookAt })).toBeTruthy();
    const names = reachable();
    expect(names, names.join("\n")).toContain(`button "${copy.check.lookAt}"`);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
  });

  const wordsOpen = async (rows: number, more: number, me: Me = GUEST) => {
    await guestStudio(readers(rows, more), me);
    fireEvent.click(await screen.findByRole("button", { name: copy.words.headingCount(rows + more) }));
    await screen.findByRole("button", { name: copy.words.inBook.open("Name0") });
  };

  it("every Words to check row has at most 3 controls, a flagged one too", async () => {
    const flagged = { word: "Telemachus", count: 14, say: "", from: null, heard: false,
      listen: [{ job: "j1", key: "k1", chapter: 1, fragment: 4, score: -1.6, entry: "e1", title: "Alice" }] };
    const words = (async () => ({ words: [flagged, ...wordItems(3)], more: 0, lang: "en", clip_usd: 0 })) as Api["words"];
    await guestStudio(words);
    fireEvent.click(await screen.findByRole("button", { name: copy.words.headingCount(4) }));
    await screen.findByRole("button", { name: copy.words.inBook.open("Name0") });
    const items = [...document.querySelectorAll("ul[data-words] > li")];
    const count = (li: Element) => li.querySelectorAll("button, input, textarea").length;
    const mark = items.find((li) => (li as HTMLElement).dataset.word === "Telemachus")!;
    expect(within(mark as HTMLElement).getByRole("button", { name: copy.words.inBook.open("Telemachus") })).toBeTruthy();
    expect(mark.textContent).toContain(copy.listen.pillLine("Alice", 1));
    expect(count(mark), mark.outerHTML).toBeLessThanOrEqual(3);
    for (const li of items.filter((li) => li !== mark)) expect(count(li), li.outerHTML).toBeLessThanOrEqual(3);
  });

  /** The controls that aren't in a row: what follows the list inside the panel. */
  const afterList = () => {
    const panel = document.querySelector("ul[data-words]")!.parentElement!;
    return [...panel.querySelectorAll("button, input, textarea")]
      .filter((el) => !el.closest("ul[data-words]") && !el.closest("[data-words-portable]"));
  };

  it.each([
    ["one reader", GUEST],
    ["several readers", { ...GUEST, engines: [COSY, FISH] }],
  ])("a guest with Words to check open, %s: the rows don't count, each has at most 3 controls, and the studio stays within 10", async (_label, me) => {
    const [rows, more] = [12, 4];
    await wordsOpen(rows, more, me);
    const names = reachable();
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    expect(names, names.join("\n")).toContain(`button "${copy.words.headingCount(rows + more)}"`);
    const items = document.querySelectorAll("ul[data-words] > li");
    expect(items).toHaveLength(rows);
    for (const li of items) expect(li.querySelectorAll("button, input, textarea").length, li.outerHTML).toBeLessThanOrEqual(3);
    // after the list: Show all (when there is more), Add a word and Add; Download and Load are a group of their own
    expect(afterList().length).toBeLessThanOrEqual(3);
    const portable = document.querySelector("[data-words-portable]")!;
    expect(portable.querySelectorAll("button, a[href]").length).toBeLessThanOrEqual(3);
    expect(within(portable as HTMLElement).getByRole("link", { name: copy.words.download })).toBeTruthy();
    expect(names, names.join("\n")).not.toContain(`link "${copy.words.download}"`);
    expect(names, names.join("\n")).not.toContain(`button "${copy.words.load}"`);
    expect(screen.getByRole("textbox", { name: copy.words.add })).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.words.addButton })).toBeTruthy();
    expect(!!screen.queryByRole("button", { name: copy.words.showAll(rows + more) })).toBe(more > 0);
    expect(screen.queryByRole("button", { name: copy.words.asText })).toBeNull(); // the owner's, not a guest's
  });

  describe("a voice before a book", () => {
    const own = (lang: string): Voice => ({ ...voice("g1-me", "My voice"), lang, kind: "recorded", mine: true });

    /** A studio whose voice list gains the person's own voice once it is created. */
    function voiceStudio(lang: string, me: Me = GUEST) {
      let made: Voice | null = null;
      const createVoice = vi.fn(async () => { made = own(lang); return { ...made, warnings: [] }; });
      const api = studio(me);
      Object.assign(api, { createVoice, voices: async () => (made ? [...VOICES, made] : VOICES) });
      return api;
    }

    const voiceCard = async () => (await screen.findByRole("heading", { name: copy.voice.heading })).closest("section")!;

    async function addOwnVoice(card: HTMLElement) {
      fireEvent.click(within(card).getByRole("button", { name: copy.voice.make }));
      const dialog = await screen.findByRole("dialog", { hidden: true });
      fireEvent.click(within(dialog).getByRole("tab", { name: copy.voice.upload, hidden: true }));
      fireEvent.change(dialog.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [new File(["x"], "me.wav")] } });
      await within(dialog).findByText(copy.voice.chosenFile("me.wav"));
      fireEvent.change(within(dialog).getByLabelText(copy.voice.name, { selector: "input" }), { target: { value: "My voice" } });
      fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
      const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
      await waitFor(() => expect(add.disabled).toBe(false));
      fireEvent.click(add);
    }

    it("Make your own voice is reachable while Voice waits, and opens with Upload to hand", async () => {
      render(<ApiProvider api={studio(GUEST)}><App /></ApiProvider>);
      const card = await voiceCard();
      const make = await within(card).findByRole("button", { name: copy.voice.make });
      expect(make.closest("[inert]")).toBeNull();
      fireEvent.click(make);
      const dialog = await screen.findByRole("dialog", { hidden: true });
      expect(within(dialog).getByRole("tab", { name: copy.voice.upload, hidden: true })).toBeTruthy();
    });

    it("adding one returns the focus to the button, keeps Voice waiting and opens nothing but Book", async () => {
      render(<ApiProvider api={voiceStudio("en")}><App /></ApiProvider>);
      const card = await voiceCard();
      await addOwnVoice(await voiceCard());
      const make = within(card).getByRole("button", { name: copy.voice.make });
      await waitFor(() => expect(document.activeElement).toBe(make));
      expect(card.getAttribute("data-state")).toBe("waiting");
      expect(within(card).getByText(copy.voice.noBook)).toBeTruthy();
      const open = Array.from(document.querySelectorAll("section[data-state=open]")).map((s) => s.querySelector("h2")?.textContent);
      expect(open).toEqual([copy.book.heading]);
    });

    it("opening an English book after an English own voice picks that voice", async () => {
      render(<ApiProvider api={voiceStudio("en")}><App /></ApiProvider>);
      await addOwnVoice(await voiceCard());
      await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: copy.voice.make })));
      fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
      await waitFor(() => expect(screen.getByRole("radio", { name: /My voice/ }).getAttribute("aria-checked")).toBe("true"));
      expect(screen.getByRole("radio", { name: /Bella/ }).getAttribute("aria-checked")).toBe("false");
    });

    it("an own voice in another language doesn't win the pick", async () => {
      render(<ApiProvider api={voiceStudio("de")}><App /></ApiProvider>);
      await addOwnVoice(await voiceCard());
      await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: copy.voice.make })));
      fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
      await waitFor(() => expect(screen.getByRole("radio", { name: /Bella/ }).getAttribute("aria-checked")).toBe("true"));
    });

    it("the button isn't shown while the current reader is an online one", async () => {
      render(<ApiProvider api={studio({ ...OWNER, default_engine: "openai" })}><App /></ApiProvider>);
      const card = await voiceCard();
      expect(await within(card).findByText(copy.voice.noBook)).toBeTruthy();
      await pause(50);
      expect(within(card).queryByRole("button", { name: copy.voice.make })).toBeNull();
    });

    it("the dialog's Language starts as the last book's language, else English", async () => {
      localStorage.setItem("folivox.lang.g1", "de");
      const german = render(<ApiProvider api={studio(GUEST)}><App /></ApiProvider>);
      fireEvent.click(await within(await voiceCard()).findByRole("button", { name: copy.voice.make }));
      let dialog = await screen.findByRole("dialog", { hidden: true });
      fireEvent.click(within(dialog).getByRole("tab", { name: copy.voice.upload, hidden: true }));
      expect(within(dialog).getByRole("combobox", { name: copy.voice.language, hidden: true }).textContent).toBe("German");
      german.unmount();
      localStorage.clear();
      render(<ApiProvider api={studio(GUEST)}><App /></ApiProvider>);
      fireEvent.click(await within(await voiceCard()).findByRole("button", { name: copy.voice.make }));
      dialog = await screen.findByRole("dialog", { hidden: true });
      fireEvent.click(within(dialog).getByRole("tab", { name: copy.voice.upload, hidden: true }));
      expect(within(dialog).getByRole("combobox", { name: copy.voice.language, hidden: true }).textContent).toBe("English");
    });

    it("a guest with no book has at most 10 controls", async () => {
      render(<ApiProvider api={studio(GUEST)}><App /></ApiProvider>);
      await within(await voiceCard()).findByRole("button", { name: copy.voice.make });
      await screen.findByRole("heading", { name: copy.book.heading });
      const names = reachable();
      expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    });
  });

  it("a returning guest's audiobooks don't count, and each row has at most 2 controls plus More", async () => {
    const api = studio(GUEST);
    (api as unknown as { jobs: () => Promise<Entry[]> }).jobs = async () => [
      entry({ id: "a", label: "Alpha", state: "done", job_id: "j", listen: 2 }),
      entry({ id: "b", label: "Bravo", state: "done", job_id: "j", missing: true }),
      entry({ id: "c", label: "Charlie", state: "error", error: "Something went wrong making this audio." }),
      entry({ id: "d", label: "Delta", state: "cancelled", error: "Stopped." }),
      entry({ id: "e", label: "Echo" }),
      entry({ id: "f", label: "Foxtrot", state: "running", job_id: "j2" }),
    ];
    await openStudio(api);
    const list = await screen.findByRole("region", { name: copy.make.audiobooks });
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(6));
    expect(within(list).getByRole("button", { name: copy.listen.rowButton(2) })).toBeTruthy(); // Wave 2: places to listen to
    expect(within(list).getByText(copy.listen.rowLine(2))).toBeTruthy();
    expect(reachable().length, reachable().join("\n")).toBeLessThanOrEqual(10);
    for (const row of within(list).getAllByRole("listitem")) {
      const named = [...within(row).queryAllByRole("button"), ...within(row).queryAllByRole("link")]
        .map((el) => el.getAttribute("aria-label") ?? el.textContent ?? "");
      expect(named.filter((n) => !n.startsWith("More for ")).length, named.join("\n")).toBeLessThanOrEqual(2);
      expect(named.filter((n) => n.startsWith("More for ")).length, named.join("\n")).toBeLessThanOrEqual(1);
    }
  });

  it("a guest with Make it open has at most 10 controls", async () => {
    await guestStudio();
    fireEvent.click(screen.getByRole("button", { name: /^Make it: / }));
    await screen.findByRole("heading", { name: copy.make.heading });
    // the theme, Book's and Voice's summaries, More options, Preview, Make
    const names = reachable();
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    expect(names, names.join("\n")).toContain(`button "${copy.make.render}"`);
    expect(names.some((n) => n.startsWith("radiogroup")), names.join("\n")).toBe(false); // folded with Voice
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


describe("MakeStep names a guest's reader by what it is good at (review 2026-12-03)", () => {
  it("the licence sheet and the preview line never name the model", async () => {
    const terms = problem("terms_needed", "Before your first book with this reader, read its terms and accept them.", "read_terms");
    const view = make(fake({
      preflight: async () => ({ problems: [terms], estimate: FREE }),
      terms: async () => ({ id: "fish-research", name: "Fish Audio Research License", version: "2026-03-07", sha256: "aa7d92",
        text: "LICENCE TEXT", notice: null, attribution: "Built with Fish Audio", page: "", accepted: false, accepted_at: null }),
    }), { me: { ...GUEST, engines: [COSY, S2] }, engine: "fish-s2", voice: "mine" });
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.read_terms }));
    // a trait is a label, not a name for a sentence (review I2): "this reader"
    expect(await screen.findByText("Before your first book with this reader")).toBeTruthy();
    const dialog = screen.getAllByRole("dialog", { hidden: true }).at(-1)!;
    // the licence's own name and text may say Fish Audio; the sheet's words about the reader don't name the model
    const words = (dialog.cloneNode(true) as HTMLElement);
    words.querySelector("details")?.remove();
    expect(words.textContent).not.toMatch(/S2 Pro|Fish S2|CosyVoice|VoxCPM|Drama 3|Most natural/);
    expect(words.textContent).toContain("This reader is made by Fish Audio.");
    view.unmount();
  });
});
