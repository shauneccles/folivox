// The JSON of /api/v2, as the server sends it (src/folivox/ui/v2_routes.py and its neighbours).

export type VoiceKind = "bundled" | "recorded" | "designed" | "public";

export interface EngineCaps {
  name: string;
  /** The reader's model name ("Fish S2 Pro"), for the owner; where it runs and what it costs are `local` and `paid`. */
  label: string;
  local: boolean;
  paid: boolean;
  voice_kinds: VoiceKind[];
  speed: boolean;
  device: boolean;
  quality_check: boolean;
  /** The reader can run now for this person: installed, licence accepted, a key, a known price (for a guest). */
  ready: boolean;
  /** Why it can't, in the preflight's words; null when it can. */
  why: string | null;
  /** Who may use it, by its licence (absent from an older server). */
  guests?: "guest-usable" | "guest-with-terms" | "owner-only";
  /** The line its licence asks the studio to show wherever it is chosen or shown ("Built with Fish Audio"). */
  attribution?: string | null;
  /** For a guest: the licence they accept once before their first book with it, and whether they have; else null. */
  terms?: { id: string; accepted: boolean } | null;
  /** The owner's only: the reader's own fragment length, its longest (per model online), and an online reader's
   *  models with their price an hour (null: not listed). */
  fragment_chars?: number;
  max_chars?: number;
  model_max_chars?: Record<string, number>;
  models?: ReaderModel[];
}

/** An online reader's model, as the owner's More options lists it. */
export interface ReaderModel {
  id: string;
  label: string;
  note: string;
  per_hour: number | null;
}

/** Russian reading aids (folivox.text.stress): restore ё (the render's own), leave the text, or ё and stress marks. */
export type StressMode = "yo" | "none" | "all";

/** How strict the check of each fragment is (pipeline.QA_LEVELS). */
export type QaLevel = "low" | "standard" | "high";

/** A reader's licence, as the studio serves it to a guest (GET /api/v2/terms/{id}). */
export interface Terms {
  id: string;
  name: string;
  version: string;
  sha256: string;
  text: string;
  /** The licence's attribution notice, kept with every copy. */
  notice: string | null;
  attribution: string;
  page: string;
  accepted: boolean;
  accepted_at: string | null;
}

export interface Me {
  id: string;
  name: string;
  role: "owner" | "guest";
  engines: EngineCaps[];
  /** The reader they start with before a book is open: the first of theirs in the owner's reader order (review I3). */
  default_engine: string;
  default_voice: string;
  may_design: boolean;
  /** Describe is offered: designing is turned on, something is left to pay with, and a provider has a key. */
  can_describe: boolean;
  /** The studio can listen to recordings; absent from an older server, which counts as true. */
  transcriber?: boolean;
  deliver_abs: boolean;
  /** `left` is null when there is no limit (the owner). */
  allowance: { usd: number; period: "once" | "month"; left: number | null };
}

export interface PersonRef {
  id: string;
  name: string;
}

/** A book's cover: one the person chose, none, the book's own, or "" (the book has none). */
export type CoverKind = "custom" | "none" | "book" | "";

export interface Book {
  book_id: string;
  title: string;
  author: string;
  lang: string;
  chars: number;
  name: string;
  used: number;
  warnings: string[];
  person: PersonRef;
  /** The book's saved split: 1 fewer, longer chapters; 2 usual; 3 or more, more and shorter. */
  depth: number;
  /** Read by one voice, or by the book's cast (several voices). */
  voices: BookVoices;
  /** The owner's only: tries per fragment and check strictness saved with the book (null: the render's own). */
  takes?: number | null;
  qa_level?: QaLevel | null;
  /** Russian reading aids saved with the book (null: the render's own, restore ё). */
  stress?: StressMode | null;
  /** The reader, voice and speed saved with the book (null: nothing saved, the page's own ways). */
  engine?: string | null;
  voice?: string | null;
  speed?: number | null;
  /** Only in answers that read the book (one book, an upload, a paste), not in the list. */
  cover?: CoverKind;
  has_cover?: boolean;
}

/** One voice reads the book, or its cast does (the markup's speakers, each in their own voice). */
export type BookVoices = "one" | "cast";

