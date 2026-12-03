import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { EngineCaps, Entry, Me, Person, Template, Voice } from "../api/types";
import { copy } from "../copy";
import { MeContext } from "../shell/useMe";
import { People, REMOVED_MS } from "./People";
import { Queue } from "./Queue";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", voice_kinds: ["recorded"] };

const OWNER_ME: Me = {
  id: "o", name: "Olly", role: "owner", engines: [COSY, FISH], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: true, can_describe: true, deliver_abs: false, allowance: { usd: 0, period: "once", left: null },
};

const TEMPLATE: Template = {
  engines: ["cosyvoice3"], default_engine: "cosyvoice3", default_voice: "bella", may_design: false, allowance_usd: 5,
  allowance_period: "month", deliver_abs: false,
};
const person = (over: Partial<Person>): Person => ({
  ...TEMPLATE, id: "g1", name: "Gina", role: "guest", created: 0, revoked: false, spent: 1.25, left: 3.75, ...over,
});
const OWNER_ROW = person({ id: "o", name: "Olly", role: "owner", engines: ["cosyvoice3", "fish-s2"], left: null, spent: 0 });
const GINA = person({});

const voice = (over: Partial<Voice>): Voice => ({
  id: "x", name: "X", gender: "f", lang: "en", kind: "bundled", mine: false, shared: false, usable: true, reason: null, person: null,
  ...over,
});
const BELLA = voice({ id: "bella", name: "Bella" });
const ADAM = voice({ id: "adam", name: "Adam", gender: "m" });

function fake(extra: Partial<Api> = {}): Api {
  return {
    me: async () => OWNER_ME,
    people: async () => [OWNER_ROW, GINA],
    template: async () => TEMPLATE,
    voices: async () => [BELLA, ADAM],
    ownVoices: async () => [],
    ...extra,
  } as unknown as Api;
}

function page(api: Api, ui = <People />, me: Me = OWNER_ME) {
  return render(<ApiProvider api={api}><MeContext.Provider value={me}>{ui}</MeContext.Provider></ApiProvider>);
}

/** The open dialog with this title (jsdom gives a popover dialog no accessible name, so its title is read). */
function titled(title: string) {
  return waitFor(() => {
    const found = screen.queryAllByRole("dialog", { hidden: true })
      .find((d) => document.getElementById(d.getAttribute("aria-labelledby") ?? "")?.textContent === title);
    if (!found) throw new Error(`no dialog titled ${title}`);
    return found;
  });
}

const entry = (over: Partial<Entry>): Entry => ({
  id: "e1", pid: "g1", kind: "render", label: "Moby", book_id: "b1", created: 0, state: "waiting", job_id: null, error: null,
  person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, ...over,
});

afterEach(() => {
  Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
  Object.defineProperty(navigator, "share", { value: undefined, configurable: true });
});

