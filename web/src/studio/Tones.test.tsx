import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { ClipState, EngineCaps, Me, ToneList, ToneTag } from "../api/types";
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
const DONE: ClipState = { clip_id: "c1", state: "done", url: "/api/v2/clips/c1/audio" };

function fake(items: ToneTag[], over: Partial<ToneList> = {}) {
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
  };
  return spies as unknown as Api & typeof spies;
}

const ui = (api: Api, engine = "fish-s2") =>
  <ApiProvider api={api}><Tones bookId="b1" engine={engine} voice="bella" me={ME} pollMs={10} /></ApiProvider>;

async function open(api: Api, n: number, engine?: string) {
  render(ui(api, engine));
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
    fireEvent.click(within(row("angry", "I'm")).getByRole("button", { name: copy.tones.notThis }));
    await screen.findByText(copy.tones.none);
    expect(api.toneAction).toHaveBeenCalledWith("b1", "dismiss", { chapter: 0, b: 1, at: 1, tag: "angry" });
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
    fireEvent.click(within(r).getByRole("button", { name: copy.tones.hearWithout }));
    await waitFor(() => expect(api.clip).toHaveBeenCalledTimes(2));
    const sent = api.clip.mock.calls.map((c) => (c as unknown as [{ tone: { with: boolean } }])[0].tone);
    expect(sent).toEqual([{ chapter: 0, b: 1, at: 1, tag: "angry", with: true }, { chapter: 0, b: 1, at: 1, tag: "angry", with: false }]);
  });

  it("says when the reader does not use a tag", async () => {
    await open(fake([tag({ used_here: false })]), 1, "fish-s2");
    expect(within(row("angry", "I'm")).getByText(copy.tones.notUsed("Fish S2"))).toBeTruthy();
  });

  it("changes nothing in a chapter whose text changed", async () => {
    await open(fake([], { stale: true }), 0);
    expect(screen.getByText(copy.tones.stale)).toBeTruthy();
    expect((screen.getByRole("button", { name: copy.tones.suggest }) as HTMLButtonElement).disabled).toBe(true);
  });
});
