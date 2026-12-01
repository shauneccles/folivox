import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { CheckReport, CheckState, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { MakeVoice } from "./MakeVoice";

const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [], default_engine: "cosyvoice3", default_voice: "",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 2.5 },
};
const MADE = { id: "g1-me", name: "Me", gender: "f", lang: "en", kind: "recorded", mine: true, usable: true, reason: null,
  person: null, peaks: [], seconds: 4, warnings: [] } as Voice & { warnings: string[] };

const green = { snr_db: "green", clipped: "green", c50_db: "green", level_spread_db: "green", lead_s: "green", trail_s: "green" } as const;

function report(over: Partial<CheckReport> = {}): CheckReport {
  return {
    complete: true, checked_at: 0, stamp: "s", lang: "en",
    lights: { transcript: "green", sound: "green", likeness: "green" },
    transcript: { heard: "", diffs: [], light: "green", reason: null, mergeable: false },
    sound: { light: "green", lights: { ...green }, seconds: 22 },
    likeness: { light: "green", reason: null, pending: false, to_clip: 0.8, to_source: null },
    renders: ["now-0.flac", "now-1.flac"], proposals: [],
    ...over,
  };
}
const done = (r: CheckReport): CheckState => ({ state: "done", progress: null, report: r });

async function upload(api: Partial<Api>, words = "We walked to the key at dawn and the gulls cried.") {
  const onMade = vi.fn();
  render(
    <ApiProvider api={{ voiceSample: () => "", draftAudio: () => "", ...api } as Api}>
      <MakeVoice me={ME} engine="cosyvoice3" mine={[]} onChanged={() => {}} onMade={onMade} design={null} onDesign={() => {}} />
    </ApiProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
  const dialog = await screen.findByRole("dialog", { hidden: true });
  fireEvent.click(screen.getByRole("tab", { name: copy.voice.upload, hidden: true }));
  fireEvent.change(within(dialog).getByLabelText(copy.voice.transcript, { selector: "textarea" }), { target: { value: words } });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(["x"], "reading.wav")] } });
  fireEvent.change(within(dialog).getByLabelText(copy.voice.name, { selector: "input" }), { target: { value: "Sam" } });
  fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.voice.consent, hidden: true }));
  return { dialog, onMade };
}

const addButton = (dialog: HTMLElement) => within(dialog).getByRole("button", { name: copy.voice.add, hidden: true }) as HTMLButtonElement;

