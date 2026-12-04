import { createContext, createElement, useContext, useMemo, useState, type ReactNode } from "react";
import type {
  Audit, Book, BookChapters, BookMeta, CheckReport, CoverKind, CheckState, ClipBody, ClipState, DesignBody, DesignEstimate, Draft, Entry, Estimate,
  Invited, JobEvent, KeptReader, Me, Person, ReaderPick, Places, PlanBody, ImportResult, Problem, Pronounce, Remake, Rerender, Template, TagLine, TagVocabulary, ToneList, ToneModel, ToneModelState, TonePlace, TryLine,
  SayChips, SayChoice, Terms, Voice, WordList, WordSaved, WordUses, BookVoices, Cast, CastCharacter, CastEstimate, CastPlace, CastRunState, Gender, KeptVoice,
  QaLevel, StressMode,
} from "./types";
import { copy } from "../copy";

/** The server ended the session (HTTP 401). */
export class Unauthorized extends Error {
  constructor() {
    super("unauthorized");
    this.name = "Unauthorized";
  }
}

/** The server refused to start the work (HTTP 422) and says every reason. */
export class Blocked extends Error {
  readonly problems: Problem[];
  /** The rest of the refusal's body (a paid retake's `usd` and `reader`). */
  readonly detail: Record<string, unknown>;
  constructor(problems: Problem[], detail: Record<string, unknown> = {}) {
    super("blocked");
    this.name = "Blocked";
    this.problems = problems;
    this.detail = detail;
  }
}

/** Any other refusal; `message` is the server's own sentence when `said`, else the page's general one (never an
 *  "HTTP 502"). */
export class ApiFailure extends Error {
  readonly status: number;
  readonly said: boolean;
  constructor(message: string, status: number, said = true) {
    super(message);
    this.name = "ApiFailure";
    this.status = status;
    this.said = said;
  }
}

