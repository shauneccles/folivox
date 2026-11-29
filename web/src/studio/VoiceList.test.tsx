import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { VoiceList } from "./VoiceList";

const voice = (id: string, name: string, lang: string, gender = "f", over: Partial<Voice> = {}): Voice => ({
  id, name, gender, lang, kind: "bundled", mine: false, usable: true, reason: null, person: null, peaks: [], seconds: 3, ...over,
});

function show(voices: Voice[], lang?: string, viewerId?: string) {
  render(
    <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
      <VoiceList voices={voices} voice="" onVoice={() => {}} lang={lang} viewerId={viewerId} />
    </ApiProvider>,
  );
  return screen.getAllByRole("radio").map((r) => r.closest("li")!.textContent);
}

describe("VoiceList", () => {
  it("names a voice once: a name that starts with its language and gender is shortened", () => {
    const rows = show([
      voice("a", "Russian female · RussLib (LibriVox)", "ru"),
      voice("b", "Bella", "en"),
    ]);
    expect(rows[0]).toBe("RussLib (LibriVox) Russian · Female");
    expect(rows[1]).toBe("Bella English · Female");
  });

  it("lists voices in the book's language first, keeping the server's order otherwise", () => {
    const rows = show([
      voice("a", "Anna", "de"), voice("b", "Ben", "en"), voice("c", "Ivan", "ru"), voice("d", "Cara", "en"),
    ], "en");
    expect(rows.map((r) => r!.split(" ")[0])).toEqual(["Ben", "Cara", "Anna", "Ivan"]);
  });

  it("puts the language first within Your voices as well", () => {
    show([voice("a", "Mine de", "de", "f", { mine: true }), voice("b", "Mine en", "en", "f", { mine: true })], "en");
    const list = screen.getByRole("heading", { name: /./ }).nextElementSibling as HTMLElement;
    expect(within(list).getAllByRole("radio")[0]!.closest("li")!.textContent).toMatch(/^Mine en/);
  });

  it("the owner's list names the person whose voice it is, for other people's voices only", () => {
    const rows = show([
      voice("a", "Gina's own", "en", "f", { person: { id: "g1", name: "Gina" }, person_id: "g1" }),
      voice("b", "Mine", "en", "f", { mine: true, person: { id: "o1", name: "Olly" }, person_id: "o1" }),
      voice("c", "Bella", "en"),
    ], undefined, "o1");
    expect(rows.find((r) => r!.startsWith("Gina's own"))).toContain(copy.voice.heldBy("Gina"));
    expect(rows.find((r) => r!.startsWith("Mine"))).not.toContain(copy.voice.heldBy("Olly"));
    expect(rows.find((r) => r!.startsWith("Bella"))).not.toContain("held");
  });

  it("a sample that cannot be played says so", () => {
    render(
      <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
        <VoiceList voices={[voice("a", "Anna", "en")]} voice="a" onVoice={() => {}} />
      </ApiProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: copy.voice.hear("Anna") }));
    fireEvent.error(document.querySelector("audio")!);
    expect(screen.getByText(copy.make.clipFailed)).toBeTruthy();
  });
});