describe("People", () => {
  it("lists everyone with their readers and what is spent, and hides the owner's actions", async () => {
    page(fake());
    const row = (await screen.findByRole("row", { name: /Gina/ }));
    expect(within(row).getByText("CosyVoice 3")).toBeTruthy();
    // someone with every reader the studio has
    expect(within(screen.getByRole("row", { name: /Olly/ })).getByText(copy.people.allReaders)).toBeTruthy();
    expect(within(row).getByText(copy.people.allowanceLine(5, "month", 1.25))).toBeTruthy();
    const owner = screen.getByRole("row", { name: /Olly/ });
    expect(within(owner).queryByRole("button")).toBeNull();
  });

  it("shows what Characters cost each guest, and what batches took past a cap (Ruling 16)", async () => {
    page(fake({ people: async () => [OWNER_ROW, person({ cast_spent: 0.4, cast_over_cap: 0.4 }), person({ id: "g2", name: "Hal" })] }));
    const row = await screen.findByRole("row", { name: /Gina/ });
    expect(within(row).getByText(copy.people.castSpent(0.4))).toBeTruthy();
    expect(within(row).getByText(copy.people.castOverCap(0.4))).toBeTruthy();
    expect(within(screen.getByRole("row", { name: /Hal/ })).queryByText(/^Characters/)).toBeNull(); // nothing spent on it
  });

  it("the heading counts everyone, the owner first, then the newest", async () => {
    page(fake({ people: async () => [person({ id: "a", name: "A", created: 5 }), person({ id: "b", name: "B", created: 9 }), { ...OWNER_ROW, created: 1 }] }));
    expect(await screen.findByRole("heading", { name: "People · 3" })).toBeTruthy();
    const names = screen.getAllByRole("rowheader").map((h) => h.querySelector(":scope > span:last-child")?.textContent);
    expect(names).toEqual([`Olly (${copy.people.owner})`, "B", "A"]);
  });

  it("both owner section headings are in the foreground colour", async () => {
    page(fake());
    for (const name of [copy.people.yourVoices, copy.people.templateHeading]) {
      expect((await screen.findByRole("heading", { name })).className).not.toContain("text-muted-foreground");
    }
  });

  it("the heading has no count while the list loads", async () => {
    page(fake({ people: () => new Promise<Person[]>(() => {}) }));
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe(copy.people.heading(null));
    expect(copy.people.heading(null)).toBe("People");
    expect(copy.people.heading(2)).toBe("People · 2");
  });

  it("the person just invited is highlighted", async () => {
    let all = [OWNER_ROW, GINA];
    const invite = vi.fn(async (name: string) => {
      const made = person({ id: "g9", name, created: 9 });
      all = [...all, made];
      return { person: made, link: "https://studio/in/x" };
    });
    page(fake({ invite, people: async () => all }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.inviteCreate, hidden: true }));
    await waitFor(() => expect(screen.getByRole("row", { name: /Hal/ }).hasAttribute("data-new")).toBe(true));
    expect(screen.getByRole("row", { name: /Gina/ }).hasAttribute("data-new")).toBe(false);
    // said, not only coloured: the row header reads "Hal (new)"
    const header = within(screen.getByRole("row", { name: /Hal/ })).getByRole("rowheader");
    expect(header.textContent).toContain(`Hal ${copy.people.isNew}`);
    expect(within(header).getByText(copy.people.isNew).className).toContain("sr-only");
    expect(within(screen.getByRole("row", { name: /Gina/ })).getByRole("rowheader").textContent).not.toContain(copy.people.isNew);
  });

  it("Copy turns into Copied with a tick, and Send… shares the link where the device can", async () => {
    const writeText = vi.fn(async () => {});
    const share = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    Object.defineProperty(navigator, "share", { value: share, configurable: true });
    const invite = vi.fn(async (name: string) => ({ person: person({ id: "g2", name }), link: "https://studio/in/abc" }));
    page(fake({ invite }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.inviteCreate, hidden: true }));
    const copyButton = await within(dialog).findByRole("button", { name: copy.people.copy, hidden: true });
    fireEvent.click(copyButton);
    await waitFor(() => expect(copyButton.textContent).toBe(copy.people.copiedShort));
    expect(copyButton.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(within(dialog).getByRole("status", { hidden: true }).textContent).toBe(copy.people.copied);
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.send, hidden: true }));
    await waitFor(() => expect(share).toHaveBeenCalledWith({ text: copy.people.shareText, url: "https://studio/in/abc" }));
  });

  it("a dismissed share sheet is ignored, and with no share there is no Send…", async () => {
    const share = vi.fn(async () => { throw new DOMException("dismissed", "AbortError"); });
    Object.defineProperty(navigator, "share", { value: share, configurable: true });
    const invite = vi.fn(async (name: string) => ({ person: person({ id: "g2", name }), link: "https://studio/in/abc" }));
    page(fake({ invite }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.inviteCreate, hidden: true }));
    fireEvent.click(await within(dialog).findByRole("button", { name: copy.people.send, hidden: true }));
    await waitFor(() => expect(share).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
    Object.defineProperty(navigator, "share", { value: undefined, configurable: true });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.done, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.people.invite }));
    const again = await titled(copy.people.inviteHeading);
    fireEvent.change(within(again).getByLabelText(copy.people.inviteName), { target: { value: "Ida" } });
    fireEvent.click(within(again).getByRole("button", { name: copy.people.inviteCreate, hidden: true }));
    await within(again).findByLabelText(copy.people.link);
    expect(within(again).queryByRole("button", { name: copy.people.send, hidden: true })).toBeNull();
  });

  it("each person row shows initials, hidden from screen readers", async () => {
    page(fake());
    const row = await screen.findByRole("row", { name: /Olly/ });
    expect(within(row).getByText("O").getAttribute("aria-hidden")).toBe("true");
    expect(within(screen.getByRole("row", { name: /Gina/ })).getByText("G").getAttribute("aria-hidden")).toBe("true");
  });

  it("keeps its column headers for screen readers, one for each cell of a row", async () => {
    page(fake());
    expect(await screen.findByRole("columnheader", { name: copy.people.readers })).toBeTruthy();
    const headers = screen.getAllByRole("columnheader");
    for (const name of [/Gina/, /Olly/]) {
      const row = screen.getByRole("row", { name });
      expect([...within(row).getAllByRole("rowheader"), ...within(row).getAllByRole("cell")]).toHaveLength(headers.length);
    }
  });

  it("each row says when the person joined", async () => {
    const at = new Date();
    at.setMonth(10, 28);
    page(fake({ people: async () => [OWNER_ROW, person({ created: at.getTime() / 1000 })] }));
    const row = await screen.findByRole("row", { name: /Gina/ });
    expect(within(row).getByText("Joined 28 Nov")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Joined" })).toBeTruthy();
    expect(copy.people.joined(new Date(2025, 0, 3).getTime() / 1000, new Date(2026, 10, 30).getTime())).toBe("Joined 3 Jan 2025");
  });

  it("invite shows link once with copy", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const invite = vi.fn(async (name: string) => ({ person: person({ id: "g2", name }), link: "https://studio/in/abc123" }));
    page(fake({ invite }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.inviteCreate, hidden: true }));
    await waitFor(() => expect((within(dialog).getByLabelText(copy.people.link) as HTMLInputElement).value).toBe("https://studio/in/abc123"));
    expect(invite).toHaveBeenCalledWith("Hal");
    expect(within(dialog).getByText(copy.people.linkNote)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.copy, hidden: true }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("https://studio/in/abc123"));
    // closing it forgets the link: opening again asks for a name
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.done, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.people.invite }));
    const again = await titled(copy.people.inviteHeading);
    expect(within(again).queryByLabelText(copy.people.link)).toBeNull();
    expect(within(again).getByLabelText(copy.people.inviteName)).toBeTruthy();
  });

  it("Create a link names what it needs while it is off", async () => {
    page(fake());
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    expect(within(dialog).getByText(copy.needs([copy.people.needName])).textContent).toBe("Add a name to continue.");
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    expect(within(dialog).queryByText(copy.needs([copy.people.needName]))).toBeNull();
  });

  it("has no Copy button when the browser has no clipboard", async () => {
    page(fake({ invite: async (name: string) => ({ person: person({ name }), link: "https://studio/in/z" }) }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.inviteCreate, hidden: true }));
    await within(dialog).findByLabelText(copy.people.link);
    expect(within(dialog).queryByRole("button", { name: copy.people.copy, hidden: true })).toBeNull();
  });

  it("a new link for someone is shown in a dialog", async () => {
    const relink = vi.fn(async () => ({ link: "https://studio/in/new" }));
    page(fake({ relink }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.newLinkFor("Gina") }));
    const dialog = await titled(copy.people.linkHeading("Gina"));
    expect((within(dialog).getByLabelText(copy.people.link) as HTMLInputElement).value).toBe("https://studio/in/new");
    expect(relink).toHaveBeenCalledWith("g1");
  });

  it("editor only offers start voices usable with the start reader, the first ticked in the reader order (review I3)", async () => {
    const voices = vi.fn(async (engine?: string) =>
      engine === "fish-s2"
        ? [voice({ id: "bella", name: "Bella", usable: false, reason: "Needs a recorded voice." }), voice({ id: "mine", name: "Mine", kind: "recorded" })]
        : [BELLA, ADAM]);
    const updatePerson = vi.fn(async (_id: string, c: Partial<Template>) => ({ ...GINA, ...c }));
    page(fake({ voices, updatePerson, readerOrder: vi.fn(async () => ["fish-s2", "cosyvoice3"]) } as Partial<Api>));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    const dialog = await titled(copy.people.editHeading("Gina"));
    await waitFor(() => expect(voices).toHaveBeenCalledWith("cosyvoice3"));
    // no choice of start reader: allowing Fish S2 makes it the start reader, as it comes first in the order
    expect(within(dialog).queryAllByRole("combobox", { hidden: true }).map((c) => c.getAttribute("aria-label") ?? c.textContent))
      .not.toContain("Reader they start with");
    expect(within(dialog).getByText(copy.people.editorVoiceNote)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Fish S2 Pro", hidden: true }));
    await waitFor(() => expect(voices).toHaveBeenCalledWith("fish-s2"));
    // the chosen Bella cannot be used by it: cleared, with why
    expect((await within(dialog).findByRole("status", { hidden: true })).textContent).toBe(copy.people.voiceCleared("Bella", "Needs a recorded voice."));
    fireEvent.click(within(dialog).getByRole("combobox", { name: copy.people.editorVoice, hidden: true }));
    expect(await screen.findByRole("option", { name: "Mine", hidden: true })).toBeTruthy();
    expect(screen.queryByRole("option", { name: "Bella", hidden: true })).toBeNull();
    fireEvent.click(screen.getByRole("option", { name: "Mine", hidden: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.save, hidden: true }));
    await waitFor(() => expect(updatePerson).toHaveBeenCalledWith("g1", expect.objectContaining({
      engines: ["cosyvoice3", "fish-s2"], default_voice: "mine", allowance_usd: 5, allowance_period: "month",
    })));
    expect(updatePerson.mock.calls[0]![1]).not.toHaveProperty("default_engine"); // the server's to work out
  });

  it("the editor never offers an owner-only reader; one given before stays, named so, to be taken away", async () => {
    const S2: EngineCaps = { ...FISH, guests: "guest-with-terms" };
    const LATER: EngineCaps = { ...COSY, name: "trial-x", label: "Trial X", guests: "owner-only" };
    const me: Me = { ...OWNER_ME, engines: [COSY, S2, LATER] };
    const first = page(fake({ me: async () => me }), <People />, me);
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    let dialog = await titled(copy.people.editHeading("Gina"));
    expect(within(dialog).getByRole("checkbox", { name: copy.people.withTerms("Fish S2 Pro"), hidden: true })).toBeTruthy();
    expect(within(dialog).queryByRole("checkbox", { name: /Trial X/, hidden: true })).toBeNull();
    first.unmount();
    const kept = person({ engines: ["cosyvoice3", "trial-x"] });
    page(fake({ me: async () => me, people: async () => [OWNER_ROW, kept] }), <People />, me);
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    dialog = await titled(copy.people.editHeading("Gina"));
    const tick = within(dialog).getByRole("checkbox", { name: copy.people.ownerOnlyKept("Trial X"), hidden: true });
    expect(tick.getAttribute("aria-checked")).toBe("true");
  });

  it("the editor shows the server's refusal", async () => {
    const updatePerson = vi.fn(async () => { throw new ApiFailure("engines must be a list of engine names this studio has", 400); });
    page(fake({ updatePerson }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    const dialog = await titled(copy.people.editHeading("Gina"));
    const save = within(dialog).getByRole("button", { name: copy.people.save, hidden: true }) as HTMLButtonElement;
    await waitFor(() => expect(save.disabled).toBe(false));
    fireEvent.click(save);
    const alert = await within(dialog).findByRole("alert", { hidden: true });
    expect(alert.textContent).toBe(copy.people.refuseEngines);
    expect(alert.textContent).not.toContain("engines must");
  });

  it("revoke asks first, then calls revoke", async () => {
    const revoke = vi.fn(async () => ({ ...GINA, revoked: true }));
    const people = vi.fn(async () => [OWNER_ROW, GINA]);
    page(fake({ revoke, people }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.removeFor("Gina") }));
    const dialog = await titled(copy.people.removeHeading);
    expect(within(dialog).getByText(copy.people.removeSure("Gina"))).toBeTruthy();
    expect(revoke).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.removeConfirm("Gina"), hidden: true }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith("g1"));
    await waitFor(() => expect(people).toHaveBeenCalledTimes(2));
    expect((await screen.findByText(copy.people.removed("Gina"))).getAttribute("role")).toBe("status");
  });

  it("Removed <name>. goes with the next action, or after a few seconds", async () => {
    const removeAndSee = async () => {
      fireEvent.click(await screen.findByRole("button", { name: copy.people.removeFor("Gina") }));
      const dialog = await titled(copy.people.removeHeading);
      fireEvent.click(within(dialog).getByRole("button", { name: copy.people.removeConfirm("Gina"), hidden: true }));
      expect(await screen.findByText(copy.people.removed("Gina"))).toBeTruthy();
    };
    const view = page(fake({ revoke: async () => ({ ...GINA, revoked: true }), relink: async () => ({ link: "https://studio/in/x" }) }));
    await removeAndSee();
    fireEvent.click(screen.getByRole("button", { name: copy.people.newLinkFor("Gina") }));
    await waitFor(() => expect(screen.queryByText(copy.people.removed("Gina"))).toBeNull());
    view.unmount();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      page(fake({ revoke: async () => ({ ...GINA, revoked: true }) }));
      await removeAndSee();
      await act(async () => { await vi.advanceTimersByTimeAsync(REMOVED_MS); });
      expect(screen.queryByText(copy.people.removed("Gina"))).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("New link says what it does, on the button itself and not under Invite someone", async () => {
    page(fake());
    const relink = await screen.findByRole("button", { name: copy.people.newLinkFor("Gina") });
    expect(relink.getAttribute("title")).toBe(copy.people.newLinkNote);
    const note = document.getElementById(relink.getAttribute("aria-describedby") ?? "");
    expect(note!.textContent).toBe(copy.people.newLinkNote);
    expect(note!.classList.contains("sr-only")).toBe(true); // the tooltip shows it; nothing sits on the page
  });

  it("Remove access cannot be pressed twice while it runs", async () => {
    let finish: (p: Person) => void = () => {};
    const revoke = vi.fn(() => new Promise<Person>((r) => { finish = r; }));
    page(fake({ revoke }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.removeFor("Gina") }));
    const dialog = await titled(copy.people.removeHeading);
    const go = within(dialog).getByRole("button", { name: copy.people.removeConfirm("Gina"), hidden: true }) as HTMLButtonElement;
    fireEvent.click(go);
    await waitFor(() => expect(go.disabled).toBe(true));
    fireEvent.click(go);
    expect(revoke).toHaveBeenCalledTimes(1);
    await act(async () => { finish(GINA); });
  });

  it("revoke does nothing when cancelled", async () => {
    const revoke = vi.fn(async () => GINA);
    page(fake({ revoke }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.removeFor("Gina") }));
    const dialog = await titled(copy.people.removeHeading);
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.cancel, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    expect(revoke).not.toHaveBeenCalled();
  });

  it("template saves", async () => {
    const putTemplate = vi.fn(async (c: Partial<Template>) => ({ ...TEMPLATE, ...c }));
    page(fake({ putTemplate }));
    const heading = await screen.findByRole("heading", { name: copy.people.templateHeading });
    const section = heading.closest("section")!;
    await waitFor(() => expect((within(section).getByRole("button", { name: copy.people.save }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(section).getByRole("checkbox", { name: copy.people.editorDeliver }));
    fireEvent.change(within(section).getByLabelText(copy.people.editorAllowance), { target: { value: "8" } });
    fireEvent.click(within(section).getByRole("button", { name: copy.people.save }));
    await waitFor(() => expect(putTemplate).toHaveBeenCalledWith(expect.objectContaining({
      deliver_abs: true, allowance_usd: 8, engines: ["cosyvoice3"], default_voice: "bella",
    })));
    expect(putTemplate.mock.calls[0]![0]).not.toHaveProperty("default_engine"); // the reader order decides (review I3)
    expect((await within(section).findByRole("status")).textContent).toBe(copy.people.saved);
  });
});

describe("Your voices", () => {
  const NARR = voice({ id: "narr", name: "Narrator", kind: "recorded", mine: true, shared: false });
  const DESIGNED = voice({ id: "warm", name: "Warm", lang: "de", kind: "designed", mine: true, shared: true });
  const section = async () => (await screen.findByRole("heading", { name: copy.people.yourVoices })).closest("section")!;

  it("lists the owner's own voices with their language, kind and a switch each", async () => {
    page(fake({ ownVoices: async () => [NARR, DESIGNED] }));
    const rows = await within(await section()).findAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("Narrator")).toBeTruthy();
    expect(within(rows[0]!).getByText(/English/)).toBeTruthy();
    expect(within(rows[1]!).getByText(/German/)).toBeTruthy();
    const on = within(rows[1]!).getByRole("switch");
    expect(on.getAttribute("aria-checked")).toBe("true");
    expect(within(rows[0]!).getByRole("switch").getAttribute("aria-checked")).toBe("false");
  });

  it("Your voices sits above the list, and its switch says who can use the voice", async () => {
    page(fake({ ownVoices: async () => [NARR], shareVoice: async (_id: string, shared: boolean) => ({ ...NARR, shared }) }));
    const heading = await screen.findByRole("heading", { name: copy.people.yourVoices });
    const list = await screen.findByRole("region", { name: copy.people.list });
    expect(heading.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const row = within(await section()).getByRole("listitem");
    expect(within(row).getByText(copy.people.onlyYou).getAttribute("aria-hidden")).toBe("true");
    const sw = within(row).getByRole("switch", { name: copy.people.sharedFor("Narrator") });
    fireEvent.click(sw);
    expect(await within(row).findByText(copy.people.guestsCan)).toBeTruthy();
  });

  it("turning the switch on asks the server to share the voice", async () => {
    const shareVoice = vi.fn(async (_id: string, shared: boolean) => ({ ...NARR, shared }));
    page(fake({ ownVoices: async () => [NARR], shareVoice }));
    const sw = await within(await section()).findByRole("switch", { name: copy.people.sharedFor("Narrator") });
    fireEvent.click(sw);
    await waitFor(() => expect(shareVoice).toHaveBeenCalledWith("narr", true));
    await waitFor(() => expect(sw.getAttribute("aria-checked")).toBe("true"));
    expect(within(await section()).queryByRole("alert")).toBeNull();
  });

  it("puts the switch back and says why when the server refuses", async () => {
    const shareVoice = vi.fn(async () => { throw new ApiFailure("Only your own voices can be shared", 400); });
    page(fake({ ownVoices: async () => [NARR], shareVoice }));
    const sw = await within(await section()).findByRole("switch", { name: copy.people.sharedFor("Narrator") });
    fireEvent.click(sw);
    expect((await within(await section()).findByRole("alert")).textContent).toBe("Only your own voices can be shared");
    await waitFor(() => expect(sw.getAttribute("aria-checked")).toBe("false"));
  });

  it("names each kind in the page's words", async () => {
    page(fake({ ownVoices: async () => [NARR, DESIGNED, { ...NARR, id: "odd", name: "Odd", kind: "preset" }] }));
    const rows = await within(await section()).findAllByRole("listitem");
    expect(within(rows[0]!).getByText(/Recorded/)).toBeTruthy();
    expect(within(rows[1]!).getByText(/Designed/)).toBeTruthy();
    expect(within(rows[2]!).getByText(/preset/)).toBeTruthy();
  });

  it("does not say there are no voices when they could not be loaded", async () => {
    page(fake({ ownVoices: async () => { throw new ApiFailure("down", 500); } }));
    const s = await section();
    expect(await within(s).findByRole("alert")).toBeTruthy();
    expect(within(s).queryByText(copy.people.noVoices)).toBeNull();
  });

  it("says so when the owner has made no voices", async () => {
    page(fake());
    const s = await section();
    expect(await within(s).findByText(copy.people.noVoices)).toBeTruthy();
    expect(copy.people.noVoices).toBe("You haven't made any voices yet.");
    expect(within(s).queryByRole("switch")).toBeNull();
  });
});

describe("editor safety", () => {
  const openGina = async (api: Api) => {
    page(api);
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    return titled(copy.people.editHeading("Gina"));
  };
  const saveButton = (dialog: HTMLElement) => within(dialog).getByRole("button", { name: copy.people.save, hidden: true }) as HTMLButtonElement;

  it("a default voice the reader does not list is cleared, and saves empty", async () => {
    const updatePerson = vi.fn(async (_id: string, c: Partial<Template>) => ({ ...GINA, ...c }));
    const dialog = await openGina(fake({
      people: async () => [OWNER_ROW, person({ default_voice: "ghost" })],
      voices: async () => [BELLA], updatePerson,
    }));
    expect((await within(dialog).findByRole("status", { hidden: true })).textContent).toBe(copy.people.voiceUnknownCleared);
    await waitFor(() => expect(saveButton(dialog).disabled).toBe(false));
    fireEvent.click(saveButton(dialog));
    await waitFor(() => expect(updatePerson).toHaveBeenCalledWith("g1", expect.objectContaining({ default_voice: "" })));
  });

  it("Save waits for the voices of the chosen reader, and stays off when they fail", async () => {
    let release: (v: Voice[]) => void = () => {};
    const slow = new Promise<Voice[]>((r) => { release = r; });
    const dialog = await openGina(fake({ voices: () => slow }));
    expect(saveButton(dialog).disabled).toBe(true);
    release([BELLA]);
    await waitFor(() => expect(saveButton(dialog).disabled).toBe(false));
  });

  it("voices that could not be loaded, or none to offer, still let it save with no voice", async () => {
    const updatePerson = vi.fn(async (_id: string, c: Partial<Template>) => ({ ...GINA, ...c }));
    const dialog = await openGina(fake({ voices: async () => { throw new Error("down"); }, updatePerson }));
    expect(await within(dialog).findByText(copy.people.pickLater)).toBeTruthy();
    expect(saveButton(dialog).disabled).toBe(false);
    fireEvent.click(saveButton(dialog));
    await waitFor(() => expect(updatePerson).toHaveBeenCalledWith("g1", expect.objectContaining({ default_voice: "" })));
  });

  it("a reader with no voices to offer saves with no voice and says they will pick one", async () => {
    const dialog = await openGina(fake({ voices: async () => [] }));
    expect(await within(dialog).findByText(copy.people.pickLater)).toBeTruthy();
    expect(saveButton(dialog).disabled).toBe(false);
  });

  it("unticking the start reader moves the voices offered to the next reader in the order", async () => {
    const ONLINE: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [] };
    const me = { ...OWNER_ME, engines: [COSY, FISH, ONLINE] };
    const voices = vi.fn(async () => [BELLA]);
    const api = fake({ voices, readerOrder: vi.fn(async () => ["cosyvoice3", "fish-s2"]) } as Partial<Api>);
    render(<ApiProvider api={api}><MeContext.Provider value={me}><People /></MeContext.Provider></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    const dialog = await titled(copy.people.editHeading("Gina"));
    const tick = (name: string) => fireEvent.click(within(dialog).getByRole("checkbox", { name, hidden: true }));
    tick("OpenAI online");
    tick("Fish S2 Pro");
    tick("CosyVoice 3");
    await waitFor(() => expect(voices).toHaveBeenLastCalledWith("fish-s2"));
  });

  it("an error goes once any field changes", async () => {
    const dialog = await openGina(fake());
    await waitFor(() => expect(saveButton(dialog).disabled).toBe(false));
    fireEvent.change(within(dialog).getByLabelText(copy.people.editorAllowance), { target: { value: "-1" } });
    fireEvent.click(saveButton(dialog));
    expect(await within(dialog).findByRole("alert", { hidden: true })).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.people.editorDeliver, hidden: true }));
    await waitFor(() => expect(within(dialog).queryByRole("alert", { hidden: true })).toBeNull());
  });

  it("no allowance with describing on says what they can't do", async () => {
    const dialog = await openGina(fake());
    expect(within(dialog).queryByText(copy.people.noAllowance)).toBeNull();
    fireEvent.change(within(dialog).getByLabelText(copy.people.editorAllowance), { target: { value: "0" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: copy.people.editorDescribe, hidden: true }));
    expect(await within(dialog).findByText(copy.people.noAllowance)).toBeTruthy();
    expect(saveButton(dialog).disabled).toBe(false); // a note, never a block
  });

  it("offers a person's default voice only from built-in voices and their own", async () => {
    const list = [
      BELLA,
      voice({ id: "g1-mine", name: "Gina's voice", kind: "recorded", person_id: "g1" }),
      voice({ id: "g2-mine", name: "Hal's voice", kind: "recorded", person_id: "g2" }),
      voice({ id: "narrator", name: "Narrator", kind: "recorded", person_id: "o" }),
    ];
    const dialog = await openGina(fake({ voices: async () => list }));
    await waitFor(() => expect(saveButton(dialog).disabled).toBe(false));
    fireEvent.click(within(dialog).getByRole("combobox", { name: copy.people.editorVoice, hidden: true }));
    const names = (await screen.findAllByRole("option", { hidden: true })).map((o) => o.textContent);
    expect(names).toEqual(["Bella", "Gina's voice"]);
  });

  it("the template offers built-in voices only", async () => {
    const list = [BELLA, voice({ id: "g1-mine", name: "Gina's voice", person_id: "g1" })];
    page(fake({ voices: async () => list }));
    const section = (await screen.findByRole("heading", { name: copy.people.templateHeading })).closest("section")!;
    await waitFor(() => expect((within(section).getByRole("button", { name: copy.people.save }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(section).getByRole("combobox", { name: copy.people.editorVoice }));
    const names = (await screen.findAllByRole("option", { hidden: true })).map((o) => o.textContent);
    expect(names).toEqual(["Bella"]);
  });

  it("the allowance is read when saved, and a bad amount is not sent", async () => {
    const updatePerson = vi.fn(async (_id: string, c: Partial<Template>) => ({ ...GINA, ...c }));
    const dialog = await openGina(fake({ updatePerson }));
    await waitFor(() => expect(saveButton(dialog).disabled).toBe(false));
    const box = within(dialog).getByLabelText(copy.people.editorAllowance) as HTMLInputElement;
    fireEvent.change(box, { target: { value: "-1" } });
    expect(box.value).toBe("-1");
    fireEvent.click(saveButton(dialog));
    expect((await within(dialog).findByRole("alert", { hidden: true })).textContent).toBe(copy.people.allowanceBad);
    expect(updatePerson).not.toHaveBeenCalled();
    fireEvent.change(box, { target: { value: "2.5" } });
    fireEvent.click(saveButton(dialog));
    await waitFor(() => expect(updatePerson).toHaveBeenCalledWith("g1", expect.objectContaining({ allowance_usd: 2.5 })));
  });
});

describe("links are not kept", () => {
  it("a relink link is gone after its dialog closes", async () => {
    page(fake({ relink: async () => ({ link: "https://studio/in/once" }) }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.newLinkFor("Gina") }));
    const dialog = await titled(copy.people.linkHeading("Gina"));
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.done, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    expect(screen.queryByDisplayValue("https://studio/in/once")).toBeNull();
    expect(document.body.textContent).not.toContain("studio/in/once");
  });

  it("an invite answered after its dialog closed shows nothing, and Create runs once", async () => {
    let release: (v: { person: Person; link: string }) => void = () => {};
    const invite = vi.fn(() => new Promise<{ person: Person; link: string }>((r) => { release = r; }));
    const people = vi.fn(async () => [OWNER_ROW, GINA]);
    page(fake({ invite, people }));
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await titled(copy.people.inviteHeading);
    fireEvent.change(within(dialog).getByLabelText(copy.people.inviteName), { target: { value: "Hal" } });
    fireEvent.submit(within(dialog).getByLabelText(copy.people.inviteName).closest("form")!);
    expect((within(dialog).getByRole("button", { name: copy.people.inviteCreate, hidden: true }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.submit(within(dialog).getByLabelText(copy.people.inviteName).closest("form")!);
    expect(invite).toHaveBeenCalledTimes(1);
    fireEvent.click(within(dialog).getByRole("button", { name: copy.people.cancel, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    release({ person: person({ id: "g2", name: "Hal" }), link: "https://studio/in/late" });
    await waitFor(() => expect(people).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: copy.people.invite }));
    const again = await titled(copy.people.inviteHeading);
    expect(within(again).queryByLabelText(copy.people.link)).toBeNull();
    expect(document.body.textContent).not.toContain("studio/in/late");
  });
});

describe("Queue", () => {
  // each job is a card (shell/jobs.tsx JobCard), found by what it says
  const cards = (name: RegExp) => screen.queryAllByRole("listitem").filter((li) => name.test(li.textContent ?? ""));
  const card = (name: RegExp) => {
    const [found] = cards(name);
    if (!found) throw new Error(`no card for ${name}`);
    return found;
  };
  const findCard = (name: RegExp) => waitFor(() => card(name));

  it("the owner's queue shows the kept-ready line and frees it", async () => {
    let kept = [{ engine: "fish_audio", label: "Fish S2 Pro", frees_in_s: 470 }];
    const freeWarm = vi.fn(async () => { kept = []; return 1; });
    page(fake({ queue: async () => [entry({})], warm: async () => kept, freeWarm }), <Queue pollMs={20} />);
    const line = await screen.findByText((_, el) => el?.tagName === "P" && el.textContent === copy.queue.kept("Fish S2 Pro", 8));
    expect(within(line).getByText("Fish S2 Pro").tagName).toBe("STRONG");
    fireEvent.click(screen.getByRole("button", { name: copy.queue.free }));
    await waitFor(() => expect(freeWarm).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByText(/is kept ready/)).toBeNull());
    expect(screen.getByRole("status").textContent).toBe(copy.queue.freed);
  });

  it("a prestarted queue entry says Starting soon", async () => {
    page(fake({ queue: async () => [entry({ prestarted: true })], warm: async () => [] }), <Queue pollMs={20} />);
    const row = await findCard(/Gina/);
    expect(within(row).getByText(copy.make.startingSoon)).toBeTruthy();
  });

  it("each queue entry shows the person's initials, hidden from screen readers", async () => {
    page(fake({ queue: async () => [entry({ person: { id: "g1", name: "Gina Rossi" } })] }), <Queue pollMs={20} />);
    const row = await findCard(/Gina Rossi/);
    const initials = within(row).getByText("GR");
    expect(initials.getAttribute("aria-hidden")).toBe("true");
  });

  it("every job is one card, as Your audiobooks shows it (the shared JobCard)", async () => {
    page(fake({ queue: async () => [
      entry({ id: "a", state: "waiting" }),
      entry({ id: "b", state: "running", person: { id: "g2", name: "Hal" } }),
      entry({ id: "c", state: "error", error: "Out of memory.", person: { id: "o", name: "Olly" } }),
    ] }), <Queue pollMs={20} />);
    await findCard(/Hal/);
    expect(screen.getAllByRole("list")).toHaveLength(1);
    for (const name of [/Gina/, /Hal/, /Olly/]) {
      expect(card(name).hasAttribute("data-job") && card(name).querySelector("[data-title]")?.textContent).toBe("Moby");
    }
  });

  it("a running queue entry has a progress bar, determinate when the job's counts are known", async () => {
    const job = { done_chars: 50, total_chars: 200 } as Entry["job"];
    page(fake({ queue: async () => [entry({ state: "running", job })] }), <Queue pollMs={20} />);
    const row = await findCard(/Gina/);
    expect(within(row).getByRole("progressbar").getAttribute("aria-valuenow")).toBe("25");
  });

  it("a running entry with no counts has an indeterminate bar, and a done one none", async () => {
    page(fake({ queue: async () => [entry({ id: "a", state: "running" }), entry({ id: "b", state: "done", person: { id: "o", name: "Olly" } })] }), <Queue pollMs={20} />);
    const bars = await screen.findAllByRole("progressbar");
    expect(bars).toHaveLength(1);
    expect(bars[0]?.hasAttribute("aria-valuenow")).toBe(false);
  });

  it("queue lists everyone's entries with cancel", async () => {
    const entries = [
      entry({ id: "e1", label: "Moby", state: "running", person: { id: "g1", name: "Gina" } }),
      entry({ id: "e2", label: "Emma", state: "waiting", person: { id: "g2", name: "Hal" } }),
      entry({ id: "e3", label: "Dracula", state: "done", person: { id: "o", name: "Olly" } }),
    ];
    const cancelJob = vi.fn(async (id: string) => entry({ id, label: "Emma", state: "cancelled", person: { id: "g2", name: "Hal" } }));
    page(fake({ queue: async () => entries, cancelJob }), <Queue pollMs={20} />);
    const hal = await findCard(/Hal/);
    expect(within(hal).getByText("Emma")).toBeTruthy();
    expect(within(hal).getByText(copy.make.waiting)).toBeTruthy();
    expect(within(card(/Gina/)).getByText(copy.make.making(null))).toBeTruthy();
    const olly = card(/Olly/); // done: nothing to cancel, only to remove
    expect(within(olly).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([copy.queue.remove("Olly: Dracula")]);
    fireEvent.click(screen.getByRole("button", { name: copy.queue.cancel("Hal: Emma") }));
    await waitFor(() => expect(cancelJob).toHaveBeenCalledWith("e2"));
  });

  it("a queue row names the reader and its place in line", async () => {
    page(fake({ queue: async () => [entry({
      created: Date.now() / 1000, position: 2, status: "2nd in line", plan: { chapters: [1], engine: "cosyvoice3", voice: "bella", options: {} },
    })] }), <Queue pollMs={20} />, { ...OWNER_ME, engines: [COSY, FISH] });
    const row = await findCard(/Gina/);
    expect(within(row).getByText(/^Gina · CosyVoice 3 · today \d\d:\d\d · 2nd in line$/, { selector: "small" })).toBeTruthy();
  });

  it("the queue lists live entries first, then the newest", async () => {
    page(fake({ queue: async () => [
      entry({ id: "a", label: "Old", state: "done", created: 10 }),
      entry({ id: "b", label: "New", state: "done", created: 30 }),
      entry({ id: "c", label: "Second", position: 2 }),
      entry({ id: "d", label: "Now", state: "running", job_id: "j" }),
      entry({ id: "f", label: "Next", position: 1 }),
    ] }), <Queue pollMs={20} />);
    await screen.findByText("Now");
    const labels = screen.getAllByRole("listitem").map((r) => r.querySelector("[data-title]")?.textContent);
    expect(labels).toEqual(["Now", "Next", "Second", "New", "Old"]);
  });

  it("a failed entry shows why, an ended one can be removed, and every row says when it was made", async () => {
    let gone = false;
    const at = new Date();
    at.setHours(9, 5, 0, 0);
    const failed = entry({ id: "e4", label: "Emma", state: "error", error: "Boom.", cause: "failed", person: { id: "g2", name: "Hal" }, created: at.getTime() / 1000 });
    const done = entry({ id: "e3", label: "Dracula", state: "done", person: { id: "o", name: "Olly" } });
    const removeJob = vi.fn(async () => { gone = true; });
    page(fake({ queue: async () => (gone ? [failed] : [failed, done]), removeJob }), <Queue pollMs={20} undoMs={50} />);
    const hal = await findCard(/Hal/);
    const why = within(hal).getByText(copy.failure.causes.failed!);
    expect(why.className).not.toContain("text-destructive");
    expect(within(hal).queryByText("Boom.")).toBeNull();
    fireEvent.click(within(hal).getByRole("button", { name: copy.failure.details }));
    expect(within(hal).getByText("Boom.").className).not.toContain("text-destructive");
    expect(within(hal).getByText(/today 09:05$/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.queue.remove("Olly: Dracula") }));
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("e3"));
    await waitFor(() => expect((cards(/Olly/)[0] ?? null)).toBeNull());
  });

  it("removing a design nobody kept asks first, as its takes go with it", async () => {
    const design = entry({ id: "v1", kind: "voice", label: "Voice: calm", state: "done", kept: null, person: { id: "g2", name: "Hal" } });
    const removeJob = vi.fn(async () => {});
    page(fake({ queue: async () => [design], removeJob }), <Queue pollMs={20} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.queue.remove("Hal: Voice: calm") }));
    const dialog = await titled(copy.queue.removeHeading);
    expect(within(dialog).getByText(copy.queue.takesLost)).toBeTruthy();
    expect(removeJob).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: copy.queue.removeText, hidden: true }));
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("v1"));
  });

  it("the owner's own ended entries can be tried again; the old row goes", async () => {
    const plan = { chapters: [1], engine: "cosyvoice3", voice: "bella", options: {} };
    const mine = entry({ id: "e3", label: "Dracula", pid: "o", state: "error", error: "Failed.", person: { id: "o", name: "Olly" }, plan });
    const theirs = entry({ id: "e4", label: "Emma", pid: "g2", state: "cancelled", person: { id: "g2", name: "Hal" }, plan });
    let listed = [mine, theirs];
    const made = entry({ id: "e5", label: "Dracula", pid: "o", state: "waiting", person: { id: "o", name: "Olly" } });
    const againJob = vi.fn(async (_id: string, _ok?: boolean) => { listed = [...listed, made]; return made; });
    const removeJob = vi.fn(async (id: string) => { listed = listed.filter((e) => e.id !== id); });
    page(fake({ queue: async () => listed, againJob, removeJob }), <Queue pollMs={20} />);
    const hal = await findCard(/Hal/);
    expect(within(hal).queryByRole("button", { name: /Try again/ })).toBeNull(); // only the owner's own
    fireEvent.click(screen.getByRole("button", { name: copy.make.again("Olly: Dracula") }));
    await waitFor(() => expect(againJob).toHaveBeenCalledWith("e3", false));
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("e3"));
    await waitFor(() => expect(cards(/Olly/)).toHaveLength(1));
    expect(within(card(/Olly/)).getByText(copy.make.waiting)).toBeTruthy();
  });

  it("Remove waits with Undo, as Your audiobooks does, and Undo keeps the entry", async () => {
    const done = entry({ id: "e3", label: "Dracula", state: "done", person: { id: "g2", name: "Hal" } });
    const removeJob = vi.fn(async () => {});
    page(fake({ queue: async () => [done], removeJob }), <Queue pollMs={20} undoMs={50} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.queue.remove("Hal: Dracula") }));
    expect(await screen.findByText(copy.make.removed("Hal: Dracula"))).toBeTruthy();
    const undo = screen.getByRole("button", { name: copy.make.undoFor("Hal: Dracula") });
    await waitFor(() => expect(document.activeElement).toBe(undo));
    fireEvent.click(undo);
    await new Promise((r) => setTimeout(r, 120));
    expect(removeJob).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: copy.queue.remove("Hal: Dracula") })).toBeTruthy();
  });

  it("a removal in the queue is carried out once the Undo time passes, or at once when the page goes", async () => {
    let listed = [entry({ id: "e3", label: "Dracula", state: "error", error: "Boom.", cause: "failed", person: { id: "g2", name: "Hal" } })];
    const removeJob = vi.fn(async (id: string) => { listed = listed.filter((e) => e.id !== id); });
    page(fake({ queue: async () => listed, removeJob }), <Queue pollMs={20} undoMs={50} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.queue.remove("Hal: Dracula") }));
    expect(removeJob).not.toHaveBeenCalled();
    await waitFor(() => expect(removeJob).toHaveBeenCalledWith("e3"));
    await waitFor(() => expect(screen.queryByText(copy.make.removed("Hal: Dracula"))).toBeNull());
    cleanup();
    const stopped = entry({ id: "e4", label: "Emma", state: "cancelled", person: { id: "g2", name: "Hal" } });
    const view = page(fake({ queue: async () => [stopped], removeJob }), <Queue pollMs={20} undoMs={60_000} />);
    fireEvent.click(await screen.findByRole("button", { name: copy.queue.remove("Hal: Emma") }));
    await screen.findByText(copy.make.removed("Hal: Emma"));
    view.unmount();
    expect(removeJob).toHaveBeenCalledWith("e4");
  });

  it("one word for one state on every page: a done entry is Ready, a stopped one Stopped (review I6)", async () => {
    page(fake({ queue: async () => [entry({ id: "e1", state: "done" }), entry({ id: "e2", label: "Emma", state: "cancelled", person: { id: "g2", name: "Hal" } })] }), <Queue pollMs={20} />);
    expect(within(await findCard(/Gina/)).getByText("Ready")).toBeTruthy();
    expect(within(card(/Hal/)).getByText("Stopped")).toBeTruthy();
  });

  it("a finished entry whose file is gone says so, as Your audiobooks does", async () => {
    page(fake({ queue: async () => [entry({ state: "done", missing: true })] }), <Queue pollMs={20} />);
    const row = await findCard(/Gina/);
    expect(within(row).getByText(copy.make.fileGone)).toBeTruthy();
    expect(within(row).queryByText(copy.make.ready)).toBeNull();
  });

  it("asks the queue again", async () => {
    const queue = vi.fn(async () => [entry({})]);
    page(fake({ queue }), <Queue pollMs={20} />);
    await waitFor(() => expect(queue.mock.calls.length).toBeGreaterThan(1));
  });
});


