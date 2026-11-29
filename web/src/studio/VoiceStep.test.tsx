import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { EngineCaps, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { VoiceStep } from "./VoiceStep";

const COSY: EngineCaps = {
  name: "cosyvoice", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded"], speed: true,
  device: true, quality_check: true,
};
const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2", voice_kinds: ["recorded"] };

const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [COSY], default_engine: "cosyvoice", default_voice: "bella",
  may_design: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 2.5 },
};

const voice = (over: Partial<Voice>): Voice => ({
  id: "x", name: "X", gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null,
  peaks: [], seconds: 3, ...over,
});

const BELLA = voice({ id: "bella", name: "Bella" });
const MINE = voice({ id: "g1-me", name: "My voice", kind: "recorded", mine: true });

function fake(extra: Partial<Api> = {}, me: Me = ME): Api {
  return {
    me: async () => me,
    voices: async () => [BELLA, MINE],
    voiceSample: (id: string) => `/api/v2/voices/${id}/sample`,
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    ...extra,
  } as unknown as Api;
}

function Harness({ api, start = "bella", onVoice = () => {}, onEngine = () => {} }: {
  api: Api; start?: string; onVoice?: (v: string) => void; onEngine?: (e: string) => void;
}) {
  const [engine, setEngine] = useState("cosyvoice");
  const [v, setV] = useState(start);
  return (
    <ApiProvider api={api}>
      <VoiceStep
        engine={engine}
        voice={v}
        bookId="b1"
        onEngine={(e) => { setEngine(e); onEngine(e); }}
        onVoice={(x) => { setV(x); onVoice(x); }}
      />
    </ApiProvider>
  );
}