/** The details written into the audiobook; "" keeps the book's own (narrator: the voice's name). */
export interface BookMeta {
  title: string;
  author: string;
  narrator: string;
  series: string;
  series_part: string;
  year: string;
  genre: string;
  description: string;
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
  /** Codes of what reading the file noticed ("lang_uk"). */
  warnings: string[];
  depth: number;
  cover: CoverKind;
  has_cover: boolean;
  /** The language the text is sure to be in when it isn't the book's; null otherwise. */
  detected: string | null;
  /** After a settings change that sent the chosen chapters: them at the new split, and whether they hold more text. */
  chosen?: number[];
  grew?: boolean;
  /** For each split ("1", "2", "3"), the marked chapters it would leave without their cast and tags; {} with none. */
  marked_stale: Record<string, number>;
  /** For each split, the names of the marked chapters it would leave stale (the warning names them). */
  marked_stale_names?: Record<string, string[]>;
}

export interface Voice {
  id: string;
  name: string;
  gender: string;
  lang: string;
  /** "preset" is an online engine's own voice. */
  kind: VoiceKind | "preset";
  mine: boolean;
  /** The owner has shared this voice with every guest. */
  shared?: boolean;
  usable: boolean;
  /** Why the engine cannot use it; null when it can. */
  reason: string | null;
  person: PersonRef | null;
  /** Who holds the voice (null for a built-in one). */
  person_id?: string | null;
  preview_url?: string;
  /** The recording check of a person's own recorded voice, for its holder and the owner; absent or null otherwise. */
  check?: VoiceCheckSummary | null;
}

// ---- the recording check (voices/check.py, ui/voice_checks.py) ----

export type Light = "green" | "amber" | "red" | "unknown";
export type CheckStatus = "none" | "waiting" | "running" | "done" | "failed";

export interface CheckLights {
  transcript: Light;
  sound: Light;
  likeness: Light;
}

export interface VoiceCheckSummary {
  state: CheckStatus;
  lights: CheckLights | null;
  /** Proposals waiting for the person's answer. */
  open: number;
}

/** One place where what was typed and what was heard differ; an empty side is a word left out or added. */
export interface WordDiff {
  typed: string;
  heard: string;
  major: boolean;
}

export interface Proposal {
  id: string;
  kind: "transcript" | "window";
  transcript: string;
  start: number | null;
  end: number | null;
  /** File names under the check's folder; the audio routes take them without ".flac". */
  clip: string | null;
  render: string | null;
  sound: ({ light?: Light; lights?: Record<string, Light> } & Record<string, unknown>) | null;
  likeness: ({ light?: Light } & Record<string, unknown>) | null;
  state: "open" | "accepted" | "dismissed";
}

export interface CheckReport {
  complete: boolean;
  checked_at: number;
  stamp: string;
  lang: string;
  lights: CheckLights;
  transcript: { heard: string; diffs: WordDiff[]; light: Light; reason: string | null; mergeable: boolean };
  sound: { light: Light; lights: Record<string, Light>; seconds: number } & Record<string, unknown>;
  likeness: { light: Light; reason: string | null; pending: boolean; to_clip: number | null; to_source: number | null };
  renders: string[];
  proposals: Proposal[];
}

export interface CheckState {
  state: CheckStatus;
  /** The running check's stage, and the wait of a test line not made yet. */
  progress: { stage: string; wait: { reason: string; seconds: number | null } | null } | null;
  report: CheckReport | null;
}

/** A recording checked before it is a voice. */
export interface Draft {
  token: string;
  seconds: number;
}

export interface TryLine {
  clip_id: string;
  state: "waiting" | "making" | "done" | "error" | "cancelled";
  wait?: { reason: string; seconds: number | null };
  error?: string;
}

/** The books made with a voice, offered to be made again after it changed. */
export interface Rerender {
  books: { book_id: string; title: string; entry_id: string; audio_seconds: number; gpu_seconds: number; usd: number | null }[];
  gpu_seconds: number;
  usd: number | null;
  /** Jobs waiting in the queue now. */
  ahead: number;
}

export interface AuditRow {
  id: string;
  name: string;
  person: PersonRef;
  state: CheckStatus;
  lights: CheckLights | null;
  open: number;
  /** Books being made again with it. */
  remaking: number;
  position: number | null;
}

export interface Audit {
  /** Unix seconds of the newest report; 0 when none. */
  checked_at: number;
  voices: AuditRow[];
}

