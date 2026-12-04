import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiFailure, Blocked } from "../api/client";
import type { Api } from "../api/client";
import type { EngineCaps, Me, PlanBody, Problem } from "../api/types";
import { copy } from "../copy";
import { COSY, FISH, ONLINE, GUEST, OWNER, FREE, entry, problem, fake, pause, make, moreButton, button, enabled, S2 } from "./makeStep.testkit";

// Make it: its problems and their fixes, the cost tick and More options. Its rows, the making and the whole Studio are
// in Audiobooks.test, MakeStep.making.test and Studio.test; a reader's licence in MakeStep.terms.test (review: split by
// concern).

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
      problem("no_key", "The am5 play writes the keys.", "check_again"),
      problem("engine_not_installed", "The am5 play installs it.", "check_again"),
      problem("future", "Something new.", "do_something_new"),
    ];
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems, estimate: { seconds: 2040, usd: 0.4 } }));
    const onFix = vi.fn();
    make(fake({ preflight }), { me: OWNER, engine: "openai", voice: "alloy", voiceName: "Alloy", onFix });
    await screen.findByText("No chapters.");
    for (const code of ["pick_all_chapters", "pick_engine", "pick_voice"] as const) {
      fireEvent.click(button(copy.make.fixes[code]));
      expect(onFix).toHaveBeenLastCalledWith(code, problems.find((p) => p.fix === code));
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
    // the am5 play sets up keys and engines: the fix is to check again once it has run, never a link to /classic
    for (const said of ["The am5 play writes the keys.", "The am5 play installs it."]) {
      const line = screen.getByText(said).closest("li")!;
      expect(within(line).queryByRole("link")).toBeNull();
      const asked = preflight.mock.calls.length;
      fireEvent.click(within(line).getByRole("button", { name: copy.make.fixes.check_again }));
      await waitFor(() => expect(preflight.mock.calls.length).toBeGreaterThan(asked));
    }
    // a fix this page doesn't know is a plain note
    const unknown = screen.getByText("Something new.").closest("li")!;
    expect(within(unknown).queryByRole("button")).toBeNull();
    expect(onFix).toHaveBeenCalledTimes(3);
  });

  it("This looks like German, not English: Use German hands the problem, with its language, to the page", async () => {
    const german = { ...problem("set_language", "This looks like German, not English.", "set_language", false), lang: "de" };
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [german], estimate: FREE }));
    const onFix = vi.fn();
    make(fake({ preflight }), { onFix });
    const line = (await screen.findByText("This looks like German, not English.")).closest("li")!;
    const use = within(line).getByRole("button", { name: "Use German" });
    expect(copy.make.useLanguage("German")).toBe("Use German");
    fireEvent.click(use);
    expect(onFix).toHaveBeenLastCalledWith("set_language", german);
  });

  it("a note about the chosen chapters shows on Make it, beside its length (review N1)", async () => {
    const said = "Your chosen chapter is now part of Part One, so this makes 1 chapter (about 2 min more).";
    make(fake(), { chapterNote: said });
    expect(await screen.findByText(said)).toBeTruthy();
  });

  it("This doesn't look like English: Choose the language hands the problem to the page (review N2)", async () => {
    const doubt = problem("language_doubt", "This doesn't look like English.", "pick_language", false);
    const onFix = vi.fn();
    make(fake({ preflight: vi.fn(async (_p: PlanBody) => ({ problems: [doubt], estimate: FREE })) }), { onFix });
    const line = (await screen.findByText("This doesn't look like English.")).closest("li")!;
    fireEvent.click(within(line).getByRole("button", { name: copy.make.fixes.pick_language }));
    expect(copy.make.fixes.pick_language).toBe("Choose the language");
    expect(onFix).toHaveBeenLastCalledWith("pick_language", doubt);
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

  it("without a book there is nothing to check yet", async () => {
    const preflight = vi.fn(async () => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { bookId: null, chapters: [] });
    expect(screen.getByText(copy.make.noBook)).toBeTruthy();
    expect(button(copy.make.render).disabled).toBe(true);
    await new Promise((r) => setTimeout(r, 300));
    expect(preflight).not.toHaveBeenCalled();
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


// ---- owner render controls (2026-12-04): tries, strictness, longest fragment and model under More options ----------
const COSY_O: EngineCaps = { ...COSY, fragment_chars: 300, max_chars: 600, model_max_chars: {}, models: [] };
const MODELS = [
  { id: "drama-3", label: "Drama 3", note: "newest", per_hour: 2.7 },
  { id: "s2.1-pro", label: "S2.1 Pro", note: "stable", per_hour: 0.81 },
  { id: "s2.1-pro-free", label: "S2.1 Pro (free tier)", note: "", per_hour: 0 },
  { id: "unlisted", label: "Unlisted", note: "", per_hour: null },
];
const FISH_O: EngineCaps = { ...ONLINE, name: "fish", label: "Fish Audio online", fragment_chars: 300, max_chars: 3000,
  model_max_chars: {}, models: MODELS };
const OWN: Me = { ...OWNER, engines: [COSY_O, FISH_O] };
const OPENAI_O: EngineCaps = { ...ONLINE, fragment_chars: 2000, max_chars: 4096, model_max_chars: {},
  models: [{ id: "gpt-4o-mini-tts", label: "GPT-4o mini TTS", note: "newest", per_hour: 0.9 }, { id: "tts-1", label: "TTS-1", note: "", per_hour: 0.76 }] };
const OWN3: Me = { ...OWNER, engines: [COSY_O, FISH_O, OPENAI_O] };
const lastOptions = (preflight: ReturnType<typeof vi.fn>) => (preflight.mock.calls.at(-1)![0] as PlanBody).options;
async function choose(combobox: string, option: string) {
  fireEvent.click(await screen.findByRole("combobox", { name: combobox }));
  fireEvent.click(await screen.findByRole("option", { name: option, hidden: true }));
}

describe("MakeStep: the owner's render controls", () => {
  it("the owner's More options has tries, strictness and length on a local reader", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const putBookSettings = vi.fn(async () => ({}));
    make(fake({ preflight, putBookSettings } as unknown as Partial<Api>), { me: OWN });
    fireEvent.click(moreButton());
    expect(screen.getByText(copy.controls.checksHint)).toBeTruthy();
    await choose(copy.controls.tries, "5");
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { takes: 5 }));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ takes: 5 })));
    await choose(copy.controls.strictness, copy.controls.strictnessLevels.high);
    await waitFor(() => expect(putBookSettings).toHaveBeenLastCalledWith("b1", { qa_level: "high" }));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ takes: 5, qa_level: "high" })));
    await choose(copy.controls.tries, copy.controls.triesUsual);
    await waitFor(() => expect(putBookSettings).toHaveBeenLastCalledWith("b1", { takes: null }));
    // with the check off there is nothing to try again for
    fireEvent.click(screen.getByRole("checkbox", { name: copy.make.quality }));
    await waitFor(() => expect(screen.queryByRole("combobox", { name: copy.controls.tries })).toBeNull());
    expect(screen.queryByRole("combobox", { name: copy.controls.strictness })).toBeNull();
    expect(screen.getByRole("textbox", { name: copy.controls.length })).toBeTruthy();
  });

  it("the owner picks an online model, priced", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: { seconds: 60, usd: 0.2 } }));
    make(fake({ preflight }), { me: OWN, engine: "fish", voice: "alloy", voiceName: "Alloy" });
    fireEvent.click(moreButton());
    fireEvent.click(await screen.findByRole("combobox", { name: copy.controls.model }));
    const names = (await screen.findAllByRole("option", { hidden: true })).map((o) => o.textContent);
    expect(names).toEqual([copy.controls.modelNewest("Drama 3"), ...MODELS.map((m) => copy.controls.modelOption(m.label, m.note, m.per_hour))]);
    expect(copy.controls.modelOption("S2.1 Pro", "stable", 0.81)).toContain("about $0.81 an hour");
    expect(copy.controls.modelOption("Free", "", 0)).toContain("no cost");
    expect(copy.controls.modelOption("Unlisted", "", null)).toContain("price not listed");
    fireEvent.click(screen.getByRole("option", { name: copy.controls.modelOption("S2.1 Pro", "stable", 0.81), hidden: true }));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ tts_model: "s2.1-pro" })));
    expect(moreButton().textContent).toContain(copy.make.moreParts.model);
  });

  it("a length past the reader's limit is not sent", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { me: OWN });
    fireEvent.click(moreButton());
    const field = screen.getByRole("textbox", { name: copy.controls.length }) as HTMLInputElement;
    expect(field.placeholder).toBe("300");
    expect(screen.getByText(copy.controls.lengthHint(300))).toBeTruthy();
    fireEvent.change(field, { target: { value: "700" } });
    expect(await screen.findByText(copy.controls.lengthRange(600))).toBeTruthy();
    expect(field.getAttribute("aria-invalid")).toBe("true");
    await pause(350);
    expect(lastOptions(preflight)).not.toHaveProperty("max_chars");
    fireEvent.change(field, { target: { value: "450" } });
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ max_chars: 450 })));
  });

  it("changing the reader clears the length and model, and says so where each was", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const view = make(fake({ preflight }), { me: OWN3, engine: "fish", voice: "alloy", voiceName: "Alloy" });
    fireEvent.click(moreButton());
    fireEvent.change(screen.getByRole("textbox", { name: copy.controls.length }), { target: { value: "2000" } });
    await choose(copy.controls.model, copy.controls.modelOption("S2.1 Pro", "stable", 0.81));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ max_chars: 2000, tts_model: "s2.1-pro" })));
    view.again({ engine: "cosyvoice3", voice: "bella", voiceName: "Bella" });
    expect(await screen.findByText(copy.controls.cleared.length("CosyVoice 3"))).toBeTruthy();
    // a local reader has no models: nothing is said about one there (review M2)
    expect(screen.queryByText(copy.controls.cleared.model("Fish Audio online"))).toBeNull();
    expect(screen.queryByText(/has its own models|the model you chose/)).toBeNull();
    expect((screen.getByRole("textbox", { name: copy.controls.length }) as HTMLInputElement).value).toBe("");
    await waitFor(() => expect(lastOptions(preflight)).not.toHaveProperty("max_chars"));
    expect(lastOptions(preflight)).not.toHaveProperty("tts_model");
    // the next online reader says which reader's model was cleared, where its models are
    view.again({ engine: "openai", voice: "alloy", voiceName: "Alloy" });
    expect(await screen.findByText(copy.controls.cleared.model("Fish Audio online"))).toBeTruthy();
    // the notes go once the owner sets each again
    fireEvent.change(screen.getByRole("textbox", { name: copy.controls.length }), { target: { value: "250" } });
    await waitFor(() => expect(screen.queryByText(copy.controls.cleared.length("CosyVoice 3"))).toBeNull());
    await choose(copy.controls.model, copy.controls.modelOption("TTS-1", "", 0.76));
    await waitFor(() => expect(screen.queryByText(copy.controls.cleared.model("Fish Audio online"))).toBeNull());
  });

  it("another book on the same reader starts with no length or model, quietly (review L5)", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const view = make(fake({ preflight }), { me: OWN, engine: "fish", voice: "alloy", voiceName: "Alloy" });
    fireEvent.click(moreButton());
    fireEvent.change(screen.getByRole("textbox", { name: copy.controls.length }), { target: { value: "2000" } });
    await choose(copy.controls.model, copy.controls.modelOption("S2.1 Pro", "stable", 0.81));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ max_chars: 2000 })));
    view.again({ bookId: "b2" });
    await waitFor(() => expect((screen.getByRole("textbox", { name: copy.controls.length }) as HTMLInputElement).value).toBe(""));
    await waitFor(() => expect(lastOptions(preflight)).not.toHaveProperty("max_chars"));
    expect(lastOptions(preflight)).not.toHaveProperty("tts_model");
    expect(screen.queryByRole("status", { name: /Cleared/ })).toBeNull();
    expect(screen.queryByText(/^Cleared:/)).toBeNull();
  });

  it("the longest fragment's limit is the one /me gives the reader (review L3)", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { me: { ...OWN, engines: [{ ...COSY_O, fragment_chars: 250, max_chars: 450 }] } });
    fireEvent.click(moreButton());
    const field = screen.getByRole("textbox", { name: copy.controls.length }) as HTMLInputElement;
    expect(field.placeholder).toBe("250");
    fireEvent.change(field, { target: { value: "500" } });
    expect(await screen.findByText(copy.controls.lengthRange(450))).toBeTruthy();
  });

  it("on another person's book the owner reads its checks and reading aids, and can't change them (review M1)", async () => {
    const putBookSettings = vi.fn(async () => ({}));
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight, putBookSettings } as unknown as Partial<Api>), {
      me: OWN, lang: "ru", ownBook: false, bookChecks: { takes: 5, qa_level: "high" }, bookStress: "all" });
    fireEvent.click(moreButton());
    expect(screen.getByText(copy.controls.savedByOther)).toBeTruthy();
    for (const name of [copy.controls.tries, copy.controls.strictness, copy.make.stress]) {
      const box = screen.getByRole("combobox", { name });
      expect(box.hasAttribute("data-disabled") || (box as HTMLButtonElement).disabled, name).toBe(true);
      fireEvent.click(box);
    }
    expect(screen.queryByRole("option", { hidden: true })).toBeNull();
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ takes: 5, qa_level: "high", stress: "all" })));
    expect(putBookSettings).not.toHaveBeenCalled();
  });

  it("a guest's More options has none of the owner's controls", async () => {
    make(fake(), { me: { ...GUEST, engines: [COSY_O] } });
    fireEvent.click(moreButton());
    await screen.findByRole("checkbox", { name: copy.make.mp3 });
    expect(screen.queryByRole("combobox", { name: copy.controls.tries })).toBeNull();
    expect(screen.queryByRole("combobox", { name: copy.controls.strictness })).toBeNull();
    expect(screen.queryByRole("textbox", { name: copy.controls.length })).toBeNull();
    expect(screen.queryByRole("combobox", { name: copy.controls.model })).toBeNull();
    expect(moreButton().textContent).toBe("More options: speed");
  });

  it("the owner sees the book's saved checks under the folded button, and they go with the plan", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { me: OWN, bookChecks: { takes: 5, qa_level: "high" } });
    expect(await screen.findByText(copy.controls.bookChecks(5, "high"))).toBeTruthy();
    expect(copy.controls.bookChecks(5, "high")).toBe("This book: up to 5 tries, strict check");
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ takes: 5, qa_level: "high" })));
  });
});


