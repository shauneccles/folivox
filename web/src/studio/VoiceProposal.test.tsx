import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { CheckReport, Me, Rerender, Voice } from "../api/types";
import { copy } from "../copy";
import { MeContext } from "../shell/useMe";
import { ProposalNote } from "./VoiceProposal";

const ME: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [], default_engine: "cosyvoice3", default_voice: "",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 10, period: "month", left: 6 },
};
const SAM = (open: number): Voice => ({ id: "g1-sam", name: "Sam", gender: "", lang: "en", kind: "recorded", mine: true,
  usable: true, reason: null, person: null, peaks: [], seconds: 22, check: { state: "done", lights: null, open } });
const green = { snr_db: "green", clipped: "green", c50_db: "green", level_spread_db: "green", lead_s: "green", trail_s: "green" } as const;
const REPORT: CheckReport = {
  complete: true, checked_at: 0, stamp: "s", lang: "en",
  lights: { transcript: "amber", sound: "amber", likeness: "green" },
  transcript: { heard: "the sea's edge", diffs: [{ typed: "sea", heard: "sea's", major: false }], light: "amber", reason: null, mergeable: true },
  sound: { light: "amber", lights: { ...green, c50_db: "amber" }, seconds: 22, c50_db: 9 },
  likeness: { light: "green", reason: null, pending: false, to_clip: 0.8, to_source: null },
  renders: ["now-0.flac", "now-1.flac"],
  proposals: [
    { id: "t1", kind: "transcript", transcript: "the sea's edge", start: null, end: null, clip: null, render: "p-t1.flac", sound: null, likeness: null, state: "open" },
    { id: "w1", kind: "window", transcript: "the sea's edge", start: 3, end: 17, clip: "w-w1.flac", render: "p-w1.flac",
      sound: { light: "green", c50_db: 15, lights: { ...green } }, likeness: null, state: "open" },
  ],
};
const offer = (usd: number | null): Rerender => ({
  books: [1, 2, 3].map((n) => ({ book_id: `b${n}`, title: `Book ${n}`, entry_id: `e${n}`, audio_seconds: 3600, gpu_seconds: 3200, usd: usd === null ? null : usd / 3 })),
  gpu_seconds: 9600, usd, ahead: 1,
});

function show(api: Partial<Api>, voices: Voice[], onChanged = () => {}) {
  render(
    <ApiProvider api={{ checkAudio: () => "", voiceCheck: async () => ({ state: "done", progress: null, report: REPORT }), ...api } as Api}>
      <MeContext.Provider value={ME}><ProposalNote voices={voices} onChanged={onChanged} /></MeContext.Provider>
    </ApiProvider>,
  );
}

async function openSheet() {
  fireEvent.click(await screen.findByRole("button", { name: copy.check.lookAt }));
  return screen.findByRole("dialog", { hidden: true });
}

describe("a voice proposal", () => {
  it("the note is one control and only while a proposal waits", async () => {
    const { unmount } = render(
      <ApiProvider api={{ voiceCheck: async () => ({ state: "done", progress: null, report: REPORT }) } as unknown as Api}>
        <MeContext.Provider value={ME}><ProposalNote voices={[SAM(0)]} onChanged={() => {}} /></MeContext.Provider>
      </ApiProvider>,
    );
    expect(screen.queryByRole("note")).toBeNull();
    unmount();
    show({}, [SAM(2)]);
    const note = await screen.findByRole("note");
    expect(within(note).getAllByRole("button").length).toBe(1);
    expect(await within(note).findByText(copy.check.note("Sam", [copy.check.foundPart, copy.check.foundWord]))).toBeTruthy();
  });

  it("a stale accept shows the 409 words", async () => {
    const stale = "This voice changed since it was checked. Check it again.";
    show({ acceptProposal: async () => { throw new ApiFailure(stale, 409); } }, [SAM(2)]);
    const sheet = await openSheet();
    expect(within(sheet).getByText(copy.check.nothingChanges)).toBeTruthy();
    fireEvent.click(within(sheet).getByRole("button", { name: copy.check.useBetter, hidden: true }));
    expect((await within(sheet).findByRole("alert", { hidden: true })).textContent).toBe(stale);
  });

  it("a free reader queues with no approval and sees its place in line", async () => {
    const rerender = vi.fn(async (_v: string, _b: string[], _c: boolean) => ({ jobs: [{ position: 2 }, { position: 3 }, { position: 4 }], problems: {} }));
    show({ acceptProposal: async () => ({ voice: SAM(0), rerender: offer(0) }), rerender }, [SAM(2)]);
    const sheet = await openSheet();
    fireEvent.click(within(sheet).getByRole("button", { name: copy.check.useBetter, hidden: true }));
    expect(await within(sheet).findByText(copy.check.remakeAsk("Sam"))).toBeTruthy();
    expect(within(sheet).getByText(copy.check.remakeFree(3, "2 h 40 min"))).toBeTruthy();
    fireEvent.click(within(sheet).getByRole("button", { name: copy.check.makeAgain, hidden: true }));
    await waitFor(() => expect(rerender).toHaveBeenCalledWith("g1-sam", ["b1", "b2", "b3"], false));
    expect(await within(sheet).findByText(copy.check.queued(3, 2))).toBeTruthy();
  });

  it("a paid reader must tick the price first", async () => {
    const rerender = vi.fn(async () => ({ jobs: [{ position: 1 }], problems: {} }));
    show({ acceptProposal: async () => ({ voice: SAM(0), rerender: offer(4.8) }), rerender }, [SAM(2)]);
    const sheet = await openSheet();
    fireEvent.click(within(sheet).getByRole("button", { name: copy.check.useBetter, hidden: true }));
    const make = (await within(sheet).findByRole("button", { name: copy.check.makeAgain, hidden: true })) as HTMLButtonElement;
    expect(within(sheet).getByText(copy.check.remakePaid(3, 4.8, 6))).toBeTruthy();
    expect(make.disabled).toBe(true);
    fireEvent.click(within(sheet).getByRole("checkbox", { name: copy.check.agree(4.8), hidden: true }));
    await waitFor(() => expect(make.disabled).toBe(false));
    fireEvent.click(make);
    await waitFor(() => expect(rerender).toHaveBeenCalledWith("g1-sam", ["b1", "b2", "b3"], true));
  });

  it("Keep mine dismisses every proposal and changes nothing else", async () => {
    const dismissProposal = vi.fn(async () => ({ report: REPORT }));
    const onChanged = vi.fn();
    show({ dismissProposal }, [SAM(2)], onChanged);
    const sheet = await openSheet();
    fireEvent.click(within(sheet).getByRole("button", { name: copy.check.keepMine, hidden: true }));
    await waitFor(() => expect(dismissProposal).toHaveBeenCalledWith("g1-sam", "all"));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });
});
