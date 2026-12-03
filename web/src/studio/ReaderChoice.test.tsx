import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { ClipState, EngineCaps, Me, ReaderPick } from "../api/types";
import { copy } from "../copy";
import { ReaderChoice } from "./ReaderChoice";

const BASE: EngineCaps = {
  name: "voxcpm2", label: "VoxCPM2", local: true, paid: false, voice_kinds: ["bundled"],
  speed: true, device: false, quality_check: true, ready: true, why: null,
};
const VOX = BASE;
const COSY: EngineCaps = { ...BASE, name: "cosyvoice3", label: "CosyVoice 3" };
const DRAMA: EngineCaps = {
  ...BASE, name: "fish-drama3", label: "Fish Drama 3", attribution: "Built with Fish Audio",
  guests: "guest-with-terms", terms: { id: "fish-community", accepted: false },
};
const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [VOX, COSY, DRAMA], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 0, period: "month", left: 0 },
};
const LINE = "The rain came down all through the night and into the grey morning. Nobody in the house wanted to go out.";
const PICK: ReaderPick = {
  pick: { engine: "voxcpm2", why: "order" },
  readers: [{ engine: "voxcpm2", terms: "none" }, { engine: "cosyvoice3", terms: "none" }],
  line: LINE,
};
const done = (id: string, cached = false): ClipState => ({ clip_id: id, state: "done", url: `/api/v2/clips/${id}/audio`, cached });

/** A clip lane that makes each clip on the next look: "making" when asked, "done" when polled. */
function lane() {
  const asked: string[] = [];
  const clip = vi.fn(async (body: { engine: string }) => { asked.push(body.engine); return { clip_id: body.engine, state: "making" } as ClipState; });
  const clipState = vi.fn(async (id: string) => done(id));
  const cancelClip = vi.fn(async (id: string) => ({ clip_id: id, state: "cancelled" }) as ClipState);
  return { asked, clip, clipState, cancelClip };
}

function show(extra: Partial<Api> = {}, props: Partial<Parameters<typeof ReaderChoice>[0]> = {}) {
  const onEngine = vi.fn();
  const onTermsAccepted = vi.fn();
  const api = { terms: vi.fn(), acceptTerms: vi.fn(), ...lane(), ...extra } as unknown as Api;
  const view = render(
    <ApiProvider api={api}>
      <ReaderChoice me={ME} bookId="b1" voice="bella" engine="voxcpm2" pick={PICK} studioPicked onEngine={onEngine}
        onTermsAccepted={onTermsAccepted} pollMs={5} {...props} />
    </ApiProvider>,
  );
  return { api: api as unknown as ReturnType<typeof lane> & Api, onEngine, onTermsAccepted, view };
}

const tryAnother = () => fireEvent.click(screen.getByRole("button", { name: copy.readers.tryAnother }));

