import { useEffect, useId, useRef } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { selectTrigger } from "../shell/fields";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps, QaLevel, StressMode } from "../api/types";
import { copy } from "../copy";
import { Tick } from "../Tick";

/** What the person picked under More options; only what the engine takes is ever sent. */
export interface Choices {
  speed: string;
  qa: boolean;
  mp3: boolean;
  /** The owner's spending cap in dollars, as typed; empty: none. */
  cap: string;
  /** The owner's longest fragment in characters, as typed; empty: the reader's own. Per job, cleared with the reader. */
  maxChars: string;
  /** The owner's model for an online reader; "auto": its newest. Per job, cleared with the reader. */
  model: string;
}

export const DEFAULT_CHOICES: Choices = { speed: "1", qa: true, mp3: false, cap: "", maxChars: "", model: "auto" };

/** The owner's checks saved with the book (tries and strictness); null: the render's own. */
export interface Checks {
  takes: number | null;
  qa_level: QaLevel | null;
}

export const NO_CHECKS: Checks = { takes: null, qa_level: null };

/** Why a choice is empty after the reader changed: the reader that cleared it (null: nothing to say). */
export interface Cleared {
  length: string | null;
  model: string | null;
}

export const NOTHING_CLEARED: Cleared = { length: null, model: null };

/** The fewest characters the owner may ask a fragment to hold (the server's floor, ui/v2/jobs.MAX_CHARS). */
export const LEAST_CHARS = 50;

/** The longest fragment this reader takes with this model, as /me gives it: an online model's own limit, else the
 *  reader's (none: no length can be asked for). */
export function limit(caps: EngineCaps, model: string): number {
  const id = model === "auto" ? caps.models?.[0]?.id : model;
  return (id ? caps.model_max_chars?.[id] : undefined) ?? caps.max_chars ?? 0;
}

/** The longest fragment as typed, when it is a whole number this reader takes; null: not one to send. */
export function lengthOf(caps: EngineCaps, c: Choices): number | null {
  if (!/^\d+$/.test(c.maxChars.trim())) return null;
  const n = Number(c.maxChars.trim());
  return n >= LEAST_CHARS && n <= limit(caps, c.model) ? n : null;
}

/** The render options for these choices: only the ones the engine allows and the person may set, and only changes. The
 *  owner's saved checks go too, as the server puts them in the job (so a job's plan matches the page's). */
export function optionsFor(caps: EngineCaps, owner: boolean, c: Choices, checks: Checks = NO_CHECKS,
  stress: StressMode | null = null): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (caps.local && stress !== null) out.stress = stress; // the book's reading aids, as the server puts them in the job
  if (caps.speed && c.speed !== DEFAULT_CHOICES.speed) out.speed = Number(c.speed);
  if (caps.quality_check && !c.qa) out.qa = false;
  if (c.mp3) out.mp3 = true;
  const cap = Number.parseFloat(c.cap);
  if (owner && caps.paid && c.cap.trim() && Number.isFinite(cap)) out.max_cost = cap;
  if (!owner) return out;
  if (caps.quality_check && checks.takes !== null) out.takes = checks.takes;
  if (caps.quality_check && checks.qa_level !== null) out.qa_level = checks.qa_level;
  const length = lengthOf(caps, c);
  if (length !== null) out.max_chars = length;
  if (caps.paid && c.model !== DEFAULT_CHOICES.model) out.tts_model = c.model;
  return out;
}

interface Props {
  /** The chosen reader's abilities; null when it isn't one this person has. */
  caps: EngineCaps | null;
  owner: boolean;
  choices: Choices;
  onChoices: (next: Choices) => void;
  open: boolean;
  onOpen: (open: boolean) => void;
  /** Bumped to open the panel at the spending cap. */
  focusCap: number;
  /** The owner's checks saved with the book, and saving a change to them. */
  checks?: Checks;
  onChecks?: (change: Partial<Checks>) => void;
  /** What the last change of reader cleared, said where the choice is. */
  cleared?: Cleared;
  /** Another person's book: its saved checks and reading aids are shown and used, and can't be changed here. */
  locked?: boolean;
  /** The book's language: a Russian book read on this computer offers its reading aids. */
  lang?: string;
  /** The reading aids saved with the book (null: restore ё), and saving a change to them. */
  stress?: StressMode | null;
  onStress?: (stress: StressMode | null) => void;
}

function Choice({ label, value, labels, onChange, disabled = false }: {
  label: string; value: string; labels: Record<string, string>; onChange: (v: string) => void; disabled?: boolean;
}) {
  const entries = Object.entries(labels);
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <Select items={entries.map(([v, l]) => ({ value: v, label: l }))} value={value} disabled={disabled}
        onValueChange={(next) => { if (next) onChange(next); }}>
        <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
        <SelectContent>
          {entries.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
  );
}

const USUAL = "usual";
/** Tries per fragment, as the select offers them: the usual first, then 1 to 10 without the usual 3. */
const TRIES: Record<string, string> = Object.fromEntries([[USUAL, copy.controls.triesUsual],
  ...Array.from({ length: 10 }, (_, i) => String(i + 1)).filter((n) => n !== "3").map((n) => [n, n])]);
const LEVELS: Record<string, string> = { [USUAL]: copy.controls.strictnessLevels.usual, low: copy.controls.strictnessLevels.low,
  high: copy.controls.strictnessLevels.high };

/** A muted line under a field. */
function Note({ id, children, status = false, bad = false }: { id?: string; children: string; status?: boolean; bad?: boolean }) {
  return <p id={id} role={status ? "status" : undefined} className={`m-0 text-sm ${bad ? "text-destructive" : "text-muted-foreground"}`}>{children}</p>;
}

