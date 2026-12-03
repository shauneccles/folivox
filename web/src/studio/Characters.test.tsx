import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, Blocked, type Api } from "../api/client";
import type { Cast, CastCharacter, CastEstimate, CastRunState, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { Characters, castVoices, charactersFor, castStatus } from "./Characters";
import { COSY, FISH, GUEST, OWNER, fake, pause, voice } from "./makeStep.testkit";

// The Characters panel (Characters phase 3, Tasks 13-16): the button and its status line on the Voice step, the run
// that finds who speaks, the cast and its voices, and reading the book by its cast.

const character = (id: number, name: string, over: Partial<CastCharacter> = {}): CastCharacter => ({
  id, name, aliases: [], gender: "f", age: "adult", unsure: [], shared: false, voice: "", voice_name: "", lines: 5,
  minor: false, warning: null, ...over,
});
const CAST: Cast = {
  everyone_else: { voice: "", voice_name: "", narrator: true, warning: null },
  characters: [character(1, "Anna", { voice: "clara", voice_name: "Clara", lines: 12 }), character(2, "Bob", { gender: "m", lines: 4, unsure: ["gender"] }),
    character(3, "Cleo", { lines: 1, minor: true }), character(14, "Other men", { gender: "m", lines: 2, minor: true, shared: true })],
  unassigned: 0, voices_needed: 0, doubts: 3, stale: 0, run: { state: "idle" }, first_run: false,
};
const EMPTY: Cast = { ...CAST, characters: [], doubts: 0, first_run: true };
const EST: CastEstimate = {
  usd: { preview: 0.12, best: 3.4, best_batch: 1.7 }, usd_max: { preview: 0.2, best: 4.5, best_batch: 2.25 }, batch: true,
  secs: { preview: 240, best: 3600, best_batch: 7200 }, cap_prefill: 3, left: 5, spent: 0, stale: 0, label: null,
};
const VOICES: Voice[] = [
  voice("bella", "Bella"), { ...voice("mine", "My voice"), kind: "recorded", mine: true }, { ...voice("studio", "Studio voice"), kind: "recorded", shared: true },
  voice("clara", "Clara"),
];

function castApi(over: Partial<Record<keyof Api, unknown>> = {}) {
  return fake({
    cast: vi.fn(async () => CAST),
    castEstimate: vi.fn(async () => EST),
    castState: vi.fn(async (): Promise<CastRunState> => ({ state: "idle" })),
    startCast: vi.fn(async () => {}),
    stopCast: vi.fn(async () => {}),
    patchCharacter: vi.fn(async (_b: string, sp: number, changes: Record<string, unknown>) => ({ ...CAST.characters.find((c) => c.id === sp)!, ...changes })),
    patchEveryoneElse: vi.fn(async (_b: string, v: string) => ({ voice: v, voice_name: v, narrator: !v, warning: null })),
    putBookSettings: vi.fn(async () => ({})),
    voices: vi.fn(async () => VOICES),
    keptVoices: vi.fn(async () => []),
    clip: vi.fn(async () => ({ clip_id: "c1", state: "making" })),
    clipState: vi.fn(async () => ({ clip_id: "c1", state: "making" })),
    cancelClip: vi.fn(async () => ({ clip_id: "c1", state: "cancelled" })),
    ...over,
  } as Partial<Api>) as Api & Record<string, ReturnType<typeof vi.fn>>;
}

type Props = Parameters<typeof Characters>[0];
function show(api: Api, over: Partial<Props> = {}) {
  const props: Props = { me: GUEST, bookId: "b1", ownBook: true, engine: "cosyvoice3", voice: "bella", chapters: [1, 2], bookVoices: "one",
    onBookVoices: () => {}, onCastVoices: () => {}, pollMs: 20, ...over };
  return render(<ApiProvider api={api}><Characters {...props} /></ApiProvider>);
}
async function openPanel() {
  fireEvent.click(await screen.findByRole("button", { name: copy.cast.button }));
  return screen.findByRole("dialog", { hidden: true });
}

describe("who sees Characters (Ruling 12)", () => {
  it("the owner always, a guest with an allowance, never a guest with none", () => {
    expect(charactersFor(OWNER)).toBe(true);
    expect(charactersFor(GUEST)).toBe(true);
    expect(charactersFor({ ...GUEST, allowance: { usd: 0, period: "month", left: 0 } })).toBe(false);
    expect(charactersFor({ ...GUEST, allowance: { usd: 5, period: "month", left: 0 } })).toBe(true); // nothing left: still shown
  });
});

describe("the status line under Characters… (Task 13)", () => {
  it("says what to do before any run, what the cast is, and how a run goes", () => {
    expect(castStatus(EMPTY, null)).toBe(copy.cast.findThem);
    expect(castStatus(CAST, null)).toBe("4 characters · 3 without a voice · 3 places to check");
    expect(castStatus({ ...CAST, doubts: 0, characters: [CAST.characters[0]!] }, null)).toBe("1 character");
    const run: CastRunState = { state: "running", stage: "analyse", done: 2, total: 5, cap: 4, spent_now: 1.12, spent_total: 0 };
    expect(castStatus(CAST, run)).toBe("Reading the book… 40% · $1.12 of $4.00");
  });

  it("is shown under the button, and the button opens the panel", async () => {
    show(castApi());
    expect(await screen.findByText("4 characters · 3 without a voice · 3 places to check")).toBeTruthy();
    const dialog = await openPanel();
    expect(within(dialog).getByRole("heading", { hidden: true, name: copy.cast.heading })).toBeTruthy();
  });
});

describe("the run card (Task 14)", () => {
  it("prefills the cap, which can't be emptied, with Batch on by default", async () => {
    show(castApi({ cast: vi.fn(async () => EMPTY) }));
    const dialog = await openPanel();
    const cap = await within(dialog).findByRole("spinbutton", { hidden: true, name: copy.cast.cap }) as HTMLInputElement;
    await waitFor(() => expect(cap.value).toBe("3"));
    expect(within(dialog).getByRole("checkbox", { hidden: true, name: copy.cast.batch }).getAttribute("aria-checked")).toBe("true");
    fireEvent.change(cap, { target: { value: "" } });
    expect(within(dialog).getByText(copy.cast.capNeeded)).toBeTruthy();
    expect((within(dialog).getByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.markChosen}`) }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.blur(cap);
    expect(cap.value).toBe("3"); // put back: a run always has a cap
  });

  it("clamps a guest's cap to what they have left, and starts with the cap and Batch", async () => {
    const api = castApi({ cast: vi.fn(async () => EMPTY) });
    show(api, { me: { ...GUEST, allowance: { usd: 5, period: "month", left: 4 } } });
    const dialog = await openPanel();
    const cap = await within(dialog).findByRole("spinbutton", { hidden: true, name: copy.cast.cap }) as HTMLInputElement;
    await waitFor(() => expect(cap.value).toBe("3"));
    fireEvent.change(cap, { target: { value: "9" } });
    expect(cap.value).toBe("4");
    fireEvent.click(within(dialog).getByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.markChosen}`) }));
    await waitFor(() => expect(api.startCast).toHaveBeenCalledWith("b1", { mode: "best", chapters: [1, 2], batch: true, max_cost: 4 }));
  });

  it("says the estimate in one price format, Batch's own time and price, and no model name for a guest", async () => {
    show(castApi({ cast: vi.fn(async () => EMPTY) }));
    const dialog = await openPanel();
    expect(await within(dialog).findByText(copy.cast.estimate(7200, 1.7, 2.25))).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("checkbox", { hidden: true, name: copy.cast.batch }));
    expect(await within(dialog).findByText(copy.cast.estimate(3600, 3.4, 4.5))).toBeTruthy();
    expect(within(dialog).getByText(copy.cast.privacyGuest)).toBeTruthy();
    expect(dialog.textContent).not.toMatch(/Claude|Opus|Sonnet/);
  });

  it("names the model to the owner, in the privacy line before a book's first run only", async () => {
    const api = castApi({ cast: vi.fn(async () => EMPTY), castEstimate: vi.fn(async () => ({ ...EST, label: "Claude Opus 5.5", left: null })) });
    const view = show(api, { me: OWNER });
    let dialog = await openPanel();
    expect(await within(dialog).findByText(copy.cast.privacyOwner("Claude"))).toBeTruthy();
    view.unmount();
    show(castApi(), { me: OWNER });
    dialog = await openPanel();
    // a cast is found: the run's controls wait behind Find who speaks again…
    fireEvent.click(await within(dialog).findByRole("button", { hidden: true, name: copy.cast.again }));
    await within(dialog).findByRole("spinbutton", { hidden: true, name: copy.cast.cap });
    expect(within(dialog).queryByText(copy.cast.privacyOwner("Claude"))).toBeNull();
  });

  it("follows the run, Stop stops it, and at the cap Raise the cap and go on sends the new cap", async () => {
    let state: CastRunState = { state: "idle" };
    const api = castApi({ castState: vi.fn(async () => state), startCast: vi.fn(async () => {
      state = { state: "running", task: "best", stage: "annotate", done: 1, total: 4, cap: 3, spent_now: 0.5, spent_total: 0 };
    }) });
    show(api);
    const dialog = await openPanel();
    expect(within(dialog).queryByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.markChosen}`) })).toBeNull();
    fireEvent.click(await within(dialog).findByRole("button", { hidden: true, name: copy.cast.again }));
    fireEvent.click(await within(dialog).findByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.markChosen}`) }));
    expect(await within(dialog).findByText("Marking who speaks… 25% · $0.50 of $3.00")).toBeTruthy();
    expect(within(dialog).getByText(copy.cast.keepsGoing)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { hidden: true, name: copy.cast.stop }));
    await waitFor(() => expect(api.stopCast).toHaveBeenCalledWith("b1"));
    state = { state: "cancelled", reason: "cost_cap", cap: 3, spent_total: 3, spent_now: 3, cap_reached: true, spend_line: "Spent $3.00 of a $3.00 cap" };
    expect(await within(dialog).findByText(copy.cast.capReached)).toBeTruthy();
    const cap = within(dialog).getByRole("spinbutton", { hidden: true, name: copy.cast.cap }) as HTMLInputElement;
    fireEvent.change(cap, { target: { value: "5" } });
    fireEvent.click(within(dialog).getByRole("button", { hidden: true, name: copy.cast.raise }));
    await waitFor(() => expect(api.startCast).toHaveBeenLastCalledWith("b1", expect.objectContaining({ max_cost: 5 })));
  });

  it("says plainly when the last batch took the spend past the cap", async () => {
    const line = "Spent $9.40 of a $9.00 cap: the last batch finished after the cap was reached";
    show(castApi({ cast: vi.fn(async () => ({ ...CAST, run: { state: "cancelled", reason: "cost_cap" } })),
      castState: vi.fn(async () => ({ state: "cancelled", reason: "cost_cap", cap: 9, spent_total: 9.4, spend_line: line, cap_reached: true })) }));
    const dialog = await openPanel();
    expect(await within(dialog).findByText(line)).toBeTruthy();
  });

  it("a guest with nothing left sees why the run can't start", async () => {
    show(castApi({ cast: vi.fn(async () => EMPTY) }), { me: { ...GUEST, allowance: { usd: 5, period: "month", left: 0 } } });
    const dialog = await openPanel();
    expect(await within(dialog).findByText(copy.cast.nothingLeft)).toBeTruthy();
    expect((within(dialog).getByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.markChosen}`) }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a refused start says the server's words", async () => {
    const api = castApi({ cast: vi.fn(async () => EMPTY),
      startCast: vi.fn(async () => { throw new Blocked([{ code: "over_cap", message: "A cap of $3.00 is more than the $1.00 left of your allowance.", blocking: true, fix: null }]); }) });
    show(api);
    const dialog = await openPanel();
    fireEvent.click(await within(dialog).findByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.sample}`) }));
    expect(await within(dialog).findByText("A cap of $3.00 is more than the $1.00 left of your allowance.")).toBeTruthy();
    expect(api.startCast).toHaveBeenCalledWith("b1", expect.objectContaining({ mode: "preview", batch: false }));
  });

  it("the owner on a guest's book reads the cast and starts nothing", async () => {
    show(castApi(), { me: OWNER, ownBook: false });
    const dialog = await openPanel();
    expect(await within(dialog).findByText(copy.cast.notYours)).toBeTruthy();
    expect(within(dialog).queryByRole("button", { hidden: true, name: new RegExp(`^${copy.cast.markChosen}`) })).toBeNull();
    expect(within(dialog).queryByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Anna") })).toBeNull();
  });
});

