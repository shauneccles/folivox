import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { Cast, Entry, Me, PlanBody, Voice } from "../api/types";
import { copy } from "../copy";
import { COSY, FISH, ONLINE, GUEST, OWNER, FREE, entry, problem, fake, pause, make, enabled, BOOK, voice, VOICES, studio, openStudio } from "./makeStep.testkit";

// The whole Studio: the three steps together.

afterEach(() => { window.location.hash = ""; });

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
    expect(onFix).toHaveBeenCalledWith("pick_engine", expect.objectContaining({ code: "voice_unusable" }));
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
    const said = "There's no key for this service on the server.";
    const cap = "The spending cap is below the estimate of $0.10.";
    const api = studio({ ...OWNER, default_engine: "openai" }, async () => ({
      problems: [problem("no_key", said, "check_again"), problem("cap_below_estimate", cap, "raise_cap")],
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
    expect(onFix).toHaveBeenCalledWith("pick_engine", expect.objectContaining({ code: "language" }));
  });

  it("a book read by its cast makes with its voices, and Open Characters opens the panel at the named character", async () => {
    const cast: Cast = {
      everyone_else: { voice: "", voice_name: "", narrator: true, warning: null },
      characters: [{ id: 1, name: "Anna", aliases: [], gender: "f", age: "adult", unsure: [], shared: false, voice: "clara", voice_name: "Clara",
        lines: 9, minor: false, warning: null }],
      unassigned: 0, voices_needed: 0, doubts: 0, stale: 0, run: { state: "idle" }, first_run: false,
    };
    const preflight = async () => ({ problems: [{ ...problem("cast_voice", "Anna's voice isn't available.", "open_cast", false), speaker: 1 }], estimate: FREE });
    const api = studio(GUEST, preflight);
    const focus = vi.spyOn(HTMLElement.prototype, "focus"); // jsdom moves no focus into a dialog (a11y.test.tsx)
    Object.assign(api, { books: async () => [{ ...BOOK, voices: "cast" }], cast: async () => cast, voices: async () => VOICES,
      keptVoices: async () => [], castEstimate: async () => ({ usd: {}, usd_max: {}, batch: false, secs: {}, cap_prefill: 1, left: 5, spent: 0, stale: 0, label: null }) });
    await openStudio(api);
    fireEvent.click(await screen.findByRole("button", { name: /^Make it: / }));
    expect(await screen.findByRole("button", { name: copy.make.renderCast(2) })).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.open_cast }));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    const anna = await within(dialog).findByRole("combobox", { hidden: true, name: copy.cast.voiceFor("Anna") });
    await waitFor(() => expect(focus.mock.contexts).toContain(anna));
    focus.mockRestore();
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
    expect(screen.queryByRole("button", { name: copy.book.detailsItem })).toBeNull(); // in the Book menu
  });

  it.each([
    // Characters… is one control more for a guest with an allowance (Ruling 12); the cap stays 10
    ["one reader", GUEST, 9],
    ["several readers", { ...GUEST, engines: [COSY, FISH] }, 10],
  ])("a guest with a book open, Words to check and Tone tags folded, has at most 10 controls (%s)", async (_label, me, most) => {
    await guestStudio(readers(3), me as Me);
    const names = reachable();
    expect(names, names.join("\n")).toContain(`button "${copy.words.headingCount(3)}"`);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(most as number);
  });

  it("a guest with a Russian book open still has at most 10 controls: the reading aids wait under More options", async () => {
    const api = studio(GUEST);
    (api as unknown as { voices: () => Promise<Voice[]> }).voices = async () => [...VOICES, { ...voice("hans", "Hans"), lang: "de" }];
    Object.assign(api, { words: readers(3), books: async () => [{ ...BOOK, lang: "ru" }] });
    await openStudio(api);
    await enabled();
    const names = reachable();
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    expect(names.some((n) => n.includes(copy.make.stress)), names.join("\n")).toBe(false);
  });

  it("a guest with an allowance has Characters… once, and still at most 10 controls", async () => {
    await guestStudio();
    const names = reachable();
    expect(names.filter((n) => n === `button "${copy.cast.button}"`), names.join("\n")).toHaveLength(1);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
    expect(screen.getByText(copy.cast.findThem)).toBeTruthy();
  });

  it("a guest with no allowance sees no Characters", async () => {
    await guestStudio(readers(3), { ...GUEST, allowance: { usd: 0, period: "month", left: 0 } });
    expect(screen.queryByRole("button", { name: copy.cast.button })).toBeNull();
  });

  it("a guest with Book open has at most 10 controls, Chapters look wrong? counted once", async () => {
    await guestStudio();
    fireEvent.click(screen.getAllByRole("button").find((b) => b.textContent?.startsWith(copy.book.heading))!);
    await waitFor(() => expect(screen.getByRole("button", { name: copy.book.chaptersWrong }).closest("[inert]")).toBeNull());
    const names = reachable();
    expect(names.filter((n) => n === `button "${copy.book.chaptersWrong}"`), names.join("\n")).toHaveLength(1);
    expect(names.some((n) => n.startsWith("radio")), names.join("\n")).toBe(false);
    expect(names.length, names.join("\n")).toBeLessThanOrEqual(10);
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