describe("ReaderChoice", () => {
  it("shows the pick's trait and its line, and no model name until Details opens", () => {
    const { view } = show();
    expect(screen.getByText("Reader: Closest to the chosen voice")).toBeTruthy(); // the chosen voice is often a stock one, not "yours"
    expect(screen.queryByText(/your voice/i)).toBeNull();
    expect(screen.getByText("Picked for you: closest to the voice you chose.")).toBeTruthy();
    const details = view.container.querySelector("details")!;
    expect(details.open).toBe(false);
    expect(within(details).getByText(copy.readers.details)).toBeTruthy();
    // the names are only inside the closed Details
    const outside = view.container.cloneNode(true) as HTMLElement;
    outside.querySelector("details")!.remove();
    expect(outside.textContent).not.toMatch(/VoxCPM2|CosyVoice/);
    expect(details.textContent).toContain("Closest to the chosen voice: VoxCPM2");
    expect(details.textContent).toContain("Clear and steady: CosyVoice 3");
  });

  it("says why for a dialogue pick, and nothing once the guest chose the reader", () => {
    const dialogue = { ...PICK, pick: { engine: "fish-drama3", why: "dialogue" as const } };
    const first = show({}, { pick: dialogue, engine: "fish-drama3" });
    expect(screen.getByText("Picked for you: good with lots of dialogue.")).toBeTruthy();
    first.view.unmount();
    show({}, { studioPicked: false, engine: "cosyvoice3" });
    expect(screen.queryByText(/Picked for you/)).toBeNull();
    expect(screen.getByText(copy.readers.reader("Clear and steady"))).toBeTruthy();
  });

  it("Try another reader makes the cards one after another and plays nothing unasked", async () => {
    let finish: (c: ClipState) => void = () => {};
    const { api, view } = show({ clipState: vi.fn((id: string) => id === "voxcpm2" ? new Promise<ClipState>((r) => { finish = r; }) : Promise.resolve(done(id))) });
    tryAnother();
    expect(screen.getByText(LINE, { exact: false })).toBeTruthy();
    await waitFor(() => expect(screen.getByText(copy.readers.making(1, 2))).toBeTruthy());
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    expect(api.asked).toEqual(["voxcpm2"]); // the second waits for the first
    expect(screen.queryByRole("heading", { name: "Clear and steady" })).toBeNull(); // its card is not shown yet
    await act(async () => finish(done("voxcpm2")));
    await waitFor(() => expect(api.asked).toEqual(["voxcpm2", "cosyvoice3"]));
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    expect(screen.getByRole("heading", { name: "Clear and steady" })).toBeTruthy();
    expect(view.container.querySelector("audio")).toBeNull();
  });

  it("a card plays only when its play button is pressed", async () => {
    const { view } = show();
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    expect(view.container.querySelector("audio")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.readers.play("Clear and steady") }));
    expect(view.container.querySelector("audio")?.getAttribute("src")).toBe("/api/v2/clips/cosyvoice3/audio");
    expect(view.container.querySelectorAll("audio")).toHaveLength(1);
  });

  it("reopening shows the made cards at once; a new page gets them from the studio's cache", async () => {
    const first = show();
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: copy.readers.close }));
    tryAnother();
    expect(screen.getByText(copy.readers.allReady)).toBeTruthy(); // nothing is made again
    expect(first.api.clip).toHaveBeenCalledTimes(2);
    first.view.unmount();
    // a new page: the studio answers each from its cache, made already
    const { api } = show({ clip: vi.fn(async (body: { engine: string }) => done(body.engine, true)) });
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    expect(api.clip).toHaveBeenCalledTimes(2);
    expect(api.clipState).not.toHaveBeenCalled();
    expect(api.clip).toHaveBeenCalledWith({ book_id: "b1", word: "", say: null, engine: "cosyvoice3", voice: "bella", sample: true });
  });

  it("Use this reader applies it", async () => {
    const { onEngine } = show();
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    const vox = screen.getByRole("heading", { name: "Closest to the chosen voice" }).closest("li")!;
    expect(within(vox).getByText(copy.readers.inUse)).toBeTruthy();
    const cosy = screen.getByRole("heading", { name: "Clear and steady" }).closest("li")!;
    fireEvent.click(within(cosy).getByRole("button", { name: copy.readers.use }));
    expect(onEngine).toHaveBeenCalledWith("cosyvoice3");
  });

  it("a reader whose terms are due shows its licence step; accepting unlocks its sample, choosing it stays a click", async () => {
    const withDrama = { ...PICK, readers: [...PICK.readers, { engine: "fish-drama3", terms: "due" as const }] };
    const terms = { id: "fish-community", name: "Fish Audio Community License", version: "1", sha256: "abc", readers: ["Fish Drama 3"], text: "TEXT", notice: "", accepted: false, accepted_at: null };
    const acceptTerms = vi.fn(async () => ({ id: "fish-community", accepted: true, accepted_at: "2026-12-03T00:00:00Z" }));
    const { api, onEngine, onTermsAccepted } = show({ terms: vi.fn(async () => terms), acceptTerms } as unknown as Partial<Api>, { pick: withDrama });
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.termsFirst)).toBeTruthy());
    expect(api.asked).toEqual(["voxcpm2", "cosyvoice3"]); // no clip for a reader whose terms are due
    fireEvent.click(screen.getByRole("button", { name: copy.readers.readTerms }));
    const accept = await screen.findByRole("button", { name: copy.terms.accept, hidden: true });
    await waitFor(() => expect((accept as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(accept);
    await waitFor(() => expect(acceptTerms).toHaveBeenCalledWith("fish-community", "abc"));
    await waitFor(() => expect(onTermsAccepted).toHaveBeenCalled());
    await waitFor(() => expect(api.asked).toEqual(["voxcpm2", "cosyvoice3", "fish-drama3"])); // now it can be heard
    expect(onEngine).not.toHaveBeenCalled(); // the guest hasn't heard it yet: the reader stays as it was
    const drama = (await screen.findByRole("heading", { name: "Most expressive (slower)" })).closest("li")!;
    fireEvent.click(await within(drama).findByRole("button", { name: copy.readers.use }));
    expect(onEngine).toHaveBeenCalledWith("fish-drama3");
  });

  it("a new voice while the panel is open makes the cards for it, and the old voice's come back with it", async () => {
    const asked: string[] = [];
    const clip = vi.fn(async (b: { engine: string; voice: string }) => { asked.push(`${b.engine}@${b.voice}`); return done(`${b.engine}-${b.voice}`); });
    const api = { ...lane(), clip, terms: vi.fn(), acceptTerms: vi.fn() } as unknown as Api;
    const ui = (voice: string, pick: ReaderPick) => (
      <ApiProvider api={api}>
        <ReaderChoice me={ME} bookId="b1" voice={voice} engine="voxcpm2" pick={pick} studioPicked onEngine={() => {}} pollMs={5} />
      </ApiProvider>
    );
    const view = render(ui("bella", PICK));
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    view.rerender(ui("adam", { ...PICK })); // App asks again for the new voice: a new pick object
    await waitFor(() => expect(asked).toEqual(["voxcpm2@bella", "cosyvoice3@bella", "voxcpm2@adam", "cosyvoice3@adam"]));
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    expect(screen.getByRole("heading", { name: "Clear and steady" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Closest to the chosen voice" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.readers.play("Clear and steady") }));
    expect(view.container.querySelector("audio")?.getAttribute("src")).toBe("/api/v2/clips/cosyvoice3-adam/audio");
    view.rerender(ui("adam", { ...PICK })); // the same readers again: nothing is asked or lost
    view.rerender(ui("bella", PICK)); // back to the first voice: its cards are there, made already
    expect(screen.getByText(copy.readers.allReady)).toBeTruthy();
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    expect(asked).toHaveLength(4);
  });

  it("an online reader is a card with its strength and its cost: never made unasked, its provider only in Details", async () => {
    const ONLINE: EngineCaps = { ...BASE, name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [] };
    const me = { ...ME, engines: [VOX, COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 5 } };
    const pick: ReaderPick = { ...PICK, readers: [...PICK.readers, { engine: "openai", terms: "none", paid: true }] };
    const voices = vi.fn(async () => [
      { id: "kore", name: "Kore", lang: "de", usable: true }, { id: "alloy", name: "Alloy", lang: "en", usable: true },
    ]);
    const { api, onEngine, view } = show({ voices } as unknown as Partial<Api>, { me, pick, lang: "en" });
    tryAnother();
    await waitFor(() => expect(screen.getByText(copy.readers.someReady(2, 3))).toBeTruthy()); // not "All ready"
    expect(api.asked).toEqual(["voxcpm2", "cosyvoice3"]); // the paid one is not made unasked
    // the intro does not claim an online reader reads in the chosen voice
    expect(screen.getByText("Each reader reads this line from your book in the voice you chose (online readers use their own voices):")).toBeTruthy();
    const card = screen.getByRole("heading", { name: copy.readers.trait.openai! }).closest("li")!;
    expect(within(card).getByText(copy.readers.costs)).toBeTruthy();
    const outside = view.container.cloneNode(true) as HTMLElement;
    outside.querySelector("details")!.remove();
    expect(outside.textContent).not.toMatch(/OpenAI|VoxCPM|CosyVoice/);
    expect(view.container.querySelector("details")!.textContent).toContain("OpenAI online");
    fireEvent.click(within(card).getByRole("button", { name: copy.readers.hear(copy.readers.trait.openai!) }));
    await waitFor(() => expect(api.asked).toEqual(["voxcpm2", "cosyvoice3", "openai"]));
    // read in one of its own voices, in the book's language
    expect(api.clip).toHaveBeenLastCalledWith(expect.objectContaining({ engine: "openai", voice: "alloy", sample: true }));
    await within(card).findByRole("button", { name: copy.readers.play(copy.readers.trait.openai!) });
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
    fireEvent.click(within(card).getByRole("button", { name: copy.readers.use }));
    expect(onEngine).toHaveBeenCalledWith("openai");
  });

  it("Try again on another card never cancels an online sample being made: it waits, and both cards end", async () => {
    const ONLINE: EngineCaps = { ...BASE, name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [] };
    const me = { ...ME, engines: [VOX, COSY, ONLINE], allowance: { usd: 5, period: "month" as const, left: 5 } };
    const pick: ReaderPick = { ...PICK, readers: [...PICK.readers, { engine: "openai", terms: "none", paid: true }] };
    const asked: string[] = [];
    let cosyFails = true;
    let release = () => {};
    const onlineDone = new Promise<void>((r) => { release = r; });
    let released = false;
    void onlineDone.then(() => { released = true; });
    const clip = vi.fn(async (b: { engine: string }) => {
      asked.push(b.engine);
      if (b.engine === "cosyvoice3" && cosyFails) { cosyFails = false; throw new Error("busy"); }
      return { clip_id: b.engine, state: "making" } as ClipState;
    });
    const clipState = vi.fn(async (id: string) => (id === "openai" && !released ? { clip_id: id, state: "making" } as ClipState : done(id)));
    const cancelClip = vi.fn(async (id: string) => ({ clip_id: id, state: "cancelled" }) as ClipState);
    const voices = vi.fn(async () => [{ id: "alloy", name: "Alloy", lang: "en", usable: true }]);
    show({ clip, clipState, cancelClip, voices } as unknown as Partial<Api>, { me, pick, lang: "en" });
    tryAnother();
    const cosy = (await screen.findByRole("heading", { name: "Clear and steady" })).closest("li")!;
    await within(cosy).findByRole("button", { name: copy.readers.tryAgain });
    const card = screen.getByRole("heading", { name: copy.readers.trait.openai! }).closest("li")!;
    fireEvent.click(within(card).getByRole("button", { name: copy.readers.hear(copy.readers.trait.openai!) }));
    await waitFor(() => expect(asked).toContain("openai"));
    fireEvent.click(within(cosy).getByRole("button", { name: copy.readers.tryAgain }));
    await act(async () => { await new Promise((r) => setTimeout(r, 40)); });
    expect(cancelClip).not.toHaveBeenCalledWith("openai"); // it may be billed already
    expect(asked.filter((e) => e === "cosyvoice3")).toHaveLength(1); // the retry waits behind it
    release();
    await within(card).findByRole("button", { name: copy.readers.play(copy.readers.trait.openai!) });
    await within(cosy).findByRole("button", { name: copy.readers.play("Clear and steady") });
    await waitFor(() => expect(screen.getByText(copy.readers.allReady)).toBeTruthy());
  });

  it("a sample waiting behind a book says why, as a word's clip does (review I4)", async () => {
    const waiting = { clip_id: "voxcpm2", state: "waiting", wait: { reason: "other_reader", seconds: 2400 } } as ClipState;
    show({ clip: vi.fn(async () => waiting), clipState: vi.fn(async () => waiting) });
    tryAnother();
    const line = await screen.findByText(`${copy.readers.making(1, 2)} ${copy.words.waitOther(40)}`);
    expect(line.textContent).toBe("Making 1 of 2… Ready after the current book, about 40 min.");
  });

  it("closing the panel cancels the clip being made and asks for no more", async () => {
    const { api } = show({ clipState: vi.fn(async (id: string) => ({ clip_id: id, state: "making" }) as ClipState) });
    tryAnother();
    await waitFor(() => expect(api.asked).toEqual(["voxcpm2"]));
    fireEvent.click(screen.getByRole("button", { name: copy.readers.close }));
    await waitFor(() => expect(api.cancelClip).toHaveBeenCalledWith("voxcpm2"));
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    expect(api.asked).toEqual(["voxcpm2"]);
  });

  it("a card whose clip failed can be tried again", async () => {
    let first = true;
    const { api } = show({ clip: vi.fn(async (body: { engine: string }) => {
      if (body.engine === "voxcpm2" && first) { first = false; return { clip_id: "x", state: "cancelled" } as ClipState; }
      return done(body.engine);
    }) });
    tryAnother();
    await waitFor(() => expect(screen.getByRole("button", { name: copy.readers.tryAgain })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: copy.readers.tryAgain }));
    await waitFor(() => expect(screen.getByRole("button", { name: copy.readers.play("Closest to the chosen voice") })).toBeTruthy());
    expect(api.clip).toHaveBeenCalledTimes(3);
  });

  it("with one reader to offer, or none yet, no Try another reader and no model name", () => {
    for (const pick of [{ ...PICK, readers: [PICK.readers[0]!] }, null]) {
      const { view } = show({}, { pick });
      expect(screen.queryByRole("button", { name: copy.readers.tryAnother })).toBeNull();
      expect(screen.getByText(copy.readers.reader("Closest to the chosen voice"))).toBeTruthy();
      const outside = view.container.cloneNode(true) as HTMLElement;
      outside.querySelector("details")?.remove();
      expect(outside.textContent).not.toMatch(/VoxCPM2|CosyVoice/);
      view.unmount();
    }
  });
});
