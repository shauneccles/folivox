import { useEffect, useRef, useState } from "react";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { Entry, Estimate, Me, PlanBody, Problem } from "../api/types";
import { copy } from "../copy";
import { Tick } from "../Tick";
import { usePoll } from "../shell/usePoll";
import { Audiobooks } from "./Audiobooks";
import { otherChoices } from "./EngineChange";
import { DEFAULT_CHOICES, MoreOptions, optionsFor, type Choices } from "./MoreOptions";
import { Player, type PreviewMade } from "./Player";
import { Problems, type Fix } from "./Problems";
import { usePreflight } from "./usePreflight";

type Refused = { render: Problem[] | null; preview: Problem[] | null };
const NONE_REFUSED: Refused = { render: null, preview: null };

/** How often "Your audiobooks" asks the queue how things stand. */
export const POLL_MS = 2000;

interface Props {
  me: Me;
  bookId: string | null;
  chapters: number[];
  engine: string;
  voice: string;
  /** The chosen voice's name, for the preview's label. */
  voiceName: string;
  /** The fixes another step carries out: pick_all_chapters, pick_engine, pick_voice. */
  onFix: (fix: Fix) => void;
  /** The reader has no voice it can use: picking a voice cannot help, changing the reader can. */
  noVoices?: boolean;
  /** How often the queue is asked; tests shorten it. */
  pollMs?: number;
}

function summary(chapters: number, estimate: Estimate, paid: boolean): string {
  if (chapters === 0) return copy.make.noChaptersChosen;
  const price = estimate.usd === null ? copy.make.priceUnknown : paid ? copy.make.cost(estimate.usd) : copy.make.free;
  return [copy.make.chapters(chapters), copy.make.about(estimate.seconds), price].join(" · ");
}

