import { useEffect, useRef } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { selectTrigger } from "../shell/fields";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { Tick } from "../Tick";
import { Pronunciations } from "./Pronunciations";

/** What the person picked under More options; only what the engine takes is ever sent. */
export interface Choices {
  speed: string;
  qa: boolean;
  mp3: boolean;
  /** The owner's spending cap in dollars, as typed; empty: none. */
  cap: string;
}

export const DEFAULT_CHOICES: Choices = { speed: "1", qa: true, mp3: false, cap: "" };

/** The render options for these choices: only the ones the engine allows and the person may set, and only changes. */
export function optionsFor(caps: EngineCaps, owner: boolean, c: Choices): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (caps.speed && c.speed !== DEFAULT_CHOICES.speed) out.speed = Number(c.speed);
  if (caps.quality_check && !c.qa) out.qa = false;
  if (c.mp3) out.mp3 = true;
  const cap = Number.parseFloat(c.cap);
  if (owner && caps.paid && c.cap.trim() && Number.isFinite(cap)) out.max_cost = cap;
  return out;
}

interface Props {
  /** The chosen reader's abilities; null when it isn't one this person has. */
  caps: EngineCaps | null;
  /** The open book, whose pronunciations are kept here; null: none. */
  bookId: string | null;
  owner: boolean;
  choices: Choices;
  onChoices: (next: Choices) => void;
  open: boolean;
  onOpen: (open: boolean) => void;
  /** Bumped to open the panel at the spending cap. */
  focusCap: number;
}

function Choice({ label, value, labels, onChange }: {
  label: string; value: string; labels: Record<string, string>; onChange: (v: string) => void;
}) {
  const entries = Object.entries(labels);
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <Select items={entries.map(([v, l]) => ({ value: v, label: l }))} value={value} onValueChange={(next) => { if (next) onChange(next); }}>
        <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
        <SelectContent>
          {entries.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
  );
}

/**
 * The options the engine allows: Speed, Quality check, MP3 per chapter; for the owner also Spending cap.
 * The book's pronunciations are here too. The panel stays mounted, so unsaved pronunciation rows survive closing it.
 */
export function MoreOptions({ caps, bookId, owner, choices, onChoices, open, onOpen, focusCap }: Props) {
  const capInput = useRef<HTMLInputElement>(null);
  const set = (change: Partial<Choices>) => onChoices({ ...choices, ...change });
  const showCap = owner && !!caps?.paid;
  // what the button names: the reader's own choices and the book's pronunciations, not the options every reader has
  const shownHere = [
    ...(caps?.speed ? [copy.make.moreParts.speed] : []),
    ...(showCap ? [copy.make.moreParts.cap] : []),
    ...(bookId ? [copy.make.moreParts.pronunciations] : []),
  ];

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
      <CollapsiblePanel keepMounted className="grid gap-3 rounded-lg bg-muted p-3 data-[closed]:hidden">
        {caps?.speed ? <Choice label={copy.make.speed} value={choices.speed} labels={copy.make.speeds} onChange={(speed) => set({ speed })} /> : null}
        {caps?.quality_check ? <Tick checked={choices.qa} onChange={(qa) => set({ qa })} label={copy.make.quality} /> : null}
        <Tick checked={choices.mp3} onChange={(mp3) => set({ mp3 })} label={copy.make.mp3} />
        {showCap ? (
          <Field>
            <FieldLabel>{copy.make.cap}</FieldLabel>
            <Input ref={capInput} type="number" min="0" step="0.5" inputMode="decimal" value={choices.cap}
              onChange={(e) => set({ cap: e.currentTarget.value })} />
          </Field>
        ) : null}
        {bookId ? (
          <Collapsible>
            <CollapsibleTrigger className="flex min-h-9 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">{copy.pron.heading}</CollapsibleTrigger>
            <CollapsiblePanel keepMounted><Pronunciations key={bookId} bookId={bookId} /></CollapsiblePanel>
          </Collapsible>
        ) : null}
      </CollapsiblePanel>
    </Collapsible>
  );
}
