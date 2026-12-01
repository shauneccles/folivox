// The JSON of /api/v2, as the server sends it (src/folivox/ui/v2_routes.py and its neighbours).

export type VoiceKind = "bundled" | "recorded" | "designed" | "public";

export interface EngineCaps {
  name: string;
  label: string;
  local: boolean;
  paid: boolean;
  voice_kinds: VoiceKind[];
  speed: boolean;
  device: boolean;
  quality_check: boolean;
  /** The reader can run now: installed, licence accepted, a key. */
  ready: boolean;
  /** Why it can't, in the preflight's words; null when it can. */
  why: string | null;
}

/** What the studio offers: its readers, the reader and voice it starts with, and what it can do. */
export interface Me {
  engines: EngineCaps[];
  default_engine: string;
  default_voice: string;
  /** Describe is offered: a provider that makes voices from a description has a key. */
  can_describe: boolean;
  /** The studio can listen to recordings; absent from an older server, which counts as true. */
  transcriber?: boolean;
}

export interface Book {
  book_id: string;
  title: string;
  author: string;
  lang: string;
  chars: number;
  name: string;
  used: number;
  warnings: string[];
}

/** One chapter of a book, as the classic chapter list sends it; `n` counts from 1. */
export interface Chapter {
  n: number;
  title: string;
  chars: number;
  seconds: number;
}

export interface BookChapters {
  book_id: string;
  title: string;
  author: string;
  lang: string;
  lang_name: string;
  chars: number;
  estimated_seconds: number;
  chapters: Chapter[];
  warnings: string[];
  [key: string]: unknown;
}

export interface Voice {
  id: string;
  name: string;
  gender: string;
  lang: string;
  /** "preset" is an online engine's own voice. */
  kind: VoiceKind | "preset";
  /** Recorded or designed here, not built in. */
  mine: boolean;
  usable: boolean;
  /** Why the engine cannot use it; null when it can. */
  reason: string | null;
  peaks: number[];
  seconds: number;
  preview_url?: string;
}

export interface Problem {
  code: string;
  message: string;
  blocking: boolean;
  /** A page action ("pick_voice", "pick_engine", "pick_all_chapters", "raise_cap", "confirm_cost", "open_classic_keys",
   *  "open_classic"). */
  fix: string | null;
}

/** `usd` is null when the provider publishes no price. */
export interface Estimate {
  seconds: number;
  usd: number | null;
}

export interface PlanBody {
  book_id: string;
  kind?: "render" | "preview";
  chapters: number[];
  engine: string;
  voice: string;
  options?: Record<string, unknown>;
  confirm_cost?: boolean;
}

export interface JobSummary {
  id: string;
  kind: string;
  book_id: string;
  state: string;
  result?: string | null;
  error: string | null;
  done_chars: number;
  total_chars: number;
}

export type EntryState = "waiting" | "running" | "done" | "error" | "cancelled";

/** A queue entry with its job. */
export interface Entry {
  id: string;
  kind: "render" | "preview" | "voice" | string;
  label: string;
  book_id: string;
  created: number;
  state: EntryState;
  job_id: string | null;
  error: string | null;
  job: JobSummary | null;
  position: number | null;
  status: string | null;
  /** For a voice design: the id of the voice kept from it; null until one is. */
  kept: string | null;
  /** A render made as MP3 per chapter: its download is a zip of them. */
  mp3?: boolean;
  /** A finished render whose audio file is no longer on the server. */
  missing?: boolean;
  /** A render's or preview's plan as it was asked, to check before trying it again; null for another kind. */
  plan?: { chapters: number[]; engine: string; voice: string; options: Record<string, unknown> } | null;
}

/** One event of a job's stream; the fields depend on `type`. */
export interface JobEvent {
  type: string;
  [key: string]: unknown;
}

export interface Pronounce {
  text: string;
  count: number;
  warnings: string[];
}

export interface DesignEstimate {
  usd: number | null;
  provider: string;
}

export interface DesignBody {
  description: string;
  lang?: string;
  confirm_cost?: boolean;
}

/** A name from the book, with the way it is said (empty: as written) and where that is kept. */
export interface WordItem {
  word: string;
  count: number;
  say: string;
  from: "yours" | "book" | null;
  heard: boolean;
}

export interface WordList {
  words: WordItem[];
  /** Names left out of `words`; `all` asks for them. */
  more: number;
  lang: string;
  /** What a clip costs with this reader, in dollars; null when that is not known. */
  clip_usd: number | null;
}

/** What loading a word list did: the words added, replaced and kept, and the rows that couldn't be read. */
export interface ImportResult {
  added: number;
  replaced: number;
  kept: number;
  refused: { row: number; word: string; reason: string }[];
}

export interface WordSaved extends WordItem {
  warnings: string[];
}

export interface ClipBody {
  book_id: string;
  word: string;
  say: string | null;
  engine: string;
  voice: string;
}

export interface ClipState {
  clip_id: string;
  state: "waiting" | "making" | "done" | "error" | "cancelled";
  url?: string;
  cached?: boolean;
  wait?: { reason: "fragment" | "loading" | "other_reader" | "line"; seconds: number | null };
  error?: string;
}