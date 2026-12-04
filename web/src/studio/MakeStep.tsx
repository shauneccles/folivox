import { useEffect, useRef, useState } from "react";
import { Blocked, useApi, words } from "../api/client";
import type { BookVoices, Entry, Estimate, Me, PlanBody, Problem, StressMode } from "../api/types";
import { copy } from "../copy";
import { Tick } from "../Tick";
import { button } from "../shell/buttons";
import { JOBS_POLL_MS, mark, useJobs } from "../shell/useJobs";
import { readerName } from "../shell/readers";
import { UNDO_MS } from "../shell/jobs";
import { Audiobooks, type RowFocus } from "./Audiobooks";
import { otherChoices } from "./EngineChange";
import { DEFAULT_CHOICES, MoreOptions, NO_CHECKS, NOTHING_CLEARED, optionsFor, type Checks, type Choices, type Cleared } from "./MoreOptions";
import { Player, type PreviewMade } from "./Player";
import { Problems, type Fix } from "./Problems";
import { OPEN_STEP, StepCard, type StepView } from "./StepCard";
import { TermsSheet } from "./TermsSheet";
import { usePreflight } from "./usePreflight";
import type { VoiceArea } from "./VoiceStep";

type Refused = { render: Problem[] | null; preview: Problem[] | null };
const NONE_REFUSED: Refused = { render: null, preview: null };

/** How often "Your audiobooks" asks the queue how things stand. */
export const POLL_MS = JOBS_POLL_MS;

interface Props {
  me: Me;
  bookId: string | null;
  chapters: number[];
  engine: string;
  voice: string;
  /** The chosen voice's name, for the preview's label. */
  voiceName: string;
  /** The fixes another step carries out: pick_all_chapters, pick_engine, pick_voice, set_language (with its problem). */
  onFix: (fix: Fix, problem: Problem) => void;
  /** What the server reads beside the plan ("en:2", the book's language and split): a change checks again. */
  bookStamp?: string;
  /** The book's saved choice: read by one voice, or by its cast (several voices). */
  bookVoices?: BookVoices;
  /** The owner's checks saved with the book (tries and strictness). */
  bookChecks?: Checks;
  /** The book is the person's own (false: another person's, the owner's All books): only then is a change saved. */
  ownBook?: boolean;
  /** The book's language and its saved Russian reading aids (null: restore ё). */
  lang?: string;
  bookStress?: StressMode | null;
  /** The speed saved with the book (null: none, Normal), and saving a change to it with the person's own book (App's
   *  saveBook, which keeps the open book up to date). */
  bookSpeed?: number | null;
  onSpeed?: (speed: number) => void;
  /** How many voices the book's cast reads with: a book read by its cast says "Make with N voices". */
  castVoices?: number;
  /** Said beside the length when a new split made the chosen chapters hold more than was chosen (review N1). */
  chapterNote?: string;
  /** The reader has no voice it can use: picking a voice cannot help, changing the reader can. */
  noVoices?: boolean;
  /** What the voice step already shows: those messages, and while its list failed the voice problems, aren't repeated. */
  voiceArea?: VoiceArea;
  /** One of the person's jobs ended (done, failed or stopped): what they have left may have changed. */
  onJobEnded?: () => void;
  /** The person accepted a reader's licence: what /me says about their readers changed. */
  onTermsAccepted?: () => void;
  /** A guest's: how many readers the studio offers to compare for this book and voice (undefined: not known). */
  toCompare?: number;
  /** A guest's reader is still being picked: nothing is made until it is known. */
  picking?: boolean;
  /** How often the queue is asked; tests shorten it. */
  pollMs?: number;
  /** How long Undo is offered after an audiobook is removed; tests shorten it. */
  undoMs?: number;
  card?: StepView;
}

function summary(chapters: number, estimate: Estimate, paid: boolean, voiceName: string): string {
  if (chapters === 0) return copy.make.noChaptersChosen;
  const price = estimate.usd === null ? copy.make.priceUnknown : paid ? copy.make.cost(estimate.usd) : copy.make.free;
  return [copy.make.chapters(chapters), copy.make.about(estimate.seconds), price, ...(voiceName ? [copy.make.readBy(voiceName)] : [])]
    .join(" · ");
}

