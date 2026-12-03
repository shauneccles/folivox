import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { ApiProvider, Blocked, type Api } from "../api/client";
import type { Entry, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { MakeVoice } from "./MakeVoice";

const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [], default_engine: "cosyvoice", default_voice: "",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 2.5 },
};
const MADE = { id: "g1-me", name: "Me", gender: "f", lang: "en", kind: "recorded", mine: true, usable: true, reason: null,
  person: null, peaks: [], seconds: 4, warnings: [] } as Voice & { warnings: string[] };

const entry = (state: Entry["state"]): Entry => ({
  id: "e1", pid: "g1", kind: "voice", label: "Voice: calm", book_id: "", created: 0, state, job_id: null, error: null,
  person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null,
});

/** VoiceStep's part: it holds the design entry above the dialog. */
function Holder({ me, mine, onChanged, onMade, start }: {
  me: Me; mine: Voice[]; onChanged: (g: string | null) => void; onMade: (v: Voice, w: string[]) => void;
  start: string | null;
}) {
  const [design, setDesign] = useState<string | null>(start);
  return <MakeVoice me={me} engine="cosyvoice" mine={mine} onChanged={onChanged} onMade={onMade} design={design} onDesign={setDesign} />;
}

function open(api: Partial<Api>, me: Me = ME, onMade: (v: Voice, w: string[]) => void = () => {}, mine: Voice[] = [], onChanged: (g: string | null) => void = () => {}, start: string | null = null) {
  render(
    <ApiProvider api={api as Api}>
      <Holder me={me} mine={mine} onChanged={onChanged} onMade={onMade} start={start} />
    </ApiProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
  return screen.findByRole("dialog", { hidden: true });
}

const tab = (name: string) => screen.getByRole("tab", { name, hidden: true });
const field = (dialog: HTMLElement, label: string) => within(dialog).getByLabelText(label, { selector: "input, textarea" });

afterEach(() => vi.unstubAllGlobals());

async function priced(usd: number | null, api: Partial<Api> = {}) {
  return { designEstimate: async () => ({ usd, provider: "p" }), design: async () => entry("waiting"), jobs: async () => [entry("waiting")], ...api };
}

describe("MakeVoice", () => {
  it("Describe tab absent when may_design is false", async () => {
    await open({});
    expect(tab(copy.voice.record)).toBeTruthy();
    expect(tab(copy.voice.upload)).toBeTruthy();
    expect(screen.queryByRole("tab", { name: copy.voice.describe, hidden: true })).toBeNull();
  });

  it("Describe tab absent when the studio can't describe voices, for the owner too", async () => {
    const owner: Me = { ...ME, id: "owner", role: "owner", may_design: true, can_describe: false, allowance: { usd: 0, period: "once", left: null } };
    await open({}, owner);
    expect(tab(copy.voice.upload)).toBeTruthy();
    expect(screen.queryByRole("tab", { name: copy.voice.describe, hidden: true })).toBeNull();
  });

  it("Upload shows the file chosen, takes what is said, and names what is missing below Add", async () => {
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const dialog = await open({ createVoice });
    fireEvent.click(tab(copy.voice.upload));
    const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    const needs = (parts: string[]) => within(dialog).getByText(copy.needs(parts));
    expect(add.disabled).toBe(true);
    expect(needs([copy.voice.needUpload, copy.voice.needName, copy.voice.needConsent]).id).toBe(add.getAttribute("aria-describedby"));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "me.wav")] } });
    expect(await within(dialog).findByText(copy.voice.chosenFile("me.wav"))).toBeTruthy();
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    expect(needs([copy.voice.needConsent]).textContent).toBe("Tick the consent box to continue.");
    fireEvent.change(field(dialog, copy.voice.transcript), { target: { value: "  Hello there.  " } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    await waitFor(() => expect(add.disabled).toBe(false));
    expect(add.getAttribute("aria-describedby")).toBeNull();
    fireEvent.click(add);
    await waitFor(() => expect(createVoice).toHaveBeenCalled());
    expect(createVoice.mock.calls[0]![0].get("transcript")).toBe("Hello there.");
  });

  it("Gender is optional, says so, and is never what Add waits for", async () => {
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const dialog = await open({ createVoice });
    fireEvent.click(tab(copy.voice.upload));
    expect(within(dialog).getByText(copy.voice.gender).textContent).toBe("Gender (optional)");
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "me.wav")] } });
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    await waitFor(() => expect(add.disabled).toBe(false)); // no gender picked
    fireEvent.click(add);
    await waitFor(() => expect(createVoice).toHaveBeenCalled());
    expect(createVoice.mock.calls[0]![0].get("gender")).toBe("");
  });

  it("Check the price names what it needs while it is off", async () => {
    const dialog = await open(await priced(0.4), { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    expect(within(dialog).getByText(copy.needs([copy.voice.needDescription]))).toBeTruthy();
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    expect(within(dialog).queryByText(copy.needs([copy.voice.needDescription]))).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    expect(await within(dialog).findByText(copy.needs([copy.voice.needAgree]))).toBeTruthy();
  });

  it("record without microphone shows the Upload hint", async () => {
    const dialog = await open({});
    expect(within(dialog).getByText(copy.voice.noRecording)).toBeTruthy();
    expect(within(dialog).queryByRole("button", { name: copy.voice.startRecording, hidden: true })).toBeNull();
  });

  it("a refused microphone says so and points to Upload", async () => {
    class FakeRecorder {}
    vi.stubGlobal("MediaRecorder", FakeRecorder);
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => { throw new DOMException("Permission denied", "NotAllowedError"); } } });
    const dialog = await open({});
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.startRecording, hidden: true }));
    expect(await within(dialog).findByText(copy.voice.micRefused)).toBeTruthy();
    expect(within(dialog).queryByText(copy.voice.noRecording)).toBeNull();
  });

  it("Upload says what it needs", async () => {
    const dialog = await open({});
    fireEvent.click(tab(copy.voice.upload));
    expect(within(dialog).getByText(copy.voice.uploadNeeds)).toBeTruthy();
  });

  it("on a studio that can't hear recordings, Upload needs the words and says why", async () => {
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const dialog = await open({ createVoice }, { ...ME, transcriber: false });
    fireEvent.click(tab(copy.voice.upload));
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [new File(["x"], "me.wav")] } });
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    expect(within(dialog).getByText(copy.needs([copy.voice.needTranscript]))).toBeTruthy();
    expect(within(dialog).getByText(copy.voice.transcriptWhy)).toBeTruthy();
    fireEvent.change(field(dialog, copy.voice.transcriptNeeded), { target: { value: "Hello there." } });
    await waitFor(() => expect(add.disabled).toBe(false));
  });

  it("an older server that doesn't say keeps the words optional", async () => {
    const dialog = await open({});
    fireEvent.click(tab(copy.voice.upload));
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [new File(["x"], "me.wav")] } });
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    await waitFor(() => expect(add.disabled).toBe(false));
    expect(field(dialog, copy.voice.transcript)).toBeTruthy();
    expect(within(dialog).queryByText(copy.voice.transcriptWhy)).toBeNull();
  });

  it("a microphone that fails another way says recording isn't available", async () => {
    class FakeRecorder {}
    vi.stubGlobal("MediaRecorder", FakeRecorder);
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => { throw new Error("denied"); } } });
    const dialog = await open({});
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.startRecording, hidden: true }));
    expect(await within(dialog).findByText(copy.voice.noRecording)).toBeTruthy();
  });

  it("after a take the button says Record again and the line says how long: a recording of at least ten seconds is added with the consent", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      class FakeRecorder {
        mimeType = "audio/webm";
        state = "inactive";
        ondataavailable: ((e: { data: Blob }) => void) | null = null;
        onstop: (() => void) | null = null;
        start() { this.state = "recording"; }
        stop() {
          this.state = "inactive";
          this.ondataavailable?.({ data: new Blob(["voice"]) });
          this.onstop?.();
        }
      }
      vi.stubGlobal("MediaRecorder", FakeRecorder);
      vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } });
      const createVoice = vi.fn(async (_f: FormData) => MADE);
      const onMade = vi.fn();
      const dialog = await open({ createVoice }, ME, onMade);
      fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.startRecording, hidden: true }));
      const stop = await within(dialog).findByRole("button", { name: copy.voice.stopRecording, hidden: true });
      expect((stop as HTMLButtonElement).disabled).toBe(true);
      await act(async () => { vi.advanceTimersByTime(10_000); });
      expect((stop as HTMLButtonElement).disabled).toBe(false);
      await act(async () => { vi.advanceTimersByTime(8_000); });
      fireEvent.click(stop);
      expect(await within(dialog).findByText(copy.voice.gotIt(18))).toBeTruthy();
      expect(within(dialog).getByRole("button", { name: copy.voice.recordAgain, hidden: true })).toBeTruthy();
      fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
      fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
      fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }));
      await waitFor(() => expect(createVoice).toHaveBeenCalled());
      const form = createVoice.mock.calls[0]![0];
      expect(form.get("consent")).toBe("true");
      expect(form.get("name")).toBe("Me");
      expect(form.get("engine")).toBe("cosyvoice");
      expect((form.get("file") as File).name).toBe("recording.webm");
      expect(form.get("transcript")).toBe(copy.voice.scriptText); // what it showed to read aloud
      await waitFor(() => expect(onMade).toHaveBeenCalledWith(MADE, []));
    } finally {
      vi.useRealTimers();
    }
  });

  describe("the level meter", () => {
    class FakeRecorder {
      mimeType = "audio/webm";
      state = "inactive";
      ondataavailable: ((e: { data: Blob }) => void) | null = null;
      onstop: (() => void) | null = null;
      start() { this.state = "recording"; }
      stop() {
        this.state = "inactive";
        this.ondataavailable?.({ data: new Blob(["voice"]) });
        this.onstop?.();
      }
    }
    const contexts: { close: ReturnType<typeof vi.fn> }[] = [];
    class FakeAudioContext {
      close = vi.fn(async () => {});
      resume = vi.fn(async () => {});
      constructor() { contexts.push(this); }
      createAnalyser() {
        return { fftSize: 32, getFloatTimeDomainData: (a: Float32Array) => a.fill(0.1) };
      }
      createMediaStreamSource() { return { connect() {} }; }
    }
    const microphone = (allowed = true) => {
      vi.stubGlobal("MediaRecorder", FakeRecorder);
      vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => {
        if (!allowed) throw new Error("denied");
        return { getTracks: () => [{ stop() {} }] };
      } } });
    };
    const record = async (dialog: HTMLElement) => {
      fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.startRecording, hidden: true }));
      return within(dialog).findByRole("button", { name: copy.voice.stopRecording, hidden: true });
    };
    afterEach(() => { contexts.length = 0; vi.useRealTimers(); });

    it("the level meter closes when recording stops", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      vi.stubGlobal("AudioContext", FakeAudioContext);
      microphone();
      const dialog = await open({});
      const stop = await record(dialog);
      expect(contexts).toHaveLength(1);
      expect(contexts[0]!.close).not.toHaveBeenCalled();
      await act(async () => { vi.advanceTimersByTime(10_000); });
      fireEvent.click(stop);
      await waitFor(() => expect(contexts[0]!.close).toHaveBeenCalledTimes(1));
    });

    it("the level meter closes when the dialog closes", async () => {
      vi.stubGlobal("AudioContext", FakeAudioContext);
      microphone();
      const dialog = await open({});
      await record(dialog);
      expect(contexts).toHaveLength(1);
      fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.cancel, hidden: true }));
      await waitFor(() => expect(contexts[0]!.close).toHaveBeenCalledTimes(1));
    });

    it("no microphone access shows the existing message and makes no AudioContext", async () => {
      vi.stubGlobal("AudioContext", FakeAudioContext);
      microphone(false);
      const dialog = await open({});
      fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.startRecording, hidden: true }));
      expect(await within(dialog).findByText(copy.voice.noRecording)).toBeTruthy();
      expect(contexts).toHaveLength(0);
    });

    it("no Web Audio still records", async () => {
      vi.stubGlobal("AudioContext", undefined);
      microphone();
      const dialog = await open({});
      const stop = await record(dialog);
      expect(within(dialog).getByText(copy.voice.recording(0))).toBeTruthy();
      expect(stop).toBeTruthy();
    });

    it("shows the ring to 30 seconds with a tick at 10", async () => {
      vi.stubGlobal("AudioContext", FakeAudioContext);
      microphone();
      const dialog = await open({});
      await record(dialog);
      expect(dialog.querySelector('[data-slot="record-ring"]')).toBeTruthy();
      expect(dialog.querySelector('[data-slot="record-ring-tick"]')).toBeTruthy();
    });
  });

  it("consent unticked keeps Add disabled", async () => {
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const dialog = await open({ createVoice });
    fireEvent.click(tab(copy.voice.upload));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "me.wav")] } });
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    await waitFor(() => expect(add.disabled).toBe(false));
    fireEvent.click(add);
    await waitFor(() => expect(createVoice).toHaveBeenCalled());
    expect((createVoice.mock.calls[0]![0].get("file") as File).name).toBe("me.wav");
  });

  it("design shows estimate and left, needs the tick", async () => {
    const designEstimate = vi.fn(async () => ({ usd: 0.4, provider: "p" }));
    const design = vi.fn(async () => entry("waiting"));
    const dialog = await open({ designEstimate, design, jobs: async () => [entry("waiting")] }, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "A calm older man" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    expect((await within(dialog).findByText(/About \$0\.40/)).textContent).toContain("$2.50 left");
    const make = within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }) as HTMLButtonElement;
    expect(make.disabled).toBe(true);
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.confirmCost, hidden: true }));
    await waitFor(() => expect(make.disabled).toBe(false));
    fireEvent.click(make);
    await waitFor(() => expect(design).toHaveBeenCalledWith({ description: "A calm older man", lang: "en", confirm_cost: true }));
    expect(await within(dialog).findByText(copy.voice.waiting)).toBeTruthy();
  });

  it("a finished design lets the person hear the takes and keep one with a name", async () => {
    const keepDesign = vi.fn(async () => MADE);
    const onMade = vi.fn();
    let made = false;
    const dialog = await open({
      designEstimate: async () => ({ usd: 0.4, provider: "p" }),
      design: async () => { made = true; return entry("waiting"); },
      jobs: async () => (made ? [entry("done")] : []),
      designTake: (id: string, i: number) => `/api/v2/voices/design/${id}/takes/${i}`,
      keepDesign,
    }, { ...ME, may_design: true, can_describe: true }, onMade);
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("checkbox", { name: copy.voice.confirmCost, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("radio", { name: copy.voice.take(2), hidden: true }));
    expect(document.querySelector("audio")).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.sample(copy.voice.take(2)), hidden: true }));
    expect(document.querySelector("audio")!.getAttribute("src")).toBe("/api/v2/voices/design/e1/takes/1");
    const keep = within(dialog).getByRole("button", { name: copy.voice.keep, hidden: true }) as HTMLButtonElement;
    expect(keep.disabled).toBe(true);
    fireEvent.change(field(dialog, copy.voice.keepName), { target: { value: "Calm man" } });
    await waitFor(() => expect(keep.disabled).toBe(false));
    fireEvent.click(keep);
    await waitFor(() => expect(keepDesign).toHaveBeenCalledWith("e1", 1, "Calm man", undefined));
    await waitFor(() => expect(onMade).toHaveBeenCalledWith(MADE, []));
  });

  it("reopening the dialog finds consent unticked and the form empty", async () => {
    const dialog = await open({});
    fireEvent.click(tab(copy.voice.upload));
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.cancel, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    const again = await screen.findByRole("dialog", { hidden: true });
    fireEvent.click(tab(copy.voice.upload));
    expect(within(again).getByRole("checkbox", { name: copy.voice.consent, hidden: true }).getAttribute("aria-checked")).toBe("false");
    expect((field(again, copy.voice.name) as HTMLInputElement).value).toBe("");
  });

  it("changing the description clears the confirm tick", async () => {
    const dialog = await open(await priced(0.4), { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    const tick = await within(dialog).findByRole("checkbox", { name: copy.voice.confirmCost, hidden: true });
    fireEvent.click(tick);
    await waitFor(() => expect(tick.getAttribute("aria-checked")).toBe("true"));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm and low" } });
    expect(within(dialog).queryByRole("checkbox", { name: copy.voice.confirmCost, hidden: true })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: copy.voice.makeVoices, hidden: true })).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    const fresh = await within(dialog).findByRole("checkbox", { name: copy.voice.confirmCost, hidden: true });
    expect(fresh.getAttribute("aria-checked")).toBe("false");
  });

  it("a free estimate needs no tick, an unknown price says so in plain words", async () => {
    const dialog = await open(await priced(0), { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    expect(await within(dialog).findByText(/About \$0\.00/)).toBeTruthy();
    expect(within(dialog).queryByRole("checkbox", { name: copy.voice.confirmCost, hidden: true })).toBeNull();
    expect((within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("an unknown price renders plain copy and still needs the tick", async () => {
    const dialog = await open(await priced(null), { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    expect(await within(dialog).findByText(new RegExp(copy.voice.priceUnknown))).toBeTruthy();
    expect((within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("the Describe language list leaves out Dutch, Record and Upload keep it", async () => {
    const dialog = await open({}, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(within(dialog).getByRole("combobox", { name: copy.voice.language, hidden: true }));
    expect(await screen.findByRole("option", { name: "Dutch", hidden: true })).toBeTruthy();
    fireEvent.click(await screen.findByRole("option", { name: "English", hidden: true }));
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.click(await within(dialog).findByRole("combobox", { name: copy.voice.language, hidden: true }));
    expect(await screen.findByRole("option", { name: "German", hidden: true })).toBeTruthy();
    expect(screen.queryByRole("option", { name: "Dutch", hidden: true })).toBeNull();
  });

  it("Your voices tab appears only with own voices, and renames and deletes from there", async () => {
    const own = { ...MADE, name: "My voice" } as Voice;
    const renameVoice = vi.fn(async () => ({ ...own, name: "Me" }));
    const deleteVoice = vi.fn(async () => {});
    const onChanged = vi.fn();
    const dialog = await open({ renameVoice, deleteVoice }, ME, () => {}, [own], onChanged);
    fireEvent.click(tab(copy.voice.yourVoicesTab));
    fireEvent.change(within(dialog).getByLabelText(copy.voice.renameField("My voice")), { target: { value: "Me" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.rename, hidden: true }));
    await waitFor(() => expect(renameVoice).toHaveBeenCalledWith("g1-me", "Me"));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(null));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.remove, hidden: true }));
    expect(deleteVoice).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.removeSure, hidden: true }));
    await waitFor(() => expect(deleteVoice).toHaveBeenCalledWith("g1-me"));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith("g1-me"));
  });

  it("without own voices there is no Your voices tab", async () => {
    await open({});
    expect(screen.queryByRole("tab", { name: copy.voice.yourVoicesTab, hidden: true })).toBeNull();
  });

  it("a refused design shows the server's reasons, not a generic failure", async () => {
    const design = vi.fn(async () => { throw new Blocked([
      { code: "over_allowance", message: "This would cost about $0.40, and you have $0.10 left.", blocking: true, fix: null },
    ]); });
    const dialog = await open(await priced(0.4, { design }), { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("checkbox", { name: copy.voice.confirmCost, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }));
    expect(await within(dialog).findByText("This would cost about $0.40, and you have $0.10 left.")).toBeTruthy();
    expect(within(dialog).queryByText(copy.somethingWentWrong)).toBeNull();
  });

  it("an estimate above what is left disables Make the voices before the click, with the reason beside it", async () => {
    const dialog = await open(await priced(3), { ...ME, may_design: true, can_describe: true }); // left is 2.5
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("checkbox", { name: copy.voice.confirmCost, hidden: true }));
    const make = within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }) as HTMLButtonElement;
    expect(make.disabled).toBe(true);
    expect(within(dialog).getByText(copy.voice.overAllowance(2.5))).toBeTruthy();
  });

  it("Make the voices is off while its request runs, so one click makes one design", async () => {
    let finish: (e: Entry) => void = () => {};
    const design = vi.fn(() => new Promise<Entry>((r) => { finish = r; }));
    const dialog = await open(await priced(0, { design }), { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    const make = await within(dialog).findByRole("button", { name: copy.voice.makeVoices, hidden: true }) as HTMLButtonElement;
    fireEvent.click(make);
    await waitFor(() => expect(make.disabled).toBe(true));
    fireEvent.click(make);
    expect(design).toHaveBeenCalledTimes(1);
    await act(async () => { finish(entry("waiting")); });
  });

  it("closing the dialog keeps the paid takes: reopening lands on them", async () => {
    let made = false;
    const dialog = await open({
      ...(await priced(0.4)), design: async () => { made = true; return entry("done"); }, jobs: async () => (made ? [entry("done")] : []),
      designTake: (id: string, i: number) => `/t/${id}/${i}`,
    }, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("checkbox", { name: copy.voice.confirmCost, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.makeVoices, hidden: true }));
    await within(dialog).findByRole("radio", { name: copy.voice.take(1), hidden: true });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.cancel, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    const again = await screen.findByRole("dialog", { hidden: true });
    expect(await within(again).findByRole("radio", { name: copy.voice.take(1), hidden: true })).toBeTruthy();
    expect(within(again).queryByRole("button", { name: copy.voice.makeVoices, hidden: true })).toBeNull();
  });

  it("a design that is waiting to be kept is found when the dialog opens", async () => {
    const dialog = await open({
      jobs: async () => [entry("done")], designTake: (id: string, i: number) => `/t/${id}/${i}`,
    }, { ...ME, may_design: true, can_describe: true });
    expect(await within(dialog).findByRole("radio", { name: copy.voice.take(2), hidden: true })).toBeTruthy();
  });

  it("a design the server says was kept is not offered after a reload", async () => {
    const dialog = await open({
      jobs: async () => [{ ...entry("done"), kept: "g1-calm" }], designTake: (id: string, i: number) => `/t/${id}/${i}`,
    }, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    await within(dialog).findByRole("button", { name: copy.voice.checkPrice, hidden: true });
    expect(within(dialog).queryByRole("radio", { name: copy.voice.take(1), hidden: true })).toBeNull();
  });

  it("Describe another voice lets go of a held design without keeping it", async () => {
    const keepDesign = vi.fn(async () => MADE);
    const dialog = await open({
      jobs: async () => [entry("done")], designTake: (id: string, i: number) => `/t/${id}/${i}`, keepDesign,
    }, { ...ME, may_design: true, can_describe: true });
    await within(dialog).findByRole("radio", { name: copy.voice.take(1), hidden: true });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.another, hidden: true }));
    expect(await within(dialog).findByRole("button", { name: copy.voice.checkPrice, hidden: true })).toBeTruthy();
    expect(within(dialog).queryByRole("radio", { name: copy.voice.take(1), hidden: true })).toBeNull();
    expect(keepDesign).not.toHaveBeenCalled();
  });

  it("a design that ended in error offers Describe another voice", async () => {
    const dialog = await open({
      ...(await priced(0)), design: async () => entry("waiting"),
      jobs: async () => [{ ...entry("error"), error: "ElevenLabs HTTP 503: upstream overloaded", cause: "busy" as const }],
    }, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("button", { name: copy.voice.makeVoices, hidden: true }));
    // the one failure wording, as a book's row says it; a guest never reads the raw text (batch 2 re-check)
    expect(await within(dialog).findByText(copy.failure.causes.busy!)).toBeTruthy();
    expect(within(dialog).queryByText(/ElevenLabs|HTTP 503/)).toBeNull();
    expect(within(dialog).queryByRole("alert")).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.another, hidden: true }));
    expect(await within(dialog).findByRole("button", { name: copy.voice.checkPrice, hidden: true })).toBeTruthy();
    expect(within(dialog).queryByText(copy.failure.causes.busy!)).toBeNull();
  });

  it("a design whose voice was kept is not offered again", async () => {
    let made = false;
    let kept: string | null = null;
    const dialog = await open({
      ...(await priced(0)), design: async () => { made = true; return entry("done"); },
      jobs: async () => (made ? [{ ...entry("done"), kept }] : []), // the server marks the entry once a voice is kept
      designTake: (id: string, i: number) => `/t/${id}/${i}`, keepDesign: async () => { kept = MADE.id; return MADE; },
    }, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    fireEvent.change(field(dialog, copy.voice.description), { target: { value: "calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("button", { name: copy.voice.makeVoices, hidden: true }));
    await within(dialog).findByRole("radio", { name: copy.voice.take(1), hidden: true });
    fireEvent.change(field(dialog, copy.voice.keepName), { target: { value: "Calm" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.keep, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    const again = await screen.findByRole("dialog", { hidden: true });
    fireEvent.click(tab(copy.voice.describe));
    await within(again).findByRole("button", { name: copy.voice.checkPrice, hidden: true });
    expect(within(again).queryByRole("radio", { name: copy.voice.take(1), hidden: true })).toBeNull();
  });

  it("another person's or an unfinished or kept design is not offered", async () => {
    const kept = vi.fn(async () => MADE);
    const dialog = await open({
      jobs: async () => [{ ...entry("done"), id: "other", pid: "g2" }, { ...entry("running"), id: "busy" }],
      designTake: (id: string, i: number) => `/t/${id}/${i}`, keepDesign: kept,
    }, { ...ME, may_design: true, can_describe: true });
    fireEvent.click(tab(copy.voice.describe));
    await waitFor(() => expect(within(dialog).getByRole("button", { name: copy.voice.checkPrice, hidden: true })).toBeTruthy());
    expect(within(dialog).queryByRole("radio", { name: copy.voice.take(1), hidden: true })).toBeNull();
  });

  it("Add this voice shows it is working and cannot be pressed twice", async () => {
    let finish: (v: typeof MADE) => void = () => {};
    const createVoice = vi.fn(() => new Promise<typeof MADE>((r) => { finish = r; }));
    const dialog = await open({ createVoice });
    fireEvent.click(tab(copy.voice.upload));
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [new File(["x"], "me.wav")] } });
    fireEvent.change(field(dialog, copy.voice.name), { target: { value: "Me" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
    const add = within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;
    await waitFor(() => expect(add.disabled).toBe(false));
    fireEvent.click(add);
    const busy = await within(dialog).findByRole("button", { name: copy.voice.adding, hidden: true }) as HTMLButtonElement;
    expect(busy.disabled).toBe(true);
    fireEvent.click(busy);
    expect(createVoice).toHaveBeenCalledTimes(1);
    await act(async () => { finish(MADE); });
  });

  it("deleting the last own voice moves the dialog from Your voices to Record", async () => {
    const own = { ...MADE, name: "My voice" } as Voice;
    const deleteVoice = vi.fn(async () => {});
    function Gone() {
      const [mine, setMine] = useState<Voice[]>([own]);
      return (
        <ApiProvider api={{ deleteVoice, jobs: async () => [] } as unknown as Api}>
          <MakeVoice me={ME} engine="cosyvoice" mine={mine} onChanged={() => setMine([])} onMade={() => {}} design={null} onDesign={() => {}} />
        </ApiProvider>
      );
    }
    render(<Gone />);
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    fireEvent.click(tab(copy.voice.yourVoicesTab));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.remove, hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.voice.removeSure, hidden: true }));
    await waitFor(() => expect(tab(copy.voice.record).getAttribute("aria-selected")).toBe("true"));
    expect(within(dialog).getByText(copy.voice.noRecording)).toBeTruthy();
  });
});
