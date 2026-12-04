import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider, Blocked, type Api } from "../api/client";
import type { ClipState, EngineCaps, Me, ToneList, ToneModel, ToneModelState, ToneTag } from "../api/types";
import { copy } from "../copy";
import { Tones } from "./Tones";

const FISH: EngineCaps = {
  name: "fish-s2", label: "Fish S2", local: true, paid: false, voice_kinds: ["bundled", "recorded"], speed: false,
  device: true, quality_check: true, ready: true, why: null,
};
const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [FISH], default_engine: "fish-s2", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 5 },
};
const tag = (over: Partial<ToneTag>): ToneTag => ({
  chapter: 0, b: 1, at: 1, tag: "angry", state: "suggested", by: "rules", why: "“indignantly”",
  before: "\"", after: "I'm not a serpent!\"", word: "I'm", used_here: true, ...over,
});
const list = (items: ToneTag[], over: Partial<ToneList> = {}): ToneList =>
  ({ chapter: 0, chapters: 1, title: "", stale: false, items, ...over });
const MODEL: ToneModel = { label: "Claude Sonnet 5.5", usd: 0.004, left: 0.42, why: null };
const DONE: ClipState = { clip_id: "c1", state: "done", url: "/api/v2/clips/c1/audio" };

function fake(items: ToneTag[], over: Partial<ToneList> = {}, engine = "fish-s2") {
  let now = items;
  const spies = {
    tones: vi.fn(async () => list(now, over)),
    suggestTones: vi.fn(async () => ({ added: 1 })),
    toneAction: vi.fn(async (_b: string, action: string) => {
      now = action === "accept" ? now.map((t) => ({ ...t, state: "used" as const, by: "" })) : [];
      return { ok: true };
    }),
    clip: vi.fn(async () => DONE),
    clipState: vi.fn(async () => DONE),
    cancelClip: vi.fn(async () => ({ clip_id: "c1", state: "cancelled" as const })),
    tonesModel: vi.fn(async (): Promise<ToneModel> => MODEL),
    startTonesModel: vi.fn(async () => undefined),
    tonesModelState: vi.fn(async (): Promise<ToneModelState> => ({ state: "done", message: "", stats: { suggested: 2 } })),
    cancelTonesModel: vi.fn(async () => undefined),
    tagVocabulary: vi.fn(async () => (engine === "cosyvoice3" ? { groups: [{ name: "sounds", tags: ["laugh", "sigh", "breath", "stress"] }], free: false } : { groups: [], free: true })),
    tagLines: vi.fn(async () => ({ lines: [] })),
  };
  return spies as unknown as Api & typeof spies;
}

const ui = (api: Api, engine = "fish-s2", ownBook = true) =>
  <ApiProvider api={api}><Tones bookId="b1" engine={engine} voice="bella" me={ME} ownBook={ownBook} pollMs={10} /></ApiProvider>;

async function open(api: Api, n: number, engine?: string, ownBook = true) {
  render(ui(api, engine, ownBook));
  fireEvent.click(await screen.findByRole("button", { name: n ? copy.tones.headingCount(n) : copy.tones.heading }));
}
const row = (t: string, w: string) => screen.getByRole("group", { name: copy.tones.rowLabel(t, w) });

afterEach(cleanup);

