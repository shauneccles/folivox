/**
 * The Wave 2 screens with fixed data, for headless screenshots (docs/superpowers/specs/2026-12-01-ux-wave2-mockups/
 * built/shoot.py). Served by `npm run dev` at /shots/?scene=<name>; never part of the built studio. The data is
 * made up, from public-domain books (the Odyssey after Butler, Alice).
 */
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@ui-sdk/react/preferences";
import { ApiProvider, type Api } from "../src/api/client";
import type { Audit, EngineCaps, Entry, Me, Place, Remake, ToneTag, WordItem } from "../src/api/types";
import { Queue } from "../src/owner/Queue";
import { VoiceCheck } from "../src/owner/VoiceCheck";
import { colorScheme } from "../src/shell/scheme";
import { MeContext } from "../src/shell/useMe";
import { Audiobooks } from "../src/studio/Audiobooks";
import { ListenSheet } from "../src/studio/ListenSheet";
import { RemakeStrip } from "../src/studio/RemakeStrip";
import { Tones } from "../src/studio/Tones";
import { WordsToCheck } from "../src/studio/WordsToCheck";
import { remakeStore } from "../src/studio/useRemakes";
import "../src/styles.css";

const COSY: EngineCaps = {
  name: "cosyvoice3", label: "CosyVoice 3", local: true, paid: false, voice_kinds: ["bundled", "recorded"], speed: true,
  device: true, quality_check: true, ready: true, why: null,
};
const FISH: EngineCaps = { ...COSY, name: "fish-s2", label: "Fish S2 Pro", speed: false };
const GUEST: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [COSY, FISH], default_engine: "cosyvoice3", default_voice: "bella",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "month", left: 5 },
};
const OWNER: Me = { ...GUEST, id: "owner", name: "Olly", role: "owner", allowance: { usd: 0, period: "once", left: null } };
const NOW = Date.now() / 1000;
const plan = { chapters: [1], engine: "cosyvoice3", voice: "bella", options: {} };
const entry = (over: Partial<Entry>): Entry => ({
  id: "e1", pid: "g1", kind: "render", label: "The Odyssey · Book I", book_id: "b1", created: NOW - 3600, state: "done",
  job_id: "j1", error: null, person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, plan,
  ...over,
});
const job = (done: number, total: number) => ({ id: "j", kind: "render", book_id: "b1", state: "running", result: null, error: null,
  done_chars: done, total_chars: total }) as unknown as Entry["job"];

const PLACES: Place[] = [
  { kind: "name", key: "aaaaaaaaaaaaaaaa", chapter: 1, minute: 4, before: "Then ", word: "Telemachus",
    after: " rose from his seat, for he was eager to speak, and stood in the middle of the assembly.", say: "tel-em-a-kus",
    heard: null, book_word: null, tries: 1, gone: false, parts: 14, stored: "tel-em-uh-kus", stored_plain: "tel-em-uh-kus", from: "yours" },
  { kind: "word", key: "bbbbbbbbbbbbbbbb", chapter: 1, minute: 11, before: "The house stood high on the ", word: "hill",
    after: " above the harbour, where the ships lay at anchor.", say: "", heard: "hall", book_word: "hill", tries: 3, gone: false },
];
const remake = (over: Partial<Remake>): Remake => ({
  id: "r1", word: "Telemachus", say: "tel-em-uh-kus", before: "tel-em-a-kus", state: "soon", book_id: "b1", scope: "yours",
  books: [{ title: "The Odyssey · Book I", parts: 14, entry_id: "e1", book_id: "b1" }], due: NOW + 7, left: 7, settle: 10, usd: null,
  reader: "CosyVoice 3", done: 0, total: 14, position: null, again: false, set_aside: 0, entries: [], ...over,
});