export interface Api {
  me(): Promise<Me>;
  // the owner's
  people(): Promise<Person[]>;
  invite(name: string): Promise<Invited>;
  relink(personId: string): Promise<{ link: string }>;
  updatePerson(personId: string, changes: Partial<Template> & { name?: string }): Promise<Person>;
  revoke(personId: string): Promise<Person>;
  template(): Promise<Template>;
  putTemplate(changes: Partial<Template>): Promise<Template>;
  queue(): Promise<Entry[]>;
  /** A reader's licence as the studio serves it, for a guest to read before their first book with it. */
  terms(licenceId: string): Promise<Terms>;
  /** The guest accepts the licence text they were shown (its sha256). */
  acceptTerms(licenceId: string, sha256: string): Promise<{ id: string; accepted: boolean; accepted_at: string }>;
  /** The readers kept ready on the graphics card (owner only). */
  warm(): Promise<KeptReader[]>;
  /** Free it now: the kept readers are stopped; answers how many. */
  freeWarm(): Promise<number>;
  // books
  books(): Promise<Book[]>;
  book(bookId: string): Promise<Book>;
  chapters(bookId: string): Promise<BookChapters>;
  uploadBook(file: File): Promise<Book>;
  pasteText(text: string, title?: string): Promise<Book>;
  deleteBook(bookId: string): Promise<void>;
  /** The book's details as saved, and the book's own. */
  bookDetails(bookId: string): Promise<{ meta: BookMeta; defaults: BookMeta }>;
  /** Saves some of the book's details, or puts back the book's own; answers them as they now stand. */
  putBookMeta(bookId: string, changes: Partial<BookMeta> | { reset: true }): Promise<{ meta: BookMeta; defaults: BookMeta }>;
  /** Sets the audiobook's cover: an image, the book's own, or none. Takes effect at once. */
  putCover(bookId: string, image: File | "book" | "none"): Promise<{ cover: CoverKind }>;
  /** The cover's address; `stamp` makes a changed cover load again. */
  coverUrl(bookId: string, stamp: number): string;
  /** Saves the book's split and language; answers its chapters at the saved split. */
  /** `chosen`: the chapters chosen now, carried to the new split in the answer (`chosen`, `grew`). */
  /** `takes` and `qa_level`: the owner's checks for the book (null: the render's own). */
  putBookSettings(bookId: string, changes: { depth?: number; lang?: string; chosen?: number[]; voices?: BookVoices;
    takes?: number | null; qa_level?: QaLevel | null; stress?: StressMode | null;
    engine?: string | null; voice?: string | null; speed?: number | null }): Promise<BookChapters>;
  /** The book's cast; `engine`: the reader whose limits the warnings name. */
  cast(bookId: string, engine: string): Promise<Cast>;
  /** A character's voice, name, gender or age; the answer's warning is the reader's, as cast() says it. */
  patchCharacter(bookId: string, speaker: number, changes: { voice?: string; name?: string; gender?: Gender; age?: string }, engine: string): Promise<CastCharacter>;
  patchEveryoneElse(bookId: string, voice: string): Promise<Cast["everyone_else"]>;
  castEstimate(bookId: string, mode: "preview" | "best", chapters: number[]): Promise<CastEstimate>;
  startCast(bookId: string, body: { mode: "preview" | "best"; chapters: number[]; batch: boolean; max_cost: number }): Promise<void>;
  castState(bookId: string): Promise<CastRunState>;
  stopCast(bookId: string): Promise<void>;
  keptVoices(engine: string): Promise<KeptVoice[]>;
  /** The book's places to check, in book order. */
  castPlaces(bookId: string): Promise<CastPlace[]>;
  /** Settles a place: it sounds right, or a part's speaker; answers the places left. */
  settlePlace(bookId: string, body: { chapter: number; b: number; action: "fine" } | { chapter: number; b: number; speakers: number[] }): Promise<CastPlace[]>;
  getPronounce(bookId: string): Promise<Pronounce>;
  putPronounce(bookId: string, text: string): Promise<Pronounce>;
  /** The names the book needs the reader to get right; `all` lifts the cap on how many come. */
  words(bookId: string, engine: string, all?: boolean): Promise<WordList>;
  /** Keeps how a word is said ("" removes it), in the person's own list or the book's. */
  putWord(bookId: string, word: string, say: string, scope: "yours" | "book", phonemes?: string): Promise<WordSaved>;
  /** Up to 3 sentences of the book that use the word, and how many do. */
  wordUses(bookId: string, word: string): Promise<WordUses>;
  /** The first ways to say the word to choose from by ear (after "as written"). */
  /** `now`: how the saved way sounds (a pick by ear), never offered again. */
  wordChoices(bookId: string, word: string, now?: string): Promise<{ choices: SayChoice[] }>;
  /** Ways near `pick` (null: as written) not yet `heard`. */
  wordMore(bookId: string, word: string, pick: string | null, heard: string[]): Promise<{ choices: SayChoice[] }>;
  /** A way to say the word as syllables (null: as written). */
  wordChips(bookId: string, word: string, phonemes: string | null): Promise<SayChips>;
  /** The syllables with the loud one and a syllable's sound changed. */
  wordBuild(bookId: string, word: string, phonemes: string, stress: number, vowels: Record<number, string>): Promise<SayChips>;
  /** Where the person's own word list downloads from (an href); the book's language names a PLS file's. `person`: the
   *  owner asks for someone else's list. */
  wordsExport(format: "csv" | "pls", bookId?: string, person?: string): string;
  /** Loads a CSV or PLS file into the person's list (`person`: the owner loads into someone else's); `replace` takes
   *  the file's way for words already there. */
  importWords(file: File, replace: boolean, person?: string): Promise<ImportResult>;
  /** Asks for one word spoken. Throws Blocked, with the server's problems, when refused; any other refusal is an
   *  ApiFailure with its status (429 when asked too often). */
  clip(body: ClipBody): Promise<ClipState>;
  /** The studio's pick of reader for the book in this voice, the readers to compare and the line they read. */
  readers(bookId: string, voice: string): Promise<ReaderPick>;
  /** The owner's: the order the studio picks readers in. */
  readerOrder(): Promise<string[]>;
  putReaderOrder(order: string[]): Promise<string[]>;
  /** A chapter's expression tags and suggestions, and whether `engine` uses each. */
  tones(bookId: string, chapter: number, engine: string): Promise<ToneList>;
  /** Proposes tags for a chapter by rules (on this machine); answers how many are new. */
  suggestTones(bookId: string, chapter: number): Promise<{ added: number }>;
  /** The book's model for a chapter's tags (the book's owner only): its name, price and why it can't run. */
  tonesModel(bookId: string, chapter: number): Promise<ToneModel>;
  /** Starts the book's model on a chapter. Throws Blocked (over_cap) when it would cost more than is left. */
  startTonesModel(bookId: string, chapter: number): Promise<void>;
  tonesModelState(bookId: string): Promise<ToneModelState>;
  cancelTonesModel(bookId: string): Promise<void>;
  /** Uses a suggestion, turns one down, puts a tag in (for `engine`, which must take it), or takes one out. */
  toneAction(bookId: string, action: "accept" | "dismiss" | "add" | "remove", place: TonePlace & { engine?: string }): Promise<{ ok: boolean }>;
  /** The tags a reader acts on, grouped, and whether it takes free words. */
  tagVocabulary(engine: string): Promise<TagVocabulary>;
  /** Sentences of a chapter with every word of `q`, at most 8. */
  tagLines(bookId: string, chapter: number, q: string): Promise<{ lines: TagLine[] }>;
  clipState(clipId: string): Promise<ClipState>;
  cancelClip(clipId: string): Promise<ClipState>;
  // jobs
  preflight(plan: PlanBody): Promise<{ problems: Problem[]; estimate: Estimate }>;
  /** Throws Blocked, with the server's problems, when the server will not start it. */
  submitJob(plan: PlanBody): Promise<Entry>;
  jobs(): Promise<Entry[]>;
  cancelJob(entryId: string): Promise<Entry>;
  /** Forgets an ended entry (done, failed or stopped); a live one is refused. */
  removeJob(entryId: string): Promise<void>;
  /** Submits an ended entry's plan again, as a new entry; a paid one needs `confirmCost`, the person's consent to this
   *  spend. Throws Blocked, with the server's problems, when refused. */
  againJob(entryId: string, confirmCost?: boolean): Promise<Entry>;
  /** A finished render's places to listen to. */
  listen(entryId: string): Promise<Places>;
  /** One part's own take, as an audio element's src. */
  listenAudio(entryId: string, key: string): string;
  /** The person says the place sounds right: it is not asked about again. */
  soundsRight(entryId: string, key: string, word: string): Promise<void>;
  /** Makes those parts again with new seeds; answers the queued re-make (or, `after_remake`, the book's entry: it
   *  waits for the book's running re-make). A paid reader refuses (Blocked, `confirm_cost`) until `confirm`. */
  retake(entryId: string, keys: string[], confirm?: boolean): Promise<Entry & { after_remake?: boolean }>;
  /** The person's automatic re-makes. */
  remakes(): Promise<Remake[]>;
  remakeAction(remakeId: string, action: "undo" | "cancel" | "confirm"): Promise<void>;
  /** That job's own finished audio, as a link's href: the m4b, or a zip of its mp3s. */
  jobDownload(entryId: string): string;
  /** One chapter of a job's audio, as an audio element's src. */
  jobChapter(entryId: string, n: number): string;
  /**
   * The job's events as they arrive; returns the unsubscribe. `onEnd` runs when the stream closes for good: the
   * entry has not started yet (the server answers 409), or the job is over.
   */
  events(entryId: string, onEvent: (event: JobEvent) => void, onEnd?: () => void, opts?: { log?: boolean }): () => void;
  // voices
  voices(engine?: string): Promise<Voice[]>;
  createVoice(form: FormData): Promise<Voice & { warnings: string[] }>;
  /** The owner's own voices (recorded or designed), the ones that can be shared. */
  ownVoices(): Promise<Voice[]>;
  /** The owner shares a voice with every guest, or stops. */
  shareVoice(voiceId: string, shared: boolean): Promise<Voice>;
  renameVoice(voiceId: string, name: string): Promise<Voice>;
  deleteVoice(voiceId: string): Promise<void>;
  /** A voice's sample, as an audio element's src. */
  voiceSample(voiceId: string): string;
  designEstimate(body: DesignBody): Promise<DesignEstimate>;
  design(body: DesignBody): Promise<Entry>;
  /** One candidate of a voice made from a description, as an audio element's src. */
  designTake(entryId: string, i: number): string;
  keepDesign(entryId: string, take: number, name: string, gender?: string): Promise<Voice>;
  // the recording check
  /** Checks a recording before it is a voice (file, transcript, lang, engine); its token goes with Add as `check`. */
  checkDraft(form: FormData): Promise<Draft>;
  draft(token: string): Promise<CheckState>;
  /** A draft's test line or part ("now-0", "w-…", "p-…"), as an audio element's src. */
  draftAudio(token: string, name: string): string;
  /** The typed words with the chosen differences (their numbers in the report) taken from what was heard. */
  draftTranscript(token: string, use: number[]): Promise<{ transcript: string }>;
  /** A test line made with the choices: a part of the file (`window`) and words. */
  tryDraft(token: string, body: { transcript: string; window: string | null }): Promise<TryLine>;
  tryState(token: string, clipId: string): Promise<TryLine>;
  tryAudio(token: string, clipId: string): string;
  voiceCheck(voiceId: string): Promise<CheckState>;
  checkAudio(voiceId: string, name: string): string;
  /** `proposalId` "all": every open one. Answers the changed voice and the books that could be made again. */
  acceptProposal(voiceId: string, proposalId: string): Promise<{ voice: Voice; rerender: Rerender }>;
  dismissProposal(voiceId: string, proposalId: string): Promise<{ report: CheckReport }>;
  /** Queues the books again with the voice; a paid reader needs `confirmCost`. */
  rerender(voiceId: string, bookIds: string[], confirmCost: boolean): Promise<{ jobs: Partial<Entry>[]; problems: Record<string, Problem[]> }>;
  /** The owner's: every recorded voice's check. */
  audit(): Promise<Audit>;
  startAudit(again: boolean): Promise<{ queued: number }>;
}