describe("Tones", () => {
  it("shows a suggestion as a chip in its sentence and uses it only when asked", async () => {
    const api = fake([tag({})]);
    await open(api, 1);
    const r = row("angry", "I'm");
    expect(r.dataset.state).toBe("suggested");
    expect(within(r).getByLabelText(copy.tones.chip("angry")).textContent).toBe("angry");
    expect(r.textContent).toContain("I'm not a serpent!");
    expect(api.toneAction).not.toHaveBeenCalled();
    fireEvent.click(within(r).getByRole("button", { name: copy.tones.use }));
    await waitFor(() => expect(row("angry", "I'm").dataset.state).toBe("used"));
    expect(api.toneAction).toHaveBeenCalledWith("b1", "accept", { chapter: 0, b: 1, at: 1, tag: "angry" });
    expect(within(row("angry", "I'm")).getByRole("button", { name: copy.tones.remove })).toBeTruthy();
  });

  it("turns a suggestion down", async () => {
    const api = fake([tag({})]);
    await open(api, 1);
    fireEvent.click(within(row("angry", "I'm")).getByRole("button", { name: copy.tones.moreFor("angry", "I'm") }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.tones.notThis, hidden: true }));
    await screen.findByText(copy.tones.none);
    expect(api.toneAction).toHaveBeenCalledWith("b1", "dismiss", { chapter: 0, b: 1, at: 1, tag: "angry" });
  });

  it("every row has at most three controls, a suggestion's ▶ labelled", async () => {
    await open(fake([tag({}), tag({ b: 4, at: 0, tag: "whisper", state: "used", by: "", word: "Hush", after: "Hush!" })]), 2);
    for (const r of [row("angry", "I'm"), row("whisper", "Hush")]) {
      expect(r.querySelectorAll("button, input, select, a[href]").length, r.outerHTML).toBeLessThanOrEqual(3);
    }
    expect(within(row("angry", "I'm")).getByText(copy.tones.withTag)).toBeTruthy(); // words beside ▶ from 640 px
  });

  it("a failed model run says so plainly, never the raw error", async () => {
    const api = fake([]);
    api.tonesModelState.mockResolvedValue({ state: "error", message: "KeyError: 'ANTHROPIC_API_KEY'", stats: {} });
    await open(api, 0);
    fireEvent.click(await screen.findByRole("button", { name: "Suggest with Claude Sonnet 5.5" }));
    expect(await screen.findByText(copy.tones.failed)).toBeTruthy();
    expect(screen.queryByText(/KeyError/)).toBeNull();
  });

  it("a model id that is no name reads as the book's model", () => {
    expect(copy.tones.modelLineFree("gemma4:31b-it-qat")).toBe("The book's model reads this chapter's lines of speech on this computer. Free.");
  });

  it("asks for suggestions for the chapter", async () => {
    const api = fake([]);
    await open(api, 0);
    fireEvent.click(screen.getByRole("button", { name: copy.tones.suggest }));
    await waitFor(() => expect(api.suggestTones).toHaveBeenCalledWith("b1", 0));
    await waitFor(() => expect(api.tones).toHaveBeenCalledTimes(2));
  });

  it("hears the sentence with the tag and without it", async () => {
    const api = fake([tag({})]);
    await open(api, 1);
    const r = row("angry", "I'm");
    fireEvent.click(within(r).getByRole("button", { name: copy.tones.hearWith("angry") }));
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(1));
    fireEvent.click(within(r).getByRole("button", { name: copy.tones.moreFor("angry", "I'm") }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.tones.hearWithout, hidden: true }));
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(2));
    const sent = api.clip.mock.calls.map((c) => (c as unknown as [{ tone: { with: boolean } }])[0].tone);
    expect(sent).toEqual([{ chapter: 0, b: 1, at: 1, tag: "angry", with: true }, { chapter: 0, b: 1, at: 1, tag: "angry", with: false }]);
  });

  it("says when the reader does not use a tag", async () => {
    await open(fake([tag({ used_here: false })]), 1, "fish-s2");
    // a guest's sentence says "this reader", never the trait as a name (review I2)
    expect(within(row("angry", "I'm")).getByText("Not used by this reader: it reads this line plain.")).toBeTruthy();
    expect(row("angry", "I'm").textContent).not.toContain("Most natural");
  });

  it("changes nothing in a chapter whose text changed", async () => {
    await open(fake([], { stale: true }), 0);
    expect(screen.getByText(copy.tones.stale)).toBeTruthy();
    expect((screen.getByRole("button", { name: copy.tones.suggest }) as HTMLButtonElement).disabled).toBe(true);
  });

  describe("the book's model (owner decision Q4)", () => {
    it("the book's owner sees Suggest with the model and its price", async () => {
      await open(fake([]), 0);
      expect(await screen.findByRole("button", { name: "Suggest with Claude Sonnet 5.5" })).toBeTruthy();
      expect(screen.getByText(/About \$0\.01 for this chapter, from your allowance \(\$0\.42 left\)\./)).toBeTruthy();
    });

    it("someone else's book has no model button", async () => {
      const api = fake([]);
      await open(api, 0, "fish-s2", false);
      expect(screen.getByRole("button", { name: copy.tones.suggest })).toBeTruthy();
      expect(screen.queryByRole("button", { name: /Suggest with/ })).toBeNull();
      expect(api.tonesModel).not.toHaveBeenCalled();
    });

    it("asking shows Asking and Stop, then reloads the list", async () => {
      const api = fake([]);
      let state: ToneModelState = { state: "running", message: "", stats: {} };
      api.tonesModelState.mockImplementation(async () => state);
      await open(api, 0);
      fireEvent.click(await screen.findByRole("button", { name: "Suggest with Claude Sonnet 5.5" }));
      await waitFor(() => expect(api.startTonesModel).toHaveBeenCalledWith("b1", 0));
      expect(await screen.findByRole("button", { name: "Asking Claude…" })).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: copy.tones.stopModel }));
      expect(api.cancelTonesModel).toHaveBeenCalledWith("b1");
      const before = api.tones.mock.calls.length;
      state = { state: "done", message: "", stats: { suggested: 2 } };
      await waitFor(() => expect(api.tones.mock.calls.length).toBeGreaterThan(before));
      await waitFor(() => expect(screen.getByText("2 tags suggested.")).toBeTruthy());
      expect(screen.getByRole("button", { name: "Suggest with Claude Sonnet 5.5" })).toBeTruthy();
    });

    it("over the cap shows the plain words and keeps the rules button", async () => {
      const OVER = "This chapter would cost about $0.03, and the markup spending cap has $0.01 left. Suggest tags still works, free, on this computer.";
      const api = fake([]);
      api.startTonesModel.mockRejectedValue(new Blocked([{ code: "over_cap", message: OVER, blocking: true, fix: null }]));
      await open(api, 0);
      fireEvent.click(await screen.findByRole("button", { name: "Suggest with Claude Sonnet 5.5" }));
      const note = await screen.findByText(OVER);
      expect(note.closest("[role=alert]")).toBeNull();
      expect(note.className).toContain("text-muted-foreground");
      expect((screen.getByRole("button", { name: copy.tones.suggest }) as HTMLButtonElement).disabled).toBe(false);
      expect(api.tonesModelState).not.toHaveBeenCalled();
    });

    it("a guest who owns the book reads no model's name: the server sends none (batch 1 re-check)", async () => {
      const api = fake([tag({ by: "model", why: "half thrilled", b: 1 })]);
      api.tonesModel.mockImplementation(async () => ({ ...MODEL, label: null }));
      let state: ToneModelState = { state: "running", message: "", stats: {} };
      api.tonesModelState.mockImplementation(async () => state);
      await open(api, 1);
      expect(await screen.findByText("Suggested by the book's model: half thrilled")).toBeTruthy();
      expect(screen.getByText(/^The book's model reads this chapter's lines of speech\. About \$0\.01/)).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Suggest with the book's model" }));
      expect(await screen.findByRole("button", { name: "Asking the book's model…" })).toBeTruthy();
      expect(document.body.textContent).not.toContain("Claude");
      state = { state: "done", message: "", stats: { suggested: 0 } };
    });

    it("a model suggestion says who suggested it", async () => {
      await open(fake([tag({ by: "model", why: "half thrilled", b: 1 }), tag({ by: "rules", why: "“to itself”", b: 2, tag: "sad", word: "Oh" })]), 2);
      expect(await screen.findByText("Suggested by Claude: half thrilled")).toBeTruthy();
      expect(screen.getByText("Suggested by the rules: “to itself”.")).toBeTruthy();
    });
  });

  describe("rows that follow the reader", () => {
    const COSY: EngineCaps = { ...FISH, name: "cosyvoice3", label: "CosyVoice 3" };
    const ui3 = (api: Api) => <ApiProvider api={api}><Tones bookId="b1" engine="cosyvoice3" voice="bella" me={{ ...ME, engines: [FISH, COSY] }} ownBook={false} pollMs={10} /></ApiProvider>;

    it("a dropped tag is struck through and says why", async () => {
      render(ui3(fake([tag({ state: "used", tag: "whisper", used_here: false })], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(1) }));
      const r = row("whisper", "I'm");
      expect(within(r).getByLabelText(copy.tones.chip("whisper")).className).toContain("line-through");
      expect(within(r).getByText(copy.tones.notUsed("this reader"))).toBeTruthy();
    });

    it("a CosyVoice 3 sound says it is the reader's own", async () => {
      render(ui3(fake([tag({ state: "used", tag: "laughing", used_here: true, own_sound: "laughter" })], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(1) }));
      expect(within(row("laughing", "I'm")).getByText("This reader reads this as its own laughter sound.")).toBeTruthy();
      expect(within(row("laughing", "I'm")).getByLabelText(copy.tones.chip("laughing")).className).not.toContain("line-through");
    });

    it("a direction written in the book says what the reader does with it, with no model's name", async () => {
      const typed = (t: string, used: boolean, given: string | null = null) =>
        tag({ state: "typed", tag: t, by: "", why: "", used_here: used, given, word: t === "pause" ? "Gently" : "our", at: t.length });
      render(ui3(fake([typed("soft tone", false), typed("whispering", true, "whisper"), typed("pause", true)], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(3) }));
      const soft = row("soft tone", "our");
      expect(within(soft).getByText("Written in the book. This reader has no tag for this, so it's left out, not read aloud.")).toBeTruthy();
      expect(within(soft).getByLabelText(copy.tones.chip("soft tone")).className).toContain("line-through");
      expect(within(row("whispering", "our")).getByText("Written in the book. This reader acts on it as “whisper”.")).toBeTruthy();
      expect(within(row("pause", "Gently")).getByText("Written in the book. This reader acts on it.")).toBeTruthy();
      cleanup();
      render(ui3(fake([{ ...typed("whispering", false), left_out: "poem" }, { ...typed("pause", false), left_out: "off" }], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(2) }));
      // a reader that has the tag says why it is left out all the same (review M3)
      expect(within(row("whispering", "our")).getByText(copy.tones.typedInPoem)).toBeTruthy();
      expect(within(row("pause", "Gently")).getByText(copy.tones.typedTagsOff)).toBeTruthy();
      cleanup();
      render(ui3(fake([typed("soft tone", false), typed("whispering", true, "whisper")], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(2) }));
      // the book's own text: nothing to use, turn down or remove
      for (const r of [row("soft tone", "our"), row("whispering", "our")]) expect(within(r).queryByRole("button")).toBeNull();
      expect(document.body.textContent).not.toMatch(/CosyVoice|Drama|Fish/);
    });

    it("a paired tag written in the book says it is left out and its words are read", async () => {
      render(ui3(fake([tag({ state: "typed", tag: "<whisper>…</whisper>", by: "", why: "", used_here: false, word: "Gently",
        at: 0, left_out: "reader", paired: true })], {}, "fish-drama3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(1) }));
      const r = row("<whisper>…</whisper>", "Gently");
      expect(within(r).getByText("Written in the book around these words. This reader leaves this tag out and reads the words.")).toBeTruthy();
      expect(within(r).getByLabelText(copy.tones.chip("<whisper>…</whisper>")).className).toContain("line-through");
      expect(document.body.textContent).not.toMatch(/CosyVoice|Drama|Fish/);
    });

    it("the reader note shows only when a tag is dropped", async () => {
      render(ui3(fake([tag({ state: "used", tag: "laughing", used_here: true })], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(1) }));
      expect(screen.queryByRole("note")).toBeNull();
      cleanup();
      render(ui3(fake([tag({ state: "used", tag: "whisper", used_here: false })], {}, "cosyvoice3")));
      fireEvent.click(await screen.findByRole("button", { name: copy.tones.headingCount(1) }));
      // a guest's note names no model (review 2026-12-03); the owner's is CosyVoice 3's own
      expect(screen.getByRole("note").textContent).toBe("This reader acts on laugh, sigh, breath and stress. Another reader acts on more: try another reader in Voice to hear the difference.");
      cleanup();
      await open(fake([tag({ used_here: false })]), 1, "fish-s2");
      expect(screen.queryByRole("note")).toBeNull(); // Fish S2 takes any words: nothing to say about the reader
    });
  });
});
