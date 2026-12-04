import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect } from "vitest";
import { App } from "../App";
import { ApiProvider, type Api } from "../api/client";
import type { Book, EngineCaps, Entry, Me, PlanBody, Problem, Voice } from "../api/types";
import { copy } from "../copy";
import { MakeStep } from "./MakeStep";

// What the Make it, Your audiobooks and Studio tests share (split out of MakeStep.test.tsx).

export const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded", "designed", "public"],
  speed: true, device: true, quality_check: true, ready: true, why: null,
};
export const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", voice_kinds: ["recorded", "designed"], speed: false, device: false };
export const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online", local: false, paid: true, voice_kinds: [], speed: false, device: false, quality_check: false, ready: true, why: null,
};

export const GUEST: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [COSY], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 5 },
};
export const OWNER: Me = { ...GUEST, id: "owner", name: "Olly", role: "owner", engines: [COSY, ONLINE], allowance: { usd: 0, period: "once", left: null } };

export const FREE = { seconds: 2040, usd: 0 };

export const entry = (over: Partial<Entry> = {}): Entry => ({
  id: "e1", pid: "g1", kind: "render", label: "Moby", book_id: "b1", created: 0, state: "waiting", job_id: null, error: null,
  person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, ...over,
});

export const problem = (code: string, message: string, fix: string | null, blocking = true): Problem => ({ code, message, blocking, fix });

export function fake(extra: Partial<Api> = {}): Api {
  return {
    preflight: async () => ({ problems: [], estimate: FREE }),
    submitJob: async (p: PlanBody) => entry({ id: p.kind === "preview" ? "p1" : "e1", kind: p.kind ?? "render" }),
    jobs: async () => [],
    events: () => () => {},
    cancelJob: async (id: string) => entry({ id, state: "cancelled", error: "Stopped." }),
    jobChapter: (id: string, n: number) => `/api/v2/jobs/${id}/chapters/${n}`,
    jobDownload: (id: string) => `/api/v2/jobs/${id}/download`,
    removeJob: async () => {},
    putBookSettings: async () => ({}),
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    words: async () => ({ words: [], more: 0, lang: "en", clip_usd: 0 }),
    tones: async () => ({ chapter: 0, chapters: 1, title: "", stale: false, items: [] }),
    wordsExport: () => "/api/v2/words/export?format=csv",
    ...extra,
  } as unknown as Api;
}

export type Props = Parameters<typeof MakeStep>[0];
/** The queue is asked this often in these tests (ms), so nothing waits on the page's own 2 s. */
export const POLL = 20;
export const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function make(api: Api, over: Partial<Props> = {}) {
  const props: Props = {
    me: GUEST, bookId: "b1", chapters: [1, 2], engine: "cosyvoice3", voice: "bella", voiceName: "Bella", onFix: () => {}, pollMs: POLL, ...over,
  };
  const view = render(<ApiProvider api={api}><MakeStep {...props} /></ApiProvider>);
  return { ...view, again: (more: Partial<Props>) => view.rerender(<ApiProvider api={api}><MakeStep {...props} {...more} /></ApiProvider>) };
}

export const moreButton = () => screen.getByRole("button", { name: /^More options/ });
export const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
export const enabled = () => waitFor(() => expect(button(copy.make.render).disabled).toBe(false));
/** The <audio> a press of ▶ starts. A press that lands right after the button appeared (a commit outside act whose
 * effects have not run yet, so the button is not yet listening to what plays) is heard once they run: wait for that. */
export const audioStarted = () => waitFor(() => {
  const audio = document.querySelector("audio");
  if (!audio) throw new Error("no <audio> yet");
  return audio;
});


export const S2: EngineCaps = { ...FISH, attribution: "Built with Fish Audio", guests: "guest-with-terms", terms: { id: "fish-research", accepted: false } };

// ---- the whole Studio: the three steps together ----------------------------------------------------------------
export const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [], depth: 2, voices: "one",
  person: { id: "g1", name: "Gina" },
};
export const voice = (id: string, name: string): Voice => ({
  id, name, gender: "f", lang: "en", kind: "bundled", mine: false, usable: true, reason: null, person: null,
});
export const VOICES = [voice("bella", "Bella"), voice("adam", "Adam"), voice("clara", "Clara"), voice("dora", "Dora"), voice("emil", "Emil")];

/** A book no run has read yet: Characters asks for its cast once the book is open. */
export const NO_CAST = {
  cast: async () => ({ everyone_else: { voice: "", voice_name: "", narrator: true, warning: null }, characters: [], unassigned: 0,
    voices_needed: 0, doubts: 0, stale: 0, run: { state: "idle" }, first_run: true }),
  castState: async () => ({ state: "idle" }),
} as const;

export function studio(me: Me, preflight: Api["preflight"] = async () => ({ problems: [], estimate: FREE })): Api {
  return fake({
    me: async () => me,
    books: async () => [BOOK],
    book: async () => BOOK,
    chapters: async (id: string) => ({
      book_id: id, chapters: [{ n: 1, title: "One", chars: 500, seconds: 1000 }, { n: 2, title: "Two", chars: 500, seconds: 1040 }],
    }),
    voices: async () => VOICES,
    voiceSample: (id: string) => `/api/v2/voices/${id}/sample`,
    getPronounce: async () => ({ text: "", count: 0, warnings: [] }),
    ...NO_CAST,
    preflight,
  } as unknown as Partial<Api>);
}

export async function openStudio(api: Api) {
  render(<ApiProvider api={api}><App /></ApiProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Moby" }));
  await screen.findByText(copy.book.selected(2, 2));
  await screen.findByRole("radio", { name: /Bella/ });
}

export const SHOT_06 = "The native runtime was requested but the native engine is not installed. Install it with folivox runtime install, or use --runtime pytorch.";
export const UNDO = 50;
