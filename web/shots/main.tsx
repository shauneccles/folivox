/**
 * The Wave 2 screens with fixed data, for headless screenshots (docs/superpowers/specs/2026-12-01-ux-wave2-mockups/
 * built/shoot.py). Served by `npm run dev` at /shots/?scene=<name>; never part of the built studio. The data is
 * made up, from public-domain books (the Odyssey after Butler, Alice).
 */
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@ui-sdk/react/preferences";
import { ApiProvider, type Api } from "../src/api/client";
import type { Audit, EngineCaps, Entry, Me, Place, Remake, SayChips, SayChoice, SoundChoice, ToneTag, WordItem, WordUses } from "../src/api/types";
import { PersonEditor } from "../src/owner/PersonEditor";
import { Queue } from "../src/owner/Queue";
import { VoiceCheck } from "../src/owner/VoiceCheck";
import { colorScheme } from "../src/shell/scheme";
import { MeContext } from "../src/shell/useMe";
import { Audiobooks } from "../src/studio/Audiobooks";
import { EngineChange } from "../src/studio/EngineChange";
import { ListenSheet } from "../src/studio/ListenSheet";
import { MakeStep } from "../src/studio/MakeStep";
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

// Hear it in the book: Telemachus in the Odyssey (after Butler); the choices and syllables are what the studio's
// modules offer for the name (folivox.text.candidates and readings), the sounds never shown
const USES: WordUses = {
  total: 14,
  uses: [
    { id: "c0.b3.0", chapter: 0, lead: "", before: "Then ", word: "Telemachus",
      after: " rose from his seat, for he was eager to speak, and stood in the middle of the assembly." },
    { id: "c0.b9.0", chapter: 0, lead: "Minerva answered.", before: "“", word: "Telemachus",
      after: ", there will be no lack of wit in you hereafter.”" },
    { id: "c1.b2.40", chapter: 1, lead: "", before: "So ", word: "Telemachus",
      after: " went down to the ship with the old woman's blessing." },
  ],
  choose_in: "c0.b3.0",
};
const CHOICES: SayChoice[] = [
  { say: "teh-lih-ma-chuhs", phonemes: "T EH1 L IH0 M AE0 CH AH0 S", hint: "teh rhymes with red", loud: "teh" },
  { say: "tih-leh-muh-kuhs", phonemes: "T IH0 L EH1 M AH0 K AH0 S", hint: "leh rhymes with bed", loud: "leh" },
  { say: "tih-leh-muh-kuhs", phonemes: "T IH1 L EH0 M AH0 K AH0 S", hint: "", loud: "tih" },
];
const SOUNDS: SoundChoice[] = [["ah", "AA", "father"], ["a", "AE", "cat"], ["ay", "EY", "day"], ["e", "EH", "bed"],
  ["ee", "IY", "see"], ["i", "IH", "sit"], ["eye", "AY", "my"], ["oh", "OW", "go"], ["uh", "AH", "cup"]]
  .map(([say, value, as_in]) => ({ say: say!, value: value!, as_in: as_in! }));
