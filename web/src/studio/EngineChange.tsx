import { useImperativeHandle, useRef, useState, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { selectTrigger } from "../shell/fields";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { readerName } from "../shell/readers";

export interface EngineChangeHandle {
  /** Opens the choice of reader and puts the focus on it. */
  open(): void;
}

/** The readers a person may pick: a paid one is left out once their allowance is spent (`left` 0; null: no limit), and
 *  a guest's list has only the readers that can run now. The owner sees every one, labelled (see readerLabel). */
export function engineChoices(engines: EngineCaps[], left: number | null, owner = false): EngineCaps[] {
  return engines.filter((e) => (left !== 0 || !e.paid) && (owner || e.ready));
}

/** A reader's name in the owner's choice: one that can't run yet says what it lacks. */
export function readerLabel(e: EngineCaps, owner: boolean): string {
  // a guest reads a local reader by what it is good at, never its model's name; an online one by its service
  if (!owner) return e.local ? readerName(e.name, e, false) : e.label;
  if (e.ready) return e.label;
  return e.local ? copy.voice.notSetUp(e.label) : copy.voice.needsKey(e.label);
}

interface Props {
  ref?: Ref<EngineChangeHandle>;
  engines: EngineCaps[];
  /** What is left of the person's allowance; null: no limit. */
  left: number | null;
  /** The owner also sees the readers that can't run yet, labelled with what they lack. */
  owner?: boolean;
  engine: string;
  onEngine: (engine: string) => void;
}

/** The readers a person could switch to: the choices other than the one in use (the current reader may be paid and
 *  no longer offered, so a lone free reader still counts). */
export function otherChoices(engines: EngineCaps[], left: number | null, engine: string, owner = false): EngineCaps[] {
  return engineChoices(engines, left, owner).filter((e) => e.name !== engine);
}

/** The owner's note under CosyVoice 3: what its other weights would trade (perf bench, 2026-12-01). Guests never see it. */
function WeightsNote({ owner, engine }: { owner: boolean; engine: string }) {
  if (!owner || engine !== "cosyvoice3") return null;
  return <p className="mt-1 text-sm text-muted-foreground">{copy.voice.cosyvoiceWeights}</p>;
}

/** Under the chosen reader: what it is good at, when its name alone does not say (VoxCPM2). */
function AboutNote({ caps }: { caps: EngineCaps | undefined }) {
  if (!caps?.about) return null;
  return <p className="mt-1 text-sm text-muted-foreground">{caps.about}</p>;
}

/** Under the chosen reader: the line its licence asks to show ("Built with Fish Audio"), and, for a guest who accepts
 *  its licence, what books made with it are for (owner decision 2026-12-02). */
function LicenceNote({ caps, owner }: { caps: EngineCaps | undefined; owner: boolean }) {
  if (!caps?.attribution && (owner || !caps?.terms)) return null;
  return (
    <>
      {caps.attribution ? <p className="mt-1 text-sm text-muted-foreground">{caps.attribution}</p> : null}
      {!owner && caps.terms ? <p className="mt-1 text-sm text-muted-foreground">{copy.voice.personalUse(caps.terms.id)}</p> : null}
    </>
  );
}

/** The reader line. With another reader to pick it is the choice itself, a Select named Reader; with none, the owner
 *  reads the reader's full name and a guest reads where it runs. Under CosyVoice 3 the owner reads WeightsNote. */
export function EngineChange({ ref, engines: all, left, owner = false, engine, onEngine }: Props) {
  const engines = engineChoices(all, left, owner);
  const another = otherChoices(all, left, engine, owner).length > 0;
  const [open, setOpen] = useState(false);
  const field = useRef<HTMLDivElement>(null);
  const caps = all.find((e) => e.name === engine);

  useImperativeHandle(ref, () => ({
    open: () => {
      field.current?.querySelector<HTMLElement>('[role="combobox"]')?.focus();
      setOpen(true);
    },
  }));

  if (!another) {
    const line = owner ? (caps ? copy.voice.reader(readerLabel(caps, true)) : null) : caps ? (caps.local ? copy.voice.readHere : copy.voice.readOnline) : null;
    if (line === null) return null;
    return (
      <div className="my-2">
        <p className="text-sm text-muted-foreground">{line}</p>
        <AboutNote caps={caps} />
        <LicenceNote caps={caps} owner={owner} />
        <WeightsNote owner={owner} engine={engine} />
      </div>
    );
  }
  // the reader in use may be one no longer offered (paid, nothing left), but the trigger still names it
  const named = caps && !engines.some((e) => e.name === caps.name) ? [caps, ...engines] : engines;
  return (
    <div ref={field} className="my-2">
      <Field>
        <FieldLabel>{copy.voice.readerField}</FieldLabel>
        <Select
          items={named.map((e) => ({ value: e.name, label: readerLabel(e, owner) }))}
          value={engine}
          open={open}
          onOpenChange={setOpen}
          onValueChange={(next) => { if (next) onEngine(next); }}
        >
          <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
          <SelectContent>
            {engines.map((e) => <SelectItem key={e.name} value={e.name}>{readerLabel(e, owner)}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      <AboutNote caps={caps} />
      <LicenceNote caps={caps} owner={owner} />
      <WeightsNote owner={owner} engine={engine} />
    </div>
  );
}