// ---- Russian reading aids: with the book, for anyone, on a Russian book read by a local reader (the settings rule) ----
describe("MakeStep: Russian reading aids", () => {
  it("a guest sets Russian reading aids on a Russian book", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const putBookSettings = vi.fn(async () => ({}));
    make(fake({ preflight, putBookSettings } as unknown as Partial<Api>), { lang: "ru" });
    fireEvent.click(moreButton());
    await choose(copy.make.stress, copy.make.stressModes.all);
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { stress: "all" }));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ stress: "all" })));
    await choose(copy.make.stress, copy.make.stressModes.yo);
    await waitFor(() => expect(putBookSettings).toHaveBeenLastCalledWith("b1", { stress: null }));
  });

  it("the saved aids are shown and go with the plan", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { lang: "ru", bookStress: "none" });
    fireEvent.click(moreButton());
    expect((await screen.findByRole("combobox", { name: copy.make.stress })).textContent).toContain(copy.make.stressModes.none);
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ stress: "none" })));
  });

  it("no reading aids on an English book or an online reader", async () => {
    const view = make(fake(), { lang: "en" });
    fireEvent.click(moreButton());
    await screen.findByRole("checkbox", { name: copy.make.mp3 });
    expect(screen.queryByRole("combobox", { name: copy.make.stress })).toBeNull();
    view.unmount();
    make(fake({ preflight: async () => ({ problems: [], estimate: { seconds: 60, usd: 0.2 } }) }),
      { me: OWNER, engine: "openai", voice: "alloy", voiceName: "Alloy", lang: "ru" });
    fireEvent.click(moreButton());
    await screen.findByRole("checkbox", { name: copy.make.mp3 });
    expect(screen.queryByRole("combobox", { name: copy.make.stress })).toBeNull();
  });
});


