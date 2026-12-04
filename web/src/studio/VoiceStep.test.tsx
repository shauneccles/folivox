import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, httpApi, type Api } from "../api/client";
import type { EngineCaps, Me, Voice } from "../api/types";
import { copy } from "../copy";
import type { StepView } from "./StepCard";
import { VoiceStep, type VoiceArea } from "./VoiceStep";
import { NO_CAST } from "./makeStep.testkit";

/** Matches any voice's sample button, built from the copy. */
const sampleAny = new RegExp("^" + copy.voice.sample("\u0000").split("\u0000").map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join(".+") + "$");

const COSY: EngineCaps = {
  name: "cosyvoice", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2", voice_kinds: ["recorded"] };
const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false, device: false, quality_check: false, ready: true, why: null,
};

const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [COSY], default_engine: "cosyvoice", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 2.5 },
};

const voice = (over: Partial<Voice>): Voice => ({
  id: "x", name: "X", gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null,
  ...over,
});

const BELLA = voice({ id: "bella", name: "Bella" });
const MINE = voice({ id: "g1-me", name: "My voice", kind: "recorded", mine: true });

function fake(extra: Partial<Api> = {}, me: Me = ME): Api {
  return {
    me: async () => me,
    voices: async () => [BELLA, MINE],
    voiceSample: (id: string) => `/api/v2/voices/${id}/sample`,
    words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }),
    tones: async () => ({ chapter: 0, chapters: 1, title: "", stale: false, items: [] }),
    ...NO_CAST,
    wordsExport: () => "/api/v2/words/export?format=csv",
    ...extra,
  } as unknown as Api;
}

/** `lang`: the open book's language ("en" unless a test says); `book` false: no book is open. */
function Harness({ api, start = "bella", onVoice = () => {}, onEngine = () => {}, lang: bookLang = "en", book = true, bookId, onNoVoices, onVoiceName, onShown, card }: {
  api: Api; start?: string; onVoice?: (v: string) => void; onEngine?: (e: string) => void; lang?: string; book?: boolean; bookId?: string | null;
  onNoVoices?: (none: boolean) => void; onVoiceName?: (name: string) => void; onShown?: (shown: VoiceArea) => void; card?: StepView;
}) {
  const lang = book ? bookLang : undefined;
  const [engine, setEngine] = useState("cosyvoice");
  const [v, setV] = useState(start);
  return (
    <ApiProvider api={api}>
      <VoiceStep
        engine={engine}
        voice={v}
        lang={lang}
        bookId={bookId}
        onEngine={(e) => { setEngine(e); onEngine(e); }}
        onVoice={(x) => { setV(x); onVoice(x); }}
        onNoVoices={onNoVoices}
        onVoiceName={onVoiceName}
        onShown={onShown}
        card={card}
      />
    </ApiProvider>
  );
}

/** Opens the reader choice and picks one. */
async function changeReader(label: string) {
  fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
  // the owner's options say where a reader runs and what it costs after its name
  fireEvent.click(await screen.findByRole("option", { name: (n) => n === label || n.startsWith(`${label} — `), hidden: true }));
}

