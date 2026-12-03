import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProvider, Blocked, Unauthorized, type Api } from "../api/client";
import type { EngineCaps, Entry, Me, Remake } from "../api/types";
import { copy } from "../copy";
import { MeContext } from "../shell/useMe";
import { Audiobooks } from "./Audiobooks";
import { RemakeStrip } from "./RemakeStrip";
import { remakeStore, useRemakes } from "./useRemakes";

const base: Remake = {
  id: "r1", word: "Telemachus", say: "tel-em-uh-kus", before: "", state: "soon", book_id: "b1", scope: "yours",
  books: [{ title: "The Odyssey · Book I", parts: 14, entry_id: "e1" }], due: Date.now() / 1000 + 10, settle: 10, usd: null,
  engine: "cosyvoice3", done: 0, total: 14, position: null, again: false, set_aside: 0, entries: [],
};
const r = (over: Partial<Remake>): Remake => ({ ...base, ...over });
const plain = (text: string) => text.replace(/\*\*/g, "");

function fake(sequence: Remake[][]) {
  let n = 0;
  const spies = {
    remakes: vi.fn(async () => sequence[Math.min(n++, sequence.length - 1)]!),
    remakeAction: vi.fn(async () => undefined),
    putWord: vi.fn(async (_b: string, word: string, say: string) => ({ word, say, count: 14, from: "yours" as const, heard: true, warnings: [], remake: r({ id: "r2", say, before: "tel-em-uh-kus" }) })),
    cancelJob: vi.fn(async (id: string) => ({ id, state: "cancelled" })),
    jobDownload: (id: string) => `/api/v2/jobs/${id}/download`,
    retake: vi.fn(async () => ({ id: "e3", state: "waiting" })),
    listen: vi.fn(async () => ({ places: [], owner_details: null })),
    events: () => () => {},
  };
  return spies as unknown as Api & typeof spies;
}

function Strips() {
  const { items } = useRemakes(10);
  return <>{items.map((i) => <RemakeStrip key={i.id} item={i} />)}</>;
}
const strips = (api: Api) => render(<ApiProvider api={api}><Strips /></ApiProvider>);

afterEach(() => remakeStore.reset());

describe("a re-make the licence gate stopped", () => {
  it("says why under its failure, so Try again is understood", () => {
    const why = "Before your first book with this reader, read its terms and accept them.";
    render(<ApiProvider api={fake([[]])}><RemakeStrip item={r({ state: "error", why })} /></ApiProvider>);
    expect(screen.getByText(why)).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.remake.tryAgain })).toBeTruthy();
  });
});

