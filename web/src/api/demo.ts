import type {
  Book, BookChapters, ClipState, EngineCaps, Entry, JobEvent, Me, PlanBody, Problem, Voice, WordItem,
} from "./types";
import { ApiFailure, Blocked, type Api } from "./client";

// An Api that answers in the browser, for trying the page without the /api/v2 routes. Nothing leaves the page and
// nothing is read aloud: every sound is the same short tone.

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3 — free, on this computer", local: true, paid: false,
  voice_kinds: ["bundled", "recorded", "designed", "public"], speed: true, device: true, quality_check: true, ready: true, why: null,
};
const FISH: EngineCaps = {
  name: "fish-s2", label: "Fish S2 Pro — your own voices only", local: true, paid: false, voice_kinds: ["recorded", "designed"],
  speed: false, device: false, quality_check: true, ready: false, why: "This reader isn't set up yet.",
};
const ONLINE: EngineCaps = {
  name: "openai", label: "OpenAI online — paid", local: false, paid: true, voice_kinds: [], speed: true, device: false,
  quality_check: false, ready: true, why: null,
};
const ENGINES = [COSY, FISH, ONLINE];

/** A short, quiet tone as a WAV data URL, so the players have something to play. */
function tone(hz = 220, seconds = 1.2): string {
  const rate = 8000;
  const n = Math.round(rate * seconds);
  const bytes = new Uint8Array(44 + n * 2);
  const view = new DataView(bytes.buffer);
  const text = (at: number, s: string) => { for (let i = 0; i < s.length; i++) view.setUint8(at + i, s.charCodeAt(i)); };
  text(0, "RIFF"); view.setUint32(4, 36 + n * 2, true); text(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, "data"); view.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) {
    const fade = Math.min(1, i / 400, (n - i) / 400);
    view.setInt16(44 + i * 2, Math.round(Math.sin((2 * Math.PI * hz * i) / rate) * 2500 * fade), true);
  }
  let raw = "";
  for (const b of bytes) raw += String.fromCharCode(b);
  return `data:audio/wav;base64,${btoa(raw)}`;
}

const bundled = (id: string, name: string, lang: string, gender: string): Voice => ({
  id, name, gender, lang, kind: "bundled", mine: false, usable: true, reason: null, peaks: [], seconds: 9,
});
const LIBRARY: Voice[] = [
  bundled("en-ada", "English female · Ada", "en", "f"), bundled("en-ben", "English male · Ben", "en", "m"),
  bundled("en-clara", "English female · Clara", "en", "f"), bundled("en-hugh", "English male · Hugh", "en", "m"),
  bundled("de-greta", "German female · Greta", "de", "f"), bundled("fr-luc", "French male · Luc", "fr", "m"),
];
const PRESETS: Voice[] = [
  { ...bundled("alloy", "Alloy", "en", ""), kind: "preset" }, { ...bundled("nova", "Nova", "en", "f"), kind: "preset" },
];

interface DemoBook { book: Book; chapters: { title: string; chars: number }[] }

const odyssey: DemoBook = {
  book: { book_id: "odyssey", title: "The Odyssey", author: "Homer, tr. Samuel Butler", lang: "en", chars: 0, name: "the-odyssey.epub", used: 0, warnings: [] },
  chapters: ["Book I", "Book II", "Book III", "Book IV", "Book V", "Book VI", "Book VII", "Book VIII"]
    .map((title, i) => ({ title, chars: 24000 + i * 1800 })),
};
const alice: DemoBook = {
  book: { book_id: "alice", title: "Alice's Adventures in Wonderland", author: "Lewis Carroll", lang: "en", chars: 0, name: "alice.epub", used: 0, warnings: [] },
  chapters: ["Down the Rabbit-Hole", "The Pool of Tears", "A Caucus-Race and a Long Tale", "The Rabbit Sends in a Little Bill",
    "Advice from a Caterpillar", "Pig and Pepper"].map((title, i) => ({ title, chars: 11000 + i * 900 })),
};

const NAMES: Record<string, [string, number][]> = {
  odyssey: [["Telemachus", 212], ["Penelope", 96], ["Persephone", 7], ["Eurymachus", 31], ["Antinous", 58], ["Ithaca", 74],
    ["Phaeacians", 40], ["Alcinous", 45], ["Nausicaa", 18], ["Eumaeus", 52]],
  alice: [["Dinah", 14], ["Gryphon", 55], ["Caterpillar", 27]],
};

