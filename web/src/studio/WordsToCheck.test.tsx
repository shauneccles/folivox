import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, Blocked, type Api } from "../api/client";
import type { ClipState, EngineCaps, Me, WordItem } from "../api/types";
import { copy } from "../copy";
import { nowPlaying } from "./nowPlaying";
import { WordsToCheck } from "./WordsToCheck";
import { remakeStore } from "./useRemakes";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false, device: false, quality_check: false,
  ready: true, why: null,
};
const GUEST: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [COSY, ONLINE], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 5 },
};

const OWNER: Me = { ...GUEST, id: "o1", name: "Olly", role: "owner" };

const word = (over: Partial<WordItem>): WordItem => ({ word: "x", count: 1, say: "", from: null, heard: false, ...over });
const WORDS = [
  word({ word: "Zarathustra", count: 36 }),
  word({ word: "Golgotha", count: 12, say: "Gol-go-tha", from: "book" }),
  word({ word: "Lucifer", count: 4, say: "Loo-si-fer", from: "yours" }),
];
const DONE: ClipState = { clip_id: "c1", state: "done", url: "/api/v2/clips/c1/audio" };

function fake(extra: Partial<Api> = {}) {
  const spies = {
    words: vi.fn(async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: 0 })),
    putWord: vi.fn(async (_b: string, w: string, say: string, scope: "yours" | "book") =>
      ({ ...word({ word: w, count: 1 }), say, from: say ? scope : null, warnings: [] as string[] })),
    clip: vi.fn(async () => DONE),
    clipState: vi.fn(async () => DONE),
    getPronounce: vi.fn(async (_b: string) => ({ text: "tomato = toh-may-toh\n# my note", count: 1, warnings: [] as string[] })),
    putPronounce: vi.fn(async (_b: string, text: string) => ({ text, count: 1, warnings: [] as string[] })),
    importWords: vi.fn(async (_f: File, _replace: boolean) => ({ added: 1, replaced: 0, kept: 0, refused: [] as { row: number; word: string; reason: string }[] })),
    wordsExport: vi.fn((format: string, bookId?: string) => `/api/v2/words/export?format=${format}${bookId ? `&book_id=${bookId}` : ""}`),
    cancelClip: vi.fn(async () => ({ clip_id: "c1", state: "cancelled" as const })),
    wordUses: vi.fn(async () => ({ uses: [], total: 0 })),
    wordChoices: vi.fn(async () => ({ choices: [] })),
  };
  return { ...spies, ...extra } as unknown as Api & typeof spies;
}

type Props = Parameters<typeof WordsToCheck>[0];
const PROPS: Props = { bookId: "b1", engine: "cosyvoice3", voice: "bella", me: GUEST, pollMs: 10 };
const ui = (api: Api, over: Partial<Props> = {}) => <ApiProvider api={api}><WordsToCheck {...PROPS} {...over} /></ApiProvider>;

async function open(api: Api, over: Partial<Props> = {}, n = 3) {
  const view = render(ui(api, over));
  fireEvent.click(await screen.findByRole("button", { name: copy.words.headingCount(n) }));
  return view;
}
const row = (w: string) => screen.getByRole("group", { name: w });
/** The word's door: Hear it in the book. */
const door = (w: string) => within(row(w)).getByRole("button", { name: copy.words.inBook.open(w) });
const sheet = () => screen.queryByRole("dialog", { hidden: true });
/** ▶ as written, at the top of the word's sheet (opened through the door when it isn't). */
const hear = (w: string) => {
  if (!sheet()) fireEvent.click(door(w));
  return within(sheet()!).getByRole("button", { hidden: true, name: copy.words.hear(w) });
};
const stopIn = (w: string) => within(sheet()!).findByRole("button", { hidden: true, name: copy.words.stop(w) });
const hearMine = (w: string) => within(row(w)).getByRole("button", { name: copy.words.hearMine(w) });
const box = (w: string) => within(row(w)).getByRole("textbox", { name: copy.words.sayLabel(w) }) as HTMLInputElement;
const type = (w: string, say: string) => fireEvent.change(box(w), { target: { value: say } });
const enter = (el: Element) => fireEvent.keyDown(el, { key: "Enter" });
const live = () => document.querySelector('[aria-live="polite"]')!;

