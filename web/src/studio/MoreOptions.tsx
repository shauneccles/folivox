import { useEffect, useRef } from "react";
import { Checkbox, CheckboxIndicator } from "@ui-sdk/react/checkbox";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { Pronunciations } from "./Pronunciations";

/** What the person picked under More options; only what the engine takes is ever sent. */
export interface Choices {
  speed: string;
  qa: boolean;
  mp3: boolean;
  /** The owner's spending cap in dollars, as typed; empty: none. */
  cap: string;
  device: string;
}

export const DEFAULT_CHOICES: Choices = { speed: "1", qa: true, mp3: false, cap: "", device: "auto" };

/** The render options for these choices: only the ones the engine allows and the person may set, and only changes. */
export function optionsFor(caps: EngineCaps, owner: boolean, c: Choices): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (caps.speed && c.speed !== DEFAULT_CHOICES.speed) out.speed = Number(c.speed);
  if (caps.quality_check && !c.qa) out.qa = false;
  if (c.mp3) out.mp3 = true;
  const cap = Number.parseFloat(c.cap);
  if (owner && caps.paid && c.cap.trim() && Number.isFinite(cap)) out.max_cost = cap;
  if (owner && caps.device && c.device !== DEFAULT_CHOICES.device) out.device = c.device;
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

function Tick({ checked, onChange, label }: { checked: boolean; onChange: (on: boolean) => void; label: string }) {
  return (
    <label>
      <Checkbox checked={checked} onCheckedChange={(c) => onChange(c === true)}>
        <CheckboxIndicator>✓</CheckboxIndicator>
      </Checkbox>
      {label}
    </label>
  );
}

function Choice({ label, value, labels, onChange }: {
  label: string; value: string; labels: Record<string, string>; onChange: (v: string) => void;
}) {
  const entries = Object.entries(labels);
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <Select items={entries.map(([v, l]) => ({ value: v, label: l }))} value={value} onValueChange={(next) => { if (next) onChange(next); }}>
        <SelectTrigger><SelectValue /></SelectTrigger>
        <SelectContent>
          {entries.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
  );
}

/**
 * The options the engine allows: Speed, Quality check, MP3 per chapter; for the owner also Spending cap and Device.
 * The book's pronunciations are here too. The panel stays mounted, so unsaved pronunciation rows survive closing it.
 */
export function MoreOptions({ caps, bookId, owner, choices, onChoices, open, onOpen, focusCap }: Props) {
  const capInput = useRef<HTMLInputElement>(null);
  const set = (change: Partial<Choices>) => onChoices({ ...choices, ...change });
  const showCap = owner && !!caps?.paid;

  useEffect(() => {
    if (focusCap > 0 && open) capInput.current?.focus();
  }, [focusCap, open]);

  return (
    <Collapsible open={open} onOpenChange={(next) => onOpen(next)}>
      <CollapsibleTrigger>{copy.make.more}</CollapsibleTrigger>
      <CollapsiblePanel keepMounted>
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
        {owner && caps?.device ? (
          <Choice label={copy.make.device} value={choices.device} labels={copy.make.devices} onChange={(device) => set({ device })} />
        ) : null}
        {bookId ? (
          <Collapsible>
            <CollapsibleTrigger>{copy.pron.heading}</CollapsibleTrigger>
            <CollapsiblePanel keepMounted><Pronunciations bookId={bookId} /></CollapsiblePanel>
          </Collapsible>
        ) : null}
      </CollapsiblePanel>
    </Collapsible>
  );
}
