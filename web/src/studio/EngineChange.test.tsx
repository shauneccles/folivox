import { createRef } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { EngineChange, type EngineChangeHandle } from "./EngineChange";

// The owner's reader line: a guest compares readers by ear in ReaderChoice (review M1).
const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const ONLINE: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true };

function show(engine: string, engines = [COSY, ONLINE]) {
  const onEngine = vi.fn();
  const ref = createRef<EngineChangeHandle>();
  const view = render(<EngineChange ref={ref} engines={engines} engine={engine} onEngine={onEngine} />);
  return { onEngine, ref, view };
}

describe("EngineChange", () => {
  it("the owner can change to any reader, a paid one too, each marked free or paid", async () => {
    const { onEngine } = show("cosyvoice3");
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "OpenAI online — paid", hidden: true }));
    expect(onEngine).toHaveBeenCalledWith("openai");
  });

  it("a reader that can't run yet says what it lacks", async () => {
    show("cosyvoice3", [COSY, { ...ONLINE, ready: false }, { ...COSY, name: "fish-s2", label: "Fish S2 Pro", ready: false }]);
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    expect(await screen.findByRole("option", { name: copy.voice.needsKey("OpenAI online"), hidden: true })).toBeTruthy();
    expect(screen.getByRole("option", { name: copy.voice.notSetUp("Fish S2 Pro"), hidden: true })).toBeTruthy();
  });

  it("the reader line is the reader choice: one combobox named Reader, showing the reader", () => {
    show("cosyvoice3");
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.getByRole("combobox", { name: copy.voice.readerField }).textContent).toContain("CosyVoice 3");
    expect(screen.queryByRole("button", { name: "Change" })).toBeNull();
  });

  it("open() focuses the choice and opens it", async () => {
    const { ref } = show("cosyvoice3");
    act(() => ref.current!.open());
    expect(await screen.findByRole("option", { name: "OpenAI online — paid", hidden: true })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("combobox", { name: copy.voice.readerField }));
  });

  it("the owner reads what q8_0 weights would trade under CosyVoice 3, and under no other reader", () => {
    const two = show("cosyvoice3");
    expect(screen.getByText(copy.voice.cosyvoiceWeights).className).toContain("text-muted-foreground");
    two.view.unmount();
    const alone = show("cosyvoice3", [COSY]);
    expect(screen.getByText(copy.voice.cosyvoiceWeights)).toBeTruthy();
    alone.view.unmount();
    show("openai");
    expect(screen.queryByText(copy.voice.cosyvoiceWeights)).toBeNull();
  });

  it("under Fish S2 Pro: Built with Fish Audio, and no guest's licence line", () => {
    const S2: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", attribution: "Built with Fish Audio", terms: null };
    const two = show("fish-s2", [COSY, S2]);
    expect(screen.getByText("Built with Fish Audio").className).toContain("text-muted-foreground");
    expect(screen.queryByText(copy.voice.personalUse("fish-research"))).toBeNull(); // the owner accepted in the classic studio
    two.view.unmount();
    const alone = show("fish-s2", [S2]); // one reader: the line still says it
    expect(screen.getByText("Built with Fish Audio")).toBeTruthy();
    alone.view.unmount();
    show("cosyvoice3", [COSY, S2]);
    expect(screen.queryByText("Built with Fish Audio")).toBeNull();
  });

  it("the owner with one reader reads its name and where it runs, quietly", () => {
    show("cosyvoice3", [COSY]);
    const line = screen.getByText("Reader: CosyVoice 3 — free, on the studio's computer");
    expect(line.className).toContain("text-muted-foreground");
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("under VoxCPM2 the owner reads the line a guest's card says (one table, review M2); under CosyVoice 3, its own", () => {
    const vox: EngineCaps = { ...COSY, name: "voxcpm2", label: "VoxCPM2" };
    const two = show("voxcpm2", [COSY, vox]);
    expect(screen.getByText(copy.readers.about.voxcpm2!).className).toContain("text-muted-foreground");
    two.view.unmount();
    show("openai", [COSY, ONLINE]);
    expect(screen.queryByText(copy.readers.about.voxcpm2!)).toBeNull();
  });
});
