import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { ClipState, TagLine, TagVocabulary } from "../api/types";
import { copy } from "../copy";
import { AddTag } from "./AddTag";

const FISH: TagVocabulary = {
  groups: [{ name: "said", tags: ["whisper", "excited", "shouting", "sad"] }, { name: "sounds", tags: ["sigh", "laughing", "chuckle"] }],
  free: true,
};
const COSY: TagVocabulary = { groups: [{ name: "sounds", tags: ["laugh", "sigh", "breath", "stress"] }], free: false };
const SLEEPY: TagLine = {
  b: 1, start: 0, text: "for the hot day made her feel very sleepy and stupid",
  words: ["for", "the", "hot", "day", "made", "her", "feel", "very", "sleepy"].map((word, i) => ({ at: 100 + i * 10, word })),
};
const DINAH: TagLine = { b: 2, start: 5, text: "and was just saying to herself, very earnestly", words: [{ at: 5, word: "and" }] };
const DONE: ClipState = { clip_id: "c1", state: "done", url: "/api/v2/clips/c1/audio" };

function fake(vocab: TagVocabulary = FISH) {
  const spies = {
    tagVocabulary: vi.fn(async () => vocab),
    tagLines: vi.fn(async () => ({ lines: [SLEEPY, DINAH] })),
    toneAction: vi.fn(async () => ({ ok: true })),
    clip: vi.fn(async () => DONE),
    clipState: vi.fn(async () => DONE),
    cancelClip: vi.fn(async () => ({ clip_id: "c1", state: "cancelled" as const })),
  };
  return spies as unknown as Api & typeof spies;
}

afterEach(cleanup);

async function openSheet(api: Api, engine = "fish-s2", onAdded = vi.fn()) {
  render(<ApiProvider api={api}><AddTag bookId="b1" chapter={0} engine={engine} voice="bella" onAdded={onAdded} pollMs={10} /></ApiProvider>);
  fireEvent.click(screen.getByRole("button", { name: copy.tones.addTag, hidden: true }));
  await screen.findByRole("dialog", { hidden: true });
  return onAdded;
}

async function findLine(api: Api & { tagLines: ReturnType<typeof vi.fn> }) {
  fireEvent.change(screen.getByRole("textbox", { name: copy.tones.searchLabel, hidden: true }), { target: { value: "very sleepy" } });
  await waitFor(() => expect(api.tagLines).toHaveBeenCalledWith("b1", 0, "very sleepy"));
  return screen.findByRole("radiogroup", { name: copy.tones.linesLabel, hidden: true });
}

describe("AddTag", () => {
  it("finding a line, a word and a tag adds it", async () => {
    const api = fake();
    const onAdded = await openSheet(api);
    const add = () => screen.getByRole("button", { name: /^Add (the tag|“)/, hidden: true });
    expect(add().getAttribute("aria-disabled")).toBe("true");
    const lines = await findLine(api);
    const [first, second] = within(lines).getAllByRole("radio", { hidden: true }) as [HTMLElement, HTMLElement];
    expect(within(first).getByText("very sleepy").tagName).toBe("STRONG");
    fireEvent.click(first);
    expect(first.getAttribute("aria-checked")).toBe("true");
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(second.getAttribute("aria-checked")).toBe("true");
    expect(second.tabIndex).toBe(0); // the roving stop moves with the choice (jsdom keeps focus out of a closed <dialog>)
    expect(first.tabIndex).toBe(-1);
    fireEvent.keyDown(second, { key: "ArrowUp" });
    expect(first.getAttribute("aria-checked")).toBe("true");
    const words = screen.getByRole("radiogroup", { name: copy.tones.pickWord, hidden: true });
    fireEvent.click(within(words).getByRole("radio", { name: "made", hidden: true }));
    fireEvent.keyDown(within(words).getByRole("radio", { name: "made", hidden: true }), { key: "ArrowRight" });
    const her = within(words).getByRole("radio", { name: "her", hidden: true });
    expect(her.getAttribute("aria-checked")).toBe("true");
    expect(her.tabIndex).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "sad", hidden: true }));
    expect(add().textContent).toBe("Add “sad” before “her”");
    expect(add().getAttribute("aria-disabled")).toBeNull();
    fireEvent.click(add());
    await waitFor(() => expect(api.toneAction).toHaveBeenCalledWith("b1", "add", { chapter: 0, b: 1, at: 150, tag: "sad", engine: "fish-s2" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    expect(onAdded).toHaveBeenCalledWith("sad", "her");
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: copy.tones.addTag, hidden: true })));
  });

  it("free words only for Fish S2", async () => {
    const api = fake(COSY);
    await openSheet(api, "cosyvoice3");
    await screen.findByRole("button", { name: "laugh", hidden: true });
    expect(screen.queryByPlaceholderText(copy.tones.ownPlaceholder)).toBeNull();
    expect(screen.queryByText(copy.tones.fishOnly)).toBeNull();
    expect(screen.queryByRole("button", { name: "whisper", hidden: true })).toBeNull();
  });

  it("own words and chips exclude each other", async () => {
    await openSheet(fake());
    const sad = await screen.findByRole("button", { name: "sad", hidden: true });
    fireEvent.click(sad);
    expect(sad.getAttribute("aria-pressed")).toBe("true");
    const own = screen.getByPlaceholderText(copy.tones.ownPlaceholder);
    fireEvent.change(own, { target: { value: "half asleep" } });
    expect(sad.getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByText("11 / 80")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "whisper", hidden: true }));
    expect((own as HTMLInputElement).value).toBe("");
    expect(screen.getByRole("button", { name: "whisper", hidden: true }).getAttribute("aria-pressed")).toBe("true");
  });

  it("hears the line with the tag before adding it, and nothing before a click", async () => {
    const api = fake();
    await openSheet(api);
    const lines = await findLine(api);
    fireEvent.click(within(lines).getAllByRole("radio", { hidden: true })[0]!);
    fireEvent.click(within(screen.getByRole("radiogroup", { name: copy.tones.pickWord, hidden: true })).getByRole("radio", { name: "her", hidden: true }));
    fireEvent.click(screen.getByRole("button", { name: "sigh", hidden: true }));
    expect(api.clip).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: copy.tones.hearTag, hidden: true }));
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(1));
    const body = (api.clip.mock.calls[0] as unknown as [{ tone: unknown; engine: string }])[0];
    expect(body.tone).toEqual({ chapter: 0, b: 1, at: 150, tag: "sigh", with: true });
  });
});
