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

function show(engine: string, engines = [COSY, ONLINE]) {
  const onEngine = vi.fn();
  const ref = createRef<EngineChangeHandle>();
  const view = render(<EngineChange ref={ref} engines={engines} engine={engine} onEngine={onEngine} />);
  return { onEngine, ref, view };
}

describe("EngineChange", () => {

  it("the reader line is the reader choice: one combobox named Reader, showing the reader", () => {
    show("cosyvoice3");
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.getByRole("combobox", { name: copy.voice.readerField }).textContent).toContain("CosyVoice 3");
    expect(screen.queryByRole("button", { name: "Change" })).toBeNull();
  });

  it("open() focuses the choice and opens it", async () => {
    const { ref } = show("cosyvoice3");
    act(() => ref.current!.open());
    expect(await screen.findByRole("option", { name: "OpenAI online", hidden: true })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("combobox", { name: copy.voice.readerField }));
  });

  it("with one reader, the line reads its full name, quietly", () => {
    show("cosyvoice3", [COSY]);
    const line = screen.getByText(copy.voice.reader("CosyVoice 3"));
    expect(line.className).toContain("text-muted-foreground");
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});