function api(extra: Record<string, unknown>): Api {
  return {
    me: async () => GUEST,
    jobs: async () => [],
    events: () => () => {},
    jobDownload: (id: string) => `#${id}`,
    remakes: async () => remakeStore.get(),
    remakeAction: async () => undefined,
    listen: async () => ({ places: PLACES, owner_details: null }),
    listenAudio: () => "",
    clip: async () => ({ clip_id: "c", state: "waiting" }),
    clipState: async () => ({ clip_id: "c", state: "waiting" }),
    cancelClip: async () => ({ clip_id: "c", state: "cancelled" }),
    putWord: async (_b: string, word: string, say: string) => ({ word, say, count: 14, from: "yours", heard: true, warnings: [], remake: null }),
    wordsExport: () => "#",
    ...extra,
  } as unknown as Api;
}

function Page({ children, me = GUEST, title }: { children: ReactNode; me?: Me; title?: string }) {
  return (
    <MeContext.Provider value={me}>
      <main className="mx-auto max-w-[760px] px-4 py-6">
        {title ? <h1 className="mb-4 mt-0 font-serif text-2xl font-medium">{title}</h1> : null}
        {children}
      </main>
    </MeContext.Provider>
  );
}

const WORDS: WordItem[] = [
  { word: "Telemachus", count: 14, say: "tel-em-a-kus", from: "yours", heard: true,
    listen: [{ job: "j1", key: "k1", chapter: 1, fragment: 4, score: -1.6, entry: "e1", title: "The Odyssey · Book I" },
      { job: "j1", key: "k2", chapter: 2, fragment: 9, score: -1.2, entry: "e1", title: "The Odyssey · Book I" }] },
  { word: "Penelope", count: 9, say: "pen-el-oh-pee", from: "yours", heard: true },
  { word: "Eurycleia", count: 3, say: "", from: null, heard: false },
];

const TAGS: ToneTag[] = [
  { chapter: 0, b: 1, at: 1, tag: "angry", state: "suggested", by: "model", why: "“indignantly”", before: "“", after: "I'm not a serpent!” said Alice indignantly.", word: "I'm", used_here: true },
  { chapter: 0, b: 4, at: 0, tag: "whisper", state: "used", by: "", why: "", before: "", after: "“Hush!” said the Rabbit in a low, hurried tone.", word: "Hush", used_here: true },
];

