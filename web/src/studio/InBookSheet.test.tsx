import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { ClipBody, ClipState, SayChoice, WordItem, WordUses } from "../api/types";
import { copy } from "../copy";
import { InBookSheet } from "./InBookSheet";
import { nowPlaying } from "./nowPlaying";

const ITEM: WordItem = { word: "Hephaestus", count: 5, say: "", from: null, heard: false };
const USES: WordUses = {
  total: 5,
  uses: [
    { id: "c0.b1.0", chapter: 0, lead: "", before: "Then, when the fire was lit, ", word: "Hephaestus", after: " went down to the forge." },
    { id: "c1.b4.12", chapter: 1, lead: "", before: "The gods laughed at ", word: "Hephaestus's", after: " limp." },
    { id: "c2.b0.0", chapter: 2, lead: "It was late.", before: "", word: "Hephaestus", after: " slept." },
  ],
  choose_in: "c1.b4.12",
};
const CHOICES: SayChoice[] = [
  { say: "hih-fee-stuhs", phonemes: "HH IH0 F IY1 S T AH0 S", hint: "fee rhymes with see", loud: "fee" },
  { say: "heh-fee-stuhs", phonemes: "HH EH0 F IY1 S T AH0 S", hint: "", loud: "fee" },
  { say: "hef-ee-stuhs", phonemes: "HH EH1 F IY0 S T AH0 S", hint: "", loud: "hef" },
];
const MORE: SayChoice[] = [{ say: "hih-fay-stuhs", phonemes: "HH IH0 F EY1 S T AH0 S", hint: "", loud: "fay" }];
const DONE = (id: string): ClipState => ({ clip_id: id, state: "done", url: `/api/v2/clips/${id}/audio` });

function fake(extra: Partial<Api> = {}) {
  let n = 0;
  const spies = {
    wordUses: vi.fn(async () => USES),
    wordChoices: vi.fn(async () => ({ choices: CHOICES })),
    wordMore: vi.fn(async () => ({ choices: MORE })),
    wordChips: vi.fn(async () => ({
      syllables: [{ text: "hih", vowel: "IH", sounds: [{ say: "ee", value: "IY", as_in: "see" }] },
        { text: "fee", vowel: "IY", sounds: [{ say: "ay", value: "EY", as_in: "day" }] },
        { text: "stuhs", vowel: "AH", sounds: [{ say: "i", value: "IH", as_in: "sit" }] }],
      stress: 1, say: "hih-fee-stuhs", phonemes: "HH IH0 F IY1 S T AH0 S", hint: "",
    })),
    wordBuild: vi.fn(async () => ({
      syllables: [{ text: "hih", vowel: "IH", sounds: [] }, { text: "fee", vowel: "IY", sounds: [] }, { text: "stuhs", vowel: "AH", sounds: [] }],
      stress: 0, say: "hih-fee-stuhs", phonemes: "HH IH1 F IY0 S T AH0 S", hint: "",
    })),
    clip: vi.fn(async (_b: ClipBody) => DONE(`c${++n}`)),
    clipState: vi.fn(async (id: string) => DONE(id)),
    cancelClip: vi.fn(async (id: string) => ({ clip_id: id, state: "cancelled" as const })),
    putWord: vi.fn(async (_b: string, w: string, say: string, scope: "yours" | "book", phonemes?: string) =>
      ({ ...ITEM, word: w, say, from: scope, tuned: Boolean(phonemes), warnings: [] as string[], remake: null })),
  };
  return { ...spies, ...extra } as unknown as Api & typeof spies;
}

async function sheet(api: Api, over: Partial<Parameters<typeof InBookSheet>[0]> = {}) {
  const props = { bookId: "b1", item: ITEM, engine: "cosyvoice3", voice: "bella", pollMs: 10, onSaved: vi.fn(),
    announce: vi.fn(), onClose: vi.fn(), ...over };
  render(<ApiProvider api={api}><InBookSheet {...props} /></ApiProvider>);
  await screen.findByRole("dialog", { hidden: true });
  return props;
}
const dialog = () => screen.getByRole("dialog", { hidden: true });
const choice = (name: string) => within(dialog()).getByRole("radio", { hidden: true, name: new RegExp(name) });

