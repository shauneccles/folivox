import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { EngineChange } from "./EngineChange";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const ONLINE: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true };

function show(left: number | null, engine: string, engines = [COSY, ONLINE]) {
  const onEngine = vi.fn();
  render(<EngineChange engines={engines} left={left} engine={engine} onEngine={onEngine} />);
  return onEngine;
}

describe("EngineChange", () => {
  it("a guest with nothing left on a paid reader can still change to the one free reader", async () => {
    const onEngine = show(0, "openai");
    fireEvent.click(screen.getByRole("button", { name: copy.voice.change }));
    fireEvent.click(await screen.findByRole("combobox", { name: copy.voice.readerField }));
    fireEvent.click(await screen.findByRole("option", { name: "CosyVoice 3", hidden: true }));
    expect(onEngine).toHaveBeenCalledWith("cosyvoice3");
  });

  it("there is no Change when the current reader is the only one", () => {
    show(0, "cosyvoice3");
    expect(screen.queryByRole("button", { name: copy.voice.change })).toBeNull();
    expect(screen.getByText(copy.voice.reader("CosyVoice 3"))).toBeTruthy();
  });
});