describe("RemakeStrip", () => {
  it("a save shows soon with Undo, then running with Cancel", async () => {
    const api = fake([[base], [r({ state: "running", done: 4, entries: ["e2"] })]]);
    remakeStore.add(base);
    strips(api);
    expect(screen.getByRole("status").textContent).toBe(plain(copy.remake.soon("Telemachus", 14)));
    expect(screen.getByText(copy.remake.only)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.remake.undo }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "undo"));
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(copy.remake.running("Telemachus", "tel-em-uh-kus", 4, 14)));
    fireEvent.click(screen.getByRole("button", { name: copy.remake.cancel }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "cancel"));
  });

  it("a second edit while running says re-making with the new way", async () => {
    remakeStore.add(r({ again: true, set_aside: 4, say: "tel-uh-mah-kus" }));
    strips(fake([[r({ again: true, set_aside: 4, say: "tel-uh-mah-kus" })]]));
    expect(screen.getByRole("status").textContent).toBe("You changed Telemachus again. Re-making with tel-uh-mah-kus instead.");
    expect(screen.getByText(copy.remake.setAside(4))).toBeTruthy();
  });

  it("done offers put back the old way", async () => {
    const done = r({ state: "done", done: 14, before: "tel-em-a-kus" });
    const api = fake([[done]]);
    remakeStore.add(done);
    strips(api);
    expect(screen.getByRole("status").textContent).toBe(plain(copy.remake.done(14, "tel-em-uh-kus")));
    fireEvent.click(screen.getByRole("button", { name: copy.remake.putBack }));
    await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b1", "Telemachus", "tel-em-a-kus", "yours"));
  });

  it("a paid reader is asked with the price", async () => {
    const ask = r({ state: "ask", usd: 0.04, engine: "elevenlabs" });
    const api = fake([[ask]]);
    remakeStore.add(ask);
    strips(api);
    // a guest's sentence names no model (review I1): "this reader", as the server sends only the engine's id
    expect(screen.getByRole("status").textContent).toBe(copy.remake.paid("Telemachus", 14, 0.04));
    expect(screen.getByRole("status").textContent).toContain("Re-making the 14 parts with Telemachus costs about $0.04 from your allowance.");
    fireEvent.click(screen.getByRole("button", { name: "Re-make for $0.04" }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "confirm"));
    fireEvent.click(screen.getByRole("button", { name: copy.remake.notNow }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "cancel"));
  });

  it("the strip is one polite live region, not an alert; only a failure is", async () => {
    remakeStore.add(base);
    const { unmount } = strips(fake([[base]]));
    expect(screen.getAllByRole("status")).toHaveLength(1);
    expect(screen.getByRole("status").getAttribute("aria-live")).toBe("polite");
    expect(screen.queryByRole("alert")).toBeNull();
    unmount();
    remakeStore.reset();
    const failed = r({ state: "error" });
    remakeStore.add(failed);
    const api = fake([[failed]]);
    strips(api);
    expect(screen.getByRole("alert").textContent).toBe(copy.remake.failed("Telemachus"));
    fireEvent.click(screen.getByRole("button", { name: copy.remake.tryAgain }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "confirm"));
  });

  it("a re-make shows inside its book's row and keeps Download", async () => {
    const original: Entry = {
      id: "e1", pid: "g1", kind: "render", label: "The Odyssey · Book I", book_id: "b1", created: 0, state: "done", job_id: "j1",
      error: null, person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, listen: 2,
    };
    const child: Entry = { ...original, id: "e2", state: "running", job_id: "j2", listen: 0, remake_of: "e1",
      remake: { word: "Telemachus", say: "tel-em-uh-kus", parts: 14 } };
    const running = r({ state: "running", done: 4, entries: ["e2"] });
    remakeStore.add(running);
    const api = fake([[running]]);
    render(<ApiProvider api={api}><Audiobooks entries={[original, child]} onEntry={() => {}} onRemoved={() => {}} onAgain={() => {}} paid={() => false} owner={false} /></ApiProvider>);
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    const row = rows[0]!;
    expect(within(row).getByText(copy.remake.pill)).toBeTruthy();
    expect(within(row).getByText(copy.remake.running("Telemachus", "tel-em-uh-kus", 4, 14))).toBeTruthy();
    expect(within(row).getByRole("link", { name: copy.make.download(original.label, false) })).toBeTruthy();
    expect(within(row).queryByRole("button", { name: copy.listen.rowButton(2) })).toBeNull(); // the parts can still change
    const named = [...within(row).queryAllByRole("button"), ...within(row).queryAllByRole("link")]
      .map((el) => el.getAttribute("aria-label") ?? el.textContent ?? "");
    expect(named.filter((n) => !n.startsWith("More for ")).length, named.join("\n")).toBeLessThanOrEqual(2);
    fireEvent.click(within(row).getByRole("button", { name: copy.remake.cancel }));
    await waitFor(() => expect(api.cancelJob).toHaveBeenCalledWith("e2"));
  });

  it("a book made again with a voice's better recording shows Re-making in its own row", async () => {
    const original: Entry = {
      id: "e1", pid: "g1", kind: "render", label: "Alice", book_id: "b1", created: 0, state: "done", job_id: "j1",
      error: null, person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null,
    };
    const child: Entry = { ...original, id: "e2", state: "waiting", job_id: null, remake_of: "e1", status: "2nd in line",
      remake: { voice: "v1" } };
    render(<ApiProvider api={fake([[]])}><Audiobooks entries={[original, child]} onEntry={() => {}} onRemoved={() => {}} onAgain={() => {}} paid={() => false} owner={false} /></ApiProvider>);
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(within(rows[0]!).getByText(copy.remake.pill)).toBeTruthy();
    expect(within(rows[0]!).getByText("2nd in line")).toBeTruthy();
    expect(rows[0]!.textContent).not.toMatch(/undefined/);
    expect(within(rows[0]!).getByRole("link", { name: copy.make.download("Alice", false) })).toBeTruthy();
  });

  it("its poll stops when the session ends (review I4: no raw setInterval)", async () => {
    const live = r({ state: "running" });
    let calls = 0;
    const api = { ...fake([[live]]), remakes: vi.fn(async () => { calls += 1; if (calls > 1) throw new Unauthorized(); return [live]; }) } as unknown as Api;
    strips(api);
    await waitFor(() => expect(calls).toBeGreaterThan(1));
    await act(async () => { await new Promise((done) => setTimeout(done, 60)); });
    const after = calls;
    await act(async () => { await new Promise((done) => setTimeout(done, 60)); });
    expect(calls).toBe(after);
  });

  it("the ask names no reader, for the owner or a guest (review I1)", () => {
    const ELEVEN: EngineCaps = { name: "elevenlabs", label: "ElevenLabs online", local: false, paid: true, voice_kinds: [], speed: false,
      device: false, quality_check: false, ready: true, why: null };
    const person = (role: Me["role"]): Me => ({ id: role, name: "P", role, engines: [ELEVEN], default_engine: "elevenlabs",
      default_voice: "", may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 5 } });
    const ask = r({ state: "ask", usd: 0.04, paid: true, engine: "elevenlabs" });
    for (const role of ["owner", "guest"] as const) {
      const { unmount } = render(<MeContext.Provider value={person(role)}><ApiProvider api={fake([[ask]])}><RemakeStrip item={ask} /></ApiProvider></MeContext.Provider>);
      const text = screen.getByRole("status").textContent ?? "";
      expect(text).toBe("Re-making the 14 parts with Telemachus costs about $0.04 from your allowance.");
      unmount();
    }
  });

  it("a paid reader whose price can't be known asks, never free", async () => {
    const ask = r({ state: "ask", usd: null, paid: true, engine: "elevenlabs" });
    const api = fake([[ask]]);
    remakeStore.add(ask);
    strips(api);
    expect(screen.getByRole("status").textContent).toBe(copy.remake.paidUnknown("Telemachus", 14));
    fireEvent.click(screen.getByRole("button", { name: copy.remake.confirmUnknown }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "confirm"));
  });

  it("a price under a cent reads in cents, never $0.00", () => {
    expect(copy.remake.paid("Telemachus", 14, 0.004)).toContain("about $0.01 from");
    expect(copy.remake.confirm(0.004)).toBe("Re-make for $0.01");
  });

  it("the settle runs on the seconds left as read, and Undo goes when it ends", async () => {
    vi.useFakeTimers();
    try {
      const soon = r({ due: 0, left: 1, settle: 10 }); // the browser's clock is far off the server's
      remakeStore.add(soon);
      render(<ApiProvider api={fake([[soon]])}><RemakeStrip item={soon} /></ApiProvider>);
      expect(screen.getByRole("button", { name: copy.remake.undo })).toBeTruthy();
      await act(async () => { vi.advanceTimersByTime(1500); });
      expect(screen.queryByRole("button", { name: copy.remake.undo })).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("under a Words to check row the strip is a status line: Undo only", async () => {
    const running = r({ state: "running", done: 4, entries: ["e2"] });
    render(<ApiProvider api={fake([[running]])}><RemakeStrip item={running} compact /></ApiProvider>);
    expect(screen.getByRole("status")).toBeTruthy();
    expect(screen.queryAllByRole("button")).toEqual([]);
    const soon = r({ id: "r9" });
    render(<ApiProvider api={fake([[soon]])}><RemakeStrip item={soon} compact /></ApiProvider>);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([copy.remake.undo]);
  });

  const BOOK: Entry = {
    id: "e1", pid: "g1", kind: "render", label: "The Odyssey · Book I", book_id: "b1", created: 0, state: "done", job_id: "j1",
    error: null, person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, listen: 1,
  };
  const row = (api: Api, entries: Entry[]) => render(<ApiProvider api={api}><Audiobooks entries={entries} onEntry={() => {}} onRemoved={() => {}} onAgain={() => {}} paid={() => false} owner={false} /></ApiProvider>);
  const controls = (li: HTMLElement) => [...within(li).queryAllByRole("button"), ...within(li).queryAllByRole("link")]
    .map((el) => el.getAttribute("aria-label") ?? el.textContent ?? "");

  it("a part made again that failed says so on the book's row, with Try again in More", async () => {
    const api = fake([[]]);
    row(api, [{ ...BOOK, last_remake: { state: "error", word: "", voice: null, keys: ["k1"], at: 0 } }]);
    const li = screen.getByRole("listitem");
    expect(within(li).getByText(copy.listen.failedRetake)).toBeTruthy();
    expect(controls(li).length).toBeLessThanOrEqual(3);
    fireEvent.click(within(li).getByRole("button", { name: copy.make.moreFor(BOOK.label) }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.remake.tryAgain, hidden: true }));
    await waitFor(() => expect(api.retake).toHaveBeenCalledWith("e1", ["k1"]));
  });

  it("a paid re-make's ask shows on the book's row, its yes in More", async () => {
    const ask = r({ state: "ask", usd: 0.04, paid: true, engine: "elevenlabs" });
    remakeStore.add(ask);
    const api = fake([[ask]]);
    row(api, [BOOK]);
    const li = screen.getByRole("listitem");
    expect(within(li).getByText(copy.remake.paid("Telemachus", 14, 0.04))).toBeTruthy();
    expect(controls(li).length, controls(li).join("\n")).toBeLessThanOrEqual(3);
    fireEvent.click(within(li).getByRole("button", { name: copy.make.moreFor(BOOK.label) }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.remake.confirm(0.04), hidden: true }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "confirm"));
  });

  it("the sheet stays open after its last place is cleared, to say so", async () => {
    const api = fake([[]]);
    const { rerender } = row(api, [BOOK]);
    fireEvent.click(screen.getByRole("button", { name: copy.listen.rowButton(1) }));
    await screen.findByRole("dialog", { hidden: true });
    rerender(<ApiProvider api={api}><Audiobooks entries={[{ ...BOOK, listen: 0 }]} onEntry={() => {}} onRemoved={() => {}} onAgain={() => {}} paid={() => false} owner={false} /></ApiProvider>);
    expect(screen.getByRole("dialog", { hidden: true })).toBeTruthy();
  });

  it("Try again on a paid reader shows the price and asks first (re-review m1)", async () => {
    const api = fake([[]]);
    api.retake.mockRejectedValueOnce(new Blocked([{ code: "confirm_cost", message: "x", blocking: true, fix: null }], { usd: 0.04, engine: "elevenlabs" }));
    row(api, [{ ...BOOK, last_remake: { state: "error", word: "", voice: null, keys: ["k1"], at: 0 } }]);
    const li = screen.getByRole("listitem");
    fireEvent.click(within(li).getByRole("button", { name: copy.make.moreFor(BOOK.label) }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.remake.tryAgain, hidden: true }));
    expect(await within(li).findByText(copy.listen.againPaid(0.04, "this reader"))).toBeTruthy();
    expect(li.textContent).not.toContain("ElevenLabs");
    expect(within(li).queryByRole("alert")).toBeNull();
    fireEvent.click(within(li).getByRole("button", { name: copy.make.moreFor(BOOK.label) }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.listen.againConfirm(0.04), hidden: true }));
    await waitFor(() => expect(api.retake).toHaveBeenLastCalledWith("e1", ["k1"], true));
  });

  it("a part that waited and couldn't be paid for, or was dropped at a restart, says so", () => {
    const api = fake([[]]);
    const { unmount } = row(api, [{ ...BOOK, last_remake: { state: "unpaid", word: "", voice: null, keys: ["k1"], at: 0 } }]);
    expect(screen.getByText(copy.listen.unpaidRetake)).toBeTruthy();
    unmount();
    row(api, [{ ...BOOK, last_remake: { state: "dropped", word: "", voice: null, keys: ["k1"], at: 0 } }]);
    expect(screen.getByText(copy.listen.droppedRetake)).toBeTruthy();
  });

  it("a re-make held behind another shows on the book's row, Cancel re-making in More (re-review N2)", async () => {
    const held = r({ state: "waiting", entries: [] });
    remakeStore.add(held);
    const api = fake([[held]]);
    row(api, [BOOK]);
    const li = screen.getByRole("listitem");
    expect(li.textContent).toContain(plain(copy.remake.waiting("Telemachus", 14)));
    fireEvent.click(within(li).getByRole("button", { name: copy.make.moreFor(BOOK.label) }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.remake.cancel, hidden: true }));
    await waitFor(() => expect(api.remakeAction).toHaveBeenCalledWith("r1", "cancel"));
  });

  it("a book whose re-make a restart is still finishing says so (re-review T5)", () => {
    row(fake([[]]), [{ ...BOOK, finishing_remake: true }]);
    expect(within(screen.getByRole("listitem")).getByText(copy.remake.finishing)).toBeTruthy();
  });
});