describe("VoiceStep", () => {
  it("bundled voices on fish-s2 are disabled with the reason text", async () => {
    const reason = "This reader needs a voice you recorded.";
    const api = fake({
      voices: async () => [voice({ id: "bella", name: "Bella", usable: false, reason }), MINE],
    });
    render(<Harness api={api} start="g1-me" />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.more }));
    const bella = await screen.findByRole("radio", { name: /Bella/, hidden: true });
    expect(bella.hasAttribute("disabled") || bella.getAttribute("aria-disabled") === "true").toBe(true);
    expect(screen.getByText(reason)).toBeTruthy();
    // the usable voice is listed before the fold, under "Your voices"
    expect(screen.getByText(copy.voice.yours)).toBeTruthy();
    expect(screen.getByRole("radio", { name: /My voice/ })).toBeTruthy();
  });

  it("shows the reader line, and Change is hidden when only one engine", async () => {
    render(<Harness api={fake()} />);
    expect(await screen.findByText("Reader: CosyVoice 3 — free, on this computer")).toBeTruthy();
    expect(screen.queryByRole("button", { name: copy.voice.change })).toBeNull();
  });

  it("changing engine keeps the voice and shows its new reason", async () => {
    const reason = "This reader can't use Bella.";
    const voices = vi.fn(async (engine?: string) =>
      engine === "fish-s2" ? [voice({ id: "bella", name: "Bella", usable: false, reason })] : [BELLA]);
    const onVoice = vi.fn();
    const onEngine = vi.fn();
    render(<Harness api={fake({ voices }, { ...ME, engines: [COSY, FISH] })} onVoice={onVoice} onEngine={onEngine} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.change }));
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "Fish S2", hidden: true }));
    await waitFor(() => expect(onEngine).toHaveBeenCalledWith("fish-s2"));
    await waitFor(() => expect(voices).toHaveBeenCalledWith("fish-s2"));
    expect((await screen.findByRole("alert")).textContent).toBe(copy.voice.cantUse("Bella", reason));
    expect(onVoice).not.toHaveBeenCalled();
  });

  it("the default step has one Hear button and no per-voice samples or Manage button", async () => {
    const reason = "Needs a recorded voice.";
    const api = fake({
      voices: async () => [BELLA, voice({ id: "adam", name: "Adam", gender: "m" }), MINE, voice({ id: "old", name: "Old", usable: false, reason })],
    });
    render(<Harness api={api} />);
    await screen.findByRole("button", { name: copy.voice.make });
    const names = screen.getAllByRole("button").map((b) => b.textContent);
    expect([...names].sort()).toEqual([copy.voice.more, `▶ ${copy.voice.hear("Bella")}`, copy.voice.make, copy.pron.heading].sort());
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /Hear a sample of/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Manage/ })).toBeNull();
    expect(document.querySelector("audio")).toBeNull();
  });

  it("Hear plays the chosen voice only when pressed, and is disabled with none chosen", async () => {
    const { unmount } = render(<Harness api={fake()} start="" />);
    expect((await screen.findByRole("button", { name: copy.voice.sampleNone }) as HTMLButtonElement).disabled).toBe(true);
    unmount();
    render(<Harness api={fake()} />);
    await screen.findByRole("radio", { name: /Bella/ });
    expect(document.querySelector("audio")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.voice.hear("Bella") }));
    expect(document.querySelector("audio")!.getAttribute("src")).toBe("/api/v2/voices/bella/sample");
  });

  it("More voices lists a sample button per voice", async () => {
    const api = fake({ voices: async () => [BELLA, voice({ id: "old", name: "Old", usable: false, reason: "No." })] });
    render(<Harness api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.more }));
    expect(await screen.findByRole("button", { name: copy.voice.sample("Old") })).toBeTruthy();
  });

  it("changing engine clears the old list while the new one loads", async () => {
    let release: (v: Voice[]) => void = () => {};
    const voices = vi.fn((engine?: string) =>
      engine === "fish-s2" ? new Promise<Voice[]>((r) => { release = r; }) : Promise.resolve([BELLA]));
    render(<Harness api={fake({ voices }, { ...ME, engines: [COSY, FISH] })} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.voice.change }));
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "Fish S2", hidden: true }));
    expect(await screen.findByText(copy.voice.loading)).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Bella/ })).toBeNull();
    release([]);
  });

  it("the Pronunciations disclosure is hidden without a book", async () => {
    render(<ApiProvider api={fake()}><VoiceStep engine="cosyvoice" voice="bella" bookId={null} onEngine={() => {}} onVoice={() => {}} /></ApiProvider>);
    await screen.findByRole("radio", { name: /Bella/ });
    expect(screen.queryByRole("button", { name: copy.pron.heading })).toBeNull();
  });

  it("pronunciation rows round-trip to word = respelling lines", async () => {
    const putPronounce = vi.fn(async (_b: string, text: string) => ({ text, count: 2, warnings: [] }));
    const getPronounce = async () => ({ text: "tomato = toh-may-toh\n# my note\n", count: 1, warnings: [] });
    render(<Harness api={fake({ getPronounce, putPronounce })} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.heading }));
    expect((await screen.findByLabelText(copy.pron.rowWord(1)) as HTMLInputElement).value).toBe("tomato");
    expect((screen.getByLabelText(copy.pron.rowSay(1)) as HTMLInputElement).value).toBe("toh-may-toh");
    fireEvent.click(screen.getByRole("button", { name: copy.pron.add }));
    fireEvent.change(screen.getByLabelText(copy.pron.rowWord(2)), { target: { value: "neigh" } });
    fireEvent.change(screen.getByLabelText(copy.pron.rowSay(2)), { target: { value: "nay" } });
    fireEvent.click(screen.getByRole("button", { name: copy.pron.save }));
    await waitFor(() => expect(putPronounce).toHaveBeenCalledWith("b1", "tomato = toh-may-toh\n# my note\nneigh = nay"));
    // Advanced shows the raw text
    fireEvent.click(screen.getByRole("button", { name: copy.pron.advanced }));
    expect((screen.getByLabelText(copy.pron.raw) as HTMLTextAreaElement).value).toBe("tomato = toh-may-toh\n# my note\nneigh = nay");
  });

  it("a failed pronunciation save says so in the server's words", async () => {
    const putPronounce = vi.fn(async () => { throw new ApiFailure("That word is too long", 400); });
    render(<Harness api={fake({ putPronounce })} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.heading }));
    fireEvent.click(await screen.findByRole("button", { name: copy.pron.save }));
    const alert = await screen.findAllByRole("alert");
    expect(within(alert.at(-1)!).getByText("That word is too long")).toBeTruthy();
  });
});