describe("People: the reader order (reader choice, 2026-12-03)", () => {
  const VOX: EngineCaps = { ...COSY, name: "voxcpm2", label: "VoxCPM2" };
  const ONLINE: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true };
  const me: Me = { ...OWNER_ME, engines: [COSY, FISH, VOX, ONLINE] };

  it("the owner orders the readers by name and saves", async () => {
    const putReaderOrder = vi.fn(async (order: string[]) => order);
    page(fake({ readerOrder: vi.fn(async () => ["voxcpm2", "cosyvoice3"]), putReaderOrder } as Partial<Api>), <People />, me);
    const section = await screen.findByRole("region", { name: copy.people.orderHeading });
    const names = within(section).getAllByRole("listitem").map((li) => li.querySelector("[data-name]")?.textContent);
    expect(names).toEqual(["VoxCPM2", "CosyVoice 3", "Fish S2 Pro"]); // local readers only, the rest after the order
    expect(section.textContent).toContain("Closest to the chosen voice");
    fireEvent.click(within(section).getByRole("button", { name: copy.people.moveUp("CosyVoice 3") }));
    await waitFor(() => expect(putReaderOrder).toHaveBeenCalledWith(["cosyvoice3", "voxcpm2", "fish-s2"]));
    expect(await within(section).findByText(copy.people.orderSaved)).toBeTruthy();
    expect(within(section).getAllByRole("listitem")[0]!.querySelector("[data-name]")?.textContent).toBe("CosyVoice 3");
  });

  it("a move keeps the focus on the moved reader's button", async () => {
    page(fake({ readerOrder: vi.fn(async () => ["voxcpm2", "cosyvoice3", "fish-s2"]), putReaderOrder: vi.fn(async (o: string[]) => o) } as Partial<Api>), <People />, me);
    const section = await screen.findByRole("region", { name: copy.people.orderHeading });
    const down = within(section).getByRole("button", { name: copy.people.moveDown("CosyVoice 3") });
    down.focus();
    fireEvent.click(down);
    // last now: its Move down can't be pressed, so the focus goes to its Move up
    await waitFor(() => expect(document.activeElement).toBe(within(section).getByRole("button", { name: copy.people.moveUp("CosyVoice 3") })));
    expect(within(section).getAllByRole("listitem")[2]!.querySelector("[data-name]")?.textContent).toBe("CosyVoice 3");
  });
});