/** Whether a render asked as `asked` is the plan now on the page: same reader and voice, the same chapters and options,
 *  and read by one voice or by the book's cast alike (either side without `voices` is one voice). */
export function samePlan(asked: Entry["plan"], now: { chapters: number[]; engine: string; voice: string; options: Record<string, unknown>; voices?: BookVoices }): boolean {
  if (!asked) return false;
  const sorted = (c: number[]) => JSON.stringify([...c].sort((a, b) => a - b));
  const opts = (o: Record<string, unknown>) => JSON.stringify(Object.entries(o).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
  return asked.engine === now.engine && asked.voice === now.voice && sorted(asked.chapters) === sorted(now.chapters)
    && opts(asked.options ?? {}) === opts(now.options) && (asked.voices ?? "one") === (now.voices ?? "one");
}

/** The checks' own words that a new check may change: one that couldn't run, a studio too busy for now. */
const RECHECK = new Set(["preflight_failed", "memory"]);
/** Problems about the voice, which the voice step says itself while its list couldn't be loaded. */
const VOICE_PROBLEMS = new Set(["voice_unusable", "voice_unknown"]);
const LIVE = new Set(["waiting", "running"]);
const NO_VOICE_AREA: VoiceArea = { messages: [], failed: false };

/** Step 3: what the plan costs and what stops it, Preview and Make, and the preview's player. The person's audiobooks
 *  follow it as a section of their own, in view whichever step is open. */
export function MakeStep({
  me, bookId, chapters, engine, voice, voiceName, onFix, bookStamp = "", bookVoices = "one", bookChecks = NO_CHECKS, lang, bookStress = null, bookSpeed = null, onSpeed, ownBook = true, castVoices = 0, chapterNote, noVoices = false, voiceArea = NO_VOICE_AREA, onJobEnded, onTermsAccepted, toCompare, picking = false, pollMs = POLL_MS,
  undoMs = UNDO_MS, card = OPEN_STEP,
}: Props) {
  const api = useApi();
  const owner = me.role === "owner";
  const caps = me.engines.find((e) => e.name === engine) ?? null;
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES);
  /** The owner's checks for this book, as saved (and as changed here since). */
  const [checks, setChecks] = useState<Checks>(bookChecks);
  const checksKey = JSON.stringify([bookId, bookChecks]);
  useEffect(() => { setChecks(bookChecks); }, [checksKey]); // eslint-disable-line react-hooks/exhaustive-deps
  // the book's saved speed, as it opens (the settings rule, 2026-12-04); none saved: Normal
  useEffect(() => {
    setChoices((c) => ({ ...c, speed: bookSpeed === null ? DEFAULT_CHOICES.speed : String(bookSpeed) }));
  }, [bookId, bookSpeed]);
  /** The book's Russian reading aids, as saved (and as changed here since). */
  const [stress, setStress] = useState<StressMode | null>(bookStress);
  useEffect(() => { setStress(bookStress); }, [bookId, bookStress]);
  /** What the last change of reader cleared (the owner's length and model are per reader), said where they were. */
  const [cleared, setCleared] = useState<Cleared>(NOTHING_CLEARED);
  const lastEngine = useRef(engine);
  useEffect(() => {
    if (lastEngine.current === engine) return;
    const before = me.engines.find((e) => e.name === lastEngine.current)?.label ?? lastEngine.current;
    lastEngine.current = engine;
    // the length note names the reader now in use (its own length); the model note the reader whose model it was,
    // and shows where an online reader's models are (review M2)
    setCleared((c) => ({ length: choices.maxChars.trim() ? caps?.label ?? engine : null,
      model: choices.model !== DEFAULT_CHOICES.model ? before : c.model }));
    setChoices((c) => ({ ...c, maxChars: DEFAULT_CHOICES.maxChars, model: DEFAULT_CHOICES.model }));
  }, [engine]); // eslint-disable-line react-hooks/exhaustive-deps
  // the length and model are this job's: another book starts without them, quietly (review L5)
  const lastBookId = useRef(bookId);
  useEffect(() => {
    if (lastBookId.current === bookId) return;
    lastBookId.current = bookId;
    setCleared(NOTHING_CLEARED);
    setChoices((c) => ({ ...c, maxChars: DEFAULT_CHOICES.maxChars, model: DEFAULT_CHOICES.model }));
  }, [bookId]);
  const [confirm, setConfirm] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [termsOpen, setTermsOpen] = useState(false);
  const [focusCap, setFocusCap] = useState(0);
  /** What the server answered a submit with, per kind, until the plan changes. */
  const [refused, setRefused] = useState<Refused>(NONE_REFUSED);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<PreviewMade | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);
  /** The audiobook just made here, whose row takes the focus. */
  const [focusRow, setFocusRow] = useState<RowFocus | null>(null);
  const focusOn = (id: string) => setFocusRow((f) => ({ id, n: (f?.n ?? 0) + 1 }));

  const options = caps ? optionsFor(caps, owner, choices, checks, stress) : {};

  /** A change under More options: the owner's note about a cleared length or model goes once that field is set again. */
  function choose(next: Choices) {
    if (next.speed !== choices.speed && ownBook && bookId) onSpeed?.(Number(next.speed));
    setCleared((c) => ({ length: next.maxChars !== choices.maxChars ? null : c.length,
      model: next.model !== choices.model ? null : c.model }));
    setChoices(next);
  }

  /** Anyone changed their book's reading aids: saved with the book at once, as its split is. */
  async function saveStress(next: StressMode | null) {
    if (!bookId || !ownBook) return;
    setStress(next);
    try {
      await api.putBookSettings(bookId, { stress: next });
    } catch (e) {
      setError(words(e, copy.somethingWentWrong));
    }
  }

  /** The owner changed the book's checks: saved with the book at once, as its split is. */
  async function saveChecks(change: Partial<Checks>) {
    if (!bookId || !ownBook) return;
    setChecks((c) => ({ ...c, ...change }));
    try {
      await api.putBookSettings(bookId, change);
    } catch (e) {
      setError(words(e, copy.somethingWentWrong));
    }
  }
  const plan: Omit<PlanBody, "kind"> | null = bookId
    ? { book_id: bookId, chapters, engine, voice, options, ...(caps?.paid ? { confirm_cost: confirm } : {}) }
    : null;
  const planKey = JSON.stringify(plan);
  useEffect(() => { setRefused(NONE_REFUSED); setError(null); }, [planKey]);
  // A preview reads less than the whole render (its cost, its allowance), so each is checked as itself; both wait for
  // the same change and each drops its own stale answers.
  const renderCheck = usePreflight(plan && { ...plan, kind: "render" }, bookStamp);
  const previewCheck = usePreflight(plan && { ...plan, kind: "preview" }, bookStamp);
  const estimate = renderCheck.estimate;
  // A tick agrees to one cost, once: another book, chapter choice, reader or option asks again, as does an estimate
  // that changes from one it named, and each paid job it started (see start). The spending cap changes no cost, so
  // typing one leaves the tick alone.
  const costing = Object.fromEntries(Object.entries(options).filter(([k]) => k !== "max_cost"));
  const costKey = JSON.stringify([bookId, chapters, engine, costing]);
  useEffect(() => { setConfirm(false); }, [costKey]);
  const prices = [estimate?.usd, previewCheck.estimate?.usd];
  const named = useRef(prices);
  const pricesKey = prices.map((p) => (p === undefined ? "?" : String(p))).join("|");
  useEffect(() => {
    if (prices.some((p, i) => p !== undefined && named.current[i] !== undefined && p !== named.current[i])) setConfirm(false);
    named.current = prices.map((p, i) => (p === undefined ? named.current[i] : p));
  }, [pricesKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // An entry this page added (a submit, a cancel) is kept until a list asked for after it has had its chance to name
  // it: a list that was on its way before the submit doesn't know it yet.
  const changedAt = useRef(new Map<string, number>());
  /** Entries removed here: a list that was on its way before the removal still names them. */
  const removed = useRef(new Set<string>());
  /** Each entry's state when the queue last listed it, to tell when one ends. */
  const lastState = useRef(new Map<string, string>());
  const feed = useJobs(pollMs);
  useEffect(() => {
    if (!feed) return;
    const asked = feed.askedAt;
    const mine = feed.entries.filter((e) => e.pid === me.id && !removed.current.has(e.id));
    const ended = mine.some((e) => LIVE.has(lastState.current.get(e.id) ?? "") && !LIVE.has(e.state));
    lastState.current = new Map(mine.map((e) => [e.id, e.state]));
    if (ended) onJobEnded?.();
    const listed = new Set(mine.map((e) => e.id));
    setEntries((all) => [...mine, ...all.filter((e) => !listed.has(e.id) && (changedAt.current.get(e.id) ?? -1) > asked)]);
  }, [feed]); // eslint-disable-line react-hooks/exhaustive-deps

  const renderProblems = refused.render ?? renderCheck.problems;
  const previewProblems = refused.preview ?? previewCheck.problems;
  const ticked = !!caps?.paid && plan !== null; // the cost tick is on the page: it is the fix for an unconfirmed cost
  // every problem once: the render's, then what only the preview has (a preview's blocking problem is never a note).
  // Every blocker is listed, even one the voice step or the cost tick also says; only a note shown there is left out.
  const shown = [...renderProblems,
    ...previewProblems.filter((p) => !renderProblems.some((r) => r.code === p.code && r.blocking === p.blocking))]
    .filter((p) => p.blocking || (!voiceArea.messages.includes(p.message) && !(voiceArea.failed && VOICE_PROBLEMS.has(p.code))))
    .map((p) => (noVoices && p.fix === "pick_voice" ? { ...p, fix: "pick_engine" }
      : RECHECK.has(p.code) && p.fix === null ? { ...p, fix: "check_again" } : p));
  const off = (check: { pending: boolean }, problems: Problem[]) =>
    plan === null || busy || picking || check.pending || problems.some((p) => p.blocking);
  const renderOff = off(renderCheck, renderProblems);
  const previewOff = off(previewCheck, previewProblems);

  function can(fix: Fix): boolean {
    if (fix === "pick_engine") return owner ? otherChoices(me.engines, engine).length > 0 : (toCompare ?? 0) > 1;
    if (fix === "confirm_cost") return !!caps?.paid && !ticked; // the tick, when shown, is the fix
    if (fix === "raise_cap") return owner && !!caps?.paid;
    if (fix === "read_terms") return !!caps?.terms;
    return true;
  }

  function fix(code: Fix, problem: Problem) {
    if (code === "check_again") {
      renderCheck.recheck();
      previewCheck.recheck();
    } else if (code === "confirm_cost") setConfirm(true);
    else if (code === "read_terms") setTermsOpen(true);
    else if (code === "raise_cap") {
      setMoreOpen(true);
      setFocusCap((n) => n + 1);
    } else onFix(code, problem);
  }

  function update(entry: Entry) {
    changedAt.current.set(entry.id, mark());
    setEntries((all) => [...all.filter((e) => e.id !== entry.id), entry]);
  }

  function forget(entryId: string) {
    removed.current.add(entryId);
    setEntries((all) => all.filter((e) => e.id !== entryId));
  }

  async function start(kind: "render" | "preview") {
    if (!plan) return;
    const made = { voiceName: voiceName || voice, engineLabel: readerName(engine, caps ?? undefined, owner) };
    setBusy(true);
    setError(null);
    setRefused((r) => ({ ...r, [kind]: null }));
    try {
      const entry = await api.submitJob({ ...plan, kind });
      if (kind === "preview") setPreview({ ...made, entryId: entry.id });
      else focusOn(entry.id);
      update(entry);
      if (caps?.paid) setConfirm(false); // the tick paid for this one; the next paid job asks again
    } catch (e) {
      if (e instanceof Blocked) setRefused((r) => ({ ...r, [kind]: (e as Blocked).problems }));
      else setError(words(e, copy.somethingWentWrong));
    } finally {
      setBusy(false);
    }
  }

  // the person's latest render of this book, when it is done and was asked as the choices now stand
  const latest = entries.filter((e) => e.kind === "render" && e.book_id === bookId).reduce<Entry | null>(
    (best, e) => (best === null || e.created >= best.created ? e : best), null);
  const asked = latest?.plan;
  // the options count too: after a speed change, Make makes a new audiobook, so it is no "Done" (review M12)
  const made = latest?.state === "done" && samePlan(asked, { chapters, engine, voice, options, voices: bookVoices });

  /** Make while this same plan is already waiting or running goes to its row instead of queuing it again. */
  function make() {
    const same = entries.find((e) => e.kind === "render" && LIVE.has(e.state) && e.book_id === bookId
      && samePlan(e.plan, { chapters, engine, voice, options, voices: bookVoices }));
    if (same) focusOn(same.id);
    else start("render");
  }

  const line = plan !== null && estimate ? summary(renderCheck.asked?.chapters.length ?? chapters.length, estimate, !!caps?.paid, voiceName) : null;
  return (
    <>
      <StepCard id="make" n={3} title={copy.make.heading} {...card} state={plan === null ? "waiting" : card.state}
        summary={plan === null ? copy.make.noBook : line ?? (renderCheck.pending ? copy.make.checking : copy.make.checkFailed)}>
        {line !== null ? <p>{line}</p> : null}
        {chapterNote && plan !== null ? <p role="status">{chapterNote}</p> : null}
        {plan !== null && renderCheck.pending && !estimate ? <p role="status">{copy.make.checking}</p> : null}
        <MoreOptions caps={caps} owner={owner} choices={choices} onChoices={choose} open={moreOpen}
          onOpen={setMoreOpen} focusCap={focusCap} checks={checks} onChecks={(c) => void saveChecks(c)} cleared={cleared}
          lang={lang} stress={stress} onStress={(s) => void saveStress(s)} locked={!ownBook} />
        {caps?.paid && plan !== null ? (
          <>
            <Tick checked={confirm} onChange={setConfirm} label={copy.make.confirmCost(previewCheck.estimate?.usd, estimate?.usd)} />
            {!owner && me.allowance.left !== null ? <p>{copy.voice.left(me.allowance.left)}</p> : null}
          </>
        ) : null}
        <Problems problems={plan === null ? [] : shown} can={can} onFix={fix} guest={!owner} />
        {error ? <p role="alert" className="text-destructive">{error}</p> : null}
        {made ? <p role="status">{copy.make.done}</p> : null}
        <div className="mt-3.5 flex flex-wrap gap-2.5">
          <button type="button" className={`${button.secondary} flex-1 basis-48`} disabled={previewOff} onClick={() => start("preview")}>
            <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="currentColor"><path d="M8 5.5v13l11-6.5z" /></svg>
            {copy.make.preview}
          </button>
          <button type="button" className={`${made ? button.quiet : button.primary} flex-1 basis-48`} disabled={renderOff} onClick={make}>{made ? copy.make.makeAgain : bookVoices === "cast" && castVoices > 1 ? copy.make.renderCast(castVoices) : copy.make.render}</button>
        </div>
        {entries.some((e) => e.kind === "render" && LIVE.has(e.state)) ? (
          <p className="text-sm text-muted-foreground">{copy.make.keepsGoing}</p>
        ) : null}
        {preview ? <Player key={preview.entryId} made={preview} entry={entries.find((e) => e.id === preview.entryId)} owner={owner} /> : null}
        {caps?.terms ? (
          <TermsSheet licenceId={caps.terms.id} attribution={caps.attribution ?? null} open={termsOpen}
            onOpenChange={setTermsOpen}
            onAccepted={() => { setTermsOpen(false); renderCheck.recheck(); previewCheck.recheck(); onTermsAccepted?.(); }} />
        ) : null}
      </StepCard>
      <Audiobooks entries={entries} onEntry={update} onRemoved={forget} focus={focusRow} owner={owner} undoMs={undoMs}
        onAgain={(entry) => { focusOn(entry.id); update(entry); }}
        paid={(name) => !!me.engines.find((e) => e.name === name)?.paid}
        attribution={(name) => me.engines.find((e) => e.name === name)?.attribution ?? null} />
    </>
  );
}