describe("the cast list (Task 15)", () => {
  it("lists Everyone else first, the narrator's voice by default, then the characters; minor ones and groups folded", async () => {
    show(castApi());
    const dialog = await openPanel();
    const ee = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor(copy.cast.everyoneElse) }) as HTMLSelectElement;
    expect(ee.selectedOptions[0]!.textContent).toBe(copy.cast.narratorVoice(false));
    expect(within(dialog).getByText(copy.cast.everyoneElseLine)).toBeTruthy();
    const selects = within(dialog).getAllByRole("combobox", { hidden: true }).filter((s) => s.getAttribute("aria-label")?.startsWith("Voice for") && !s.closest("[hidden]"));
    expect(selects.map((s) => s.getAttribute("aria-label"))).toEqual([copy.cast.voiceFor("Everyone else"), copy.cast.voiceFor("Anna"), copy.cast.voiceFor("Bob")]);
    const folded = () => { const s = within(dialog).queryByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Other men") }); return !s || !!s.closest("[hidden]"); };
    expect(folded()).toBe(true);
    fireEvent.click(within(dialog).getByText(copy.cast.minor(2)));
    await waitFor(() => expect(folded()).toBe(false));
  });

  it("offers your voices first, then shared ones (the owner's kept Fish voices too), then built-in ones", async () => {
    show(castApi({ keptVoices: vi.fn(async () => [{ id: "fv1", name: "Old sailor", shared: true }]) }));
    const dialog = await openPanel();
    const anna = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Anna") }) as HTMLSelectElement;
    await waitFor(() => expect(anna.querySelectorAll("optgroup").length).toBe(3));
    expect([...anna.querySelectorAll("optgroup")].map((g) => [g.label, [...g.querySelectorAll("option")].map((o) => o.textContent)])).toEqual([
      [copy.cast.yours, ["My voice"]], [copy.cast.shared, ["Studio voice", "Old sailor"]], [copy.cast.builtIn, ["Bella", "Clara"]]]);
    expect(anna.options[0]!.textContent).toBe(copy.cast.everyoneElseVoice);
  });

  it("names each voice as the voice list does", async () => {
    show(castApi({ voices: vi.fn(async () => [voice("en-kalynda", "English female · Kalynda (LibriVox)")]) }));
    const dialog = await openPanel();
    const anna = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Anna") }) as HTMLSelectElement;
    await waitFor(() => expect([...anna.options].map((o) => o.textContent)).toContain("Kalynda"));
  });

  it("marks built-in voices not for Fish readers while a Fish reader is chosen", async () => {
    show(castApi(), { engine: "fish-s2", me: { ...GUEST, engines: [COSY, FISH] } });
    const dialog = await openPanel();
    const anna = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Anna") }) as HTMLSelectElement;
    await waitFor(() => expect(anna.querySelector("optgroup")).toBeTruthy());
    expect([...anna.options].map((o) => o.textContent)).toContain(`Bella (${copy.cast.notForFish})`);
    expect([...anna.options].some((o) => o.disabled)).toBe(false); // nothing is disabled
  });

  it("saves a voice, gender or age on change, and says inline when the reader can't use the voice", async () => {
    const api = castApi({ patchCharacter: vi.fn(async (_b: string, sp: number, changes: Record<string, unknown>) => ({
      ...CAST.characters.find((c) => c.id === sp)!, ...changes, warning: changes.voice === "bella" ? "Bob: That voice isn't for this reader." : null })) });
    show(api);
    const dialog = await openPanel();
    const bob = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Bob") });
    await waitFor(() => expect(bob.querySelector("optgroup")).toBeTruthy());
    fireEvent.change(bob, { target: { value: "bella" } });
    await waitFor(() => expect(api.patchCharacter).toHaveBeenCalledWith("b1", 2, { voice: "bella" }, "cosyvoice3"));
    expect(await within(dialog).findByText(`Bob: That voice isn't for this reader. ${copy.cast.readsThem(copy.readers.thisReader)}`)).toBeTruthy();
    expect(within(dialog).getByText(copy.cast.guess)).toBeTruthy(); // Bob's gender is a guess
    fireEvent.change(within(dialog).getByRole("combobox", { hidden: true, name: copy.cast.gender("Bob") }), { target: { value: "f" } });
    await waitFor(() => expect(api.patchCharacter).toHaveBeenCalledWith("b1", 2, { gender: "f" }, "cosyvoice3"));
    await waitFor(() => expect(within(dialog).queryByText(copy.cast.guess)).toBeNull()); // a person's answer is no guess
  });

  it("changes Everyone else's voice, and says when the reader can't use it", async () => {
    const api = castApi({ patchEveryoneElse: vi.fn(async (_b: string, v: string) => ({ voice: v, voice_name: "Bella", narrator: false, warning: "Everyone else: not for this reader." })) });
    show(api);
    const dialog = await openPanel();
    const ee = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor(copy.cast.everyoneElse) });
    await waitFor(() => expect(ee.querySelector("optgroup")).toBeTruthy());
    fireEvent.change(ee, { target: { value: "bella" } });
    await waitFor(() => expect(api.patchEveryoneElse).toHaveBeenCalledWith("b1", "bella"));
    expect(await within(dialog).findByText(`Everyone else: not for this reader. ${copy.cast.narratorReads}`)).toBeTruthy();
  });

  it("▶ asks the clip lane for the character's own line in their voice; nothing plays on load", async () => {
    const api = castApi();
    show(api);
    const dialog = await openPanel();
    await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Anna") });
    await pause(60);
    expect(api.clip).not.toHaveBeenCalled();
    expect(document.querySelector("audio")).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { hidden: true, name: copy.cast.hear("Anna") }));
    await waitFor(() => expect(api.clip).toHaveBeenCalledWith(expect.objectContaining({ book_id: "b1", word: "", engine: "cosyvoice3", voice: "clara", line: { speaker: 1 } })));
    fireEvent.click(within(dialog).getByRole("button", { hidden: true, name: copy.cast.hear("Bob") }));
    await waitFor(() => expect(api.clip).toHaveBeenLastCalledWith(expect.objectContaining({ voice: "bella", line: { speaker: 2 } }))); // Everyone else: the narrator's
  });
});

