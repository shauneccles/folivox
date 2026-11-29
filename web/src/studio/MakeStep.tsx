import { useEffect, useState } from "react";
import { Checkbox, CheckboxIndicator } from "@ui-sdk/react/checkbox";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { Entry, Estimate, Me, PlanBody, Problem } from "../api/types";
import { copy } from "../copy";
import { usePoll } from "../shell/usePoll";
import { Audiobooks } from "./Audiobooks";
import { DEFAULT_CHOICES, MoreOptions, optionsFor, type Choices } from "./MoreOptions";
import { Player, type PreviewMade } from "./Player";
import { Problems, type Fix } from "./Problems";
import { usePreflight } from "./usePreflight";

/** How often "Your audiobooks" asks the queue how things stand. */
const POLL_MS = 2000;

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
}

function summary(chapters: number, estimate: Estimate, paid: boolean): string {
  const price = estimate.usd === null ? copy.make.priceUnknown : paid ? copy.make.cost(estimate.usd) : copy.make.free;
  return [copy.make.chapters(chapters), copy.make.about(estimate.seconds), price].join(" · ");
}

/** Step 3: what the plan costs and what stops it, Preview and Make, the preview's player and the person's audiobooks. */
export function MakeStep({ me, bookId, chapters, engine, voice, voiceName, onFix }: Props) {
  const api = useApi();
  const owner = me.role === "owner";
  const caps = me.engines.find((e) => e.name === engine) ?? null;
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES);
  const [confirm, setConfirm] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [focusCap, setFocusCap] = useState(0);
  const [refused, setRefused] = useState<Problem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<PreviewMade | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);

  const options = caps ? optionsFor(caps, owner, choices) : {};
  // A tick agrees to one cost: another book, chapter choice, reader or option asks again.
  const costKey = JSON.stringify([bookId, chapters, engine, options]);
  useEffect(() => { setConfirm(false); }, [costKey]);
  const plan: PlanBody | null = bookId
    ? { book_id: bookId, kind: "render", chapters, engine, voice, options, ...(caps?.paid ? { confirm_cost: confirm } : {}) }
    : null;
  const planKey = JSON.stringify(plan);
  useEffect(() => { setRefused(null); setError(null); }, [planKey]);
  const { problems, estimate, pending } = usePreflight(plan);

  usePoll(async () => {
    const all = await api.jobs();
    setEntries(all.filter((e) => e.pid === me.id));
  }, POLL_MS);

  const shown = refused ?? problems;
  const blocked = plan === null || pending || busy || shown.some((p) => p.blocking);

  function can(fix: Fix): boolean {
    if (fix === "pick_engine") return me.engines.length > 1;
    if (fix === "confirm_cost") return !!caps?.paid;
    if (fix === "raise_cap") return owner && !!caps?.paid;
    if (fix === "open_classic_keys") return owner;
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
    setEntries((all) => [...all.filter((e) => e.id !== entry.id), entry]);
  }

  async function start(kind: "render" | "preview") {
    if (!plan) return;
    const made = { voiceName: voiceName || voice, engineLabel: caps?.label ?? engine, chapter: plan.chapters[0] ?? 1 };
    setBusy(true);
    setError(null);
    setRefused(null);
    try {
      const entry = await api.submitJob({ ...plan, kind });
      if (kind === "preview") setPreview({ ...made, entryId: entry.id });
      update(entry);
    } catch (e) {
      if (e instanceof Blocked) setRefused(e.problems);
      else setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="make-step">
      <h2 id="make-step">{copy.make.heading}</h2>
      {plan === null ? <p>{copy.make.noBook}</p> : null}
      {plan !== null && estimate ? <p>{summary(chapters.length, estimate, !!caps?.paid)}</p> : null}
      {plan !== null && pending && !estimate ? <p role="status">{copy.make.checking}</p> : null}
      {caps ? (
        <MoreOptions caps={caps} owner={owner} choices={choices} onChoices={setChoices} open={moreOpen} onOpen={setMoreOpen}
          focusCap={focusCap} />
      ) : null}
      {caps?.paid && plan !== null ? (
        <label>
          <Checkbox checked={confirm} onCheckedChange={(c) => setConfirm(c === true)}>
            <CheckboxIndicator>✓</CheckboxIndicator>
          </Checkbox>
          {copy.make.confirmCost(estimate?.usd ?? null)}
        </label>
      ) : null}
      <Problems problems={plan === null ? [] : shown} can={can} onFix={fix} />
      {error ? <p role="alert">{error}</p> : null}
      <div className="make-bar">
        <button type="button" disabled={blocked} onClick={() => start("preview")}>{copy.make.preview}</button>
        <button type="button" disabled={blocked} onClick={() => start("render")}>{copy.make.render}</button>
      </div>
      {preview ? <Player key={preview.entryId} made={preview} entry={entries.find((e) => e.id === preview.entryId)} /> : null}
      <Audiobooks entries={entries} onEntry={update} />
    </section>
  );
}