export interface Problem {
  code: string;
  message: string;
  blocking: boolean;
  /** A page action ("pick_voice", "pick_engine", "pick_all_chapters", "raise_cap", "confirm_cost", "check_again",
   *  "set_language", …). */
  fix: string | null;
  /** set_language's language: the one the text reads as. */
  lang?: string | null;
  /** open_cast's character: the Characters panel opens at them. */
  speaker?: number | null;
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
  /** Only the owner gets the result; a guest downloads the file through the job's download route. */
  result?: string | null;
  error: string | null;
  done_chars: number;
  total_chars: number;
}

export type EntryState = "waiting" | "running" | "done" | "error" | "cancelled";

/** Why a job failed, as the server classifies it once for everyone (folivox.ui.plain.CAUSES). */
export type FailureCause = "stopped" | "native_missing" | "out_of_memory" | "no_key" | "busy" | "failed";

/** A queue entry with its job. */
export interface Entry {
  id: string;
  pid: string;
  kind: "render" | "preview" | "voice" | string;
  label: string;
  book_id: string;
  created: number;
  state: EntryState;
  job_id: string | null;
  /** The raw error for the owner; a guest's in plain words. The page words `cause`, and shows this under Details. */
  error: string | null;
  /** Why it failed or stopped; null otherwise (absent from an older server). */
  cause?: FailureCause | null;
  person: PersonRef;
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
  plan?: { chapters: number[]; engine: string; voice: string; options: Record<string, unknown>; voices?: BookVoices } | null;
  /** A render's places to listen to (so far, while it runs). */
  listen?: number;
  /** Waiting, and its reader was made ready ahead: "Starting soon" (Wave 2). */
  prestarted?: boolean;
  /** Running with every part made: only putting the chapters together is left (Wave 2). */
  finishing?: boolean;
  /** A re-make or a part made again: the entry of the book it remakes; its row shows inside that one. */
  remake_of?: string | null;
  /** What a re-make makes again: the word and its new way ("" for Make this part again), and how many parts; or the
   *  voice whose better recording the whole book is made again with (clip quality, Q8). */
  remake?: { word: string; say: string; parts: number } | { voice: string } | null;
  /** The last re-make or part made again that failed or was stopped, until one ends well (the book is as it was). */
  /** A restart is finishing this book's re-make (left by a crash): the book is changing. */
  finishing_remake?: boolean;
  last_remake?: { state: "error" | "cancelled" | "unpaid" | "dropped"; word: string; voice?: string | null; keys: string[]; at: number } | null;
}

/** A part of a finished render to listen to: a name the name check heard otherwise, or a word the word check found
 *  wrong after every retake. */
export interface Place {
  kind: "name" | "word";
  key: string;
  chapter: number;
  minute: number;
  before: string;
  word: string;
  after: string;
  say: string;
  heard: string | null;
  book_word: string | null;
  tries: number;
  /** The part's sound was cleaned away: it can be made again, not heard. */
  gone: boolean;
  /** How many parts of the book read the word. */
  parts?: number;
  /** A name: what is saved for it as written (phonemes kept), its respelling to show (null: none), and the list it
   *  is saved in (null: not saved). The sheet's box starts from these and saves back to that list. */
  stored?: string;
  stored_plain?: string | null;
  from?: "yours" | "book" | null;
}

export interface Places {
  places: Place[];
  /** The owner's line per place (what was heard, the level, the tries); null for a guest. */
  owner_details: string[] | null;
}

/** An automatic re-make of the parts that read a respelled word (Wave 2, Q3), as its strip shows it. */
export interface Remake {
  id: string;
  word: string;
  say: string;
  before: string;
  state: "soon" | "ask" | "waiting" | "running" | "done" | "cancelled" | "error";
  /** Why a re-make ended as an error before anything was made (the licence gate's words); null otherwise. */
  why?: string | null;
  /** The book the respelling was saved on, and the list it went to: Put back the old way saves there. */
  book_id: string;
  scope: "yours" | "book";
  books: { title: string; parts: number; entry_id: string; book_id?: string }[];
  /** When the settle ends (seconds since the epoch), and how long it is. */
  due: number;
  settle: number;
  /** A paid reader's price, asked before it starts; null on a free one, or a paid one whose price can't be known. */
  usd: number | null;
  /** On a paid reader: it asks first, with its price or "can't be known". */
  paid?: boolean;
  /** Seconds of the settle left when the list was read (the browser's clock may differ from the server's). */
  left?: number;
  /** The reader it is made with (a paid one, when any book is on one): the page names it (review I1). */
  engine: string;
  done: number;
  total: number;
  position: number | null;
  /** It replaced a re-make of the same word that was running, whose parts were set aside. */
  again: boolean;
  set_aside: number;
  /** Its renders' entries. */
  entries: string[];
}

