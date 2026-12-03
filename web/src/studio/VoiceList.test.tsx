import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { Sample, VoiceList, voiceLabels } from "./VoiceList";
import { ClipButton } from "./WordRow";
import type { Clip } from "./useClip";
import { nowPlaying } from "./nowPlaying";

/** Matches any voice's sample button, built from the copy. */
const sampleAny = new RegExp("^" + copy.voice.sample("\u0000").split("\u0000").map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join(".+") + "$");

const voice = (id: string, name: string, lang: string, gender = "f", over: Partial<Voice> = {}): Voice => ({
  id, name, gender, lang, kind: "bundled", mine: false, shared: false, usable: true, reason: null, person: null, ...over,
});

function show(voices: Voice[], lang?: string, viewerId?: string, chosen = "", guest = false) {
  render(
    <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
      <VoiceList voices={voices} voice={chosen} onVoice={() => {}} lang={lang} viewerId={viewerId} guest={guest} />
    </ApiProvider>,
  );
  return screen.getAllByRole("radio").map((r) => r.closest("li")!.textContent);
}

/** The radios shown before More voices is opened. */
const shown = () => screen.getAllByRole("radio").filter((r) => !r.closest("[hidden]")).map((r) => r.closest("li")!.textContent!.split(" ")[0]);

function Picking({ voices, lang }: { voices: Voice[]; lang: string }) {
  const [chosen, setChosen] = useState("");
  return (
    <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
      <VoiceList voices={voices} voice={chosen} onVoice={setChosen} lang={lang} />
    </ApiProvider>
  );
}

describe("one play button (review M3)", () => {
  it("a sample and a word's clip are the same button: the same size, disabled the same findable way", () => {
    const clip = { phase: "idle", status: "", url: null, start: vi.fn(), stop: vi.fn(), broke: vi.fn() } as unknown as Clip;
    render(<>
      <Sample id="s" src="/a.wav" label="Play sample" disabled />
      <ClipButton clip={clip} label="Play word" stopLabel="Stop" onStart={vi.fn()} disabled reason="Not yet" />
    </>);
    const sample = screen.getByRole("button", { name: "Play sample" });
    const word = screen.getByRole("button", { name: "Play word" });
    expect(sample.className).toBe(word.className);
    expect(sample.getAttribute("aria-disabled")).toBe("true"); // still found and focused, never `disabled`
    fireEvent.click(sample);
    expect(nowPlaying.get()).toBeNull();
  });
});

describe("VoiceList samples", () => {
  const crowd = [
    voice("b", "Ben", "en"), voice("m", "Mina", "en", "f", { mine: true }), voice("a", "Anna", "de"),
    voice("x", "Old", "en", "f", { usable: false, reason: "No." }),
  ];
  const playing = (name: string) => screen.getByRole("button", { name }).getAttribute("aria-pressed") === "true";

  it("every usable voice card has its own play button, in every list, and there is no Hear button", () => {
    show(crowd, "en");
    fireEvent.click(screen.getByRole("button", { name: copy.voice.more }));
    for (const name of ["Ben", "Mina", "Anna"]) {
      expect(screen.getByRole("button", { name: copy.voice.sample(name), hidden: true })).toBeTruthy();
    }
    expect(screen.queryByRole("button", { name: /^Hear (?!a sample)/, hidden: true })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.voice.sample("Old"), hidden: true })).toBeNull();
  });

  it("nothing loads by itself, and the time shows only once the clip's length is known", () => {
    show(crowd, "en");
    expect(document.querySelector("audio")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.voice.sample("Ben") }));
    const audio = document.querySelector("audio")!;
    expect(screen.queryByText(/\//)).toBeNull();
    Object.defineProperty(audio, "duration", { value: 11, configurable: true });
    fireEvent.loadedMetadata(audio);
    expect(screen.getByText("0:00 / 0:11")).toBeTruthy();
    Object.defineProperty(audio, "currentTime", { value: 5.5, configurable: true });
    fireEvent.timeUpdate(audio);
    expect(screen.getByText("0:05 / 0:11")).toBeTruthy();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("50");
  });

  it("a clip of unknown length (Infinity) shows no time", () => {
    show(crowd, "en");
    fireEvent.click(screen.getByRole("button", { name: copy.voice.sample("Ben") }));
    const audio = document.querySelector("audio")!;
    Object.defineProperty(audio, "duration", { value: Infinity, configurable: true });
    fireEvent.loadedMetadata(audio);
    expect(screen.queryByText(/NaN|\//)).toBeNull();
    nowPlaying.stop();
  });

  it("one sample at a time", () => {
    show(crowd, "en");
    fireEvent.click(screen.getByRole("button", { name: copy.voice.sample("Ben") }));
    fireEvent.click(screen.getByRole("button", { name: copy.voice.sample("Mina") }));
    expect(playing(copy.voice.stopSample("Mina"))).toBe(true);
    expect(playing(copy.voice.sample("Ben"))).toBe(false);
    expect(document.querySelectorAll("audio")).toHaveLength(1);
    nowPlaying.stop();
  });
});

