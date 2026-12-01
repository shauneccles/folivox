import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { Audit, Me } from "../api/types";
import { copy } from "../copy";
import { Header } from "../shell/Header";
import { MeContext } from "../shell/useMe";
import { VoiceCheck } from "./VoiceCheck";

const OWNER: Me = {
  id: "owner", name: "Shaun", role: "owner", engines: [], default_engine: "cosyvoice3", default_voice: "",
  may_design: true, can_describe: false, deliver_abs: false, allowance: { usd: 0, period: "once", left: null },
};
const GUEST: Me = { ...OWNER, id: "g1", name: "Robin", role: "guest", allowance: { usd: 5, period: "month", left: 5 } };
const lights = (w: "green" | "amber" | "red") => ({ transcript: w, sound: "green" as const, likeness: "green" as const });
const AUDIT: Audit = {
  checked_at: new Date(2026, 11, 1, 6, 30).getTime() / 1000,
  voices: [
    { id: "g1-sam", name: "Sam's voice", person: { id: "g2", name: "Sam" }, state: "done", lights: lights("green"), open: 0, remaking: 3, position: 2 },
    { id: "g1-grandad", name: "Grandad", person: { id: "g1", name: "Robin" }, state: "done", lights: lights("amber"), open: 1, remaking: 0, position: null },
    { id: "owner-me", name: "Owner", person: { id: "owner", name: "Shaun" }, state: "done", lights: lights("green"), open: 0, remaking: 0, position: null },
  ],
};

function page(api: Partial<Api>) {
  render(
    <ApiProvider api={api as Api}>
      <MeContext.Provider value={OWNER}><VoiceCheck pollMs={60_000} /></MeContext.Provider>
    </ApiProvider>,
  );
}

describe("Voice check", () => {
  it("a guest gets no Voice check menu item", async () => {
    const { unmount } = render(<Header me={GUEST} />);
    expect(screen.queryByRole("button", { name: /Robin/ })).toBeNull();
    expect(screen.queryByText(copy.menu.voices)).toBeNull();
    unmount();
    render(<Header me={OWNER} />);
    fireEvent.click(screen.getByRole("button", { name: /Shaun/ }));
    expect(await screen.findByRole("menuitemradio", { name: copy.menu.voices, hidden: true })).toBeTruthy();
  });

  it("shows where each voice stands, as icon and word, with no approval buttons", async () => {
    page({ audit: async () => AUDIT });
    const table = await screen.findByRole("table", { name: copy.check.voicesChecked });
    const rows = within(table).getAllByRole("row");
    expect(rows.length).toBe(3);
    expect(within(rows[0]!).getByText(copy.check.remaking(3, 2))).toBeTruthy();
    expect(within(rows[0]!).getByText(copy.check.pills.remaking)).toBeTruthy();
    expect(within(rows[1]!).getByText(copy.check.waitingFor("Robin"))).toBeTruthy();
    expect(within(rows[2]!).getByText(copy.check.nothing)).toBeTruthy();
    expect(within(rows[2]!).getByText(copy.check.you, { exact: false })).toBeTruthy();
    expect(rows[1]!.querySelectorAll("svg[data-shape]").length).toBe(3);
    expect(within(table).queryAllByRole("button")).toEqual([]);
    expect(screen.getByText(copy.check.lastChecked(copy.check.when(AUDIT.checked_at)))).toBeTruthy();
  });

  it("rows stack under 640 px", async () => {
    page({ audit: async () => AUDIT });
    const table = await screen.findByRole("table", { name: copy.check.voicesChecked });
    const row = within(table).getAllByRole("row")[0]!;
    expect(row.className).toMatch(/(^|\s)grid(\s|$)/);
    expect(row.className).toMatch(/sm:grid-cols-/); // one column on a phone, three from 640 px
  });

  it("audit starts and the counts refresh", async () => {
    let checked = false;
    const audit = vi.fn(async (): Promise<Audit> => checked
      ? { ...AUDIT, voices: AUDIT.voices.map((v) => ({ ...v, state: "waiting" as const })) }
      : AUDIT);
    const startAudit = vi.fn(async (_again: boolean) => { checked = true; return { queued: 3 }; });
    page({ audit, startAudit });
    fireEvent.click(await screen.findByRole("button", { name: copy.check.checkAll }));
    await waitFor(() => expect(startAudit).toHaveBeenCalledWith(true));
    expect(await screen.findByText(copy.check.queuedAudit(3))).toBeTruthy();
    await waitFor(() => expect(screen.getAllByText(copy.check.pills.checking).length).toBe(3));
  });
});
