import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiProvider, Unauthorized, useApi, type Api } from "../api/client";
import type { Me, Template } from "../api/types";
import { copy } from "../copy";
import { usePoll } from "./usePoll";
import { page } from "./useMe";

const GUEST: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [], default_engine: "cosyvoice3", default_voice: "anna",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "once", left: 5 },
};
const OWNER: Me = { ...GUEST, id: "o1", name: "Olly", role: "owner" };
const TEMPLATE: Template = {
  engines: [], default_engine: "", default_voice: "", may_design: false, allowance_usd: 5, allowance_period: "month", deliver_abs: false,
};

function fake(me: Me | Error, extra: Partial<Api> = {}): Api {
  return {
    me: async () => { if (me instanceof Error) throw me; return me; }, books: async () => [], voices: async () => [], jobs: async () => [],
    people: async () => [], template: async () => TEMPLATE, queue: async () => [],
    ...extra,
  } as unknown as Api;
}

function open(api: Api, hash = "") {
  window.location.hash = hash;
  return render(<ApiProvider api={api}><App /></ApiProvider>);
}

afterEach(() => { window.location.hash = ""; });

describe("App", () => {
  it("renders the studio for a guest without owner menu items", async () => {
    open(fake(GUEST));
    expect(await screen.findByText("Gina")).toBeTruthy();
    expect(screen.getByRole("heading", { name: copy.title })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Gina/ })).toBeNull();
    expect(screen.queryByText(copy.menu.people)).toBeNull();
    expect(screen.queryByText(copy.menu.queue)).toBeNull();
    expect(screen.queryByText(copy.menu.classic)).toBeNull();
  });

  it("owner menu has People, Queue, Classic studio", async () => {
    open(fake(OWNER));
    fireEvent.click(await screen.findByRole("button", { name: /Olly/ }));
    expect(await screen.findByRole("menuitem", { name: copy.menu.people, hidden: true })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: copy.menu.queue, hidden: true })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: copy.menu.classic, hidden: true })).toBeTruthy();
  });

  it("owner menu items go to their pages", async () => {
    open(fake(OWNER));
    fireEvent.click(await screen.findByRole("button", { name: /Olly/ }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.menu.queue, hidden: true }));
    await waitFor(() => expect(window.location.hash).toBe("#/queue"));
    expect(await screen.findByRole("heading", { name: copy.menu.queue, hidden: true })).toBeTruthy();
  });

  it("guest at #/people sees the owner-only message", async () => {
    open(fake(GUEST), "#/people");
    expect(await screen.findByText(copy.ownerOnly)).toBeTruthy();
  });

  it("owner at #/people sees the people page", async () => {
    open(fake(OWNER), "#/people");
    expect(await screen.findByRole("heading", { name: copy.menu.people, hidden: true })).toBeTruthy();
    expect(screen.queryByText(copy.ownerOnly)).toBeNull();
  });

  it("on window focus /me is asked again, and another person reloads the page", async () => {
    const reload = vi.spyOn(page, "reload").mockImplementation(() => {});
    let who: Me = OWNER;
    const me = vi.fn(async () => who);
    open(fake(OWNER, { me }));
    await screen.findByRole("button", { name: /Olly/ });
    fireEvent.focus(window);
    await waitFor(() => expect(me).toHaveBeenCalledTimes(2));
    expect(reload).not.toHaveBeenCalled(); // the same person: the page stays
    who = GUEST; // another tab signed this browser in as someone else
    fireEvent.focus(window);
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    reload.mockRestore();
  });

  it("an Unauthorized from the first call shows the ended screen", async () => {
    open(fake(new Unauthorized()));
    expect(await screen.findByText(copy.ended)).toBeTruthy();
  });
});

describe("usePoll", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("an Unauthorized from any call shows the ended screen and stops polling", async () => {
    let calls = 0;
    const api = fake(GUEST, {
      queue: async () => { // the studio itself polls jobs(); this counts the test's own poller only
        calls += 1;
        if (calls >= 2) throw new Unauthorized();
        return [];
      },
    });
    function Poller() {
      const a = useApi();
      usePoll(() => a.queue().catch(() => {}), 1000);
      return null;
    }
    render(<ApiProvider api={api}><App /><Poller /></ApiProvider>);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(calls).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(calls).toBe(2);
    expect(screen.getByText(copy.ended)).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
    expect(calls).toBe(2);
  });

  it("keeps polling after a run rejects", async () => {
    let calls = 0;
    function Poller() {
      usePoll(async () => { calls += 1; if (calls === 1) throw new Error("boom"); }, 1000);
      return null;
    }
    render(<ApiProvider api={fake(GUEST)}><Poller /></ApiProvider>);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(calls).toBe(3);
  });

  it("does not refetch the session when it ends", async () => {
    let meCalls = 0;
    const api = fake(GUEST, {
      me: async () => { meCalls += 1; return GUEST; },
      books: async () => { throw new Unauthorized(); },
    });
    function Caller() {
      const a = useApi();
      return <button onClick={() => a.books().catch(() => {})}>go</button>;
    }
    render(<ApiProvider api={api}><App /><Caller /></ApiProvider>);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { fireEvent.click(screen.getByText("go")); });
    expect(meCalls).toBe(1);
  });
});