describe("VoiceList", () => {
  it("the other languages' choice keeps the language picked after a voice in it is chosen", async () => {
    render(<Picking voices={[voice("b", "Ben", "en"), voice("a", "Anna", "de"), voice("i", "Ivan", "ru")]} lang="en" />);
    expect(screen.getByRole("button", { name: "Voices in other languages…" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.voice.more }));
    fireEvent.click(screen.getByRole("combobox", { name: copy.voice.language }));
    fireEvent.click(await screen.findByRole("option", { name: "Russian", hidden: true }));
    fireEvent.click(await screen.findByRole("radio", { name: /Ivan/ }));
    await waitFor(() => expect(screen.getByRole("radio", { name: /Ivan/ }).getAttribute("aria-checked")).toBe("true"));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByRole("combobox", { name: copy.voice.language }).textContent).toBe("Russian");
  });

  it("names a voice once: a name that starts with its language and gender is shortened", () => {
    const rows = show([
      voice("a", "Russian female · RussLib (LibriVox)", "ru"),
      voice("b", "Bella", "en"),
    ]);
    expect(rows[0]).toBe("RussLib Russian · Female");
    expect(rows[1]).toBe("Bella English · Female");
  });

  it("every list drops (LibriVox); the owner reads it once in a caption", () => {
    const voices = [voice("a", "Russian female · RussLib (LibriVox)", "ru"), voice("b", "Kalynda (LibriVox)", "en")];
    const view = render(
      <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
        <VoiceList voices={voices} voice="" onVoice={() => {}} guest={false} />
      </ApiProvider>,
    );
    const rows = screen.getAllByRole("radio").map((r) => r.closest("li")!.textContent);
    expect(rows).toEqual(["RussLib Russian · Female", "Kalynda English · Female"]);
    expect(screen.getAllByText(copy.voice.librivox)).toHaveLength(1);
    view.unmount();
    expect(show(voices, undefined, undefined, "", true)).toEqual(["RussLib Russian · Female", "Kalynda English · Female"]);
    expect(screen.queryByText(copy.voice.librivox)).toBeNull();
  });

  it("the caption sits below the last grid, and shows when only a voice in another language is LibriVox", () => {
    show([voice("b", "Ben", "en", "m"), voice("a", "Russian female · RussLib (LibriVox)", "ru")], "en");
    const caption = screen.getByText(copy.voice.librivox);
    const lists = document.querySelectorAll("ul");
    expect(lists[0]!.compareDocumentPosition(caption) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("the owner's same-name voices are numbered too, without (LibriVox)", () => {
    const naf = (id: string) => voice(id, "French female · Naf (LibriVox)", "fr");
    const rows = show([naf("n1"), naf("n2")], "fr", undefined, "", false);
    expect(rows.map((r) => r!.split(" French")[0])).toEqual(["Naf 1", "Naf 2"]);
    expect(screen.getByRole("radio", { name: /^Naf 2/ })).toBeTruthy();
  });

  it("a tile ends the last grid shown", () => {
    const view = render(
      <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
        <VoiceList voices={[voice("m", "Mine", "en", "f", { mine: true }), voice("b", "Ben", "en", "m")]} voice="" onVoice={() => {}} lang="en"
          tile={<button type="button">Tile</button>} />
      </ApiProvider>,
    );
    const lists = view.container.querySelectorAll("ul");
    expect(lists[lists.length - 1]!.lastElementChild!.textContent).toBe("Tile");
    expect(lists[0]!.textContent).not.toContain("Tile");
  });

  it("voices the reader can't use are one line with how many and why, and no names", () => {
    const why = "Online engines use their own voices.";
    show([voice("a", "Anna", "en"), voice("x", "Xena", "en", "f", { usable: false, reason: why }),
      voice("y", "Yuri", "ru", "m", { usable: false, reason: why })], "en");
    fireEvent.click(screen.getByRole("button", { name: copy.voice.more }));
    expect(screen.getByText(copy.voice.cantUseCount(2, why))).toBeTruthy();
    expect(copy.voice.cantUseCount(2, why)).toBe("2 voices can't be used with this reader: Online engines use their own voices.");
    expect(copy.voice.cantUseCount(1, why)).toBe("1 voice can't be used with this reader: Online engines use their own voices.");
    expect(screen.queryByText(/Xena|Yuri/)).toBeNull();
  });

  it("shows the person's own voices and the book's language; other languages wait under More voices", async () => {
    const rows = show([
      voice("a", "Anna", "de"), voice("b", "Ben", "en"), voice("c", "Ivan", "ru"), voice("d", "Cara", "en"),
      voice("m", "Mine", "ru", "f", { mine: true }),
    ], "en");
    expect(rows.length).toBeGreaterThanOrEqual(3);
    expect(shown()).toEqual(["Mine", "Ben", "Cara"]);
    fireEvent.click(screen.getByRole("button", { name: copy.voice.more }));
    // one other language at a time: the first one present, then whichever is chosen
    const language = screen.getByRole("combobox", { name: copy.voice.language });
    expect(language.textContent).toBe("German");
    expect(shown()).toEqual(["Mine", "Ben", "Cara", "Anna"]); // still choosable
    fireEvent.click(language);
    fireEvent.click(await screen.findByRole("option", { name: "Russian", hidden: true }));
    await waitFor(() => expect(shown()).toEqual(["Mine", "Ben", "Cara", "Ivan"]));
  });

  it("a voice picked from another language stays in view once chosen", () => {
    show([voice("b", "Ben", "en"), voice("a", "Anna", "de")], "en", undefined, "a");
    expect(shown()).toEqual(["Ben", "Anna"]);
  });

  it("identical names are numbered in list order, the first too", () => {
    const rows = show([voice("a", "Bella", "en"), voice("b", "Bella", "en"), voice("c", "Bella", "en", "f", { mine: true })], "en");
    expect(rows.map((r) => r!.split(" English")[0])).toEqual(["Bella 1", "Bella 2", "Bella 3"]);
  });

  it("two voices sharing a name get the same number in the radio, the sample button and the summary's name", () => {
    const naf = (id: string) => voice(id, "French female · Naf (LibriVox)", "fr");
    const voices = [naf("fr-naf-1"), naf("fr-naf-2"), voice("b", "Ben", "fr", "m")];
    const rows = show(voices, "fr", undefined, "", true);
    expect(rows.map((r) => r!.split(" French")[0])).toEqual(["Naf 1", "Naf 2", "Ben"]);
    expect(screen.getByRole("radio", { name: /^Naf 2/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Hear a sample of Naf 2" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Hear a sample of Naf" })).toBeNull();
    expect(voiceLabels(voices, "fr", "fr-naf-2").get("fr-naf-2")).toBe("Naf 2");
    expect(voiceLabels(voices, "fr", "fr-naf-2").get("b")).toBe("Ben");
  });

  it("never offers to hear a voice the reader can't use", () => {
    show([voice("a", "Anna", "en"), voice("x", "Old", "en", "f", { usable: false, reason: "No." })], "en", undefined, "x");
    expect(screen.queryByRole("button", { name: copy.voice.sample("Old") })).toBeNull();
    expect(screen.getAllByRole("button", { name: sampleAny })).toHaveLength(1);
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

  it("a sample that cannot be played says so politely beside its card, and its button works again", () => {
    render(
      <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
        <VoiceList voices={[voice("a", "Anna", "en"), voice("b", "Ben", "en", "m")]} voice="a" onVoice={() => {}} />
      </ApiProvider>,
    );
    const play = screen.getByRole("button", { name: copy.voice.sample("Anna") });
    fireEvent.click(play);
    fireEvent.error(document.querySelector("audio")!);
    const said = screen.getByRole("status");
    expect(said.textContent).toBe(copy.voice.sampleFailed);
    expect(copy.voice.sampleFailed).toBe("Couldn't play this sample.");
    expect(said.className).not.toContain("text-destructive");
    expect(said.closest("li")).toBe(play.closest("li"));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.querySelector("audio")).toBeNull();
    expect(play.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(play); // trying again clears the line
    expect(screen.queryByRole("status")).toBeNull();
    nowPlaying.stop();
  });

  it("a sample the browser refuses to play says so too", async () => {
    const refused = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.reject(new DOMException("No.", "NotAllowedError")));
    try {
      render(
        <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
          <VoiceList voices={[voice("a", "Anna", "en")]} voice="a" onVoice={() => {}} />
        </ApiProvider>,
      );
      const play = screen.getByRole("button", { name: copy.voice.sample("Anna") });
      fireEvent.click(play);
      expect((await screen.findByRole("status")).textContent).toBe(copy.voice.sampleFailed);
      expect(refused).toHaveBeenCalled();
      expect(play.getAttribute("aria-pressed")).toBe("false");
      expect(document.querySelector("audio")).toBeNull();
    } finally {
      refused.mockRestore();
    }
  });

  it("a sample stopped before it starts says nothing went wrong", async () => {
    let refuse: (e: unknown) => void = () => {};
    const pending = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() => new Promise((_, no) => { refuse = no; }));
    try {
      show([voice("a", "Anna", "en")], "en");
      const play = screen.getByRole("button", { name: copy.voice.sample("Anna") });
      fireEvent.click(play);
      fireEvent.click(screen.getByRole("button", { name: copy.voice.stopSample("Anna") }));
      refuse(new DOMException("Interrupted.", "AbortError"));
      await new Promise((r) => setTimeout(r, 10));
      expect(screen.queryByRole("status")).toBeNull();
    } finally {
      pending.mockRestore();
    }
  });

  it("pressing the voice already chosen reports nothing", () => {
    const onVoice = vi.fn();
    render(
      <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
        <VoiceList voices={[voice("a", "Anna", "en"), voice("b", "Ben", "en", "m")]} voice="a" onVoice={onVoice} />
      </ApiProvider>,
    );
    fireEvent.click(screen.getByRole("radio", { name: /Anna/ }));
    fireEvent.keyDown(screen.getByRole("radio", { name: /Anna/ }), { key: " " });
    expect(onVoice).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("radio", { name: /Ben/ }));
    expect(onVoice).toHaveBeenCalledWith("b");
  });

  it("the tile is the grid's last card but not part of the voice radio group", () => {
    for (const voices of [[voice("a", "Anna", "en")], [voice("x", "Old", "en", "f", { usable: false, reason: "No." })]]) {
      const view = render(
        <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
          <VoiceList voices={voices} voice="" onVoice={() => {}} lang="en" tile={<button type="button">Tile</button>} />
        </ApiProvider>,
      );
      const tile = screen.getByRole("button", { name: "Tile" });
      const group = screen.getByRole("radiogroup");
      const grids = group.querySelectorAll("ul, [data-grid]");
      expect(grids[grids.length - 1]!.lastElementChild!.contains(tile)).toBe(true); // visually the last card
      const owner = document.querySelector("[aria-owns]")!;
      const owned = document.getElementById(owner.getAttribute("aria-owns")!)!;
      expect(owned.contains(tile) && owned.getAttribute("role")).toBe("none");
      expect(owner.contains(group) && !group.contains(owner)).toBe(true); // read after the group, not inside it
      view.unmount();
    }
  });
});

describe("VoiceList studio voices", () => {
  const narrator = voice("narr", "Narrator", "en", "f", { kind: "recorded", shared: true });
  const mine = voice("m", "Mina", "en", "f", { mine: true, kind: "recorded" });
  const library = [voice("b", "Ben", "en"), voice("a", "Anna", "en")];

  it("sets the studio's voices under their own heading, below Your voices and above the library", () => {
    show([...library, narrator, mine], "en");
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(
      [copy.voice.yours, copy.voice.studioVoices, copy.voice.others]);
    expect(copy.voice.studioVoices).toBe("The studio's voices");
    const group = screen.getByRole("heading", { name: copy.voice.studioVoices }).nextElementSibling as HTMLElement;
    expect(within(group).getAllByRole("radio")).toHaveLength(1);
    expect(within(group).getByRole("button", { name: copy.voice.sample("Narrator") })).toBeTruthy();
  });

  it("a studio voice is picked like any other", () => {
    const picked: string[] = [];
    render(
      <ApiProvider api={{ voiceSample: (id: string) => "/s/" + id } as unknown as Api}>
        <VoiceList voices={[...library, narrator]} voice="b" onVoice={(id) => picked.push(id)} lang="en" guest />
      </ApiProvider>,
    );
    fireEvent.click(screen.getByRole("radio", { name: /Narrator/ }));
    expect(picked).toEqual(["narr"]);
  });

  it("is in view whatever its language, and the owner's own shared voice stays under Your voices", () => {
    show([...library, { ...narrator, lang: "de" }, { ...mine, shared: true }], "en");
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(
      [copy.voice.yours, copy.voice.studioVoices, copy.voice.others]);
    expect(within(screen.getByRole("heading", { name: copy.voice.yours }).nextElementSibling as HTMLElement).getAllByRole("radio")).toHaveLength(1);
  });

  it("has no studio heading when nothing is shared", () => {
    show(library, "en");
    expect(screen.queryByRole("heading", { name: copy.voice.studioVoices })).toBeNull();
  });
});