const V2 = "/api/v2";

export function httpApi(fetchFn: typeof fetch = (...a) => fetch(...a)): Api {
  async function call<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
    const { json, ...rest } = init ?? {};
    const headers = new Headers(rest.headers);
    if (json !== undefined) {
      headers.set("Content-Type", "application/json");
      rest.body = JSON.stringify(json);
    }
    const res = await fetchFn(V2 + path, { ...rest, headers });
    if (res.ok) return (await res.json()) as T;
    let body: { error?: string; problems?: Problem[] } = {};
    try {
      body = await res.json();
    } catch {
      /* not JSON: the status says enough */
    }
    if (res.status === 401) throw new Unauthorized();
    if (res.status === 422 && Array.isArray(body.problems)) throw new Blocked(body.problems, body as Record<string, unknown>);
    if (typeof body.error === "string") throw new ApiFailure(body.error, res.status);
    throw new ApiFailure(copy.somethingWentWrong, res.status, false); // no words from the server: a proxy's page, a crash
  }
  const send = (method: string, json?: unknown) => ({ method, json });
  const id = encodeURIComponent;

  return {
    me: () => call("/me"),
    people: () => call("/people"),
    invite: (name) => call("/people", send("POST", { name })),
    relink: (pid) => call(`/people/${id(pid)}/link`, send("POST")),
    updatePerson: (pid, changes) => call(`/people/${id(pid)}`, send("PATCH", changes)),
    revoke: (pid) => call(`/people/${id(pid)}`, send("DELETE")),
    template: () => call("/people/template"),
    putTemplate: (changes) => call("/people/template", send("PUT", changes)),
    queue: async () => (await call<{ jobs: Entry[] }>("/queue")).jobs,
    terms: (lid) => call(`/terms/${id(lid)}`),
    acceptTerms: (lid, sha256) => call(`/terms/${id(lid)}`, send("POST", { sha256 })),
    warm: async () => (await call<{ kept: KeptReader[] }>("/warm")).kept,
    freeWarm: async () => (await call<{ freed: number }>("/warm/free", send("POST"))).freed,
    books: async () => (await call<{ books: Book[] }>("/books")).books,
    book: (bid) => call(`/books/${id(bid)}`),
    chapters: (bid) => call(`/books/${id(bid)}/chapters`),
    uploadBook: (file) => {
      const form = new FormData();
      form.append("file", file);
      return call("/books", { method: "POST", body: form });
    },
    pasteText: (text, title) => call("/books/text", send("POST", title ? { text, title } : { text })),
    deleteBook: async (bid) => {
      await call(`/books/${id(bid)}`, send("DELETE"));
    },
    bookDetails: (bid) => call(`/books/${id(bid)}/meta`),
    putBookMeta: (bid, changes) => call(`/books/${id(bid)}/meta`, send("PUT", changes)),
    putCover: (bid, image) => {
      if (typeof image === "string") return call(`/books/${id(bid)}/cover`, send("PUT", { mode: image }));
      const form = new FormData();
      form.append("file", image);
      return call(`/books/${id(bid)}/cover`, { method: "PUT", body: form });
    },
    coverUrl: (bid, stamp) => `${V2}/books/${id(bid)}/cover?v=${stamp}`,
    putBookSettings: (bid, changes) => call(`/books/${id(bid)}/settings`, send("PUT", changes)),
    cast: (bid, engine) => call(`/books/${id(bid)}/cast?engine=${id(engine)}`),
    patchCharacter: (bid, sp, changes, engine) => call(`/books/${id(bid)}/cast/${sp}?engine=${id(engine)}`, send("PATCH", changes)),
    patchEveryoneElse: (bid, voice) => call(`/books/${id(bid)}/cast/everyone-else`, send("PATCH", { voice })),
    castEstimate: (bid, mode, chapters) => call(`/books/${id(bid)}/cast/run?mode=${mode}&chapters=${chapters.join(",")}`),
    startCast: async (bid, body) => { await call(`/books/${id(bid)}/cast/run`, send("POST", body)); },
    castState: (bid) => call(`/books/${id(bid)}/cast/run/state`),
    stopCast: async (bid) => { await call(`/books/${id(bid)}/cast/run/cancel`, send("POST")); },
    castPlaces: async (bid) => (await call<{ places: CastPlace[] }>(`/books/${id(bid)}/cast/doubts`)).places,
    settlePlace: async (bid, body) => (await call<{ places: CastPlace[] }>(`/books/${id(bid)}/cast/doubts`, send("POST", body))).places,
    keptVoices: async (engine) => (await call<{ voices: KeptVoice[] }>(`/kept-voices?engine=${id(engine)}`)).voices,
    getPronounce: (bid) => call(`/books/${id(bid)}/pronounce`),
    putPronounce: (bid, text) => call(`/books/${id(bid)}/pronounce`, send("PUT", { text })),
    words: (bid, engine, all) => call(`/books/${id(bid)}/words?engine=${id(engine)}${all ? "&all=1" : ""}`),
    putWord: (bid, word, say, scope, phonemes) =>
      call(`/books/${id(bid)}/words/${id(word)}`, send("PUT", phonemes ? { say, scope, phonemes } : { say, scope })),
    wordUses: (bid, word) => call(`/books/${id(bid)}/words/${id(word)}/uses`),
    wordChoices: (bid, word, now) => call(`/books/${id(bid)}/words/${id(word)}/choices${now ? `?now=${encodeURIComponent(now)}` : ""}`),
    wordMore: (bid, word, pick, heard) => call(`/books/${id(bid)}/words/${id(word)}/more`, send("POST", { pick, heard })),
    wordChips: (bid, word, phonemes) => call(`/books/${id(bid)}/words/${id(word)}/chips`, send("POST", { phonemes })),
    wordBuild: (bid, word, phonemes, stress, vowels) =>
      call(`/books/${id(bid)}/words/${id(word)}/build`, send("POST", { phonemes, stress, vowels, consonants: {} })),
    wordsExport: (format, bid, person) =>
      `${V2}/words/export?format=${format}${bid ? `&book_id=${id(bid)}` : ""}${person ? `&person=${id(person)}` : ""}`,
    importWords: (file, replace, person) => {
      const form = new FormData();
      form.append("file", file);
      form.append("replace", String(replace));
      return call(person ? `/words/import?person=${id(person)}` : "/words/import", { method: "POST", body: form });
    },
    clip: (body) => call("/clips", send("POST", body)),
    readers: (bid, voice) => call(`/books/${id(bid)}/readers?voice=${id(voice)}`),
    readerOrder: async () => (await call<{ order: string[] }>("/readers/order")).order,
    putReaderOrder: async (order) => (await call<{ order: string[] }>("/readers/order", send("PUT", { order }))).order,
    tones: (bid, chapter, engine) => call(`/books/${id(bid)}/tags?chapter=${chapter}&engine=${id(engine)}`),
    suggestTones: (bid, chapter) => call(`/books/${id(bid)}/tags/suggest`, send("POST", { chapter })),
    tonesModel: (bid, chapter) => call(`/books/${id(bid)}/tags/model?chapter=${chapter}`),
    startTonesModel: async (bid, chapter) => {
      await call(`/books/${id(bid)}/tags/model`, send("POST", { chapter }));
    },
    tonesModelState: (bid) => call(`/books/${id(bid)}/tags/model/state`),
    cancelTonesModel: async (bid) => {
      await call(`/books/${id(bid)}/tags/model/cancel`, send("POST"));
    },
    tagVocabulary: (engine) => call(`/tags/vocabulary?engine=${id(engine)}`),
    tagLines: (bid, chapter, q) => call(`/books/${id(bid)}/tags/lines?chapter=${chapter}&q=${id(q)}`),
    toneAction: (bid, action, place) => call(`/books/${id(bid)}/tags/${action}`, send("POST", place)),
    clipState: (cid) => call(`/clips/${id(cid)}`),
    cancelClip: (cid) => call(`/clips/${id(cid)}`, send("DELETE")),
    preflight: (plan) => call("/preflight", send("POST", plan)),
    submitJob: (plan) => call("/jobs", send("POST", plan)),
    jobs: async () => (await call<{ jobs: Entry[] }>("/jobs")).jobs,
    cancelJob: (eid) => call(`/jobs/${id(eid)}/cancel`, send("POST")),
    removeJob: async (eid) => {
      await call(`/jobs/${id(eid)}`, send("DELETE"));
    },
    againJob: (eid, confirmCost) => call(`/jobs/${id(eid)}/again`, send("POST", confirmCost ? { confirm_cost: true } : undefined)),
    listen: (eid) => call(`/jobs/${id(eid)}/listen`),
    listenAudio: (eid, key) => `${V2}/jobs/${id(eid)}/listen/${id(key)}/audio`,
    soundsRight: async (eid, key, word) => {
      await call(`/jobs/${id(eid)}/listen/${id(key)}`, send("POST", { word }));
    },
    retake: (eid, keys, confirm) => call(`/jobs/${id(eid)}/retake`, send("POST", confirm ? { keys, confirm_cost: true } : { keys })),
    remakes: async () => (await call<{ remakes: Remake[] }>("/remakes")).remakes,
    remakeAction: async (rid, action) => {
      await call(`/remakes/${id(rid)}/${action}`, send("POST"));
    },
    jobDownload: (eid) => `${V2}/jobs/${id(eid)}/download`,
    jobChapter: (eid, n) => `${V2}/jobs/${id(eid)}/chapters/${n}`,
    events: (eid, onEvent, onEnd, opts) => {
      const source = new EventSource(`${V2}/jobs/${id(eid)}/events${opts?.log ? "?log=1" : ""}`);
      source.onmessage = (m) => {
        let event: JobEvent;
        try {
          event = JSON.parse(m.data) as JobEvent;
        } catch {
          return; // a malformed message is ignored; the stream goes on
        }
        onEvent(event);
      };
      source.onerror = () => {
        if (source.readyState === EventSource.CLOSED) onEnd?.(); // a refusal (409) or the end: never retried
      };
      return () => source.close();
    },
    voices: async (engine) =>
      (await call<{ voices: Voice[] }>(engine ? `/voices?engine=${id(engine)}` : "/voices")).voices,
    ownVoices: async () => (await call<{ voices: Voice[] }>("/voices?own=1")).voices,
    shareVoice: (vid, shared) => call(`/voices/${id(vid)}`, send("PATCH", { shared })),
    createVoice: (form) => call("/voices", { method: "POST", body: form }),
    renameVoice: (vid, name) => call(`/voices/${id(vid)}`, send("PATCH", { name })),
    deleteVoice: async (vid) => {
      await call(`/voices/${id(vid)}`, send("DELETE"));
    },
    voiceSample: (vid) => `${V2}/voices/${id(vid)}/sample`,
    designEstimate: (body) => call("/voices/design/estimate", send("POST", body)),
    design: (body) => call("/voices/design", send("POST", body)),
    designTake: (eid, i) => `${V2}/voices/design/${id(eid)}/takes/${i}`,
    keepDesign: (eid, take, name, gender) =>
      call(`/voices/design/${id(eid)}/keep`, send("POST", gender ? { take, name, gender } : { take, name })),
    checkDraft: (form) => call("/voices/checks", { method: "POST", body: form }),
    draft: (token) => call(`/voices/checks/${id(token)}`),
    draftAudio: (token, name) => `${V2}/voices/checks/${id(token)}/audio/${id(name)}`,
    draftTranscript: (token, use) => call(`/voices/checks/${id(token)}/transcript`, send("POST", { use })),
    tryDraft: (token, body) => call(`/voices/checks/${id(token)}/try`, send("POST", body)),
    tryState: (token, cid) => call(`/voices/checks/${id(token)}/try/${id(cid)}`),
    tryAudio: (token, cid) => `${V2}/voices/checks/${id(token)}/try/${id(cid)}/audio`,
    voiceCheck: (vid) => call(`/voices/${id(vid)}/check`),
    checkAudio: (vid, name) => `${V2}/voices/${id(vid)}/check/audio/${id(name)}`,
    acceptProposal: (vid, pid) => call(`/voices/${id(vid)}/proposals/${id(pid)}/accept`, send("POST")),
    dismissProposal: (vid, pid) => call(`/voices/${id(vid)}/proposals/${id(pid)}/dismiss`, send("POST")),
    rerender: (vid, bookIds, confirmCost) =>
      call(`/voices/${id(vid)}/rerender`, send("POST", confirmCost ? { book_ids: bookIds, confirm_cost: true } : { book_ids: bookIds })),
    audit: () => call("/voices/audit"),
    startAudit: (again) => call("/voices/audit", send("POST", again ? { again: true } : {})),
  };
}