afterEach(() => { cleanup(); nowPlaying.stop(); });

describe("InBookSheet", () => {
  it("asks for every sentence ahead once when it opens, and ▶ plays one from what was made", async () => {
    const api = fake();
    await sheet(api);
    await within(dialog()).findByText("Hephaestus's");
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(3));
    const asked = api.clip.mock.calls.map(([b]) => b);
    expect(asked.map((b) => b.use)).toEqual(USES.uses.map((u) => u.id));
    expect(asked.every((b) => b.ahead === true && b.say === null && b.word === "Hephaestus")).toBe(true);
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.hearSentence(2) }));
    await waitFor(() => expect(document.querySelector("audio")?.getAttribute("src")).toBe("/api/v2/clips/c2/audio"));
    expect(api.clip).toHaveBeenCalledTimes(3);
  });

  it("▶ on a sentence still being made ahead joins that clip instead of cancelling it", async () => {
    let n = 0;
    const api = fake({
      clip: vi.fn(async (b: ClipBody) => (b.ahead ? { clip_id: `e${++n}`, state: "making" as const } : DONE("e1"))),
      clipState: vi.fn(async (id: string) => ({ clip_id: id, state: "making" as const })),
    });
    await sheet(api);
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(3));
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.hearSentence(1) }));
    await waitFor(() => expect(document.querySelector("audio")?.getAttribute("src")).toBe("/api/v2/clips/e1/audio"));
    expect(api.cancelClip).not.toHaveBeenCalledWith("e1");
    expect(api.clip.mock.calls[3]![0]).toMatchObject({ use: USES.uses[0]!.id });
    expect(api.clip.mock.calls[3]![0].ahead).toBeUndefined();
  });

  it("a clip asked ahead that the studio skips is no failure", async () => {
    const api = fake({ clip: vi.fn(async (b: ClipBody) => (b.ahead ? { clip_id: "", state: "skipped" as const } : DONE("p1"))) });
    await sheet(api);
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(3));
    expect(dialog().textContent).not.toMatch(/Couldn|lot of clips/);
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.hearSentence(2) }));
    await waitFor(() => expect(document.querySelector("audio")?.getAttribute("src")).toBe("/api/v2/clips/p1/audio"));
  });

  it("As written comes first and always; the word alone plays as written at the top", async () => {
    const api = fake();
    await sheet(api);
    await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(CHOICES[0]!.say) });
    const names = within(dialog()).getAllByRole("radio", { hidden: true }).map((r) => r.getAttribute("aria-label") ?? r.closest("label")?.textContent);
    expect(names[0]).toContain(copy.words.inBook.asWritten);
    expect(names).toHaveLength(4);
    expect(within(dialog()).getByRole("button", { hidden: true, name: copy.words.hear("Hephaestus") }).className).toMatch(/(^|\s)size-11(\s|$)/);
  });

  it("More like this sends the pick and everything heard, and never asks for a sound by name", async () => {
    const api = fake();
    await sheet(api);
    fireEvent.click(await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(CHOICES[1]!.say) }));
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.moreLike }));
    await waitFor(() => expect(api.wordMore).toHaveBeenCalledWith("b1", "Hephaestus", CHOICES[1]!.phonemes,
      CHOICES.map((c) => c.phonemes)));
    expect(await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(MORE[0]!.say) })).toBeTruthy();
    expect(choice(copy.words.inBook.asWritten)).toBeTruthy();
    expect(dialog().textContent).not.toMatch(/HH|IY1|phoneme/);
  });

  it("Use this saves the respelling with how it sounds", async () => {
    const api = fake();
    const props = await sheet(api);
    fireEvent.click(await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(CHOICES[0]!.say) }));
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.useThis }));
    await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b1", "Hephaestus", CHOICES[0]!.say, "yours", CHOICES[0]!.phonemes));
    expect(props.onSaved).toHaveBeenCalled();
    expect(props.announce).toHaveBeenCalledWith(copy.words.inBook.saved("Hephaestus", CHOICES[0]!.say));
  });

  it("readings that differ only in loudness say which part is loud, and no two rows are the same", async () => {
    const twins: SayChoice[] = [
      { say: "yoo-rih-dih-see", phonemes: "Y UH0 R IH1 D IH0 S IY0", hint: "", loud: "rih" },
      { say: "yoo-rih-dih-see", phonemes: "Y UH0 R IH0 D IH1 S IY0", hint: "", loud: "dih" },
      { say: "yoo-rih-dih-see", phonemes: "Y UH0 R IH0 D IH1 S IY2", hint: "", loud: "dih" },
    ];
    await sheet(fake({ wordChoices: vi.fn(async () => ({ choices: twins })) }));
    await within(dialog()).findByText(copy.words.inBook.loudOn("rih"));
    expect(within(dialog()).getByText(copy.words.inBook.loudOn("dih"))).toBeTruthy();
    expect(within(dialog()).getAllByRole("radio", { hidden: true })).toHaveLength(3); // as written and the two told apart
    expect(dialog().textContent).not.toMatch(/ˈ|IH1/); // no stress mark, no sounds
  });

  it("a saved pick isn't offered again, and Your way now says its loud part when a choice looks like it", async () => {
    const twin: SayChoice = { say: "hih-fee-stuhs", phonemes: "HH IH1 F IY0 S T AH0 S", hint: "", loud: "hih" };
    const api = fake({ wordChoices: vi.fn(async () => ({ choices: [twin] })) });
    await sheet(api, { item: { ...ITEM, say: "hih-fee-stuhs", from: "yours", tuned: true, phonemes: "HH IH0 F IY1 S T AH0 S", loud: "fee" } });
    await waitFor(() => expect(api.wordChoices).toHaveBeenCalledWith("b1", "Hephaestus", "HH IH0 F IY1 S T AH0 S"));
    expect(await within(dialog()).findByText(copy.words.inBook.loudOn("hih"))).toBeTruthy();
    expect(within(dialog()).getByText(copy.words.inBook.loudOn("fee"))).toBeTruthy();
  });

  it("a word set by sound alone is offered as it is now without showing its sounds", async () => {
    await sheet(fake(), { item: { ...ITEM, say: "", from: "book", tuned: true, by_sound: true, phonemes: "HH IH0 F IY1 S T AH0 S" } });
    expect(await within(dialog()).findByText(copy.words.inBook.yourWay(copy.words.setBySound))).toBeTruthy();
    expect(dialog().textContent).not.toMatch(/IY1|HH /);
  });

  it("Use this says Saved on screen and picks the saved way", async () => {
    const api = fake();
    await sheet(api);
    fireEvent.click(await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(CHOICES[1]!.say) }));
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.useThis }));
    expect(await within(dialog()).findByText(copy.words.inBook.saved("Hephaestus", CHOICES[1]!.say))).toBeTruthy();
  });

  it("the ▶ by the title says it plays the word as written", async () => {
    await sheet(fake());
    const top = within(dialog()).getByRole("button", { hidden: true, name: copy.words.hear("Hephaestus") });
    expect(top.parentElement!.textContent).toContain(copy.words.inBook.asWritten);
  });

  it("on a phone the sentences after the first fold, so the choices are in view", async () => {
    await sheet(fake());
    const more = await within(dialog()).findByRole("button", { hidden: true, name: copy.words.inBook.moreSentences(2) });
    const items = () => dialog().querySelectorAll("ol > li");
    expect(items()[0]!.className).not.toMatch(/max-sm:hidden/);
    expect(items()[1]!.className).toMatch(/max-sm:hidden/);
    fireEvent.click(more);
    expect(items()[1]!.className).not.toMatch(/max-sm:hidden/);
  });

  it("▶ beside a choice plays the sentence the saved entry would change", async () => {
    const api = fake();
    await sheet(api);
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(3));
    const hear = await within(dialog()).findByRole("button", { hidden: true, name: copy.words.inBook.hearWay(CHOICES[2]!.say) });
    fireEvent.click(hear);
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(4));
    expect(api.clip.mock.calls[3]![0]).toMatchObject({ use: USES.choose_in, say: CHOICES[2]!.say, phonemes: CHOICES[2]!.phonemes });
    expect(api.clip.mock.calls[3]![0].ahead).toBeUndefined();
  });

  it("a word picked by ear before plays as saved, sounds and all", async () => {
    const api = fake();
    await sheet(api, { item: { ...ITEM, say: "hih-fee-stuhs", from: "yours", tuned: true, phonemes: "HH IH0 F IY1 S T AH0 S" } });
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(3));
    expect(api.clip.mock.calls[0]![0]).toMatchObject({ say: "hih-fee-stuhs", phonemes: "HH IH0 F IY1 S T AH0 S", ahead: true });
    expect(choice(copy.words.inBook.yourWay("hih-fee-stuhs")).getAttribute("aria-checked") ?? (choice(copy.words.inBook.yourWay("hih-fee-stuhs")) as HTMLInputElement).checked).toBeTruthy();
  });

  it("Fine-tune is folded until pressed, then moves the loud part", async () => {
    const api = fake();
    await sheet(api);
    fireEvent.click(await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(CHOICES[0]!.say) }));
    expect(within(dialog()).queryByRole("button", { hidden: true, name: copy.words.inBook.makeLoud("hih") })).toBeNull();
    expect(api.wordChips).not.toHaveBeenCalled();
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.fineTune }));
    fireEvent.click(await within(dialog()).findByRole("button", { hidden: true, name: copy.words.inBook.makeLoud("hih") }));
    await waitFor(() => expect(api.wordBuild).toHaveBeenCalledWith("b1", "Hephaestus", CHOICES[0]!.phonemes, 0, {}));
    expect(await within(dialog()).findByRole("radio", { hidden: true, name: new RegExp(copy.words.inBook.yourTuning("hih-fee-stuhs")) })).toBeTruthy();
    // Fine-tune has its own ▶, where the person tapped
    fireEvent.click(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.hearTuning }));
    await waitFor(() => expect(api.clip.mock.calls.some(([b]) => b.phonemes === "HH IH1 F IY0 S T AH0 S" && b.ahead === undefined)).toBe(true));
  });

  it("a word the book never uses still offers the choices, played in a short sentence", async () => {
    const api = fake({ wordUses: vi.fn(async () => ({ uses: [], total: 0, choose_in: "say" })) });
    await sheet(api);
    expect(await within(dialog()).findByText(copy.words.inBook.notUsed)).toBeTruthy();
    fireEvent.click(await within(dialog()).findByRole("button", { hidden: true, name: copy.words.inBook.hearWay(CHOICES[0]!.say) }));
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(1));
    expect(api.clip.mock.calls[0]![0].use).toBe("say");
  });

  it("a book the studio can't choose by ear for says why, and the sentences still play", async () => {
    const why = "Choosing by ear works for English words for now.";
    const api = fake({ wordChoices: vi.fn(async () => { throw new ApiFailure(why, 409); }) as Api["wordChoices"] });
    await sheet(api);
    expect(await within(dialog()).findByText(why)).toBeTruthy();
    expect(within(dialog()).getByRole("button", { hidden: true, name: copy.words.inBook.hearSentence(1) })).toBeTruthy();
  });
});