/**
 * The options the engine allows: Speed, Quality check, MP3 per chapter; for the owner also Spending cap, and the
 * owner's render controls: tries and strictness (saved with the book), the longest fragment and an online reader's
 * model (per job).
 */
export function MoreOptions({ caps, owner, choices, onChoices, open, onOpen, focusCap, checks = NO_CHECKS, onChecks, cleared = NOTHING_CLEARED,
  lang, stress = null, onStress, locked = false }: Props) {
  const capInput = useRef<HTMLInputElement>(null);
  const lengthHint = useId();
  const set = (change: Partial<Choices>) => onChoices({ ...choices, ...change });
  const showCap = owner && !!caps?.paid;
  const showChecks = owner && !!caps?.quality_check && choices.qa;
  const models = owner && caps?.paid ? caps.models ?? [] : [];
  // what the button names: the reader's own choices, not the options every reader has
  const shownHere = [
    ...(caps?.speed ? [copy.make.moreParts.speed] : []),
    ...(owner && caps?.quality_check ? [copy.make.moreParts.checks] : []),
    ...(models.length > 1 ? [copy.make.moreParts.model] : []),
    ...(showCap ? [copy.make.moreParts.cap] : []),
  ];
  const saved = owner && !!caps?.quality_check && (checks.takes !== null || checks.qa_level !== null);
  const typed = choices.maxChars.trim();
  const badLength = owner && caps !== null && typed !== "" && lengthOf(caps, choices) === null;
  const aids = !!caps?.local && lang === "ru";
  const lengths = owner && caps !== null && caps.fragment_chars !== undefined && caps.max_chars !== undefined;

  useEffect(() => {
    if (focusCap > 0 && open) capInput.current?.focus();
  }, [focusCap, open]);

  return (
    <Collapsible open={open} onOpenChange={(next) => onOpen(next)}>
      <CollapsibleTrigger className="mt-2 flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border-0 bg-transparent px-0 font-sans text-[0.9375rem] font-medium text-foreground">
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" className="size-4 flex-none">
          <path d="M4 7h10M18 7h2M4 17h2M10 17h10" /><circle cx="16" cy="7" r="2" /><circle cx="8" cy="17" r="2" />
        </svg>
        {copy.make.more(shownHere)}
      </CollapsibleTrigger>
      {saved ? <Note>{copy.controls.bookChecks(checks.takes, checks.qa_level)}</Note> : null}
      <CollapsiblePanel keepMounted className="grid gap-3 rounded-lg bg-muted p-3 data-[closed]:hidden">
        {caps?.speed ? <Choice label={copy.make.speed} value={choices.speed} labels={copy.make.speeds} onChange={(speed) => set({ speed })} /> : null}
        {caps?.quality_check ? <Tick checked={choices.qa} onChange={(qa) => set({ qa })} label={copy.make.quality} /> : null}
        <Tick checked={choices.mp3} onChange={(mp3) => set({ mp3 })} label={copy.make.mp3} />
        {aids ? (
          <Choice label={copy.make.stress} value={stress ?? "yo"} labels={copy.make.stressModes} disabled={locked}
            onChange={(v) => onStress?.(v === "yo" ? null : (v as StressMode))} />
        ) : null}
        {showCap ? (
          <Field>
            <FieldLabel>{copy.make.cap}</FieldLabel>
            <Input ref={capInput} type="number" min="0" step="0.5" inputMode="decimal" value={choices.cap}
              onChange={(e) => set({ cap: e.currentTarget.value })} />
          </Field>
        ) : null}
        {showChecks ? (
          <>
            <Choice label={copy.controls.tries} value={checks.takes === null ? USUAL : String(checks.takes)} labels={TRIES}
              disabled={locked} onChange={(v) => onChecks?.({ takes: v === USUAL ? null : Number(v) })} />
            <Choice label={copy.controls.strictness} value={checks.qa_level ?? USUAL} labels={LEVELS} disabled={locked}
              onChange={(v) => onChecks?.({ qa_level: v === USUAL ? null : (v as QaLevel) })} />
            <Note>{copy.controls.checksHint}</Note>
          </>
        ) : null}
        {locked && owner && (showChecks || aids) ? <Note>{copy.controls.savedByOther}</Note> : null}
        {lengths && caps ? (
          <Field invalid={badLength}>
            <FieldLabel>{copy.controls.length}</FieldLabel>
            <Input type="text" inputMode="numeric" value={choices.maxChars} placeholder={String(caps.fragment_chars)}
              aria-invalid={badLength || undefined} aria-describedby={lengthHint}
              onChange={(e) => set({ maxChars: e.currentTarget.value })} />
            <Note id={lengthHint} bad={badLength}>{badLength ? copy.controls.lengthRange(limit(caps, choices.model)) : copy.controls.lengthHint(caps.fragment_chars!)}</Note>
            {cleared.length ? <Note status>{copy.controls.cleared.length(cleared.length)}</Note> : null}
          </Field>
        ) : null}
        {models.length > 1 ? (
          <Choice label={copy.controls.model} value={choices.model}
            labels={Object.fromEntries([["auto", copy.controls.modelNewest(models[0]!.label)],
              ...models.map((m) => [m.id, copy.controls.modelOption(m.label, m.note, m.per_hour)])])}
            onChange={(model) => set({ model })} />
        ) : null}
        {models.length > 0 && cleared.model ? <Note status>{copy.controls.cleared.model(cleared.model)}</Note> : null}
      </CollapsiblePanel>
    </Collapsible>
  );
}