const CPS = 15; // characters read per second, for the estimates
const PRICE = 0.000015; // dollars per character on the paid reader

export function demoApi(): Api {
  const books = new Map<string, DemoBook>([[odyssey.book.book_id, odyssey], [alice.book.book_id, alice]]);
  for (const b of books.values()) b.book.chars = b.chapters.reduce((s, c) => s + c.chars, 0);
  const mine: Voice[] = [];
  const entries: (Entry & { began: number; seconds: number; total: number })[] = [];
  const words = new Map<string, Map<string, { say: string; from: "yours" | "book" }>>();
  const yours = new Map<string, string>();
  const pronounce = new Map<string, string>();
  const clips = new Map<string, { state: ClipState["state"]; ready: number; hz: number }>();
  let next = 1;
  const id = (prefix: string) => `${prefix}${next++}`;
  const later = <T>(value: T, ms = 250) => new Promise<T>((r) => setTimeout(() => r(value), ms));

  function find(bookId: string): DemoBook {
    const b = books.get(bookId);
    if (!b) throw new ApiFailure("That book isn't here any more.", 404);
    return b;
  }

  function check(plan: PlanBody): { problems: Problem[]; estimate: { seconds: number; usd: number | null } } {
    const b = find(plan.book_id);
    const engine = ENGINES.find((e) => e.name === plan.engine);
    const chars = plan.kind === "preview" ? 900 : plan.chapters.reduce((s, n) => s + (b.chapters[n - 1]?.chars ?? 0), 0);
    const usd = engine?.paid ? Math.round(chars * PRICE * 100) / 100 : 0;
    const problems: Problem[] = [];
    if (plan.chapters.length === 0) problems.push({ code: "no_chapters", message: "Pick at least one chapter.", blocking: true, fix: "pick_all_chapters" });
    if (!plan.voice) problems.push({ code: "voice_unknown", message: "Pick a voice.", blocking: true, fix: "pick_voice" });
    if (engine && !engine.ready) problems.push({ code: "engine_not_installed", message: "This reader isn't set up yet. Set it up in the classic studio.", blocking: true, fix: "open_classic" });
    if (engine?.paid && !plan.confirm_cost) problems.push({ code: "cost_unconfirmed", message: `This costs about $${usd.toFixed(2)}. Tick to agree.`, blocking: true, fix: "confirm_cost" });
    const cap = Number(plan.options?.max_cost);
    if (engine?.paid && Number.isFinite(cap) && cap < usd) problems.push({ code: "cap_below_estimate", message: `The spending cap is below the estimate of $${usd.toFixed(2)}.`, blocking: true, fix: "raise_cap" });
    return { problems, estimate: { seconds: Math.round(chars / CPS), usd } };
  }

  /** Moves each job along by the clock: a moment waiting, then a run that takes `seconds`. */
  function advance() {
    const now = Date.now();
    let line = 0;
    for (const e of entries) {
      if (e.state === "waiting" && now - e.began > 1500) { e.state = "running"; e.job_id = id("j"); e.began = now; }
      if (e.state === "waiting") { line += 1; e.position = line; e.status = line === 1 ? "Next in line" : `${line} in line`; }
      if (e.state === "running") {
        const share = Math.min(1, (now - e.began) / 1000 / e.seconds);
        e.job = { id: e.job_id!, kind: e.kind, book_id: e.book_id, state: "running", error: null, done_chars: Math.round(e.total * share), total_chars: e.total };
        if (share >= 1) { e.state = "done"; e.position = null; e.status = null; }
      }
    }
  }

  function enqueue(kind: Entry["kind"], label: string, bookId: string, plan: Entry["plan"], seconds: number, total: number) {
    const e = { id: id("e"), kind, label, book_id: bookId, created: Date.now() / 1000, state: "waiting" as const, job_id: null, error: null,
      job: null, position: 1, status: "Next in line", kept: null, mp3: !!plan?.options.mp3, plan, began: Date.now(), seconds, total };
    entries.push(e);
    advance();
    return { ...e };
  }

  function wordList(bookId: string): WordItem[] {
    const kept = words.get(bookId) ?? new Map();
    return (NAMES[bookId] ?? []).map(([word, count]) => {
      const own = yours.get(word.toLowerCase());
      const book = kept.get(word);
      return { word, count, say: book?.say ?? own ?? "", from: book ? "book" : own ? "yours" : null, heard: false };
    });
  }

  return {
    me: async (): Promise<Me> => ({ engines: ENGINES, default_engine: "cosyvoice3", default_voice: "en-ada", can_describe: true, transcriber: true }),
    books: async () => [...books.values()].map((b) => b.book),
    book: async (bookId) => find(bookId).book,
    chapters: async (bookId): Promise<BookChapters> => {
      const b = find(bookId);
      return later({ ...b.book, lang_name: "English", estimated_seconds: Math.round(b.book.chars / CPS),
        chapters: b.chapters.map((c, i) => ({ n: i + 1, title: c.title, chars: c.chars, seconds: Math.round(c.chars / CPS) })) });
    },
    uploadBook: async (file) => {
      const title = file.name.replace(/\.[^.]+$/, "") || "Untitled";
      const b: DemoBook = { book: { book_id: id("b"), title, author: "", lang: "en", chars: 30000, name: file.name, used: 0, warnings: ["Demo: the file isn't read; its chapters are made up."] },
        chapters: [1, 2, 3].map((n) => ({ title: `Chapter ${n}`, chars: 10000 })) };
      books.set(b.book.book_id, b);
      return later(b.book, 600);
    },
    pasteText: async (text, title) => {
      const b: DemoBook = { book: { book_id: id("b"), title: title || text.split("\n")[0]!.slice(0, 60), author: "", lang: "en", chars: text.length, name: "pasted.txt", used: 0, warnings: [] },
        chapters: [{ title: title || "Text", chars: text.length }] };
      books.set(b.book.book_id, b);
      return b.book;
    },
    deleteBook: async (bookId) => { books.delete(bookId); },
    putBookMeta: async (bookId, changes) => {
      const b = find(bookId);
      Object.assign(b.book, changes);
      return { meta: { title: b.book.title, author: b.book.author } };
    },
    getPronounce: async (bookId) => {
      const text = pronounce.get(bookId) ?? "";
      return { text, count: text.split("\n").filter((l) => l.includes("=")).length, warnings: [] };
    },
    putPronounce: async (bookId, text) => {
      pronounce.set(bookId, text);
      return { text, count: text.split("\n").filter((l) => l.includes("=")).length, warnings: [] };
    },
    words: async (bookId, engine, all) => {
      const list = wordList(bookId);
      const shown = all ? list : list.slice(0, 6);
      return later({ words: shown, more: list.length - shown.length, lang: "en", clip_usd: engine === "openai" ? 0.002 : 0 });
    },
    putWord: async (bookId, word, say, scope) => {
      const kept = words.get(bookId) ?? new Map();
      words.set(bookId, kept);
      if (scope === "book") { if (say) kept.set(word, { say, from: "book" }); else kept.delete(word); }
      else if (say) yours.set(word.toLowerCase(), say); else yours.delete(word.toLowerCase());
      const count = (NAMES[bookId] ?? []).find(([w]) => w === word)?.[1] ?? 0;
      return { word, count, say, from: say ? scope : null, heard: false, warnings: say.length < 3 && say ? ["Looks short."] : [] };
    },
    wordsExport: () => `data:text/csv;charset=utf-8,${encodeURIComponent(["word,say", ...[...yours].map(([w, s]) => `${w},${s}`)].join("\n"))}`,
    importWords: async (file) => {
      const rows = (await file.text()).split(/\r?\n/).slice(1).filter(Boolean);
      let added = 0;
      for (const row of rows) {
        const [word, say] = row.split(",");
        if (word && say) { yours.set(word.trim().toLowerCase(), say.trim()); added += 1; }
      }
      return { added, replaced: 0, kept: 0, refused: [] };
    },
    clip: async (body) => {
      const clipId = id("c");
      clips.set(clipId, { state: "making", ready: Date.now() + 700, hz: body.say ? 262 : 196 });
      return { clip_id: clipId, state: "making" };
    },
    clipState: async (clipId) => {
      const c = clips.get(clipId);
      if (!c) throw new ApiFailure("Not found", 404);
      if (c.state === "making" && Date.now() >= c.ready) c.state = "done";
      return c.state === "done" ? { clip_id: clipId, state: "done", url: tone(c.hz, 0.6) } : { clip_id: clipId, state: c.state };
    },
    cancelClip: async (clipId) => {
      const c = clips.get(clipId);
      if (c) c.state = "cancelled";
      return { clip_id: clipId, state: "cancelled" };
    },
    preflight: async (plan) => later(check(plan), 300),
    submitJob: async (plan) => {
      const { problems, estimate } = check(plan);
      if (problems.some((p) => p.blocking)) throw new Blocked(problems);
      const b = find(plan.book_id);
      const kind = plan.kind ?? "render";
      const label = kind === "preview" ? `Preview: ${b.book.title}` : b.book.title;
      return enqueue(kind, label, plan.book_id, { chapters: plan.chapters, engine: plan.engine, voice: plan.voice, options: plan.options ?? {} },
        kind === "preview" ? 5 : 40, estimate.seconds * CPS);
    },
    jobs: async () => { advance(); return entries.map((e) => ({ ...e })); },
    cancelJob: async (entryId) => {
      const e = entries.find((x) => x.id === entryId);
      if (!e) throw new ApiFailure("Not found", 404);
      e.state = "cancelled"; e.error = "Stopped."; e.position = null; e.status = null;
      return { ...e };
    },
    removeJob: async (entryId) => {
      const i = entries.findIndex((x) => x.id === entryId);
      if (i >= 0 && (entries[i]!.state === "waiting" || entries[i]!.state === "running")) throw new ApiFailure("Stop it first.", 409);
      if (i >= 0) entries.splice(i, 1);
    },
    againJob: async (entryId) => {
      const old = entries.find((x) => x.id === entryId);
      if (!old?.plan) throw new ApiFailure("Not found", 404);
      return enqueue(old.kind, old.label, old.book_id, old.plan, old.seconds, old.total);
    },
    jobDownload: () => tone(),
    jobChapter: () => tone(247, 2),
    events: (entryId, onEvent, onEnd) => {
      const e = entries.find((x) => x.id === entryId);
      const chapters = e?.plan?.chapters ?? [];
      onEvent({ type: "layout", chapters: chapters.map((n) => ({ index: n - 1 })) });
      const timer = setInterval(() => {
        advance();
        if (!e || e.state !== "running") { clearInterval(timer); onEnd?.(); return; }
        const done = e.job?.done_chars ?? 0;
        const at = Math.min(chapters.length - 1, Math.floor((done / Math.max(1, e.total)) * chapters.length));
        const event: JobEvent = { type: "progress", done_chars: done, total_chars: e.total, chapter: chapters[at] };
        onEvent(event);
      }, 1000);
      return () => clearInterval(timer);
    },
    voices: async (engine) => {
      if (engine === "openai") {
        return later([...PRESETS, ...[...LIBRARY, ...mine].map((v) => ({ ...v, usable: false, reason: "Online readers use their own voices." }))]);
      }
      if (engine === "fish-s2") {
        return later([...mine, ...LIBRARY.map((v) => ({ ...v, usable: false, reason: "This reader reads with your own voices only." }))]);
      }
      return later([...mine, ...LIBRARY]);
    },
    createVoice: async (form) => {
      const name = String(form.get("name") ?? "My voice");
      const v: Voice = { id: id("v"), name, gender: String(form.get("gender") ?? ""), lang: String(form.get("lang") ?? "en"),
        kind: "recorded", mine: true, usable: true, reason: null, peaks: [], seconds: 14 };
      mine.push(v);
      return later({ ...v, warnings: [] }, 600);
    },
    renameVoice: async (voiceId, name) => {
      const v = mine.find((x) => x.id === voiceId);
      if (!v) throw new ApiFailure("Not found", 404);
      v.name = name;
      return v;
    },
    deleteVoice: async (voiceId) => { mine.splice(mine.findIndex((x) => x.id === voiceId), 1); },
    voiceSample: (voiceId) => tone(180 + (voiceId.length * 23) % 120),
    designEstimate: async () => ({ usd: 0.04, provider: "demo" }),
    design: async (body) => enqueue("voice", `Voice: ${body.description.slice(0, 40)}`, "", null, 4, 1),
    designTake: (_entryId, i) => tone(200 + i * 40),
    keepDesign: async (entryId, take, name, gender) => {
      const e = entries.find((x) => x.id === entryId);
      const v: Voice = { id: id("v"), name, gender: gender ?? "", lang: "en", kind: "designed", mine: true, usable: true, reason: null, peaks: [], seconds: 8 + take };
      mine.push(v);
      if (e) e.kept = v.id;
      return v;
    },
  };
}