const CHIPS: SayChips = {
  syllables: [["tih", "IH"], ["leh", "EH"], ["muh", "AH"], ["kuhs", "AH"]].map(([text, vowel]) => ({ text: text!, vowel: vowel!, sounds: SOUNDS })),
  stress: 1, say: "tih-leh-muh-kuhs", phonemes: "T IH0 L EH1 M AH0 K AH0 S", hint: "",
};
const INBOOK_WORDS: WordItem[] = [
  { word: "Telemachus", count: 14, say: "", from: null, heard: false,
    listen: [{ job: "j1", key: "k1", chapter: 1, fragment: 4, score: -1.6, entry: "e1", title: "The Odyssey · Book I" }] },
  { word: "Penelope", count: 9, say: "puh-nel-uh-pee", from: "yours", heard: true, tuned: true, phonemes: "P AH0 N EH1 L AH0 P IY0" },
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
  // Hear it in the book: a word is the door to its sentences, Which sounds right? and Fine-tune
  inbook: () => (
    <ApiProvider api={api({
      words: async () => ({ words: INBOOK_WORDS, more: 0, lang: "en", clip_usd: 0, person: { id: "g1", name: "Gina" } }),
      wordUses: async () => USES,
      wordChoices: async () => ({ choices: CHOICES }),
      wordMore: async () => ({ choices: CHOICES }),
      wordChips: async () => CHIPS,
      wordBuild: async () => CHIPS,
      clip: async () => ({ clip_id: "c", state: "done", url: "#" }),
    })}>
      <Page title="Voice">
        <WordsToCheck bookId="b1" engine="cosyvoice3" voice="bella" me={GUEST} pollMs={60_000} />
      </Page>
    </ApiProvider>
  ),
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

// ---- Fish S2 Pro for guests (2026-12-02): the licence a guest accepts once, Built with Fish Audio ----------------------
const S2: EngineCaps = { ...FISH, label: "Fish S2 Pro", voice_kinds: ["recorded", "designed"], attribution: "Built with Fish Audio",
  guests: "guest-with-terms", terms: { id: "fish-research", accepted: false } };
const DRAMA: EngineCaps = { ...S2, name: "fish-drama3", label: "Fish Drama 3", terms: { id: "fish-community", accepted: false } };
const S2_GUEST: Me = { ...GUEST, engines: [{ ...COSY, guests: "guest-usable", attribution: null, terms: null }, S2, DRAMA], default_engine: "fish-s2" };
// the start of the licence's own text (Fish Audio Research License, 2026-03-07, as the catalog pins it)
const LICENCE_TEXT = "# FISH AUDIO RESEARCH LICENSE AGREEMENT\n\n**Last Updated: March 7, 2026**\n\n## I. INTRODUCTION\n\nThis Agreement applies to any individual person or entity (\"You\", \"Your\" or \"Licensee\") that uses or distributes any portion or element of the Fish Audio Materials or Derivative Works thereof for any Research, Non-Commercial, or Commercial purpose. Capitalized terms not otherwise defined herein are defined in Section V below.\n\nThis Agreement is intended to allow research and non-commercial uses of the Materials free of charge. Any Commercial use of the Materials requires a separate license from Fish Audio.\n\nBy clicking \"I Accept\" or by using, distributing, or accessing any portion or element of the Fish Audio Materials or Derivative Works, You agree that You have read, understood and are bound by the terms of this Agreement. If You are acting on behalf of a company, organization or other entity, then \"You\" includes you and that entity, and You agree that You: (i) are an authorized representative of such entity with the authority to bind such entity to this Agreement, and (ii) You agree to the terms of this Agreement on that entity's behalf.\n\n## II. RESEARCH & NON-COMMERCIAL USE LICENSE\n\nSubject to the terms of this Agreement, Fish Audio grants You a non-exclusive, worldwide, non-transferable, non-sublicensable, revocable and royalty-free limited license under Fish Audio's intellectual property or other rights owned by Fish Audio embodied in the Fish Audio Materials to use, reproduce, distribute, and create Derivative Works of, and make modifications to, the Fish Audio Materials for any Research or Non-Commercial Purpose.\n\n\"Research Purpose\" means academic or scientific advancement, and in each case, is not primarily intended for commercial advantage or monetary compensation to You or others.\n\n\"Non-Commercial Purpose\" means any purpose other than a Research Purpose that is not\n\n…";
const TERMS_API = {
  terms: async () => ({ id: "fish-research", name: "Fish Audio Research License", version: "2026-03-07", sha256: "aa7d92",
    readers: ["Fish S2 Pro"], text: LICENCE_TEXT, attribution: "Built with Fish Audio", page: "", accepted: false, accepted_at: null,
    notice: "This model is licensed under the Fish Audio Research License, Copyright © 39 AI, INC. All Rights Reserved." }),
  acceptTerms: async () => ({ id: "fish-research", accepted: true, accepted_at: "2026-12-02T09:00:00Z" }),
};
const s2plan = { chapters: [1], engine: "fish-s2", voice: "grandad", options: {} };

scenes.s2guest = () => (
  <ApiProvider api={api({
    ...TERMS_API,
    preflight: async () => ({ estimate: { seconds: 2040, usd: 0 }, problems: [{ code: "terms_needed", blocking: true, fix: "read_terms",
      message: "Before your first book with this reader, read its terms and accept them." }] }),
  })}>
    <Page me={S2_GUEST} title="Make an audiobook">
      <section className="rounded-lg border border-border bg-card p-4">
        <EngineChange engines={S2_GUEST.engines} left={5} engine="fish-s2" onEngine={() => {}} />
      </section>
      <div className="mt-3">
        <MakeStep me={S2_GUEST} bookId="b1" chapters={[1]} engine="fish-s2" voice="grandad" voiceName="Grandad" onFix={() => {}} pollMs={60_000} />
      </div>
    </Page>
  </ApiProvider>
);

scenes.s2done = () => {
  const entries = [entry({ id: "e1", label: "The Odyssey · Book I", plan: s2plan }), entry({ id: "e2", label: "Through the Looking-Glass",
    created: NOW - 7200, plan: { ...s2plan, engine: "cosyvoice3", voice: "bella" } })];
  return (
    <ApiProvider api={api({ ...TERMS_API, jobs: async () => entries, preflight: async () => ({ estimate: { seconds: 2040, usd: 0 }, problems: [] }) })}>
      <Page me={{ ...S2_GUEST, engines: S2_GUEST.engines.map((e) => ({ ...e, terms: e.terms ? { ...e.terms, accepted: true } : null })) }}>
        <MakeStep me={S2_GUEST} bookId="b1" chapters={[1]} engine="fish-s2" voice="grandad" voiceName="Grandad" onFix={() => {}} pollMs={60_000} />
      </Page>
    </ApiProvider>
  );
};

scenes.s2people = () => (
  <ApiProvider api={api({ voices: async () => [{ id: "bella", name: "Bella", gender: "f", lang: "en", kind: "bundled", mine: false, shared: false,
    usable: true, reason: null, person: null, peaks: [], seconds: 3 }] })}>
    <Page me={OWNER} title="Edit Gina">
      <PersonEditor engines={[{ ...COSY, guests: "guest-usable" }, { ...S2, terms: null }, { ...DRAMA, terms: null },
        { ...COSY, name: "openai", label: "OpenAI online — paid", local: false, paid: true, guests: "guest-usable" }]}
        personId="g1" value={{ engines: ["cosyvoice3", "fish-s2"], default_engine: "fish-s2", default_voice: "bella", may_design: false,
          allowance_usd: 5, allowance_period: "month", deliver_abs: false }} onSave={async () => {}} />
    </Page>
  </ApiProvider>
);

const scene = new URLSearchParams(location.search).get("scene") ?? "library";
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Preferences preferences={[colorScheme]}>{(scenes[scene] ?? scenes.library!)()}</Preferences>
  </StrictMode>,
);
