import { createRef } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { EngineChange, type EngineChangeHandle } from "./EngineChange";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const ONLINE: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true };

function show(left: number | null, engine: string, engines = [COSY, ONLINE], owner = false) {
  const onEngine = vi.fn();
  const ref = createRef<EngineChangeHandle>();
  const view = render(<EngineChange ref={ref} engines={engines} left={left} owner={owner} engine={engine} onEngine={onEngine} />);
  return { onEngine, ref, view };
}

describe("EngineChange", () => {
  it("a guest with nothing left on a paid reader can still change to the one free reader", async () => {
    const { onEngine } = show(0, "openai");
    // openai is no longer offered (nothing left), but the trigger still names it
    expect(screen.getByRole("combobox", { name: copy.voice.readerField }).textContent).toContain("OpenAI online");
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "Clear and steady", hidden: true })); // a guest: no model's name
    expect(onEngine).toHaveBeenCalledWith("cosyvoice3");
  });

  it("the reader line is the reader choice: one combobox named Reader, showing the reader", () => {
    show(null, "cosyvoice3");
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.getByRole("combobox", { name: copy.voice.readerField }).textContent).toContain("Clear and steady");
    expect(screen.queryByRole("button", { name: "Change" })).toBeNull();
  });

  it("open() focuses the choice and opens it", async () => {
    const { ref } = show(null, "cosyvoice3");
    act(() => ref.current!.open());
    expect(await screen.findByRole("option", { name: "OpenAI online", hidden: true })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("combobox", { name: copy.voice.readerField }));
  });

  it("the owner reads what q8_0 weights would trade under CosyVoice 3; a guest and other readers don't", () => {
    const owner = show(null, "cosyvoice3", [COSY, ONLINE], true);
    expect(screen.getByText(copy.voice.cosyvoiceWeights).className).toContain("text-muted-foreground");
    owner.view.unmount();
    const alone = show(null, "cosyvoice3", [COSY], true);
    expect(screen.getByText(copy.voice.cosyvoiceWeights)).toBeTruthy();
    alone.view.unmount();
    const guest = show(null, "cosyvoice3");
    expect(screen.queryByText(copy.voice.cosyvoiceWeights)).toBeNull();
    guest.view.unmount();
    show(null, "openai", [COSY, ONLINE], true);
    expect(screen.queryByText(copy.voice.cosyvoiceWeights)).toBeNull();
  });

  it("a guest with one reader reads where it runs, not its name", () => {
    const { view } = show(0, "cosyvoice3");
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText(copy.voice.readHere)).toBeTruthy();
    expect(view.container.textContent).not.toContain("CosyVoice");
    view.unmount();
    const online = show(null, "openai", [ONLINE]);
    expect(screen.getByText(copy.voice.readOnline)).toBeTruthy();
    expect(online.view.container.textContent).not.toContain("OpenAI");
  });

  it("under Fish S2 Pro: Built with Fish Audio, and for a guest what its books are for", () => {
    const S2: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", attribution: "Built with Fish Audio",
      guests: "guest-with-terms", terms: { id: "fish-research", accepted: false } };
    const guest = show(null, "fish-s2", [COSY, S2]);
    expect(screen.getByText("Built with Fish Audio").className).toContain("text-muted-foreground");
    expect(screen.getByText(copy.voice.personalUse("fish-research"))).toBeTruthy();
    expect(copy.voice.personalUse("fish-research")).toBe("Books made with this reader are for personal, non-commercial use.");
    guest.view.unmount();
    const alone = show(null, "fish-s2", [S2]); // one reader: the line still says it
    expect(screen.getByText("Built with Fish Audio")).toBeTruthy();
    alone.view.unmount();
    const owner = show(null, "fish-s2", [COSY, { ...S2, terms: null }], true);
    expect(screen.getByText("Built with Fish Audio")).toBeTruthy();
    expect(screen.queryByText(copy.voice.personalUse("fish-research"))).toBeNull(); // the owner accepted in the classic studio
    owner.view.unmount();
    show(null, "cosyvoice3", [COSY, S2]);
    expect(screen.queryByText("Built with Fish Audio")).toBeNull();
    expect(screen.queryByText(copy.voice.personalUse("fish-research"))).toBeNull();
  });

  it("the owner with one reader reads its full name, quietly", () => {
    show(null, "cosyvoice3", [COSY], true);
    const line = screen.getByText(copy.voice.reader("CosyVoice 3"));
    expect(line.className).toContain("text-muted-foreground");
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("under VoxCPM2 a guest and the owner read its short plain line; under a reader with none, nothing", () => {
    const vox: EngineCaps = { ...COSY, name: "voxcpm2", label: "VoxCPM2", about: "Sounds the most like the voice you pick." };
    const guest = show(null, "voxcpm2", [COSY, vox]);
    expect(screen.getByText("Sounds the most like the voice you pick.").className).toContain("text-muted-foreground");
    guest.view.unmount();
    const alone = show(null, "voxcpm2", [vox], true);
    expect(screen.getByText("Sounds the most like the voice you pick.")).toBeTruthy();
    alone.view.unmount();
    show(null, "cosyvoice3", [COSY, vox]);
    expect(screen.queryByText("Sounds the most like the voice you pick.")).toBeNull();
  });
});
