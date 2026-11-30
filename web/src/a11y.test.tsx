import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { ApiProvider, type Api } from "./api/client";
import type { Book, EngineCaps, Me, Template, Voice } from "./api/types";
import { copy } from "./copy";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded", "designed"],
  speed: true, device: true, quality_check: true, ready: true, why: null,
};
const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false, device: false, quality_check: false, ready: true, why: null,
};
const OWNER: Me = {
  id: "o", name: "Olly", role: "owner", engines: [COSY, ONLINE], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: true, can_describe: true, deliver_abs: false, allowance: { usd: 0, period: "once", left: null },
};
const GUEST: Me = { ...OWNER, id: "g1", name: "Gina", role: "guest", engines: [COSY], may_design: false, can_describe: false };
const TEMPLATE: Template = {
  engines: ["cosyvoice3"], default_engine: "cosyvoice3", default_voice: "bella", may_design: false, allowance_usd: 5,
  allowance_period: "month", deliver_abs: false,
};
const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 900, name: "moby.epub", used: 0, warnings: [],
  person: { id: "o", name: "Olly" },
};
const BELLA: Voice = {
  id: "bella", name: "Bella", gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null, peaks: [], seconds: 3,
};
const person = (over: Record<string, unknown>) => ({
  ...TEMPLATE, id: "g1", name: "Gina", role: "guest", created: 0, revoked: false, spent: 1, left: 4, ...over,
});

function fake(me: Me): Api {
  return {
    me: async () => me,
    books: async () => [BOOK],
    book: async () => BOOK,
    chapters: async () => ({
      book_id: "b1", title: "Moby", author: "Melville", lang: "en", lang_name: "English", chars: 900, estimated_seconds: 60, warnings: [],
      chapters: [{ n: 1, title: "One", chars: 400, seconds: 30 }, { n: 2, title: "Two", chars: 500, seconds: 30 }],
    }),
    voices: async () => [BELLA],
    engines: async () => [COSY, ONLINE],
    jobs: async () => [],
    people: async () => [person({ id: "o", name: "Olly", role: "owner" }), person({})],
    template: async () => TEMPLATE,
    preflight: async () => ({ problems: [], estimate: { seconds: 60, usd: 0.5 } }),
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    events: () => () => {},
    voiceSample: (id: string) => "/api/v2/voices/" + id + "/sample",
    ...({} as object),
  } as unknown as Api;
}

const SELECTOR = "input:not([type=hidden]), textarea, select, [role=checkbox], [role=radio], [role=combobox], [role=textbox], [role=switch], [role=spinbutton]";

/** Every control inside root (open dialogs included) whose accessible name is empty, as markup for the failure message. */
function unnamed(root: ParentNode = document.body): string[] {
  const named = new Set<Element>();
  for (const role of ["checkbox", "radio", "combobox", "textbox", "switch", "spinbutton"]) {
    for (const el of screen.queryAllByRole(role, { hidden: true, name: /\S/ })) named.add(el);
  }
  return Array.from(root.querySelectorAll(SELECTOR))
    .filter((el) => el.getAttribute("aria-hidden") !== "true" && !named.has(el))
    .map((el) => el.outerHTML.slice(0, 160));
}

/** A checkbox is named by a Field's label (aria-labelledby), not by a label that merely wraps it. */
function checkboxesWithoutField(root: ParentNode = document.body): string[] {
  return Array.from(root.querySelectorAll("[role=checkbox]"))
    .filter((el) => !el.getAttribute("aria-labelledby") && !el.getAttribute("aria-label"))
    .map((el) => el.outerHTML.slice(0, 160));
}

function everyInputIsNamed() {
  expect(unnamed()).toEqual([]);
  expect(checkboxesWithoutField()).toEqual([]);
}

function openedDialog(title: string) {
  return waitFor(() => {
    const found = screen.queryAllByRole("dialog", { hidden: true })
      .find((d) => document.getElementById(d.getAttribute("aria-labelledby") ?? "")?.textContent === title);
    if (!found) throw new Error("no dialog titled " + title);
    return found;
  });
}

/** The dialog is marked modal and Escape closes it. Focus cycling is not checked here: jsdom does not move focus into a dialog; the browser pass does. */
async function markedModalAndEscapeCloses(dialog: HTMLElement) {
  expect(dialog.getAttribute("aria-modal")).toBe("true");
  fireEvent.keyDown(dialog, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
}

async function studio(me: Me) {
  render(<ApiProvider api={fake(me)}><App /></ApiProvider>);
  fireEvent.click(await screen.findByRole("button", { name: new RegExp(BOOK.title) }));
  await screen.findByRole("checkbox", { name: copy.book.allChapters });
}

const RAW_COLOUR = /#[0-9a-f]{3,6}|rgb\(/i;

/** Every element whose inline style carries a hard-coded colour; colour comes from tokens. */
function rawColours(): string[] {
  return Array.from(document.body.querySelectorAll("[style]"))
    .filter((el) => RAW_COLOUR.test(el.getAttribute("style") ?? ""))
    .map((el) => el.outerHTML.slice(0, 160));
}

describe("colour comes from tokens", () => {
  it("the guest's studio with a book open has no inline colour", async () => {
    await studio(GUEST);
    expect(rawColours()).toEqual([]);
  });

  it("the owner's People page has no inline colour", async () => {
    window.location.hash = "#/people";
    render(<ApiProvider api={fake(OWNER)}><App /></ApiProvider>);
    await screen.findByRole("button", { name: copy.people.invite });
    expect(rawColours()).toEqual([]);
    window.location.hash = "";
  });
});

describe("accessibility", () => {
  it("every input in the studio has an accessible name, for a guest and for the owner", async () => {
    await studio(GUEST);
    fireEvent.click(screen.getByRole("button", { name: /^More options/ }));
    everyInputIsNamed();
  });

  it("the owner's studio with a paid reader names the cost tick and the cap", async () => {
    await studio(OWNER);
    fireEvent.click(screen.getByRole("button", { name: /^More options/ }));
    everyInputIsNamed();
  });

  it("MakeVoice names every input on each tab, and its dialog is modal and closes on Escape", async () => {
    await studio(OWNER);
    fireEvent.click(screen.getByRole("button", { name: copy.voice.make }));
    const dialog = await openedDialog(copy.voice.makeHeading);
    for (const tab of [copy.voice.upload, copy.voice.describe, copy.voice.record]) {
      fireEvent.click(within(dialog).getByRole("tab", { name: tab, hidden: true }));
      everyInputIsNamed();
    }
    await markedModalAndEscapeCloses(dialog);
  });

  it("Invite names its input, is modal and closes on Escape", async () => {
    window.location.hash = "#/people";
    render(<ApiProvider api={fake(OWNER)}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: copy.people.invite }));
    const dialog = await openedDialog(copy.people.inviteHeading);
    everyInputIsNamed();
    await markedModalAndEscapeCloses(dialog);
    window.location.hash = "";
  });

  it("PersonEditor names every input, keeps its engines in a named group, is modal and closes on Escape", async () => {
    window.location.hash = "#/people";
    render(<ApiProvider api={fake(OWNER)}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: copy.people.editFor("Gina") }));
    const dialog = await openedDialog(copy.people.editHeading("Gina"));
    await waitFor(() => expect(within(dialog).getByRole("checkbox", { name: "CosyVoice 3", hidden: true })).toBeTruthy());
    expect(within(dialog).getByRole("group", { name: copy.people.editorEngines, hidden: true })).toBeTruthy();
    everyInputIsNamed();
    await markedModalAndEscapeCloses(dialog);
    window.location.hash = "";
  });
});