// ---- speed saved with the book (settings rule, approved 2026-12-04) ------------------------------------------------
describe("MakeStep: speed saved with the book", () => {
  it("the book's saved speed is chosen, goes with the plan, and a change is saved with the book", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    const putBookSettings = vi.fn(async () => ({}));
    make(fake({ preflight, putBookSettings } as unknown as Partial<Api>), { bookSpeed: 1.1 });
    fireEvent.click(moreButton());
    expect((await screen.findByRole("combobox", { name: copy.make.speed })).textContent).toContain(copy.make.speeds["1.1"]);
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ speed: 1.1 })));
    expect(putBookSettings).not.toHaveBeenCalled();
    await choose(copy.make.speed, copy.make.speeds["0.8"]!);
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { speed: 0.8 }));
    await waitFor(() => expect(lastOptions(preflight)).toEqual(expect.objectContaining({ speed: 0.8 })));
  });

  it("a book with no saved speed reads at Normal", async () => {
    const preflight = vi.fn(async (_p: PlanBody) => ({ problems: [], estimate: FREE }));
    make(fake({ preflight }), { bookSpeed: null });
    fireEvent.click(moreButton());
    expect((await screen.findByRole("combobox", { name: copy.make.speed })).textContent).toContain(copy.make.speeds["1"]);
    await waitFor(() => expect(preflight).toHaveBeenCalled());
    expect(lastOptions(preflight)).not.toHaveProperty("speed");
  });

  it("another person's book: its speed is used, a change is not saved to it", async () => {
    const putBookSettings = vi.fn(async () => ({}));
    make(fake({ putBookSettings } as unknown as Partial<Api>), { me: OWNER, bookSpeed: 0.9, ownBook: false });
    fireEvent.click(moreButton());
    expect((await screen.findByRole("combobox", { name: copy.make.speed })).textContent).toContain(copy.make.speeds["0.9"]);
    await choose(copy.make.speed, copy.make.speeds["1.2"]!);
    await pause(50);
    expect(putBookSettings).not.toHaveBeenCalled();
  });
});
