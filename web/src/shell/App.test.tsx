import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiProvider, Unauthorized, useApi, type Api } from "../api/client";
import type { Book, BookChapters, EngineCaps, Entry, Me, PlanBody, ReaderPick, Template, Voice } from "../api/types";
import { copy } from "../copy";
import { usePoll } from "./usePoll";
import { page } from "./useMe";
import { NO_CAST } from "../studio/makeStep.testkit";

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
    people: async () => [], ownVoices: async () => [], template: async () => TEMPLATE, queue: async () => [],
    ...extra,
  } as unknown as Api;
}

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled"], speed: true, device: true,
  quality_check: true, ready: true, why: null,
};
const READER: Me = { ...GUEST, engines: [COSY], default_voice: "bella" };
const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 900, name: "moby.epub", used: 0, warnings: [], depth: 2, voices: "one",
  person: { id: "g1", name: "Gina" },
};
const voice = (id: string, name: string): Voice => ({
  id, name, gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null,
});

/** A guest's studio with one book of two chapters and two voices; with no chapters chosen the check says so. */
function studio(extra: Partial<Api> = {}): Api {
  return fake(READER, {
    books: async () => [BOOK],
    book: async () => BOOK,
    chapters: async (id: string) => ({
      book_id: id, chapters: [{ n: 1, title: "One", chars: 500, seconds: 30 }, { n: 2, title: "Two", chars: 500, seconds: 30 }],
    }),
    voices: async () => [voice("bella", "Bella"), voice("adam", "Adam")],
    voiceSample: (id: string) => `/api/v2/voices/${id}/sample`,
    preflight: async (p: PlanBody) => ({
      problems: p.chapters.length ? [] : [{ code: "no_chapters", message: "Pick at least one chapter.", blocking: true, fix: "pick_all_chapters" }],
      estimate: { seconds: 60, usd: 0 },
    }),
    ...NO_CAST,
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }),
    tones: async () => ({ chapter: 0, chapters: 1, title: "", stale: false, items: [] }),
    wordsExport: () => "/api/v2/words/export?format=csv",
    events: () => () => {},
    putBookSettings: async () => ({}),
    ...extra,
  } as unknown as Partial<Api>);
}

const MAKE_FOLDED = "Make it: 2 chapters · about 1 min long · free · read by Bella. Next";

const job = (over: Partial<Entry>): Entry => ({
  id: "e1", pid: "g1", kind: "render", label: "Moby", book_id: "b1", created: 0, state: "done", job_id: null, error: null,
  person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, ...over,
});

