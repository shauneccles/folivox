import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiProvider, Unauthorized, useApi, type Api } from "../api/client";
import type { Book, EngineCaps, Entry, Me, PlanBody, Voice } from "../api/types";
import { copy } from "../copy";
import { usePoll } from "./usePoll";

const ME: Me = {
  engines: [], default_engine: "cosyvoice3", default_voice: "anna",
  can_describe: false,
};

function fake(me: Me | Error, extra: Partial<Api> = {}): Api {
  return {
    me: async () => { if (me instanceof Error) throw me; return me; }, books: async () => [], voices: async () => [], jobs: async () => [],
    ...extra,
  } as unknown as Api;
}

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled"], speed: true, device: true,
  quality_check: true, ready: true, why: null,
};
const READER: Me = { ...ME, engines: [COSY], default_voice: "bella" };
const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 900, name: "moby.epub", used: 0, warnings: [],
  };
const voice = (id: string, name: string): Voice => ({
  id, name, gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, peaks: [], seconds: 3,
});

/** A studio with one book of two chapters and two voices; with no chapters chosen the check says so. */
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
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }),
    wordsExport: () => "/api/v2/words/export?format=csv",
    events: () => () => {},
    ...extra,
  } as unknown as Partial<Api>);
}

const MAKE_FOLDED = "Make it: 2 chapters · about 1 min long · free · read by Bella. Next";

const job = (over: Partial<Entry>): Entry => ({
  id: "e1", kind: "render", label: "Moby", book_id: "b1", created: 0, state: "done", job_id: null, error: null,
  job: null, position: null, status: null, kept: null, ...over,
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
  it("renders the studio with its heading and menu", async () => {
    open(fake(ME));
    expect(await screen.findByRole("heading", { name: copy.title })).toBeTruthy();
    expect(screen.getByRole("button", { name: copy.menu.label })).toBeTruthy();
    expect(screen.getByRole("heading", { name: copy.book.heading })).toBeTruthy();
  });

  it("on window focus /me is asked again", async () => {
    const me = vi.fn(async () => ME);
    open(fake(ME, { me }));
    await screen.findByRole("button", { name: copy.menu.label });
    fireEvent.focus(window);
    await waitFor(() => expect(me).toHaveBeenCalledTimes(2));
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
    localStorage.setItem("folivox.book", "b1");
    open(studio());
    expect(await screen.findByRole("button", { name: "Your book: Moby · 2 chapters · English. Change" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: copy.voice.heading })).toBeTruthy();
    expect(document.activeElement).toBe(document.body);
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
    expect(document.querySelector("audio")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Voice: / }));
    await screen.findByRole("heading", { name: copy.voice.heading });
    await waitFor(() => expect(document.querySelector("audio")).toBeNull());
    expect(screen.getByRole("button", { name: copy.make.playPreview("Bella"), hidden: true })).toBeTruthy(); // the player is still there, folded
  });

  it("your audiobooks stay in view below the steps while Make it is folded", async () => {
    localStorage.setItem("folivox.book", "b1");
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
    const api = fake(ME, {
      book: async () => { // the studio itself polls jobs(); this counts the test's own poller only
        calls += 1;
        if (calls >= 2) throw new Unauthorized();
        return BOOK;
      },
    });
    function Poller() {
      const a = useApi();
      usePoll(() => a.book("b1").catch(() => {}), 1000);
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
    render(<ApiProvider api={fake(ME)}><Poller /></ApiProvider>);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(calls).toBe(3);
  });

  it("does not refetch the session when it ends", async () => {
    let meCalls = 0;
    const api = fake(ME, {
      me: async () => { meCalls += 1; return ME; },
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