/** The api itself never changes identity when the session ends, so effects that depend on it do not refetch. */
export const ApiContext = createContext<Api | null>(null);
/** True once any call has found the session over; a page shows one notice and stops asking. */
export const EndedContext = createContext<boolean>(false);

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error("ApiProvider is missing");
  return api;
}

/** What went wrong, in words for the person (review M4: the one helper): a blocked request's every reason, the
 *  server's own words when it said some, else `fallback`. */
export function words(e: unknown, fallback: string): string {
  if (e instanceof Blocked) return e.problems.map((p) => p.message).join(" ") || fallback;
  if (e instanceof ApiFailure && e.said) return e.message;
  return fallback;
}

export function useEnded(): boolean {
  return useContext(EndedContext);
}

export function ApiProvider({ api, children }: { api: Api; children: ReactNode }) {
  const [ended, setEnded] = useState(false);
  const watched = useMemo<Api>(() => {
    return new Proxy(api, {
      get(target, key, receiver) {
        const member = Reflect.get(target, key, receiver);
        if (typeof member !== "function") return member;
        return (...args: unknown[]) => {
          const out = member.apply(target, args);
          if (out instanceof Promise) {
            return out.catch((e: unknown) => {
              if (e instanceof Unauthorized) setEnded(true);
              throw e;
            });
          }
          return out;
        };
      },
    });
  }, [api]);
  return createElement(ApiContext.Provider, { value: watched }, createElement(EndedContext.Provider, { value: ended }, children));
}