describe("the clip check in Make your own voice", () => {
  it("Add stays enabled whatever the check says", async () => {
    const red = report({
      lights: { transcript: "green", sound: "red", likeness: "red" },
      sound: { light: "red", lights: { ...green, c50_db: "red" }, seconds: 22 },
      likeness: { light: "red", reason: null, pending: false, to_clip: 0.3, to_source: null },
    });
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const { dialog } = await upload({ checkDraft: async () => ({ token: "t1", seconds: 22 }), draft: async () => done(red), createVoice });
    expect(await within(dialog).findByText(copy.check.soundRed.c50_db!, { exact: false })).toBeTruthy();
    expect(within(dialog).getByText(copy.check.tips.c50_db!, { exact: false })).toBeTruthy();
    expect(within(dialog).getByText(copy.check.addAnyway)).toBeTruthy();
    await waitFor(() => expect(addButton(dialog).disabled).toBe(false));
    fireEvent.click(addButton(dialog));
    await waitFor(() => expect(createVoice).toHaveBeenCalled());
    expect(createVoice.mock.calls[0]![0].get("check")).toBe("t1");
  });

  it("a difference can be accepted or kept", async () => {
    const typed = "We walked to the key at dawn and the gulls cried.";
    const r = report({
      lights: { transcript: "red", sound: "green", likeness: "green" },
      transcript: { heard: "we walked to the quay at dawn and the old gulls cried", light: "red", reason: null, mergeable: true,
        diffs: [{ typed: "key", heard: "quay", major: true }, { typed: "", heard: "old", major: true }] },
    });
    const draftTranscript = vi.fn(async (_t: string, use: number[]) =>
      ({ transcript: use.includes(0) ? typed.replace("key", "quay") : typed }));
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const { dialog } = await upload({ checkDraft: async () => ({ token: "t2", seconds: 12 }), draft: async () => done(r), draftTranscript, createVoice }, typed);
    expect(await within(dialog).findByText(copy.check.toLookAt(2), { exact: false })).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.check.use("quay"), hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.check.leaveOut, hidden: true }));
    await waitFor(() => expect(draftTranscript).toHaveBeenLastCalledWith("t2", [0]));
    expect(within(dialog).getByRole("button", { name: copy.check.use("quay"), hidden: true }).getAttribute("aria-pressed")).toBe("true");
    expect(within(dialog).getByRole("button", { name: copy.check.leaveOut, hidden: true }).getAttribute("aria-pressed")).toBe("true");
    expect(await within(dialog).findByText(copy.check.difference)).toBeTruthy(); // with/without, once the words are merged
    await act(async () => {}); // the choice reaches the dialog in the effect after that render
    fireEvent.click(addButton(dialog));
    await waitFor(() => expect(createVoice).toHaveBeenCalled());
    const form = createVoice.mock.calls[0]![0];    expect(form.get("check")).toBe("t2");
    expect(form.get("transcript")).toBe(typed.replace("key", "quay"));
  });

  it("the report finishes in Your voices if the voice is added first", async () => {
    const running: CheckState = { state: "running", progress: { stage: "transcript", wait: null }, report: null };
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const draft = vi.fn(async () => running);
    const { dialog, onMade } = await upload({ checkDraft: async () => ({ token: "t3", seconds: 12 }), draft, createVoice });
    expect(await within(dialog).findByText(copy.check.carryOn)).toBeTruthy();
    await waitFor(() => expect(draft).toHaveBeenCalledWith("t3"));
    await waitFor(() => expect(addButton(dialog).disabled).toBe(false));
    fireEvent.click(addButton(dialog));
    await waitFor(() => expect(onMade).toHaveBeenCalled());
    expect(createVoice.mock.calls[0]![0].get("check")).toBe("t3"); // the studio checks the new voice on from where it is
  });

  it("no light is colour alone", async () => {
    const mixed = report({
      lights: { transcript: "unknown", sound: "amber", likeness: "red" },
      transcript: { heard: "", diffs: [], light: "unknown", reason: "This studio can't listen to recordings.", mergeable: false },
      sound: { light: "amber", lights: { ...green, snr_db: "amber" }, seconds: 22 },
      likeness: { light: "red", reason: null, pending: false, to_clip: 0.3, to_source: null },
    });
    const { dialog } = await upload({ checkDraft: async () => ({ token: "t4", seconds: 12 }), draft: async () => done(mixed) });
    await within(dialog).findByText(copy.check.noListen);
    const rows = dialog.querySelectorAll("[data-light]");
    expect(rows.length).toBe(3);
    const shapes = Array.from(rows, (row) => row.querySelector("svg[data-shape]")!.getAttribute("data-shape"));
    expect(shapes).toEqual(["maybe", "maybe", "fix"]);
    for (const row of Array.from(rows)) expect(row.querySelector("h4")!.textContent).toMatch(/·\s*\S+/); // a word beside each icon
  });

  it("a check that couldn't run says so and can run again", async () => {
    const checkDraft = vi.fn(async () => ({ token: "t5", seconds: 12 }));
    const { dialog } = await upload({ checkDraft, draft: async () => ({ state: "failed", progress: null, report: null }) });
    expect(await within(dialog).findByText(copy.check.couldntRun)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.check.checkAgain, hidden: true }));
    await waitFor(() => expect(checkDraft).toHaveBeenCalledTimes(2));
  });

  it("a long file suggests its clearest part, and Use this part adds that part", async () => {
    const r = report({
      sound: { light: "red", lights: { ...green, snr_db: "red" }, seconds: 16 },
      proposals: [{ id: "w1", kind: "window", transcript: "Heard in the part.", start: 14, end: 29, clip: "w-abc123.flac",
        render: "p-abc123.flac", sound: { light: "green" }, likeness: null, state: "open" }],
    });
    const createVoice = vi.fn(async (_f: FormData) => MADE);
    const { dialog } = await upload({ checkDraft: async () => ({ token: "t6", seconds: 48 }), draft: async () => done(r), createVoice }, "");
    expect(await within(dialog).findByText(copy.check.fileIs(48))).toBeTruthy();
    expect(within(dialog).getByText("0:14 – 0:29")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.check.usePart, hidden: true }));
    fireEvent.click(addButton(dialog));
    await waitFor(() => expect(createVoice).toHaveBeenCalled());
    expect(createVoice.mock.calls[0]![0].get("window")).toBe("w1");
  });
});