describe("reading the book by its cast (Task 16)", () => {
  it("counts the cast's voices: the narrator, Everyone else and each character's own", () => {
    expect(castVoices(CAST, "bella")).toBe(2); // bella reads the narrator, Everyone else, Bob and Cleo; Anna is clara
    expect(castVoices({ ...CAST, everyone_else: { ...CAST.everyone_else, voice: "dora", narrator: false } }, "bella")).toBe(3);
  });

  it("saves One voice or The cast for the book, and says how many voices", async () => {
    const api = castApi();
    const onBookVoices = vi.fn();
    const onCastVoices = vi.fn();
    show(api, { onBookVoices, onCastVoices });
    const dialog = await openPanel();
    await waitFor(() => expect(onCastVoices).toHaveBeenLastCalledWith(2));
    fireEvent.click(await within(dialog).findByRole("radio", { hidden: true, name: copy.cast.theCast(2) }));
    await waitFor(() => expect(api.putBookSettings).toHaveBeenCalledWith("b1", { voices: "cast" }));
    expect(onBookVoices).toHaveBeenCalledWith("cast");
  });

  it("opens at the character a fix names", async () => {
    const ref = { current: null as null | { open: (speaker?: number | null) => void } };
    // jsdom moves no focus into a dialog (a11y.test.tsx), so the focus asked for is what is checked
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    show(castApi(), { ref: ref as never });
    await screen.findByRole("button", { name: copy.cast.button });
    ref.current!.open(3);
    const dialog = await screen.findByRole("dialog", { hidden: true });
    const cleo = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Cleo") });
    expect(cleo.closest("[hidden]")).toBeNull(); // its fold opened
    await waitFor(() => expect(focus.mock.contexts).toContain(cleo));
    focus.mockRestore();
  });
});

export const _me: Me = GUEST;