async function openBook() {
  open(studio());
  fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
  await screen.findByRole("radio", { name: /Bella/ });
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

  it("owner menu has Studio, People, Queue, Classic studio", async () => {
    open(fake(OWNER));
    fireEvent.click(await screen.findByRole("button", { name: /Olly/ }));
    expect(await screen.findByRole("menuitemradio", { name: copy.menu.studio, hidden: true })).toBeTruthy();
    expect(screen.getByRole("menuitemradio", { name: copy.menu.people, hidden: true })).toBeTruthy();
    expect(screen.getByRole("menuitemradio", { name: copy.menu.queue, hidden: true })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: copy.menu.classic, hidden: true })).toBeTruthy();
  });

  it("owner menu items go to their pages", async () => {
    open(fake(OWNER));
    fireEvent.click(await screen.findByRole("button", { name: /Olly/ }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: copy.menu.queue, hidden: true }));
    await waitFor(() => expect(window.location.hash).toBe("#/queue"));
    expect(await screen.findByRole("heading", { name: copy.menu.queue, hidden: true })).toBeTruthy();
  });

  it("Studio in the owner's menu goes back to the studio", async () => {
    open(fake(OWNER), "#/queue");
    await screen.findByRole("heading", { name: copy.menu.queue, hidden: true });
    fireEvent.click(await screen.findByRole("button", { name: /Olly/ }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: copy.menu.studio, hidden: true }));
    await waitFor(() => expect(window.location.hash).toBe(""));
    expect(await screen.findByRole("heading", { name: copy.book.heading })).toBeTruthy();
  });

  it("guest at #/people sees the owner-only message", async () => {
    open(fake(GUEST), "#/people");
    expect(await screen.findByText(copy.ownerOnly)).toBeTruthy();
  });

  it("owner at #/people sees the people page", async () => {
    open(fake(OWNER), "#/people");
    expect(await screen.findByRole("heading", { name: /^People/, hidden: true })).toBeTruthy();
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

describe("the steps unfold in turn", () => {
  it("once a book opens, Book folds to its summary, Voice opens, and Make it waits folded with the plan", async () => {
    await openBook();
    expect(screen.getByRole("heading", { name: copy.voice.heading })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Your book: Moby · 2 chapters · English. Change" })).toBeTruthy();
    expect(await screen.findByRole("button", { name: MAKE_FOLDED })).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.book.menu }).closest("[inert]")).not.toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: copy.voice.heading })));
  });

  it("a remembered book opens folded with Voice open, and leaves the focus alone", async () => {
    localStorage.setItem(`folivox.book.${READER.id}`, "b1");
    open(studio());
    expect(await screen.findByRole("button", { name: "Your book: Moby · 2 chapters · English. Change" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: copy.voice.heading })).toBeTruthy();
    expect(document.activeElement).toBe(document.body);
  });

  it("Use German, from Before you start, saves the book's language and checks again", async () => {
    let lang = "en";
    const german = { code: "set_language", message: "This looks like German, not English.", blocking: false, fix: "set_language", lang: "de" };
    const preflight = vi.fn(async (p: PlanBody) => ({ problems: lang === "en" && p.chapters.length ? [german] : [], estimate: { seconds: 60, usd: 0 } }));
    const putBookSettings = vi.fn(async (_id: string, changes: { lang?: string }) => {
      lang = changes.lang ?? lang;
      return { book_id: "b1", title: "Moby", author: "Melville", lang, lang_name: "Deutsch", chars: 900, estimated_seconds: 60,
        chapters: [{ n: 1, title: "One", chars: 500, seconds: 30 }, { n: 2, title: "Two", chars: 500, seconds: 30 }],
        warnings: [], depth: 2, cover: "", has_cover: false, detected: null, marked_stale: {} };
    });
    open(studio({ preflight, putBookSettings } as Partial<Api>));
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    fireEvent.click(await screen.findByRole("button", { name: MAKE_FOLDED }));
    fireEvent.click(await screen.findByRole("button", { name: "Use German" }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { lang: "de", chosen: [1, 2] }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Use German" })).toBeNull());
    expect(screen.queryByText("This looks like German, not English.")).toBeNull();
  });

  it("Choose the language, from Before you start, opens Book at the book's language (review N2)", async () => {
    const doubt = { code: "language_doubt", message: "This doesn't look like English.", blocking: false, fix: "pick_language" };
    const preflight = vi.fn(async (p: PlanBody) => ({ problems: p.chapters.length ? [doubt] : [], estimate: { seconds: 60, usd: 0 } }));
    open(studio({ preflight } as Partial<Api>));
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    fireEvent.click(await screen.findByRole("button", { name: MAKE_FOLDED }));
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.pick_language }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("combobox", { name: copy.voice.language })));
    expect(screen.getByRole("button", { name: copy.book.chaptersWrong }).getAttribute("aria-expanded")).toBe("true");
  });

  it("a removed book isn't opened again on the next visit, and Undo remembers it again", async () => {
    localStorage.setItem(`folivox.book.${READER.id}`, "b1");
    open(studio({ deleteBook: async () => {} } as Partial<Api>));
    fireEvent.click(await screen.findByRole("button", { name: "Your book: Moby · 2 chapters · English. Change" }));
    await waitFor(() => expect(screen.getByRole("button", { name: copy.book.menu }).closest("[inert]")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.book.menu }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.book.removeItem, hidden: true }));
    await waitFor(() => expect(localStorage.getItem(`folivox.book.${READER.id}`)).toBeNull());
    fireEvent.click(await screen.findByRole("button", { name: copy.book.undoFor("Moby") }));
    await waitFor(() => expect(localStorage.getItem(`folivox.book.${READER.id}`)).toBe("b1"));
  });

  it("a voice picked by hand keeps Voice open with the voices in view; Make it's header says Next and opens it", async () => {
    await openBook();
    await screen.findByRole("button", { name: MAKE_FOLDED }); // the page picked Bella
    expect(screen.getByRole("radio", { name: /Adam/ }).getAttribute("aria-checked")).toBe("false");
    fireEvent.click(screen.getByRole("radio", { name: /Adam/ })); // an unselected voice, pressed directly
    expect(screen.getByRole("heading", { name: copy.voice.heading })).toBeTruthy();
    expect(screen.getByRole("radio", { name: /Adam/ }).getAttribute("aria-checked")).toBe("true");
    expect(screen.queryByRole("heading", { name: copy.make.heading })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Make it: .*\. Next$/ }));
    const heading = await screen.findByRole("heading", { name: copy.make.heading });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(screen.getByRole("button", { name: /^Voice: / })).toBeTruthy();
  });

  it("pressing the chosen voice again does nothing but keep it chosen", async () => {
    await openBook();
    await screen.findByRole("button", { name: MAKE_FOLDED }); // the page picked Bella
    fireEvent.click(screen.getByRole("radio", { name: /Bella/ }));
    fireEvent.keyDown(screen.getByRole("radio", { name: /Bella/ }), { key: " " });
    expect(screen.getByRole("heading", { name: copy.voice.heading })).toBeTruthy();
    expect(screen.getByRole("radio", { name: /Bella/ }).getAttribute("aria-checked")).toBe("true");
    expect(screen.queryByRole("heading", { name: copy.make.heading })).toBeNull();
  });

  it("a summary reopens its step and folds the open one; with no chapters chosen, Pick all chapters reopens Book on All chapters, ticked", async () => {
    await openBook();
    fireEvent.click(screen.getByRole("button", { name: /^Your book: / }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: copy.book.heading })));
    expect(screen.getByRole("button", { name: /^Voice: / })).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: copy.book.allChapters })); // none chosen now
    fireEvent.click(await screen.findByRole("button", { name: "Make it: No chapters chosen. Next" }));
    fireEvent.click(await screen.findByRole("button", { name: copy.make.fixes.pick_all_chapters }));
    const all = await screen.findByRole("checkbox", { name: copy.book.allChapters });
    await waitFor(() => expect(document.activeElement).toBe(all));
    expect(all.getAttribute("aria-checked")).toBe("true");
    expect(all.closest("[inert]")).toBeNull();
  });

  it("a preview playing in Make it stops when Voice's summary is pressed", async () => {
    let asked = false;
    const preview = job({ id: "p1", kind: "preview" });
    open(studio({
      submitJob: async () => { asked = true; return preview; },
      jobs: async () => (asked ? [preview] : []),
      jobChapter: (id: string, n: number) => `/api/v2/jobs/${id}/chapters/${n}`,
    } as unknown as Partial<Api>));
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    fireEvent.click(await screen.findByRole("radio", { name: /Bella/ }));
    fireEvent.click(await screen.findByRole("button", { name: /^Make it: .*\. Next$/ }));
    await screen.findByRole("heading", { name: copy.make.heading });
    const previewButton = screen.getByRole("button", { name: copy.make.preview }) as HTMLButtonElement;
    await waitFor(() => expect(previewButton.disabled).toBe(false));
    fireEvent.click(previewButton);
    fireEvent.click(await screen.findByRole("button", { name: copy.make.playPreview("Bella") }));
    // a press right after ▶ appeared is heard once that commit's effects run (see MakeStep's audioStarted)
    await waitFor(() => expect(document.querySelector("audio")).not.toBeNull());
    fireEvent.click(screen.getByRole("button", { name: /^Voice: / }));
    await screen.findByRole("heading", { name: copy.voice.heading });
    await waitFor(() => expect(document.querySelector("audio")).toBeNull());
    expect(screen.getByRole("button", { name: copy.make.playPreview("Bella"), hidden: true })).toBeTruthy(); // the player is still there, folded
  });

  it("your audiobooks stay in view below the steps while Make it is folded", async () => {
    localStorage.setItem(`folivox.book.${READER.id}`, "b1");
    open(studio({ jobs: async () => [job({})], jobDownload: (id: string) => `/api/v2/jobs/${id}/download` } as unknown as Partial<Api>));
    await screen.findByRole("button", { name: "Your book: Moby · 2 chapters · English. Change" });
    expect(await screen.findByRole("button", { name: /^Make it: / })).toBeTruthy(); // folded
    const download = await screen.findByRole("link", { name: copy.make.download("Moby", false) });
    expect(download.closest("[inert]")).toBeNull();
    expect(screen.getByRole("heading", { name: copy.make.audiobooks })).toBeTruthy();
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


describe("App: the guest's reader (reader choice, 2026-12-03)", () => {
  const VOX: EngineCaps = { ...COSY, name: "voxcpm2", label: "VoxCPM2" };
  const TWO: Me = { ...READER, engines: [COSY, VOX] };
  const pickFor = (voiceId: string): ReaderPick => ({
    pick: { engine: voiceId === "adam" ? "cosyvoice3" : "voxcpm2", why: "order" },
    readers: voiceId === "adam" ? [{ engine: "cosyvoice3", terms: "none" }, { engine: "voxcpm2", terms: "none" }]
      : [{ engine: "voxcpm2", terms: "none" }, { engine: "cosyvoice3", terms: "none" }],
    line: "The rain came down all through the night and into the grey morning, and nobody wanted to go out.",
  });
  const guestStudio = (extra: Partial<Api> = {}, me: Me = TWO) => ({ ...studio({ readers: vi.fn(async (_b: string, v: string) => pickFor(v)), ...extra }), me: async () => me }) as unknown as Api;

  async function openMoby(api: Api) {
    open(api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await screen.findByRole("radio", { name: /Bella/ });
  }

  it("a guest's reader is the studio's pick once a book and a voice are known", async () => {
    const api = guestStudio();
    await openMoby(api);
    expect(await screen.findByText(copy.readers.reader("Closest to the chosen voice"))).toBeTruthy();
    expect(screen.getByText("Picked for you: closest to the voice you chose.")).toBeTruthy();
    expect(api.readers).toHaveBeenCalledWith("b1", "bella");
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull();
  });

  it("a new voice picks again while the reader is the studio's", async () => {
    await openMoby(guestStudio());
    await screen.findByText(copy.readers.reader("Closest to the chosen voice"));
    fireEvent.click(await screen.findByRole("radio", { name: /Adam/ }));
    expect(await screen.findByText(copy.readers.reader("Clear and steady"))).toBeTruthy();
    expect(screen.getByText("Picked for you: a steady reader for this book's language.")).toBeTruthy();
  });

  it("a reader the guest chose is kept for the book", async () => {
    const api = guestStudio({ clip: vi.fn(async (b: { engine: string }) => ({ clip_id: b.engine, state: "done" as const, url: "/a", cached: true })) });
    const first = (await (async () => { const v = open(api); fireEvent.click(await screen.findByRole("button", { name: "Moby" })); return v; })());
    fireEvent.click(await screen.findByRole("button", { name: copy.readers.tryAnother }));
    await screen.findByText(copy.readers.allReady);
    const cosy = screen.getByRole("heading", { name: "Clear and steady" }).closest("li")!;
    fireEvent.click(within(cosy).getByRole("button", { name: copy.readers.use }));
    expect(await screen.findByText(copy.readers.reader("Clear and steady"))).toBeTruthy();
    expect(screen.queryByText(/Picked for you/)).toBeNull();
    first.unmount();
    // the page again: the book opens with the reader the guest chose
    open(api);
    expect(await screen.findByText(copy.readers.reader("Clear and steady"))).toBeTruthy();
    expect(screen.queryByText(/Picked for you/)).toBeNull();
  });

  it("the owner's Voice step is unchanged", async () => {
    const owner: Me = { ...TWO, id: "o1", role: "owner" };
    const api = guestStudio({}, owner);
    await openMoby(api);
    expect(await screen.findByRole("combobox", { name: copy.voice.readerField })).toBeTruthy();
    expect(api.readers).not.toHaveBeenCalled();
    expect(screen.queryByText(/Picked for you/)).toBeNull();
  });
});


describe("App: the reader, voice and speed saved with the book (settings rule, approved 2026-12-04)", () => {
  const VOX: EngineCaps = { ...COSY, name: "voxcpm2", label: "VoxCPM2" };
  const TWO: Me = { ...READER, engines: [COSY, VOX] };
  // the studio picks VoxCPM2 ("Closest to the chosen voice") for Bella and CosyVoice 3 ("Clear and steady") for Adam
  const pickFor = (voiceId: string): ReaderPick => ({
    pick: { engine: voiceId === "adam" ? "cosyvoice3" : "voxcpm2", why: "order" },
    readers: [{ engine: "voxcpm2", terms: "none" }, { engine: "cosyvoice3", terms: "none" }],
    line: "The rain came down all through the night and into the grey morning, and nobody wanted to go out.",
  });
  const saved = (over: Partial<Book>) => ({ ...BOOK, ...over });
  function withBook(book: Book, me: Me = TWO, extra: Partial<Api> = {}) {
    const putBookSettings = vi.fn(async (_id: string, _changes: object) => ({}) as BookChapters);
    const api = { ...studio({ books: async () => [book], book: async () => book, readers: vi.fn(async (_b: string, v: string) => pickFor(v)),
      putBookSettings, ...extra }), me: async () => me } as unknown as Api;
    return { api, putBookSettings };
  }
  async function openMoby(api: Api) {
    open(api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await screen.findByRole("radio", { name: /Bella/ });
  }
  const savedWith = (put: ReturnType<typeof vi.fn>, key: string) => put.mock.calls.filter((c) => key in (c[1] as object));
  const checked = (name: RegExp) => screen.getByRole("radio", { name }).getAttribute("aria-checked") === "true";

  it("a guest's book opens on its saved reader and voice, over the studio's pick", async () => {
    const { api, putBookSettings } = withBook(saved({ engine: "voxcpm2", voice: "adam" }));
    await openMoby(api);
    await waitFor(() => expect(checked(/Adam/)).toBe(true));
    // the studio would pick CosyVoice 3 for Adam: the book's own reader wins, and it isn't "picked for you"
    await waitFor(() => expect(api.readers).toHaveBeenCalledWith("b1", "adam"));
    expect(await screen.findByText(copy.readers.reader("Closest to the chosen voice"))).toBeTruthy();
    expect(screen.queryByText(/Picked for you/)).toBeNull();
    expect(putBookSettings).not.toHaveBeenCalled(); // opening saves nothing
  });

  it("a guest's saved voice that only the saved reader can use is kept on every visit (review H1)", async () => {
    // Adam reads on VoxCPM2 only; the guest starts on CosyVoice 3
    const voices = async (engine: string) => engine === "voxcpm2" ? [voice("bella", "Bella"), voice("adam", "Adam")]
      : [voice("bella", "Bella"), { ...voice("adam", "Adam"), usable: false, reason: "Needs VoxCPM2." }];
    const { api, putBookSettings } = withBook(saved({ engine: "voxcpm2", voice: "adam" }), TWO, { voices } as Partial<Api>);
    await openMoby(api);
    expect(await screen.findByText(copy.readers.reader("Closest to the chosen voice"))).toBeTruthy();
    await waitFor(() => expect(checked(/Adam/)).toBe(true));
    await new Promise((done) => setTimeout(done, 50));
    expect(checked(/Adam/)).toBe(true);
    expect((api.readers as ReturnType<typeof vi.fn>).mock.calls.map((c) => c[1])).toEqual(["adam"]);
    expect(putBookSettings).not.toHaveBeenCalled();
  });

  it("a saved voice the offered readers can't use is replaced for this visit and kept saved (re-review N1)", async () => {
    // Adam reads on VoxCPM2 only, and the studio doesn't offer VoxCPM2 for this book now (its allowance, say)
    const voices = async (engine: string) => engine === "voxcpm2" ? [voice("bella", "Bella"), voice("adam", "Adam")]
      : [voice("bella", "Bella"), { ...voice("adam", "Adam"), usable: false, reason: "Needs VoxCPM2." }];
    const cosyOnly = vi.fn(async (_b: string, _v: string): Promise<ReaderPick> => ({
      pick: { engine: "cosyvoice3", why: "order" }, readers: [{ engine: "cosyvoice3", terms: "none" }], line: "" }));
    const book = saved({ engine: "voxcpm2", voice: "adam" });
    const first = withBook(book, TWO, { voices, readers: cosyOnly } as Partial<Api>);
    const view = open(first.api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await waitFor(() => expect(checked(/Bella/)).toBe(true));
    expect(screen.getByText(copy.voice.changedFor("Bella"))).toBeTruthy();
    await new Promise((done) => setTimeout(done, 50));
    expect(first.putBookSettings).not.toHaveBeenCalled(); // the book keeps Adam and VoxCPM2
    view.unmount();
    // VoxCPM2 is offered again: the saved voice comes back with it
    const again = withBook(book, TWO, { voices } as Partial<Api>);
    open(again.api);
    await waitFor(() => expect(checked(/Adam/)).toBe(true));
    expect(await screen.findByText(copy.readers.reader("Closest to the chosen voice"))).toBeTruthy();
  });

  it("a guest with only online readers: a saved voice their reader lacks is replaced for this visit (re-review N4)", async () => {
    const OPENAI: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false,
      device: false, quality_check: false };
    const ELEVEN: EngineCaps = { ...OPENAI, name: "elevenlabs", label: "ElevenLabs online" };
    const online: Me = { ...READER, engines: [OPENAI, ELEVEN], default_engine: "openai", default_voice: "" };
    const voices = async (engine: string) => engine === "elevenlabs" ? [voice("rachel", "Rachel")] : [voice("alloy", "Alloy")];
    const { api, putBookSettings } = withBook(saved({ engine: "elevenlabs", voice: "rachel" }), online, { voices } as Partial<Api>);
    open(api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await waitFor(() => expect(checked(/Alloy/)).toBe(true));
    await new Promise((done) => setTimeout(done, 50));
    expect(putBookSettings).not.toHaveBeenCalled(); // the book keeps Rachel and ElevenLabs
  });

  it("the reader pick is asked again on focus only when the guest's readers or allowance changed (re-review N5)", async () => {
    let now: Me = TWO;
    const me = vi.fn(async () => ({ ...now, engines: now.engines.map((e) => ({ ...e })) })); // a fresh /me each time
    const { api } = withBook(BOOK, TWO);
    const withMe = { ...api, me } as unknown as Api;
    await openMoby(withMe);
    await screen.findByText(copy.readers.reader("Closest to the chosen voice"));
    const asked = () => (api.readers as ReturnType<typeof vi.fn>).mock.calls.length;
    const before = asked();
    fireEvent.focus(window);
    await waitFor(() => expect(me).toHaveBeenCalledTimes(2));
    await new Promise((done) => setTimeout(done, 50));
    expect(asked()).toBe(before); // the same readers and allowance: nothing to ask again
    now = { ...TWO, allowance: { ...TWO.allowance, left: 0 } };
    fireEvent.focus(window);
    await waitFor(() => expect(asked()).toBe(before + 1)); // the allowance changed: the pick is asked again
  });

  it("a speed changed here is the book's when it is opened again from a list read before (review L4)", async () => {
    const emma: Book = { ...BOOK, book_id: "b2", title: "Emma", author: "Austen" };
    const moby = saved({ speed: 1.1 });
    const { api, putBookSettings } = withBook(moby, TWO, { books: async () => [moby, emma] } as Partial<Api>);
    await openMoby(api);
    fireEvent.click(await screen.findByRole("button", { name: /^Make it: .*\. Next$/ }));
    fireEvent.click(await screen.findByRole("button", { name: /^More options/ }));
    fireEvent.click(await screen.findByRole("combobox", { name: copy.make.speed }));
    fireEvent.click(await screen.findByRole("option", { name: copy.make.speeds["0.8"]!, hidden: true }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { speed: 0.8 }));
    for (const title of ["Emma", "Moby"]) {
      fireEvent.click(screen.getByRole("button", { name: copy.book.menu }));
      fireEvent.click(await screen.findByRole("menuitem", { name: copy.book.changeItem, hidden: true }));
      fireEvent.click(await screen.findByRole("button", { name: title, hidden: true }));
      await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    }
    fireEvent.click(await screen.findByRole("button", { name: /^Make it: .*\. Next$/ }));
    const speed = await screen.findByRole("combobox", { name: copy.make.speed, hidden: true });
    await waitFor(() => expect(speed.textContent).toContain(copy.make.speeds["0.8"]));
  });

  it("a book with nothing saved opens as today: the studio's pick and the default voice, and saves nothing", async () => {
    const { api, putBookSettings } = withBook(BOOK);
    await openMoby(api);
    await waitFor(() => expect(checked(/Bella/)).toBe(true));
    expect(await screen.findByText("Picked for you: closest to the voice you chose.")).toBeTruthy();
    await new Promise((done) => setTimeout(done, 50));
    expect(putBookSettings).not.toHaveBeenCalled();
  });

  it("a voice the guest picks is saved with the book; the studio's new reader for it is not", async () => {
    const { api, putBookSettings } = withBook(BOOK);
    await openMoby(api);
    await screen.findByText(copy.readers.reader("Closest to the chosen voice")); // the studio's pick is in
    fireEvent.click(await screen.findByRole("radio", { name: /Adam/ }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { voice: "adam" }));
    expect(await screen.findByText(copy.readers.reader("Clear and steady"))).toBeTruthy(); // the studio picked again
    expect(savedWith(putBookSettings, "engine")).toHaveLength(0);
  });

  it("a reader the guest chooses is saved with the book", async () => {
    const { api, putBookSettings } = withBook(BOOK, TWO, {
      clip: vi.fn(async (b: { engine: string }) => ({ clip_id: b.engine, state: "done" as const, url: "/a", cached: true })),
    } as Partial<Api>);
    await openMoby(api);
    fireEvent.click(await screen.findByRole("button", { name: copy.readers.tryAnother }));
    await screen.findByText(copy.readers.allReady);
    const cosy = screen.getByRole("heading", { name: "Clear and steady" }).closest("li")!;
    fireEvent.click(within(cosy).getByRole("button", { name: copy.readers.use }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { engine: "cosyvoice3" }));
  });

  it("a saved reader the guest no longer has falls back to the studio's pick", async () => {
    const { api } = withBook(saved({ engine: "fish-s2" }));
    await openMoby(api);
    expect(await screen.findByText("Picked for you: closest to the voice you chose.")).toBeTruthy();
  });

  it("the owner's book opens on its saved reader, and the owner's pick is saved with it", async () => {
    const owner: Me = { ...TWO, id: "o1", role: "owner" };
    const { api, putBookSettings } = withBook(saved({ engine: "voxcpm2", person: { id: "o1", name: "Olly" } }), owner);
    await openMoby(api);
    const reader = await screen.findByRole("combobox", { name: copy.voice.readerField });
    await waitFor(() => expect(reader.textContent).toContain("VoxCPM2"));
    fireEvent.click(reader);
    fireEvent.click(await screen.findByRole("option", { name: /^CosyVoice 3/, hidden: true }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { engine: "cosyvoice3" }));
    fireEvent.click(await screen.findByRole("radio", { name: /Adam/ }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { voice: "adam" }));
  });

  it("on a guest's book the owner reads its saved values and saves nothing to it", async () => {
    const owner: Me = { ...TWO, id: "o1", role: "owner" };
    const { api, putBookSettings } = withBook(saved({ engine: "voxcpm2", voice: "adam" }), owner);
    await openMoby(api);
    const reader = await screen.findByRole("combobox", { name: copy.voice.readerField });
    await waitFor(() => expect(reader.textContent).toContain("VoxCPM2"));
    await waitFor(() => expect(checked(/Adam/)).toBe(true));
    fireEvent.click(screen.getByRole("radio", { name: /Bella/ }));
    fireEvent.click(reader);
    fireEvent.click(await screen.findByRole("option", { name: /^CosyVoice 3/, hidden: true }));
    await new Promise((done) => setTimeout(done, 50));
    expect(putBookSettings).not.toHaveBeenCalled();
  });
});

describe("App: a guest never reads a model name outside Details (review 2026-12-03)", () => {
  const VOX: EngineCaps = { ...COSY, name: "voxcpm2", label: "VoxCPM2" };
  const S2: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", voice_kinds: ["bundled", "recorded"] };
  const THREE: Me = { ...READER, engines: [COSY, VOX, S2], default_engine: "cosyvoice3" };
  const NAMES = /VoxCPM|CosyVoice|S2 Pro|Fish S2|Drama 3/;
  const LINE = "The rain came down all through the night and into the grey morning, and nobody wanted to go out.";
  /** The page's text without what Details holds (and without the hidden live regions' empty lines). */
  const shown = (root: HTMLElement) => {
    const copyOf = root.cloneNode(true) as HTMLElement;
    copyOf.querySelectorAll("details").forEach((d) => d.remove());
    return copyOf.textContent ?? "";
  };
  const guestWith = (readers: Api["readers"]) => ({ ...studio({ readers }), me: async () => THREE }) as unknown as Api;

  async function openMoby(api: Api) {
    const view = open(api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    await screen.findByRole("radio", { name: /Bella/ });
    return view;
  }

  it("while the pick loads", async () => {
    let answer: (p: ReaderPick) => void = () => {};
    const view = await openMoby(guestWith(() => new Promise((r) => { answer = r; })));
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull();
    expect(shown(view.container)).not.toMatch(NAMES);
    // nothing is made before the reader it would be made with is known
    const make = () => screen.getByRole("button", { name: copy.make.render, hidden: true }) as HTMLButtonElement;
    await new Promise((r) => setTimeout(r, 400));
    expect(make().disabled).toBe(true);
    answer({ pick: { engine: "voxcpm2", why: "order" }, readers: [{ engine: "voxcpm2", terms: "none" }], line: LINE });
    await waitFor(() => expect(make().disabled).toBe(false));
  });

  it("with an online reader too: the same comparison, no provider's name, the free reader picked", async () => {
    const OPENAI: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [] };
    const pick: ReaderPick = { pick: { engine: "voxcpm2", why: "order" }, line: LINE,
      readers: [{ engine: "voxcpm2", terms: "none", paid: false }, { engine: "openai", terms: "none", paid: true }] };
    const api = { ...studio({ readers: async () => pick }), me: async () => ({ ...THREE, engines: [COSY, VOX, OPENAI],
      allowance: { usd: 5, period: "month", left: 5 } }) } as unknown as Api;
    const view = await openMoby(api);
    expect(await screen.findByText(copy.readers.reader("Closest to the chosen voice"))).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.readers.tryAnother })).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull();
    expect(shown(view.container)).not.toMatch(/OpenAI|VoxCPM|CosyVoice/);
  });

  it("with no reader to compare, or one", async () => {
    for (const readers of [[], [{ engine: "voxcpm2", terms: "none" as const }]]) {
      const pick: ReaderPick = { pick: readers.length ? { engine: "voxcpm2", why: "order" } : null, readers, line: LINE };
      const view = await openMoby(guestWith(async () => pick));
      await waitFor(() => expect(screen.queryByText(copy.readers.reader(readers.length ? "Closest to the chosen voice" : "Clear and steady"))).toBeTruthy());
      expect(screen.queryByRole("combobox", { name: copy.voice.readerField })).toBeNull();
      expect(screen.queryByRole("button", { name: copy.readers.tryAnother })).toBeNull();
      expect(shown(view.container)).not.toMatch(NAMES);
      view.unmount();
      localStorage.clear(); // the next one opens Moby from the list again
    }
  });

  it("a guest who starts on an online reader is still offered the free readers, and the studio picks one", async () => {
    const OPENAI: EngineCaps = { ...COSY, name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [] };
    const asked: string[] = [];
    const pick: ReaderPick = { pick: { engine: "cosyvoice3", why: "order" }, line: LINE,
      readers: [{ engine: "cosyvoice3", terms: "none", paid: false }, { engine: "openai", terms: "none", paid: true }] };
    const api = { ...studio({
      readers: async (_b: string, v: string) => { asked.push(v); return pick; },
      voices: async (engine?: string) => (engine === "openai" ? [{ ...voice("alloy", "Alloy"), kind: "preset" }]
        : [{ ...voice("bella", "Bella"), usable: false }, voice("adam", "Adam")]),
    }), me: async () => ({ ...READER, engines: [OPENAI, COSY], default_engine: "openai", default_voice: "alloy",
      allowance: { usd: 5, period: "month", left: 5 } }) } as unknown as Api;
    open(api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    // no studio voice chosen yet: the readers are compared in the first studio voice that can be used
    await waitFor(() => expect(asked).toContain("adam"));
    expect(await screen.findByText(copy.readers.reader("Clear and steady"))).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.readers.tryAnother })).toBeTruthy();
  });

  it("in the folded Voice step's summary", async () => {
    const pick: ReaderPick = { pick: { engine: "voxcpm2", why: "order" }, readers: [{ engine: "voxcpm2", terms: "none" }, { engine: "cosyvoice3", terms: "none" }], line: LINE };
    const view = await openMoby(guestWith(async () => pick));
    await screen.findByText(copy.readers.reader("Closest to the chosen voice"));
    fireEvent.click(await screen.findByRole("button", { name: /^Make it:/ }));
    const summary = await screen.findByRole("button", { name: /^Voice:/ });
    expect(summary.textContent).toContain("Closest to the chosen voice");
    expect(shown(view.container)).not.toMatch(NAMES);
  });
});


describe("App: a book's saved checks and reading aids, read again as it opens (re-review N2)", () => {
  it("a book opened from a list read before its aids and checks changed opens with the saved ones", async () => {
    const owner: Me = { ...OWNER, engines: [COSY] };
    const listed: Book = { ...BOOK, lang: "ru", person: { id: "o1", name: "Olly" } }; // read before the change
    const fresh: Book = { ...listed, stress: "all", takes: 5, qa_level: "high" };
    const api = { ...studio({ books: async () => [listed], book: async () => fresh }), me: async () => owner } as unknown as Api;
    open(api);
    fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
    expect(await screen.findByText(copy.controls.bookChecks(5, "high"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^More options/, hidden: true }));
    const aids = await screen.findByRole("combobox", { name: copy.make.stress, hidden: true });
    await waitFor(() => expect(aids.textContent).toContain(copy.make.stressModes.all));
  });
});
