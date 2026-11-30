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
    fireEvent.click(await screen.findByRole("option", { name: "CosyVoice 3", hidden: true }));
    expect(onEngine).toHaveBeenCalledWith("cosyvoice3");
  });

  it("the reader line is the reader choice: one combobox named Reader, showing the reader", () => {
    show(null, "cosyvoice3");
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.getByRole("combobox", { name: copy.voice.readerField }).textContent).toContain("CosyVoice 3");
    expect(screen.queryByRole("button", { name: "Change" })).toBeNull();
  });

  it("open() focuses the choice and opens it", async () => {
    const { ref } = show(null, "cosyvoice3");
    act(() => ref.current!.open());
    expect(await screen.findByRole("option", { name: "OpenAI online", hidden: true })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("combobox", { name: copy.voice.readerField }));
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

  it("the owner with one reader reads its full name, quietly", () => {
    show(null, "cosyvoice3", [COSY], true);
    const line = screen.getByText(copy.voice.reader("CosyVoice 3"));
    expect(line.className).toContain("text-muted-foreground");
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});