describe("VoiceStep", () => {
  it("Words to check and Tone tags show once a book is open", async () => {
    const view = render(<Harness api={fake()} book={false} bookId="b1" />);
    await waitFor(() => expect(screen.getAllByText(copy.voice.noBook).length).toBeGreaterThan(0));
    expect(screen.queryByRole("button", { name: copy.words.heading })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.tones.heading })).toBeNull();
    view.unmount();
    render(<Harness api={fake()} lang="en" bookId="b1" />);
    expect(await screen.findByRole("button", { name: copy.words.heading })).toBeTruthy();
    expect(await screen.findByRole("button", { name: copy.tones.heading })).toBeTruthy();
  });

  it("voices the reader can't use sit under More voices, with the reason once and no radio or sample", async () => {
    const reason = "This reader needs a voice you recorded.";
    const api = fake({
      voices: async () => [voice({ id: "bella", name: "Bella", usable: false, reason }), voice({ id: "adam", name: "Adam", usable: false, reason }), MINE],
    });
    render(<Harness api={api} start="g1-me" />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.more }));
    expect(await screen.findByText(copy.voice.cantUseCount(2, reason))).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Bella/, hidden: true })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.voice.sample("Bella"), hidden: true })).toBeNull();
    // the usable voice is listed before the fold, under "Your voices"
    expect(screen.getByText(copy.voice.yours)).toBeTruthy();
    expect(screen.getByRole("radio", { name: /My voice/ })).toBeTruthy();
  });

  it("with only one reader there is nothing to choose: a guest reads it by what it is, never its name", async () => {
    const view = render(<Harness api={fake()} />);
    expect(await screen.findByText(copy.readers.reader(copy.readers.local))).toBeTruthy(); // "cosyvoice" has no trait
    expect(view.container.querySelector("details")?.open).toBe(false);
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull();
  });

  it("changing the reader re-picks a voice it can use, even after a manual pick, and says so", async () => {
    const adam = voice({ id: "adam", name: "Adam", gender: "m" });
    const voices = vi.fn(async (engine?: string) =>
      engine === "fish-s2" ? [voice({ id: "bella", name: "Bella", usable: false, reason: "No." }), voice({ ...adam, usable: false, reason: "No." }), MINE]
        : [BELLA, adam, MINE]);
    const onVoice = vi.fn();
    render(<Harness api={fake({ voices }, { ...ME, role: "owner", engines: [COSY, FISH] })} onVoice={onVoice} lang="en" />);
    fireEvent.click(await screen.findByRole("radio", { name: /Adam/ }));
    expect(onVoice).toHaveBeenLastCalledWith("adam");
    await changeReader("Fish S2");
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("g1-me"));
    expect((await screen.findByText(copy.voice.changedFor("My voice"))).getAttribute("aria-live")).toBe("polite");
  });

  it("a reader change keeps a voice it can still use, and says nothing stale", async () => {
    const a = voice({ id: "a", name: "Anna" });
    const b = voice({ id: "b", name: "Ben", gender: "m" });
    const mine = voice({ id: "g1-m", name: "Meine", lang: "de", kind: "recorded", mine: true });
    const voices = vi.fn(async (engine?: string) =>
      engine === "fish-s2" ? [{ ...a, usable: false, reason: "No." }, b, mine] : [a, b, mine]);
    const onVoice = vi.fn();
    render(<Harness api={fake({ voices }, { ...ME, role: "owner", default_voice: "", engines: [COSY, FISH] })} start="" onVoice={onVoice} lang="en" />);
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("a")); // CosyVoice: the page picks Anna
    expect(screen.queryByText(/Voice changed/)).toBeNull();
    await changeReader("Fish S2");
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("b")); // Fish can't use Anna: Ben, said
    expect(await screen.findByText(copy.voice.changedFor("Ben"))).toBeTruthy();
    await changeReader("CosyVoice 3");
    await waitFor(() => expect(voices).toHaveBeenLastCalledWith("cosyvoice"));
    await screen.findByRole("radio", { name: /Anna/ });
    await new Promise((r) => setTimeout(r, 20));
    expect(onVoice).toHaveBeenLastCalledWith("b"); // Ben still reads: kept, no silent switch back to Anna
    expect(screen.queryByText(/Voice changed/)).toBeNull();
  });

  it("the page's own change is said with the voice's listed name, and a new book's language re-picks with a word", async () => {
    const first = voice({ id: "b1", name: "Bella" });
    const second = voice({ id: "b2", name: "Bella", kind: "recorded" });
    const third = voice({ id: "b3", name: "Bella", kind: "recorded" }); // the start voice, listed after b2 on Fish
    const hans = voice({ id: "hans", name: "Hans", lang: "de", gender: "m" });
    const voices = vi.fn(async (engine?: string) =>
      engine === "fish-s2" ? [{ ...first, usable: false, reason: "No." }, second, third, hans]
        : [first, second, { ...third, usable: false, reason: "No." }, hans]);
    const onVoice = vi.fn();
    const api = fake({ voices }, { ...ME, role: "owner", default_voice: "b3", engines: [COSY, FISH] });
    const view = render(<Harness api={api} start="" onVoice={onVoice} lang="en" />);
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("b1"));
    await changeReader("Fish S2");
    expect(await screen.findByText(copy.voice.changedFor("Bella 2"))).toBeTruthy();
    view.rerender(<Harness api={api} start="" onVoice={onVoice} lang="de" />);
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("hans"));
    expect(await screen.findByText(copy.voice.changedForBook("Hans"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.voice.more }));
    fireEvent.click((await screen.findAllByRole("radio", { name: /Bella/ }))[0]!); // the person's own pick clears the line
    expect(screen.queryByText(/Voice changed/)).toBeNull();
  });

  it("with no voice the reader can use, the step says so and offers only Change the reader", async () => {
    const voices = vi.fn(async (engine?: string) =>
      engine === "fish-s2" ? [voice({ id: "bella", name: "Bella", usable: false, reason: "No." })] : [BELLA]);
    const onNoVoices = vi.fn();
    render(<Harness api={fake({ voices }, { ...ME, role: "owner", engines: [COSY, FISH] })} onNoVoices={onNoVoices} lang="en" />);
    await changeReader("Fish S2");
    expect(await screen.findByText(copy.voice.noneOwnOnly("Fish S2"))).toBeTruthy();
    await waitFor(() => expect(onNoVoices).toHaveBeenLastCalledWith(true));
    expect(screen.getByRole("button", { name: copy.make.fixes.pick_engine })).toBeTruthy();
    expect(screen.queryByRole("button", { name: copy.make.fixes.pick_voice })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.voice.sample("Bella") })).toBeNull();
  });

  it("a reader that can use only a shared studio voice lists it, and does not say it has no voices", async () => {
    const fishVoices = [voice({ id: "bella", name: "Bella", usable: false, reason: "No." }),
      voice({ id: "narr", name: "Narrator", kind: "recorded", shared: true })];
    const api = fake({ voices: async (engine?: string) => (engine === "fish-s2" ? fishVoices : [BELLA]) }, { ...ME, role: "owner", engines: [COSY, FISH] });
    render(<Harness api={api} lang="en" />);
    await changeReader("Fish S2");
    expect(await screen.findByRole("radio", { name: /Narrator/ })).toBeTruthy();
    expect(screen.getByRole("heading", { name: copy.voice.studioVoices })).toBeTruthy();
    expect(screen.queryByText(copy.voice.noneOwnOnly("Fish S2"))).toBeNull();
    expect(screen.queryByText(copy.voice.none)).toBeNull();
  });

  it("a reader with no built-in voices and none of the person's own says so, by its short name, with Make your own voice below", async () => {
    const fishVoices = [voice({ id: "bella", name: "Bella", usable: false, reason: "No." })];
    const api = fake({ voices: async (engine?: string) => (engine === "fish-s2" ? fishVoices : [BELLA]) },
      { ...ME, role: "owner", engines: [COSY, { ...FISH, label: "Fish S2 Pro" }] });
    render(<Harness api={api} lang="en" />);
    await changeReader("Fish S2 Pro");
    expect(await screen.findByText("Fish S2 Pro can't use the built-in voices. Make your own voice below.")).toBeTruthy();
    expect(screen.queryByText(copy.voice.none)).toBeNull();
    expect(screen.getByRole("button", { name: copy.make.fixes.pick_engine })).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.voice.make })).toBeTruthy();
  });

  it("a guest with only the own-voices reader is not offered a change of reader", async () => {
    // one reader, so no change to offer; FISH renamed "cosyvoice" because the Harness starts on the engine named cosyvoice
    const only: Me = { ...ME, engines: [{ ...FISH, name: "cosyvoice", label: "Fish S2 Pro" }] };
    const api = fake({ voices: async () => [voice({ id: "bella", name: "Bella", usable: false, reason: "No." })] }, only);
    render(<Harness api={api} lang="en" />);
    // a guest reads no name, and no trait as one (review I2)
    expect(await screen.findByText("This reader can't use the built-in voices. Make your own voice below.")).toBeTruthy();
    expect(copy.voice.noneOwnOnly("Fish S2 Pro")).toBe("Fish S2 Pro can't use the built-in voices. Make your own voice below.");
    expect(screen.queryByRole("button", { name: copy.make.fixes.pick_engine })).toBeNull();
    expect(screen.getByRole("button", { name: copy.voice.make })).toBeTruthy();
  });

  it("with usable voices, Make your own voice is the last tile of the voice grid", async () => {
    render(<Harness api={fake()} lang="en" />);
    await screen.findByRole("radio", { name: /Bella/ });
    const group = screen.getByRole("radiogroup");
    const lists = group.querySelectorAll("ul");
    const last = lists[lists.length - 1]!.lastElementChild as HTMLElement;
    expect(within(last).getByRole("button", { name: copy.voice.make })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: copy.voice.make })).toHaveLength(1);
  });

  /** Makes a voice from the Make your own voice button, by upload; the dialog closes once the voice is added. */
  async function makeFromUpload() {
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.make }));
    await screen.findByRole("dialog", { hidden: true });
    fireEvent.click(screen.getByRole("tab", { name: copy.voice.upload, hidden: true }));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "me.wav")] } });
    await screen.findByText(copy.voice.chosenFile("me.wav"));
    fireEvent.change(screen.getByLabelText(copy.voice.name, { selector: "input, textarea" }), { target: { value: "Me" } });
    fireEvent.click(screen.getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    const add = screen.getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    await waitFor(() => expect(add.disabled).toBe(false));
    fireEvent.click(add);
  }
  const made = (): Voice => voice({ id: "g1-me", name: "Me", kind: "recorded", mine: true });

  it("making a voice from the tile keeps the tile mounted through the reload", async () => {
    let added = false;
    const api = fake({ voices: async () => (added ? [BELLA, made()] : [BELLA]), createVoice: async () => { added = true; return made(); } } as unknown as Partial<Api>);
    render(<Harness api={api} lang="en" />);
    const tile = await screen.findByRole("button", { name: copy.voice.make });
    await makeFromUpload();
    await screen.findByRole("radio", { name: /Me/ }); // the reloaded list is in
    expect(tile.isConnected).toBe(true);
    expect(screen.getByRole("button", { name: copy.voice.make })).toBe(tile);
  });

  it("deleting the last usable voice from the tile's dialog keeps the dialog open", async () => {
    let gone = false;
    const api = fake({
      voices: async () => [voice({ id: "bella", name: "Bella", usable: false, reason: "No." }), ...(gone ? [] : [MINE])],
      deleteVoice: async () => { gone = true; },
    } as unknown as Partial<Api>);
    render(<Harness api={api} start="g1-me" lang="en" />);
    await screen.findByRole("radio", { name: /My voice/ });
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make })); // the tile
    const dialog = await screen.findByRole("dialog", { hidden: true });
    fireEvent.click(within(dialog).getByRole("tab", { name: copy.voice.yourVoicesTab, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.remove, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.removeSure, hidden: true }));
    expect(await screen.findByText(copy.voice.none)).toBeTruthy(); // the list is in again, with nothing usable
    await new Promise((r) => setTimeout(r, 20));
    expect(dialog.isConnected).toBe(true);
    expect(screen.getByRole("dialog", { hidden: true })).toBe(dialog);
    fireEvent.keyDown(dialog, { key: "Escape" }); // closed, the trigger is the button below the list, focused
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    const trigger = await screen.findByRole("button", { name: copy.voice.make });
    expect(trigger.closest("[role=radiogroup]")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("while the voices load, Make your own voice is not shown; when they fail to load, it is", async () => {
    const view = render(<Harness api={fake({ voices: () => new Promise<Voice[]>(() => {}) })} lang="en" />);
    expect(await screen.findByText(copy.voice.loading)).toBeTruthy();
    expect(screen.queryByRole("button", { name: copy.voice.make })).toBeNull();
    view.unmount();
    render(<Harness api={fake({ voices: async () => { throw new ApiFailure("Broken.", 500); } })} lang="en" />);
    expect(await screen.findByRole("button", { name: copy.voice.make })).toBeTruthy();
  });

  it("making the first voice on a reader with none moves the trigger to the tile and focuses it", async () => {
    let added = false;
    const api = fake({
      voices: async () => (added ? [made()] : [voice({ id: "bella", name: "Bella", usable: false, reason: "No." })]),
      createVoice: async () => { added = true; return made(); },
    } as unknown as Partial<Api>);
    render(<Harness api={api} lang="en" start="" />);
    await makeFromUpload();
    await screen.findByRole("radio", { name: /Me/ });
    const tile = screen.getByRole("button", { name: copy.voice.make });
    expect(tile.closest("[role=radiogroup]")).not.toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(tile));
  });

  it("a reader that can use built-in voices keeps the plain empty line", async () => {
    const api = fake({ voices: async () => [voice({ id: "bella", name: "Bella", usable: false, reason: "No." })] });
    render(<Harness api={api} lang="en" />);
    expect(await screen.findByText(copy.voice.none)).toBeTruthy();
    expect(screen.queryByText(/can't use the built-in voices/)).toBeNull();
  });

  it("before a book the card says to choose one, with no voices to pick; once its language is known one in it is", async () => {
    const onVoice = vi.fn();
    const hans = voice({ id: "hans", name: "Hans", lang: "de", gender: "m" });
    const api = fake({ voices: async () => [hans, BELLA] }, { ...ME, default_voice: "" });
    const view = render(<Harness api={api} start="" onVoice={onVoice} book={false} />);
    expect(await screen.findByText(copy.voice.noBook)).toBeTruthy();
    expect(await screen.findByRole("button", { name: copy.voice.make })).toBeTruthy();
    await new Promise((r) => setTimeout(r, 20));
    expect(onVoice).not.toHaveBeenCalled();
    expect(screen.queryAllByRole("radio")).toEqual([]);
    expect(screen.queryAllByRole("button", { name: sampleAny })).toEqual([]);
    expect(screen.queryByRole("button", { name: copy.voice.more })).toBeNull();
    view.rerender(<Harness api={api} start="" onVoice={onVoice} lang="en" />);
    expect(await screen.findByRole("radio", { name: /Bella/ })).toBeTruthy();
    await waitFor(() => expect(onVoice).toHaveBeenCalledWith("bella"));
  });

  it("the person's start voice is the one picked when it reads the book's language", async () => {
    const onVoice = vi.fn();
    const adam = voice({ id: "adam", name: "Adam", gender: "m" });
    render(<Harness api={fake({ voices: async () => [BELLA, adam] }, { ...ME, default_voice: "adam" })} start="" onVoice={onVoice} lang="en" />);
    await waitFor(() => expect(onVoice).toHaveBeenCalledWith("adam"));
  });

  it("a voice list that fails shows the server's words", async () => {
    const said = "The online service isn't connected yet. Ask the studio's owner.";
    render(<Harness api={fake({ voices: async () => { throw new ApiFailure(said, 412); } })} />);
    expect((await screen.findByRole("alert")).textContent).toBe(said);
    expect(screen.queryByText(copy.somethingWentWrong)).toBeNull();
  });

  it("a voice list that fails without the server's words says the voices couldn't be loaded", async () => {
    const fetchFn = (async () => new Response("<html>bad gateway</html>", { status: 502 })) as unknown as typeof fetch;
    const failing = httpApi(fetchFn);
    render(<Harness api={fake({ voices: (e?: string) => failing.voices(e) })} />);
    expect((await screen.findByRole("alert")).textContent).toBe(copy.voice.loadFailed);
    expect(screen.queryByText(/HTTP/)).toBeNull();
  });

  it("the owner with no key for an online reader gets the server's words alone, which say whether the play writes it", async () => {
    // the server says whether the am5 play writes this service's key (it writes only Fish's): a line of the page's own
    // saying the play writes the keys would contradict it for every other service
    const said = "There's no key for this service on the server, and the am5 play writes only the Fish key. "
      + "Pick another reader, or add this service's key to the play in homelab first.";
    const owner: Me = { ...ME, id: "owner", role: "owner", engines: [COSY, ONLINE] };
    render(<Harness api={fake({ voices: async () => { throw new ApiFailure(said, 412); } }, owner)} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(said);
    expect(within(alert).queryByRole("link")).toBeNull();
  });

  it("Make your own voice is not offered while the reader is online", async () => {
    const voices = vi.fn(async (engine?: string) => (engine === "openai" ? [voice({ id: "alloy", name: "Alloy", kind: "preset" })] : [BELLA]));
    render(<Harness api={fake({ voices }, { ...ME, role: "owner", engines: [COSY, ONLINE] })} />);
    expect(await screen.findByRole("button", { name: copy.voice.make })).toBeTruthy();
    await changeReader("OpenAI online");
    await waitFor(() => expect(voices).toHaveBeenCalledWith("openai"));
    await screen.findByRole("radio", { name: /Alloy/ });
    expect(screen.queryByRole("button", { name: copy.voice.make })).toBeNull();
  });

  it("the default step has a play button on every voice card and no Manage button", async () => {
    const reason = "Needs a recorded voice.";
    const api = fake({
      voices: async () => [BELLA, voice({ id: "adam", name: "Adam", gender: "m" }), MINE, voice({ id: "old", name: "Old", usable: false, reason })],
    });
    render(<Harness api={api} />);
    await screen.findByRole("button", { name: copy.voice.make });
    const names = screen.getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent);
    expect([...names].sort()).toEqual([
      copy.voice.more, copy.voice.make, ...["Bella", "Adam", "My voice"].map(copy.voice.sample),
    ].sort());
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /Manage/ })).toBeNull();
    expect(document.querySelector("audio")).toBeNull();
  });

  it("folding the step stops the sample", async () => {
    const api = fake();
    const view = render(<Harness api={api} card={{ state: "open", onOpen: () => {} }} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.sample("Bella") }));
    // a press right after ▶ appeared is heard once that commit's effects run (see MakeStep's audioStarted)
    await waitFor(() => expect(document.querySelector("audio")).not.toBeNull());
    view.rerender(<Harness api={api} card={{ state: "folded", onOpen: () => {} }} />);
    await waitFor(() => expect(document.querySelector("audio")).toBeNull());
  });

  it("a card's play button plays its voice only when pressed", async () => {
    render(<Harness api={fake()} />);
    await screen.findByRole("radio", { name: /Bella/ });
    expect(document.querySelector("audio")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.voice.sample("Bella") }));
    await waitFor(() => expect(document.querySelector("audio")?.getAttribute("src")).toBe("/api/v2/voices/bella/sample"));
  });

  it("More voices lists other languages' voices, each with a sample", async () => {
    const api = fake({ voices: async () => [BELLA, voice({ id: "hans", name: "Hans", lang: "de" })] });
    render(<Harness api={api} lang="en" />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.more }));
    expect(screen.getByRole("combobox", { name: copy.voice.language }).textContent).toBe("German");
    expect(await screen.findByRole("button", { name: copy.voice.sample("Hans") })).toBeTruthy();
  });

  it("a guest's chosen voice is named as the list shows it", async () => {
    const onVoiceName = vi.fn();
    render(<Harness api={fake({ voices: async () => [voice({ id: "k", name: "Kalynda (LibriVox)" })] })} start="k" onVoiceName={onVoiceName} />);
    await waitFor(() => expect(onVoiceName).toHaveBeenLastCalledWith("Kalynda"));
  });

  it("names no voice the reader can't use", async () => {
    const onVoiceName = vi.fn();
    render(<Harness api={fake({ voices: async () => [voice({ id: "bella", name: "Bella", usable: false, reason: "No." })] })} onVoiceName={onVoiceName} />);
    await screen.findByText(copy.voice.none);
    await new Promise((r) => setTimeout(r, 20));
    expect(onVoiceName).not.toHaveBeenCalledWith("Bella");
    expect(onVoiceName).toHaveBeenLastCalledWith("");
  });

  it("a book in a language no voice speaks falls back to the start voice, else English, and says why", async () => {
    const ivan = voice({ id: "ivan", name: "Ivan", lang: "ru", gender: "m" });
    const hans = voice({ id: "hans", name: "Hans", lang: "de", gender: "m" });
    const onVoice = vi.fn();
    const view = render(<Harness api={fake({ voices: async () => [ivan, BELLA, hans] }, { ...ME, default_voice: "" })} start="" onVoice={onVoice} lang="th" />);
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("bella"));
    expect(await screen.findByText("No Thai voices here; picked Bella.")).toBeTruthy();
    view.unmount();
    render(<Harness api={fake({ voices: async () => [ivan, BELLA, hans] }, { ...ME, default_voice: "hans" })} start="" onVoice={onVoice} lang="th" />);
    await waitFor(() => expect(onVoice).toHaveBeenLastCalledWith("hans"));
    expect(await screen.findByText(copy.voice.noneInLanguage("Thai", "Hans"))).toBeTruthy();
  });

  it("says which messages it shows, so the make step need not repeat them", async () => {
    const said = "The online service isn't connected yet. Ask the studio's owner.";
    const onShown = vi.fn();
    render(<Harness api={fake({ voices: async () => { throw new ApiFailure(said, 412); } })} onShown={onShown} />);
    await waitFor(() => expect(onShown).toHaveBeenLastCalledWith({ messages: [said], failed: true }));
  });

  it("a guest picks no reader by name; the owner sees why the others can't", async () => {
    const broken: EngineCaps = { ...ONLINE, name: "elevenlabs", label: "ElevenLabs online", ready: false, why: "No key." };
    const unset: EngineCaps = { ...FISH, ready: false, why: "Not set up." };
    const view = render(<Harness api={fake({}, { ...ME, engines: [COSY, ONLINE, broken, unset] })} />);
    // a guest who may also read online compares readers like any guest: no Select, no provider's name
    expect(await screen.findByText(copy.readers.reader(copy.readers.local))).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull();
    const outside = view.container.cloneNode(true) as HTMLElement;
    outside.querySelectorAll("details").forEach((d) => d.remove());
    expect(outside.textContent).not.toMatch(/OpenAI|CosyVoice/);
    view.unmount();
    render(<Harness api={fake({}, { ...ME, id: "owner", role: "owner", engines: [COSY, ONLINE, broken, unset] })} />);
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    const options = (await screen.findAllByRole("option", { hidden: true })).map((o) => o.textContent);
    // the owner's picker says where each runs and what it costs (re-check of batch 1), or what it lacks
    expect(options).toEqual(["CosyVoice 3 — free, on the studio's computer", "OpenAI online — paid", "ElevenLabs online — needs a key", "Fish S2 — not set up"]);
  });

  it("changing engine clears the old list while the new one loads", async () => {
    let release: (v: Voice[]) => void = () => {};
    const voices = vi.fn((engine?: string) =>
      engine === "fish-s2" ? new Promise<Voice[]>((r) => { release = r; }) : Promise.resolve([BELLA]));
    render(<Harness api={fake({ voices }, { ...ME, role: "owner", engines: [COSY, FISH] })} />);
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "Fish S2 — free, on the studio's computer", hidden: true }));
    expect(await screen.findByText(copy.voice.loading)).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Bella/ })).toBeNull();
    release([]);
  });

});