/** Step 3: what the plan costs and what stops it, Preview and Make, the preview's player and the person's audiobooks. */
export function MakeStep({ me, bookId, chapters, engine, voice, voiceName, onFix, noVoices = false, pollMs = POLL_MS }: Props) {
  const api = useApi();
  const owner = me.role === "owner";
  const caps = me.engines.find((e) => e.name === engine) ?? null;
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES);
  const [confirm, setConfirm] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [focusCap, setFocusCap] = useState(0);
  /** What the server answered a submit with, per kind, until the plan changes. */
  const [refused, setRefused] = useState<Refused>(NONE_REFUSED);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<PreviewMade | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);
  /** The audiobook just made here, whose row takes the focus. */
  const [focusId, setFocusId] = useState<string | null>(null);

  const options = caps ? optionsFor(caps, owner, choices) : {};
  // A tick agrees to one cost, once: another book, chapter choice, reader or option asks again, and so does each paid
  // job it started (see start).
  const costKey = JSON.stringify([bookId, chapters, engine, options]);
  useEffect(() => { setConfirm(false); }, [costKey]);
  const plan: Omit<PlanBody, "kind"> | null = bookId
    ? { book_id: bookId, chapters, engine, voice, options, ...(caps?.paid ? { confirm_cost: confirm } : {}) }
    : null;
  const planKey = JSON.stringify(plan);
  useEffect(() => { setRefused(NONE_REFUSED); setError(null); }, [planKey]);
  // A preview reads less than the whole render (its cost, its allowance), so each is checked as itself; both wait for
  // the same change and each drops its own stale answers.
  const renderCheck = usePreflight(plan && { ...plan, kind: "render" });
  const previewCheck = usePreflight(plan && { ...plan, kind: "preview" });
  const estimate = renderCheck.estimate;

  // An entry this page added (a submit, a cancel) is kept until a list asked for after it has had its chance to name
  // it: a list that was on its way before the submit doesn't know it yet.
  const changes = useRef(0);
  const changedAt = useRef(new Map<string, number>());
  /** Entries removed here: a list that was on its way before the removal still names them. */
  const removed = useRef(new Set<string>());
  usePoll(async () => {
    const asked = changes.current;
    const mine = (await api.jobs()).filter((e) => e.pid === me.id && !removed.current.has(e.id));
    const listed = new Set(mine.map((e) => e.id));
    setEntries((all) => [...mine, ...all.filter((e) => !listed.has(e.id) && (changedAt.current.get(e.id) ?? -1) > asked)]);
  }, pollMs);

  const renderProblems = refused.render ?? renderCheck.problems;
  const previewProblems = refused.preview ?? previewCheck.problems;
  // every problem once: the render's, then what only the preview has (a preview's blocking problem is never a note)
  const shown = [...renderProblems,
    ...previewProblems.filter((p) => !renderProblems.some((r) => r.code === p.code && r.blocking === p.blocking))]
    .map((p) => (noVoices && p.fix === "pick_voice" ? { ...p, fix: "pick_engine" } : p));
  const off = (check: { pending: boolean }, problems: Problem[]) =>
    plan === null || busy || check.pending || problems.some((p) => p.blocking);
  const renderOff = off(renderCheck, renderProblems);
  const previewOff = off(previewCheck, previewProblems);

  function can(fix: Fix): boolean {
    if (fix === "pick_engine") return otherChoices(me.engines, me.allowance.left, engine).length > 0;
    if (fix === "confirm_cost") return !!caps?.paid;
    if (fix === "raise_cap") return owner && !!caps?.paid;
    if (fix === "open_classic_keys" || fix === "open_classic") return owner;
    return true;
  }

  function fix(code: Fix) {
    if (code === "confirm_cost") setConfirm(true);
    else if (code === "raise_cap") {
      setMoreOpen(true);
      setFocusCap((n) => n + 1);
    } else onFix(code);
  }

  function update(entry: Entry) {
    changedAt.current.set(entry.id, ++changes.current);
    setEntries((all) => [...all.filter((e) => e.id !== entry.id), entry]);
  }

  function forget(entryId: string) {
    removed.current.add(entryId);
    setEntries((all) => all.filter((e) => e.id !== entryId));
  }

  async function start(kind: "render" | "preview") {
    if (!plan) return;
    const made = { voiceName: voiceName || voice, engineLabel: caps?.label ?? engine };
    setBusy(true);
    setError(null);
    setRefused((r) => ({ ...r, [kind]: null }));
    try {
      const entry = await api.submitJob({ ...plan, kind });
      if (kind === "preview") setPreview({ ...made, entryId: entry.id });
      else setFocusId(entry.id);
      update(entry);
      if (caps?.paid) setConfirm(false); // the tick paid for this one; the next paid job asks again
    } catch (e) {
      if (e instanceof Blocked) setRefused((r) => ({ ...r, [kind]: (e as Blocked).problems }));
      else setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="make-step">
      <h2 id="make-step">{copy.make.heading}</h2>
      {plan === null ? <p>{copy.make.noBook}</p> : null}
      {plan !== null && estimate ? <p>{summary(renderCheck.asked?.chapters.length ?? chapters.length, estimate, !!caps?.paid)}</p> : null}
      {plan !== null && renderCheck.pending && !estimate ? <p role="status">{copy.make.checking}</p> : null}
      <MoreOptions caps={caps} bookId={bookId} owner={owner} choices={choices} onChoices={setChoices} open={moreOpen}
        onOpen={setMoreOpen} focusCap={focusCap} />
      {caps?.paid && plan !== null ? (
        <>
          <Tick checked={confirm} onChange={setConfirm} label={copy.make.confirmCost(previewCheck.estimate?.usd, estimate?.usd)} />
          {!owner && me.allowance.left !== null ? <p>{copy.voice.left(me.allowance.left)}</p> : null}
        </>
      ) : null}
      <Problems problems={plan === null ? [] : shown} can={can} onFix={fix} />
      {error ? <p role="alert">{error}</p> : null}
      <div className="make-bar">
        <button type="button" className="secondary" disabled={previewOff} onClick={() => start("preview")}>{copy.make.preview}</button>
        <button type="button" className="primary" disabled={renderOff} onClick={() => start("render")}>{copy.make.render}</button>
      </div>
      {preview ? <Player key={preview.entryId} made={preview} entry={entries.find((e) => e.id === preview.entryId)} /> : null}
      <Audiobooks entries={entries} onEntry={update} onRemoved={forget} focus={focusId} />
    </section>
  );
}