const scenes: Record<string, () => ReactNode> = {
  // Your audiobooks: places to listen to, a re-make inside its book's row, Starting soon, Putting the chapters together
  library: () => {
    const entries = [
      entry({ id: "r", label: "Alice's Adventures in Wonderland", state: "running", job_id: "j2", job: job(2000, 2000), finishing: true }),
      entry({ id: "w", label: "The Odyssey · Book II", state: "waiting", job_id: null, status: "Next in line", prestarted: true, created: NOW - 60 }),
      entry({ id: "e1", listen: 2 }),
      entry({ id: "t", label: "Through the Looking-Glass", created: NOW - 7200 }),
      entry({ id: "t2", label: "Through the Looking-Glass", state: "running", job_id: "j3", job: job(40, 100), remake_of: "t",
        remake: { word: "Jabberwock", say: "jab-er-wok", parts: 6 } }),
    ];
    remakeStore.set([remake({ id: "r2", word: "Jabberwock", say: "jab-er-wok", state: "running", done: 2, total: 6, entries: ["t2"],
      books: [{ title: "Through the Looking-Glass", parts: 6, entry_id: "t" }] })]);
    return (
      <ApiProvider api={api({ jobs: async () => entries })}>
        <Page>
          <Audiobooks entries={entries} onEntry={() => {}} onRemoved={() => {}} onAgain={() => {}} paid={() => false} owner={false} />
        </Page>
      </ApiProvider>
    );
  },
  // the review sheet at a name, with the re-make strip in its footer
  listen: () => {
    const r = remake({});
    remakeStore.set([r]);
    return (
      <ApiProvider api={api({})}>
        <Page title="Your audiobooks">
          <ListenSheet entry={entry({ listen: 2 })} open onOpenChange={() => {}} footer={<RemakeStrip item={r} />} />
        </Page>
      </ApiProvider>
    );
  },
  // Words to check: the Listen pill on a flagged name, a re-make strip under a respelled one
  words: () => {
    remakeStore.set([remake({ id: "r3", word: "Penelope", say: "pen-el-oh-pee", state: "running", done: 4, total: 9, entries: ["x"],
      books: [{ title: "The Odyssey · Book I", parts: 9, entry_id: "e1" }] })]);
    return (
      <ApiProvider api={api({ words: async () => ({ words: WORDS, more: 0, lang: "en", clip_usd: 0, person: { id: "g1", name: "Gina" } }) })}>
        <Page title="Voice">
          <WordsToCheck bookId="b1" engine="cosyvoice3" voice="bella" me={GUEST} pollMs={60_000} />
        </Page>
      </ApiProvider>
    );
  },
  // Tone tags: Suggest with the book's model and its price, a model's suggestion, Add a tag
  tones: () => (
    <ApiProvider api={api({
      tones: async () => ({ chapter: 0, chapters: 3, title: "Down the Rabbit-Hole", stale: false, items: TAGS, person: { id: "g1", name: "Gina" } }),
      tonesModel: async () => ({ label: "Claude Sonnet 5.5", usd: 0.004, left: 0.42, why: null }),
      tonesModelState: async () => ({ state: "idle", message: "" }),
      tagVocabulary: async () => ({ groups: [{ name: "said", tags: ["whisper", "excited", "shouting", "sad"] }, { name: "sounds", tags: ["sigh", "laughing", "chuckle"] }], free: true }),
      tagLines: async () => ({ lines: [
        { b: 1, start: 0, text: "“I'm not a serpent!” said Alice indignantly.", words: ["I'm", "not", "a", "serpent!"].map((word, at) => ({ at, word })) },
        { b: 4, start: 0, text: "“Hush!” said the Rabbit in a low, hurried tone.", words: ["Hush!", "said", "the", "Rabbit"].map((word, at) => ({ at, word })) },
      ] }),
    })}>
      <Page me={{ ...GUEST, default_engine: "fish-s2" }} title="Voice">
        <Tones bookId="b1" engine="fish-s2" voice="bella" me={{ ...GUEST, default_engine: "fish-s2" }} ownBook pollMs={60_000} />
      </Page>
    </ApiProvider>
  ),
  // the owner's Queue: the kept-ready line with Free it now
  queue: () => (
    <ApiProvider api={api({
      me: async () => OWNER,
      queue: async () => [
        entry({ id: "r", label: "Alice's Adventures in Wonderland", state: "running", job_id: "j2", job: job(2000, 2000), finishing: true }),
        entry({ id: "w", label: "The Odyssey · Book II", state: "waiting", job_id: null, status: "Next in line", prestarted: true,
          person: { id: "g2", name: "Hal" }, pid: "g2" }),
      ],
      warm: async () => [{ engine: "fish_audio", label: "Fish S2 Pro", frees_in_s: 470 }],
      freeWarm: async () => 1,
    })}>
      <MeContext.Provider value={OWNER}><Queue pollMs={60_000} /></MeContext.Provider>
    </ApiProvider>
  ),
  // the owner's Voice check page (clip quality)
  voicecheck: () => {
    const lights = (w: "green" | "amber" | "red") => ({ transcript: w, sound: "green" as const, likeness: "green" as const });
    const audit: Audit = {
      checked_at: NOW - 3 * 3600,
      voices: [
        { id: "g2-sam", name: "Sam's voice", person: { id: "g2", name: "Hal" }, state: "done", lights: lights("green"), open: 0, remaking: 3, position: 2 },
        { id: "g1-grandad", name: "Grandad", person: { id: "g1", name: "Gina" }, state: "done", lights: lights("amber"), open: 1, remaking: 0, position: null },
        { id: "owner-me", name: "Olly", person: { id: "owner", name: "Olly" }, state: "done", lights: lights("green"), open: 0, remaking: 0, position: null },
      ],
    };
    return (
      <ApiProvider api={api({ me: async () => OWNER, audit: async () => audit, startAudit: async () => ({ queued: 3 }) })}>
        <MeContext.Provider value={OWNER}><VoiceCheck pollMs={60_000} /></MeContext.Provider>
      </ApiProvider>
    );
  },
};

const scene = new URLSearchParams(location.search).get("scene") ?? "library";
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Preferences preferences={[colorScheme]}>{(scenes[scene] ?? scenes.library!)()}</Preferences>
  </StrictMode>,
);