describe("WordsToCheck", () => {
  it("folded, it is one button that names the count, and opens to the list", async () => {
    const api = fake();
    render(ui(api));
    const trigger = await screen.findByRole("button", { name: copy.words.headingCount(3) });
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(screen.getAllByRole("button")).toHaveLength(1);
    fireEvent.click(trigger);
    const list = document.querySelector("ul[data-words]")!;
    const rows = within(list as HTMLElement).getAllByRole("group");
    expect(rows).toHaveLength(3);
    expect(rows.map((r) => r.tagName)).toEqual(["LI", "LI", "LI"]);
    for (const w of ["Zarathustra", "Golgotha", "Lucifer"]) expect(row(w)).toBeTruthy();
    expect(api.words).toHaveBeenCalledWith("b1", "cosyvoice3");
  });

  it("a flagged word shows its places, and its Listen pill (in Hear it in the book) opens the review sheet at it", async () => {
    const flagged = [word({ word: "Telemachus", count: 14, say: "tel-em-a-kus", from: "yours",
      listen: [{ job: "j1", key: "k1", chapter: 1, fragment: 4, score: -1.6, entry: "e1", title: "The Odyssey · Book I" },
        { job: "j1", key: "k2", chapter: 2, fragment: 9, score: -1.2, entry: "e1", title: "The Odyssey · Book I" }] }), ...WORDS.slice(0, 1)];
    const listen = vi.fn(async () => ({ places: [{ kind: "name" as const, key: "k1", chapter: 1, minute: 4, before: "Then ", word: "Telemachus",
      after: " rose.", say: "tel-em-a-kus", heard: null, book_word: null, tries: 1, gone: false, parts: 14 }], owner_details: null }));
    const api = fake({ words: vi.fn(async () => ({ words: flagged, more: 0, lang: "en", clip_usd: 0 })), listen,
      listenAudio: (e: string, k: string) => `/api/v2/jobs/${e}/listen/${k}/audio` });
    await open(api, {}, 2);
    expect(within(row("Telemachus")).getByText(copy.listen.pillLine("The Odyssey · Book I", 2))).toBeTruthy();
    expect(within(row("Telemachus")).queryByText(/fragment/)).toBeNull();
    fireEvent.click(door("Telemachus"));
    fireEvent.click(within(sheet()!).getByRole("button", { hidden: true, name: copy.listen.pillLabel("Telemachus", 2) }));
    await waitFor(() => expect(listen).toHaveBeenCalledWith("e1"));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    expect(within(dialog).getByText("Telemachus", { selector: "mark" })).toBeTruthy();
  });

  it("a flagged row keeps to three controls: the word is the door, and the Listen pill is in its sheet", async () => {
    const flagged = [word({ word: "Telemachus", count: 14, say: "tel-em-a-kus", from: "yours",
      listen: [{ job: "j1", key: "k1", chapter: 1, fragment: 4, score: -1.6, entry: "e1", title: "The Odyssey · Book I" }] })];
    await open(fake({ words: vi.fn(async () => ({ words: flagged, more: 0, lang: "en", clip_usd: 0 })) }), {}, 1);
    const r = row("Telemachus");
    expect(r.querySelectorAll("button, input, textarea").length).toBe(3);
    expect(within(r).queryByRole("button", { name: copy.words.hear("Telemachus") })).toBeNull();
    expect(within(r).queryByRole("button", { name: copy.listen.pillLabel("Telemachus", 1) })).toBeNull();
    fireEvent.click(door("Telemachus"));
    expect(within(sheet()!).getByRole("button", { hidden: true, name: copy.listen.pillLabel("Telemachus", 1) })).toBeTruthy();
  });

  it("a re-make shows only on the rows of a book it touches", async () => {
    const other = { id: "r1", word: "Telemachus", say: "tel-em-uh-kus", before: "", state: "running" as const, book_id: "b2",
      scope: "book" as const, books: [{ title: "Book II", parts: 3, entry_id: "e9", book_id: "b2" }], due: 0, settle: 10,
      usd: null, engine: "cosyvoice3", done: 1, total: 3, position: null, again: false, set_aside: 0, entries: ["x"] };
    remakeStore.set([other]);
    const flagged = [word({ word: "Telemachus", count: 14, say: "tel-em-uh-kus", from: "yours" })];
    await open(fake({ words: vi.fn(async () => ({ words: flagged, more: 0, lang: "en", clip_usd: 0 })),
      remakes: vi.fn(async () => [other]) } as Partial<Api>), {}, 1);
    expect(within(row("Telemachus")).queryByRole("status")).toBeNull();
    remakeStore.reset();
  });

  it("an unflagged word has no pill", async () => {
    await open(fake(), {}, 3);
    expect(screen.queryByRole("button", { name: /^Listen to .+ in \d+ place/ })).toBeNull();
  });

  it("the pill's name says the count", async () => {
    const flagged = [word({ word: "Golgotha", count: 2, say: "", from: null,
      listen: [{ job: "j1", key: "k1", chapter: 3, fragment: 12, score: -1.6, entry: "e1", title: "Alice" }] })];
    await open(fake({ words: vi.fn(async () => ({ words: flagged, more: 0, lang: "en", clip_usd: 0 })) }), {}, 1);
    fireEvent.click(door("Golgotha"));
    const pill = within(sheet()!).getByRole("button", { hidden: true, name: "Listen to Golgotha in 1 place" });
    expect(pill.textContent).toBe(copy.listen.pill(1));
  });

  it("with no names the trigger is just the heading", async () => {
    render(ui(fake({ words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }) })));
    expect(await screen.findByRole("button", { name: copy.words.heading })).toBeTruthy();
  });

  it("each row has the word (its door to the book), its count, the Say box and ▶ your way, which waits for a respelling", async () => {
    await open(fake());
    const li = row("Zarathustra");
    expect(within(li).getByText(copy.words.count(36))).toBeTruthy();
    expect(door("Zarathustra").textContent).toBe("Zarathustra");
    expect(within(li).queryByRole("button", { name: copy.words.hear("Zarathustra") })).toBeNull();
    const mine = hearMine("Zarathustra");
    expect(mine.getAttribute("aria-disabled")).toBe("true");
    expect(mine.hasAttribute("disabled")).toBe(false);
    expect(mine.getAttribute("aria-describedby")).toBeTruthy();
    expect(document.getElementById(mine.getAttribute("aria-describedby")!)!.textContent).toBe(copy.words.sayFirst);
    expect(box("Zarathustra").getAttribute("placeholder")).toBe(copy.words.sayPlaceholder);
    for (const w of ["Zarathustra", "Golgotha", "Lucifer"]) {
      expect(within(row(w)).getAllByRole("button").length + within(row(w)).getAllByRole("textbox").length).toBeLessThanOrEqual(3);
    }
  });

  it("the Say box and the capitals note teach the house style: lower case, hyphens, no stress marks", async () => {
    await open(fake());
    for (const shown of [box("Zarathustra").placeholder, copy.words.capsNote]) {
      const example = shown.match(/e\.g\. (\S+?)\.?$/)?.[1] ?? "";
      expect(example, shown).toMatch(/^[a-z]+(-[a-z]+)+$/);
    }
  });

  it("a book switch shows the new book's respelling, and its blur saves against the new book", async () => {
    const api = fake({
      words: vi.fn(async (b: string) => ({
        words: [word({ word: "Zarathustra", count: 2, say: b === "b1" ? "Zah-rah-thoos-trah" : "Zarathoostra", from: "yours" })], more: 0, lang: "en", clip_usd: 0,
      })),
    });
    const view = await open(api, {}, 1);
    await waitFor(() => expect(box("Zarathustra").value).toBe("Zah-rah-thoos-trah"));
    type("Zarathustra", "draft for book one");
    view.rerender(ui(api, { bookId: "b2" }));
    await waitFor(() => expect(box("Zarathustra").value).toBe("Zarathoostra"));
    type("Zarathustra", "Zarathustrin");
    fireEvent.blur(box("Zarathustra"));
    await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b2", "Zarathustra", "Zarathustrin", "yours"));
    expect(api.putWord).toHaveBeenCalledTimes(1);
  });

  it("announces the same message again", async () => {
    const api = fake();
    await open(api);
    const spoken: string[] = [];
    const watch = new MutationObserver(() => spoken.push(live().textContent ?? ""));
    watch.observe(live(), { childList: true, characterData: true, subtree: true });
    for (const say of ["Aa", "Bb"]) {
      type("Golgotha", say);
      fireEvent.blur(box("Golgotha"));
      await waitFor(() => expect(api.putWord).toHaveBeenCalledTimes(say === "Aa" ? 1 : 2));
      await waitFor(() => expect(spoken.filter((s) => s === copy.words.saved)).toHaveLength(say === "Aa" ? 1 : 2));
    }
    watch.disconnect();
  });

  it("nothing plays before a click, and ▶ plays the word as written", async () => {
    const api = fake();
    await open(api);
    expect(document.querySelector("audio")).toBeNull();
    const button = hear("Zarathustra");
    fireEvent.click(button);
    await waitFor(() => expect(document.querySelectorAll("audio")).toHaveLength(1));
    expect(api.clip).toHaveBeenCalledWith({ book_id: "b1", word: "Zarathustra", say: null, engine: "cosyvoice3", voice: "bella" });
    expect(document.querySelector("audio")!.getAttribute("src")).toBe("/api/v2/clips/c1/audio");
    const stop = await stopIn("Zarathustra");
    expect(stop).toBe(button);  // the same button: its name and state change, so focus stays on it
    expect(stop.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(stop);
    expect(document.querySelector("audio")).toBeNull();
  });

  it("Enter saves to your list and plays your way", async () => {
    const api = fake();
    await open(api);
    box("Zarathustra").focus();
    type("Zarathustra", "Zah-rah-thoos-trah");
    enter(box("Zarathustra"));
    await waitFor(() => expect(api.clip).toHaveBeenCalled());
    expect(api.putWord).toHaveBeenCalledWith("b1", "Zarathustra", "Zah-rah-thoos-trah", "yours");
    expect(api.clip).toHaveBeenCalledWith({ book_id: "b1", word: "Zarathustra", say: "Zah-rah-thoos-trah", engine: "cosyvoice3", voice: "bella" });
    expect(api.putWord.mock.invocationCallOrder[0]).toBeLessThan(api.clip.mock.invocationCallOrder[0]!);
    expect(await within(row("Zarathustra")).findByText(copy.words.saved + " " + copy.words.allBooks)).toBeTruthy();
    expect(document.activeElement).toBe(box("Zarathustra"));
  });

  it("a pick by ear shows in the row's box, and the row's ▶ plays it by its sound", async () => {
    const pick = { say: "zar-uh-thoo-struh", phonemes: "Z AE2 R AH0 TH UW1 S T R AH0", hint: "", loud: "thoo" };
    const api = fake({
      wordChoices: vi.fn(async () => ({ choices: [pick] })),
      wordUses: vi.fn(async () => ({ uses: [], total: 0, choose_in: "say" })),
      putWord: vi.fn(async (_b: string, w: string, say: string, scope: "yours" | "book", phonemes?: string) =>
        ({ ...word({ word: w, count: 36 }), say, from: scope, tuned: Boolean(phonemes), phonemes, warnings: [] as string[] })),
    });
    await open(api);
    fireEvent.click(door("Zarathustra"));
    fireEvent.click(await within(sheet()!).findByRole("radio", { hidden: true, name: new RegExp(pick.say) }));
    fireEvent.click(within(sheet()!).getByRole("button", { hidden: true, name: copy.words.inBook.useThis }));
    await waitFor(() => expect((box("Zarathustra") as HTMLInputElement).value).toBe(pick.say));
    fireEvent.click(within(sheet()!).getByRole("button", { hidden: true, name: copy.words.inBook.close }));
    fireEvent.click(hearMine("Zarathustra"));
    await waitFor(() => expect(api.clip).toHaveBeenCalledWith(expect.objectContaining({ say: pick.say, phonemes: pick.phonemes })));
    expect(api.putWord).toHaveBeenCalledTimes(1);
  });

  it("a word set by sound alone says so in its box and plays by its sound", async () => {
    const api = fake({ words: vi.fn(async () => ({ words: [word({ word: "Golgotha", say: "", from: "book", tuned: true, by_sound: true, phonemes: "G AA1 L G AH0 TH AH0" })], more: 0, lang: "en", clip_usd: 0 })) });
    await open(api, {}, 1);
    expect((box("Golgotha") as HTMLInputElement).placeholder).toBe(copy.words.setBySound);
    fireEvent.click(hearMine("Golgotha"));
    await waitFor(() => expect(api.clip).toHaveBeenCalledWith(expect.objectContaining({ say: null, phonemes: "G AA1 L G AH0 TH AH0" })));
    expect(api.putWord).not.toHaveBeenCalled();
  });

  it("▶ your way saves a changed respelling and plays it", async () => {
    const api = fake();
    await open(api);
    type("Zarathustra", "Zarathoostra");
    fireEvent.click(hearMine("Zarathustra"));
    await waitFor(() => expect(api.clip).toHaveBeenCalled());
    expect(api.putWord).toHaveBeenCalledWith("b1", "Zarathustra", "Zarathoostra", "yours");
    expect(api.putWord).toHaveBeenCalledTimes(1);
  });

  it("a word in the book's list saves to the book's list, and clearing it removes it", async () => {
    const api = fake();
    await open(api);
    type("Golgotha", "Golgotha2");
    fireEvent.blur(box("Golgotha"));
    await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b1", "Golgotha", "Golgotha2", "book"));
    expect(await within(row("Golgotha")).findByText(copy.words.saved)).toBeTruthy();
    expect(within(row("Golgotha")).queryByText(copy.words.allBooks)).toBeNull();
    type("Golgotha", "");
    fireEvent.blur(box("Golgotha"));
    await waitFor(() => expect(api.putWord).toHaveBeenLastCalledWith("b1", "Golgotha", "", "book"));
    const calls = api.putWord.mock.calls.length;
    fireEvent.blur(box("Golgotha"));
    await new Promise((r) => setTimeout(r, 30));
    expect(api.putWord).toHaveBeenCalledTimes(calls);
  });

  it("the server's warnings follow Saved.", async () => {
    const api = fake({ putWord: vi.fn(async () => ({ ...WORDS[0]!, say: "ar", from: "yours" as const, warnings: ["Looks short."] })) });
    await open(api);
    type("Zarathustra", "ar");
    fireEvent.blur(box("Zarathustra"));
    expect(await within(row("Zarathustra")).findByText("Looks short.")).toBeTruthy();
  });

  it.each([
    ["other_reader", 240, "Ready after the current book, about 4 min."],
    ["fragment", 25, "Waiting for the reader, about 25 s."],
    ["loading", 40, "Getting the reader ready, about 40 s."],
    ["line", 6, "Other clips first, about 6 s."],
  ] as const)("a waiting clip (%s) says why and for how long, then plays", async (reason, seconds, words) => {
    const api = fake({
      clip: vi.fn(async () => ({ clip_id: "c1", state: "waiting" as const, wait: { reason, seconds } })),
      clipState: vi.fn()
        .mockResolvedValueOnce({ clip_id: "c1", state: "waiting", wait: { reason, seconds } })
        .mockResolvedValue(DONE),
    });
    await open(api);
    fireEvent.click(hear("Zarathustra"));
    expect(await within(sheet()!).findByText(words)).toBeTruthy();
    const waiting = hear("Zarathustra");
    expect(waiting.getAttribute("aria-busy")).toBe("true");
    await waitFor(() => expect(document.querySelector("audio")).not.toBeNull());
    expect(api.clipState).toHaveBeenCalledWith("c1");
  });

  it("a wait with no seconds says what it can", async () => {
    const api = fake({ clip: vi.fn(async () => ({ clip_id: "c1", state: "waiting" as const, wait: { reason: "other_reader" as const, seconds: null } })) });
    await open(api);
    fireEvent.click(hear("Zarathustra"));
    expect(await within(sheet()!).findByText(copy.words.waitOtherUnknown)).toBeTruthy();
  });

  it("a second press while it waits cancels, and says nothing", async () => {
    const waiting = { clip_id: "c1", state: "waiting" as const, wait: { reason: "line" as const, seconds: 30 } };
    const api = fake({ clip: vi.fn(async () => waiting), clipState: vi.fn(async () => waiting) });
    await open(api);
    fireEvent.click(hear("Zarathustra"));
    await within(sheet()!).findByText(copy.words.waitLine(30));
    fireEvent.click(hear("Zarathustra"));
    await waitFor(() => expect(api.cancelClip).toHaveBeenCalledWith("c1"));
    expect(within(sheet()!).queryByText(copy.words.waitLine(30))).toBeNull();
    expect(hear("Zarathustra").getAttribute("aria-busy")).toBeNull();
    expect(document.querySelector("audio")).toBeNull();
  });

  it("a clip the server cancelled is idle, with no message", async () => {
    const api = fake({ clip: vi.fn(async () => ({ clip_id: "c1", state: "cancelled" as const })) });
    await open(api);
    fireEvent.click(hear("Zarathustra"));
    await waitFor(() => expect(api.clip).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 30));
    expect(hear("Zarathustra").getAttribute("aria-busy")).toBeNull();
    expect(sheet()!.textContent).not.toMatch(/Making|Couldn/);
  });

  describe("refusals read plainly", () => {
    const refuse = async (error: unknown, expected: string) => {
      await open(fake({ clip: vi.fn(async () => { throw error; }) }));
      fireEvent.click(hear("Zarathustra"));
      expect(await within(sheet()!).findByText(expected)).toBeTruthy();
    };
    it("429 says the studio's words, with the real wait", () => refuse(new ApiFailure("That's a lot of clips. Try again in 8 minutes.", 429), "That's a lot of clips. Try again in 8 minutes."));
    it("429 with no words from the studio says too many", () => refuse(new ApiFailure("x", 429, false), copy.words.tooMany));
    it("a blocked clip says the first problem", () => {
      const message = "You've used this month's $0.25 for hearing words with paid readers.";
      return refuse(new Blocked([{ code: "clip_cap", message, blocking: true, fix: null }]), message);
    });
    it("an unsaid failure says the one failure sentence", () => refuse(new ApiFailure(copy.somethingWentWrong, 502, false), "Couldn't say this word. Try again."));
    it("a said failure says the server's words", () => refuse(new ApiFailure("Choose a voice for the reader first.", 409), "Choose a voice for the reader first."));
    it("a clip that ends in error says its words", async () => {
      await open(fake({ clip: vi.fn(async () => ({ clip_id: "c1", state: "error" as const, error: "Couldn't say this word. Try again." })) }));
      fireEvent.click(hear("Zarathustra"));
      expect(await within(sheet()!).findByText("Couldn't say this word. Try again.")).toBeTruthy();
    });

    it("a refused save shows its words in the row, in red", async () => {
      const api = fake({ putWord: vi.fn(async () => { throw new ApiFailure("phonemes need a closing «/»", 422); }) });
      await open(api);
      type("Zarathustra", "/zar");
      fireEvent.blur(box("Zarathustra"));
      const text = await within(row("Zarathustra")).findByText("phonemes need a closing «/»");
      expect(text.closest("p")!.className).toContain("text-destructive");
    });

    it("a refused save does not play", async () => {
      const api = fake({ putWord: vi.fn(async () => { throw new ApiFailure("no", 422); }) });
      await open(api);
      type("Zarathustra", "x");
      enter(box("Zarathustra"));
      await within(row("Zarathustra")).findByText("no");
      expect(api.clip).not.toHaveBeenCalled();
    });
  });

  it("Show all asks for every word", async () => {
    const api = fake({ words: vi.fn(async (_b: string, _e: string, all?: boolean) => ({ words: WORDS, more: all ? 0 : 13, lang: "en", clip_usd: 0 })) });
    await open(api, {}, 16);
    fireEvent.click(screen.getByRole("button", { name: copy.words.showAll(16) }));
    await waitFor(() => expect(api.words).toHaveBeenCalledWith("b1", "cosyvoice3", true));
    await waitFor(() => expect(screen.queryByRole("button", { name: copy.words.showAll(16) })).toBeNull());
  });

  it("Add a word adds a row first, with the focus in its box", async () => {
    const api = fake();
    await open(api);
    fireEvent.change(screen.getByLabelText(copy.words.add), { target: { value: "Steiner" } });
    enter(screen.getByLabelText(copy.words.add));
    const rows = screen.getAllByRole("group");
    expect(rows).toHaveLength(4);
    expect(rows[0]!.getAttribute("aria-labelledby")).toBeTruthy();
    expect(row("Steiner")).toBe(rows[0]);
    await waitFor(() => expect(document.activeElement).toBe(box("Steiner")));
    expect(api.putWord).not.toHaveBeenCalled();
    expect((screen.getByLabelText(copy.words.add) as HTMLInputElement).value).toBe("");
  });

  it("a saved added word is counted once when the server lists it beyond the rows shown", async () => {
    const words = vi.fn(async () => ({ words: WORDS, more: words.mock.calls.length > 1 ? 14 : 13, lang: "en", clip_usd: 0 }));
    const api = fake({ words });
    const view = await open(api, {}, 16);
    fireEvent.change(screen.getByLabelText(copy.words.add), { target: { value: "Steiner" } });
    enter(screen.getByLabelText(copy.words.add));
    type("Steiner", "sty-ner");
    fireEvent.blur(box("Steiner"));
    await waitFor(() => expect(api.putWord).toHaveBeenCalled());
    expect(await screen.findByRole("button", { name: copy.words.headingCount(17) })).toBeTruthy();
    view.rerender(ui(api, { engine: "openai" }));
    await waitFor(() => expect(api.words.mock.calls.length).toBeGreaterThan(1));
    await waitFor(() => expect(screen.getByRole("button", { name: /^Words to check/ }).textContent).toBe(copy.words.headingCount(17)));
  });

  it("a word already there takes the focus to its box, and adds nothing", async () => {
    await open(fake());
    fireEvent.change(screen.getByLabelText(copy.words.add), { target: { value: "golgotha" } });
    fireEvent.click(screen.getByRole("button", { name: copy.words.addButton }));
    expect(screen.getAllByRole("group")).toHaveLength(3);
    await waitFor(() => expect(document.activeElement).toBe(box("Golgotha")));
  });

  it("an empty Add field does nothing", async () => {
    await open(fake());
    fireEvent.click(screen.getByRole("button", { name: copy.words.addButton }));
    expect(screen.getAllByRole("group")).toHaveLength(3);
  });

  it("a new voice resets every row, and a new reader asks for its words again", async () => {
    const api = fake();
    const view = await open(api);
    fireEvent.click(hear("Zarathustra"));
    await stopIn("Zarathustra");
    view.rerender(ui(api, { voice: "adam" }));
    expect(document.querySelector("audio")).toBeNull();
    expect(hear("Zarathustra").getAttribute("aria-pressed")).toBe("false");
    expect(api.words).toHaveBeenCalledTimes(1);
    view.rerender(ui(api, { voice: "adam", engine: "fish-s2" }));
    await waitFor(() => expect(api.words).toHaveBeenCalledWith("b1", "fish-s2"));
  });

  it("keeps a draft while the panel is folded", async () => {
    await open(fake());
    type("Zarathustra", "Zarathoostra");
    fireEvent.click(screen.getByRole("button", { name: copy.words.headingCount(3) }));
    fireEvent.click(screen.getByRole("button", { name: copy.words.headingCount(3) }));
    expect(box("Zarathustra").value).toBe("Zarathoostra");
  });

  it("another sound stops this one", async () => {
    await open(fake());
    fireEvent.click(hear("Zarathustra"));
    await stopIn("Zarathustra");
    act(() => nowPlaying.play("voice:other"));
    expect(document.querySelector("audio")).toBeNull();
    expect(hear("Zarathustra").getAttribute("aria-pressed")).toBe("false");
    act(() => nowPlaying.stop());
  });

  it("a paid reader says what a clip costs, and says nothing when the cost is unknown", async () => {
    const paid = { engine: "openai" };
    const view = render(ui(fake({ words: async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: 0.002 }) }), paid));
    // a guest's note names no model (review I1)
    expect(await screen.findByText("Each clip with this reader costs under $0.01 from your allowance.")).toBeTruthy();
    expect(view.container.textContent).not.toContain("OpenAI");
    view.unmount();
    render(ui(fake({ words: async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: 0.02 }) }), paid));
    expect(await screen.findByText("Each clip with this reader costs about $0.02 from your allowance.")).toBeTruthy();
  });

  it("no cost line for a free reader, or when clip_usd is null", async () => {
    const view = render(ui(fake()));
    await screen.findByRole("button", { name: copy.words.headingCount(3) });
    expect(screen.queryByText(/costs/)).toBeNull();
    view.unmount();
    render(ui(fake({ words: async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: null }) }), { engine: "openai" }));
    await screen.findByRole("button", { name: copy.words.headingCount(3) });
    expect(screen.queryByText(/costs/)).toBeNull();
  });

  it("with no names it says so, and still adds", async () => {
    render(ui(fake({ words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }) })));
    fireEvent.click(await screen.findByRole("button", { name: copy.words.heading }));
    expect(screen.getByText(copy.words.none)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(copy.words.add), { target: { value: "Steiner" } });
    enter(screen.getByLabelText(copy.words.add));
    expect(row("Steiner")).toBeTruthy();
  });

  it("one polite live region speaks for the rows", async () => {
    let finish: (s: ClipState) => void = () => {};
    const api = fake({ clip: vi.fn(() => new Promise<ClipState>((r) => { finish = r; })) });
    await open(api);
    expect(document.querySelectorAll('[aria-live="polite"]')).toHaveLength(1);
    fireEvent.click(hear("Zarathustra"));
    await waitFor(() => expect(live().textContent).toBe(copy.words.making));
    await act(async () => finish(DONE));
    type("Golgotha", "Gol-goth-a");
    fireEvent.blur(box("Golgotha"));
    await waitFor(() => expect(live().textContent).toContain(copy.words.saved));
    expect(document.querySelectorAll('[aria-live="polite"]')).toHaveLength(1);
  });

  describe("a respelling in capitals", () => {
    it("draws a gentle note, and still saves and plays", async () => {
      const api = fake();
      await open(api);
      expect(screen.queryByText(copy.words.capsNote)).toBeNull();
      type("Zarathustra", "ZAH-rah-thoos-trah"); // what a person typed is kept as typed
      expect(within(row("Zarathustra")).getByText(copy.words.capsNote)).toBeTruthy();
      enter(box("Zarathustra"));
      await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b1", "Zarathustra", "ZAH-rah-thoos-trah", "yours"));
      await waitFor(() => expect(api.clip).toHaveBeenCalled());
    });
    it("is silent for mixed case and single capitals", async () => {
      await open(fake());
      for (const say of ["Zarathoostra", "Zah-rah-Thoos-trah", "Za-ra-thus-tra", "za-ra-thus-tra"]) {
        type("Zarathustra", say);
        expect(within(row("Zarathustra")).queryByText(copy.words.capsNote), say).toBeNull();
      }
    });
  });

  describe("taking your words with you", () => {
    const csv = () => new File(["word,say\r\nGolgotha,Gol-go-tha\r\n"], "words.csv", { type: "text/csv" });
    const fileBox = () => document.querySelector('input[type="file"]') as HTMLInputElement;
    const pick = (f: File) => fireEvent.change(fileBox(), { target: { files: [f] } });
    const statuses = () => screen.getAllByRole("status").map((el) => el.textContent);
    const REFUSED = { row: 3, word: "a=b", reason: "A word is letters, with ' - . or spaces between them." };

    it("the open section offers Download my words and Load words…", async () => {
      const api = fake();
      await open(api);
      const link = screen.getByRole("link", { name: copy.words.download });
      expect(link.getAttribute("href")).toBe("/api/v2/words/export?format=csv&book_id=b1");
      expect(api.wordsExport).toHaveBeenCalledWith("csv", "b1");
      expect(link.hasAttribute("download")).toBe(true);
      expect(fileBox().getAttribute("accept")).toBe(".csv,.pls,.xml,text/csv,application/pls+xml");
      expect(screen.getByRole("button", { name: copy.words.load })).toBeTruthy();
    });

    it("loading a file says what happened, lists what it couldn't read, and asks for the words again", async () => {
      const result = { added: 2, replaced: 0, kept: 1, refused: [REFUSED] };
      const importWords = vi.fn(async (_f: File, replace: boolean) => (replace ? { added: 0, replaced: 1, kept: 0, refused: [] } : result));
      const api = fake({ importWords });
      await open(api);
      const asked = api.words.mock.calls.length;
      const file = csv();
      pick(file);
      expect(importWords).toHaveBeenCalledWith(file, false);
      const said = copy.words.loaded(result);
      expect(said).toBe("Words loaded: 2 added, 1 kept as you had them, 1 couldn't be read.");
      await waitFor(() => expect(statuses()).toContain(said));
      await waitFor(() => expect(live().textContent).toBe(said));
      expect(screen.getByText("a=b: A word is letters, with ' - . or spaces between them.").className).toMatch(/text-destructive/);
      await waitFor(() => expect(api.words.mock.calls.length).toBeGreaterThan(asked));
      fireEvent.click(screen.getByRole("button", { name: "Use the file's way for that word" }));
      expect(importWords).toHaveBeenLastCalledWith(file, true);
      await waitFor(() => expect(statuses()).toContain("Words loaded: 0 added, 1 replaced."));
      expect(screen.queryByRole("button", { name: /Use the file's way/ })).toBeNull();
      expect(screen.queryByText(/a=b/)).toBeNull();
    });

    it("the owner on a guest's book downloads, loads and saves that guest's list, and says whose", async () => {
      const words = vi.fn(async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: 0, person: { id: "g1", name: "Gina" } }));
      const api = fake({ words });
      await open(api, { me: OWNER });
      expect(screen.getByRole("link", { name: "Download Gina's words" })).toBeTruthy();
      expect(api.wordsExport).toHaveBeenLastCalledWith("csv", "b1", "g1");
      expect(screen.queryByRole("link", { name: copy.words.download })).toBeNull();
      expect(screen.getByRole("button", { name: "Load words into Gina's list" })).toBeTruthy();
      const file = csv();
      pick(file);
      expect(api.importWords).toHaveBeenCalledWith(file, false, "g1");
      type("Zarathustra", "Zah-rah-thoos-trah");
      fireEvent.blur(box("Zarathustra"));
      expect(await within(row("Zarathustra")).findByText("Saved. Used for all of Gina's books.")).toBeTruthy();
      expect(api.putWord).toHaveBeenCalledWith("b1", "Zarathustra", "Zah-rah-thoos-trah", "yours");
    });

    it("a guest's own book, and the owner's own, keep the reader's own words", async () => {
      for (const [me, person] of [[GUEST, { id: "g1", name: "Gina" }], [OWNER, { id: "o1", name: "Olly" }]] as const) {
        const words = vi.fn(async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: 0, person }));
        const api = fake({ words });
        await open(api, { me });
        expect(screen.getByRole("link", { name: "Download my words" })).toBeTruthy();
        expect(api.wordsExport).toHaveBeenLastCalledWith("csv", "b1");
        expect(screen.getByRole("button", { name: "Load words…" })).toBeTruthy();
        const file = csv();
        pick(file);
        expect(api.importWords).toHaveBeenCalledWith(file, false);
        type("Zarathustra", "Zah-rah-thoos-trah");
        fireEvent.blur(box("Zarathustra"));
        expect(await within(row("Zarathustra")).findByText("Saved. Used for all your books.")).toBeTruthy();
        cleanup();
      }
    });

    it("says the words for a row with no word, and for several kept words", () => {
      expect(copy.words.refusedRow(6, "", "Type a word first.")).toBe("Row 6: Type a word first.");
      expect(copy.words.replaceKept(3)).toBe("Use the file's way for those 3 words");
    });

    it("a file the server refuses says so in its words; an unsaid failure says it couldn't", async () => {
      const bad = "This file isn't a word list. Use a CSV with the columns word, say, note, or a PLS file.";
      const importWords = vi.fn()
        .mockRejectedValueOnce(new ApiFailure(bad, 400))
        .mockRejectedValueOnce(new ApiFailure(copy.somethingWentWrong, 502, false));
      await open(fake({ importWords: importWords as unknown as Api["importWords"] }));
      pick(csv());
      expect((await screen.findByRole("alert")).textContent).toBe(bad);
      pick(csv());
      await waitFor(() => expect(screen.getByRole("alert").textContent).toBe(copy.words.loadFailed));
    });
  });

  describe("Edit as text, for the owner", () => {
    const edit = () => screen.findByRole("button", { name: copy.words.asText });
    const text = () => screen.getByRole("textbox", { name: copy.pron.raw }) as HTMLTextAreaElement;

    it("the owner edits the book's list as text; a guest can't", async () => {
      const api = fake();
      await open(api, { me: OWNER });
      fireEvent.click(await edit());
      await waitFor(() => expect(text().value).toBe("tomato = toh-may-toh\n# my note"));
      expect(api.getPronounce).toHaveBeenCalledWith("b1");
      cleanup();
      await open(fake(), { me: GUEST });
      expect(screen.queryByRole("button", { name: copy.words.asText })).toBeNull();
    });

    it("the text is saved when it loses the focus, and the words are asked again", async () => {
      const api = fake();
      await open(api, { me: OWNER });
      fireEvent.click(await edit());
      await waitFor(() => expect(text().value).toContain("tomato"));
      const asked = api.words.mock.calls.length;
      fireEvent.change(text(), { target: { value: "tomato = tuh-mah-toh" } });
      expect(api.putPronounce).not.toHaveBeenCalled();
      fireEvent.blur(text());
      await waitFor(() => expect(api.putPronounce).toHaveBeenCalledWith("b1", "tomato = tuh-mah-toh"));
      expect(await screen.findByText(copy.words.saved)).toBeTruthy();
      await waitFor(() => expect(api.words.mock.calls.length).toBeGreaterThan(asked));
    });

    it("a save still on its way for one book never lands on the next", async () => {
      type Out = { text: string; count: number; warnings: string[] };
      let answer: (p: Out) => void = () => {};
      const putPronounce = vi.fn((_b: string, _t: string) => new Promise<Out>((r) => { answer = r; }));
      const getPronounce = vi.fn(async (b: string) => ({ text: b === "b1" ? "tomato = toh-may-toh" : "neigh = nay", count: 1, warnings: [] as string[] }));
      const api = fake({ getPronounce, putPronounce });
      const view = await open(api, { me: OWNER });
      fireEvent.click(await edit());
      await waitFor(() => expect(text().value).toBe("tomato = toh-may-toh"));
      fireEvent.change(text(), { target: { value: "tomato = tuh-mah-toh" } });
      fireEvent.blur(text());
      await waitFor(() => expect(putPronounce).toHaveBeenCalledWith("b1", "tomato = tuh-mah-toh"));
      const asked = api.words.mock.calls.length;
      view.rerender(ui(api, { me: OWNER, bookId: "b2" }));
      await waitFor(() => expect(text().value).toBe("neigh = nay"));
      await waitFor(() => expect(api.words.mock.calls.slice(asked).some((c) => (c as unknown[])[0] === "b2")).toBe(true));
      const settled = api.words.mock.calls.length;
      answer({ text: "tomato = tuh-mah-toh", count: 1, warnings: [] }); // book one's answer arrives, after book two's words
      await new Promise((r) => setTimeout(r, 30));
      expect(text().value).toBe("neigh = nay");
      expect(screen.queryByText(copy.words.saved)).toBeNull();
      expect(putPronounce).toHaveBeenCalledTimes(1); // and nothing of book one is sent as book two's
      expect(api.words.mock.calls.length).toBe(settled); // the old answer makes the page ask for nothing
    });

    it("a failed save says so in the server's words", async () => {
      const putPronounce = vi.fn(async () => { throw new ApiFailure("That word is too long", 400); });
      await open(fake({ putPronounce }), { me: OWNER });
      fireEvent.click(await edit());
      await waitFor(() => expect(text().value).toContain("tomato"));
      fireEvent.change(text(), { target: { value: "x".repeat(300) + " = y" } });
      fireEvent.blur(text());
      const alert = await screen.findAllByRole("alert");
      expect(within(alert.at(-1)!).getByText("That word is too long")).toBeTruthy();
    });
  });
});
