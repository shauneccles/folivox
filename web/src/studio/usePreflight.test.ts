import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { Estimate, PlanBody, Problem } from "../api/types";
import { usePreflight } from "./usePreflight";

type Answer = { problems: Problem[]; estimate: Estimate };

const plan = (voice: string): PlanBody => ({ book_id: "b1", kind: "render", chapters: [1, 2], engine: "cosyvoice3", voice });
const problem = (message: string): Problem => ({ code: "voice_unusable", message, blocking: true, fix: "pick_voice" });

/** A preflight whose answers the test releases one by one, in any order. */
function controlled() {
  const calls: { body: PlanBody; answer: (a: Answer) => void }[] = [];
  const api = {
    preflight: vi.fn((body: PlanBody) => new Promise<Answer>((answer) => { calls.push({ body, answer }); })),
  } as unknown as Api;
  return { api, calls };
}

function hook(api: Api, first: PlanBody | null) {
  const wrapper = ({ children }: { children: ReactNode }) => createElement(ApiProvider, { api, children });
  return renderHook((p: PlanBody | null) => usePreflight(p), { wrapper, initialProps: first });
}

describe("usePreflight", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("stale preflight answers are ignored", async () => {
    const { api, calls } = controlled();
    const view = hook(api, plan("bella"));
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    view.rerender(plan("adam"));
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    expect(calls.map((c) => c.body.voice)).toEqual(["bella", "adam"]);
    // the second answer arrives first, then the slow first one
    await act(async () => { calls[1]!.answer({ problems: [problem("Adam's problem")], estimate: { seconds: 60, usd: 0 } }); });
    await act(async () => { calls[0]!.answer({ problems: [problem("Bella's problem")], estimate: { seconds: 99, usd: 0 } }); });
    expect(view.result.current.problems.map((p) => p.message)).toEqual(["Adam's problem"]);
    expect(view.result.current.estimate).toEqual({ seconds: 60, usd: 0 });
    expect(view.result.current.pending).toBe(false);
  });

  it("a changed stamp asks again for the same plan, and sends no stamp", async () => {
    const { api, calls } = controlled();
    const wrapper = ({ children }: { children: ReactNode }) => createElement(ApiProvider, { api, children });
    const view = renderHook((stamp: string) => usePreflight(plan("bella"), stamp), { wrapper, initialProps: "en:2" });
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    view.rerender("de:2");
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    expect(calls.map((c) => c.body)).toEqual([plan("bella"), plan("bella")]);
  });

  it("waits 250 ms after the last change and asks once, for the latest plan", async () => {
    const { api, calls } = controlled();
    const view = hook(api, plan("bella"));
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    view.rerender(plan("adam"));
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    view.rerender(plan("clara"));
    await act(async () => { await vi.advanceTimersByTimeAsync(249); });
    expect(calls).toHaveLength(0);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(calls.map((c) => c.body.voice)).toEqual(["clara"]);
  });

  it("is pending from a change until its own answer arrives", async () => {
    const { api, calls } = controlled();
    const view = hook(api, plan("bella"));
    expect(view.result.current.pending).toBe(true);
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    await act(async () => { calls[0]!.answer({ problems: [], estimate: { seconds: 60, usd: 0 } }); });
    expect(view.result.current.pending).toBe(false);
    view.rerender(plan("adam"));
    expect(view.result.current.pending).toBe(true);
    expect(view.result.current.estimate).toEqual({ seconds: 60, usd: 0 }); // the last answer stays until the next
  });

  it("asks nothing without a plan", async () => {
    const { api, calls } = controlled();
    const view = hook(api, null);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(calls).toHaveLength(0);
    expect(view.result.current).toEqual({ problems: [], estimate: null, asked: null, pending: false, recheck: expect.any(Function) });
  });

  it("a failed check is a blocking problem, so nothing starts unchecked", async () => {
    const api = { preflight: vi.fn(async () => { throw new Error("down"); }) } as unknown as Api;
    const view = hook(api, plan("bella"));
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    expect(view.result.current.pending).toBe(false);
    expect(view.result.current.problems.some((p) => p.blocking)).toBe(true);
  });
});