/** One event of a job's stream; the fields depend on `type`. */
export interface JobEvent {
  type: string;
  [key: string]: unknown;
}

export interface Template {
  engines: string[];
  /** Derived by the server from the reader order (review I3); a page never sets it. */
  default_engine: string;
  default_voice: string;
  may_design: boolean;
  allowance_usd: number;
  allowance_period: "once" | "month";
  deliver_abs: boolean;
}

export interface Person extends Template {
  id: string;
  name: string;
  role: "owner" | "guest";
  created: number;
  revoked: boolean;
  spent: number;
  left: number | null;
  /** What finding who speaks (Characters) cost them this allowance period. */
  cast_spent?: number;
  /** What batches that finished after a run's cap was reached took past it, over all their books. */
  cast_over_cap?: number;
  /** The licences this guest accepted: {licence id: {version, sha256, accepted_at}}. */
  terms?: Record<string, { version: string; sha256: string; accepted_at: string }>;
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

export interface Invited {
  person: Person;
  link: string;
}

/** A fragment of a render where the phoneme check heard the word otherwise than its entry: one to listen to. */
export interface WordListen {
  job: string;
  key: string;
  chapter: number;
  fragment: number;
  score: number;
  /** The render's entry and title, to open its places to listen to; null when the queue no longer keeps it. */
  entry?: string | null;
  title?: string | null;
}

/** A name from the book, with the way the person says it (empty: as written) and where that is kept. */
export interface WordItem {
  word: string;
  count: number;
  say: string;
  from: "yours" | "book" | null;
  heard: boolean;
  /** Fragments a render made where the word may not sound as listed; absent when there are none. */
  listen?: WordListen[];
  /** Picked by ear: the entry keeps how it sounds hidden; `say` is its respelling. */
  tuned?: boolean;
  /** How a word picked by ear sounds, never shown: the sheet plays it as saved. */
  phonemes?: string;
  /** Set by sound alone (phonemes typed in the file): `say` is empty, and the box says "(set by sound)". */
  by_sound?: boolean;
  /** A word picked by ear: its loud part, shown ("loud on fee") when a choice has the same respelling. */
  loud?: string;
}

/** A sentence of the book that uses a word, named by an id the clip route takes. */
export interface WordUse {
  id: string;
  chapter: number;
  /** The sentence said before, when the one with the word is short. */
  lead: string;
  before: string;
  word: string;
  after: string;
}

export interface WordUses {
  uses: WordUse[];
  /** Every sentence that uses the word. */
  total: number;
  /** The sentence the choices play in: one whose form of the word the saved entry changes, or "say" (a short built
   *  sentence, "Say it: <word>."). */
  choose_in?: string;
}

/** A way to say a word, to choose by ear: its respelling, how it sounds (hidden) and a rhyme to read. */
export interface SayChoice {
  say: string;
  phonemes: string;
  hint: string;
  /** The loud part as the respelling writes it: shown ("loud on rih") when another row has the same respelling. */
  loud?: string;
}

/** One sound to choose for a syllable (`value` is hidden). */
export interface SoundChoice {
  say: string;
  value: string;
  as_in: string;
}

/** A way to say a word as syllables, for Fine-tune. */
export interface SayChips {
  syllables: { text: string; vowel: string; sounds: SoundChoice[] }[];
  /** The loud syllable. */
  stress: number;
  say: string;
  phonemes: string;
  hint: string;
}

export interface WordList {
  words: WordItem[];
  /** Names left out of `words`; `all` asks for them. */
  more: number;
  lang: string;
  /** What a clip costs with this reader, in dollars; null when that is not known. */
  clip_usd: number | null;
  /** Whose list a "yours" word is on: the book's owner. Absent from an older server, which counts as the reader's own. */
  person?: PersonRef;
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
  /** The re-make this save started (null: no finished book reads the word). */
  remake?: Remake | null;
}

export interface ClipBody {
  book_id: string;
  word: string;
  say: string | null;
  /** A sentence of the book (a WordUse id), said with the word as `say`. */
  use?: string;
  /** How a choice by ear sounds, sent with its respelling. */
  phonemes?: string;
  /** Asked before it is pressed: waits behind every pressed clip and any render. */
  ahead?: boolean;
  engine: string;
  voice: string;
  /** A sentence with an expression tag (`with`) or without it, instead of a word. */
  tone?: TonePlace & { with: boolean };
  /** The reader's sample of the book's own line (Try another reader), instead of a word: `word` is "". */
  sample?: boolean;
  /** A character's own line from the book (the Characters panel's ▶), instead of a word: `word` is "". */
  line?: { speaker: number };
}

/** The studio's pick of reader for a book in a voice, and the readers to compare (GET /books/{id}/readers). */
export interface ReaderPick {
  /** The reader the studio picks and why: first in the owner's order, or Drama 3 for a book with lots of dialogue. */
  pick: { engine: string; why: "order" | "dialogue" } | null;
  /** The readers to compare, in the owner's order; one whose terms are "due" can't be heard before they're accepted. */
  readers: { engine: string; terms: "none" | "accepted" | "due"; /** online: costs money, never picked */ paid?: boolean }[];
  /** The line of the book they read. */
  line: string;
}

/** Where an expression tag is: a chapter, a paragraph, the place of the word it comes before, the tag. */
export interface TonePlace {
  chapter: number;
  b: number;
  at: number;
  tag: string;
}

/** A tag of the book ("used") or one proposed for it ("suggested"), with the sentence around it. */
export interface ToneTag extends TonePlace {
  /** "typed": a direction written in the book's own text ("[whispering]"), read by the same rule as a tag. */
  state: "suggested" | "used" | "typed";
  /** "rules" or "model" for a suggestion; "" for a tag a person put in. */
  by: string;
  why: string;
  /** The sentence before the tag's word, and from that word on. */
  before: string;
  after: string;
  word: string;
  /** Whether the chosen reader acts on this tag; one that doesn't reads the sentence plain. */
  used_here: boolean;
  /** The reader's own sound the tag becomes (CosyVoice 3: "laughter", "sigh", "breath"); null or absent otherwise. */
  own_sound?: string | null;
  /** A typed direction the reader acts on in its own spelling ("whisper" for "whispering"); null or absent otherwise. */
  given?: string | null;
  /** Why a typed direction is left out: "reader" (no tag for it), "poem" (a stanza takes no tags) or "off" (the
   *  book's tags are off); null when the reader acts on it. Absent from an older server. */
  left_out?: "reader" | "poem" | "off" | null;
  /** A paired tag typed around words ("<whisper>…</whisper>"): its words are read, the tag is left out. */
  paired?: boolean;
}

export interface ToneList {
  chapter: number;
  chapters: number;
  title: string;
  /** The book's text changed since its tags were made: they are not used, and can't be changed here. */
  stale: boolean;
  items: ToneTag[];
  /** The book's owner: only they may ask the book's model for tags. Absent from an older server. */
  person?: PersonRef;
}

/** The book's markup model, as its owner may ask it for a chapter's tags: its name, the price of one chapter (null:
 *  not known), what is left of the person's allowance (null: the studio's owner, who has none) and why it can't run. */
export interface ToneModel {
  /** The model's name, for the owner; null for a guest, who reads "the book's model". */
  label: string | null;
  usd: number | null;
  left: number | null;
  why: string | null;
}

/** The tags a reader acts on, as Add a tag offers them; `free`: it also takes a person's own words (Fish S2). */
export interface TagVocabulary {
  groups: { name: string; tags: string[] }[];
  free: boolean;
}

/** A sentence that has the searched words, with each word's place in its paragraph (where a tag can go). */
export interface TagLine {
  b: number;
  start: number;
  text: string;
  words: { at: number; word: string }[];
}

/** The model's run over a chapter: running, done, cancelled or error, with how many tags it suggested. */
export interface ToneModelState {
  state: string;
  message: string;
  stats?: { suggested?: number };
  reason?: string;
}

export interface ClipState {
  clip_id: string;
  /** "skipped": a clip asked ahead that the studio didn't ask (clip_id is "" then) */
  state: "waiting" | "making" | "done" | "error" | "cancelled" | "skipped";
  url?: string;
  cached?: boolean;
  wait?: { reason: "fragment" | "loading" | "other_reader" | "line"; seconds: number | null };
  error?: string;
}

/** A reader kept ready on the graphics card between jobs (the owner's Queue, Wave 2). */
export interface KeptReader {
  engine: string;
  label: string;
  /** Seconds until it frees itself. */
  frees_in_s: number;
}

// ---- the cast of a book: Characters (ui/v2/cast.py) ----

export type Gender = "f" | "m" | "n" | "";

/** One character of a book's cast, busiest first. */
export interface CastCharacter {
  id: number;
  name: string;
  aliases: string[];
  gender: Gender;
  age: string;
  /** What is still a guess: "gender", "age". */
  unsure: string[];
  /** Other men, Other women: several minor characters who share one voice. */
  shared: boolean;
  /** "" reads them in Everyone else's voice. */
  voice: string;
  voice_name: string;
  lines: number;
  /** Under 3 lines: folded, read by Everyone else unless given a voice. */
  minor: boolean;
  /** Why the reader asked about can't read this voice (Everyone else reads them); null when it can. */
  warning: string | null;
}

export interface CastRunState {
  state: "idle" | "running" | "done" | "cancelled" | "error";
  task?: "preview" | "best";
  /** analyse, consolidate, annotate, review or waiting. */
  stage?: string;
  done?: number;
  total?: number;
  /** "cost_cap" when it stopped at its cap. */
  reason?: string;
  /** The owner's only: the model's words. */
  message?: string;
  cap?: number | null;
  spent_total?: number;
  /** What it has spent so far, the run going included. */
  spent_now?: number;
  /** "Spent $9.40 of a $9.00 cap: the last batch finished after the cap was reached". */
  spend_line?: string | null;
  cap_reached?: boolean;
  /** The chapters (1-based) the run asked for, at the book's split now: a raise goes on with the same run. */
  chapters?: number[];
}

export interface Cast {
  everyone_else: { voice: string; voice_name: string; narrator: boolean; warning: string | null };
  characters: CastCharacter[];
  unassigned: number;
  voices_needed: number;
  /** Places to check. */
  doubts: number;
  /** Marked chapters whose text changed since. */
  stale: number;
  run: CastRunState;
  /** No run has read this book yet: the privacy line shows before the first. */
  first_run: boolean;
  /** The reader asked about reads voices kept in the Fish Audio account: they are offered only then. */
  reads_kept?: boolean;
  /** Mark them again: the chapters of this split (1-based) holding text marked at another split. */
  stale_chapters?: number[];
}

/** A place to check: a paragraph whose speaker is in doubt, in the parts each speaker reads. */
export interface CastPlace {
  chapter: number;
  b: number;
  code: string;
  /** Why it is in doubt, in words. */
  why: string;
  parts: { text: string; speaker: number; name: string }[];
}

/** What finding who speaks would cost, per way ("preview", "best", "best_batch"). */
export interface CastEstimate {
  usd: Record<string, number | null>;
  usd_max: Record<string, number | null>;
  /** The model has batches: Batch (half the price, slower) can be on. */
  batch: boolean;
  secs: Record<string, number>;
  /** The cap to start from: the upper figure rounded up to the dollar, no more than a guest has left. */
  cap_prefill: number | null;
  left: number | null;
  /** What this run has spent against its cap so far. */
  spent: number;
  stale: number;
  /** The model's name: the owner's only. */
  label: string | null;
  /** What finding who speaks has cost this person this allowance period (a guest's spend line). */
  cast_spent?: number;
  /** The highest cap the server takes for the asked way: what that run spent and holds plus what is left; null: none. */
  cap_max?: number | null;
  /** The same, for each way (a sample and marking the chosen chapters are each their own run). */
  cap_max_by_mode?: Record<string, number | null>;
  /** Who the book's text is sent to ("Anthropic's Claude"): the privacy line names it. */
  sent_to?: string;
}

/** A voice the owner kept in a provider account (Fish), shared with every guest or not. */
export interface KeptVoice {
  id: string;
  name: string;
  shared: boolean;
}
