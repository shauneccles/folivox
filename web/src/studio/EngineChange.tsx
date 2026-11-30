import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";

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
  if (!owner || e.ready) return e.label;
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

/** The reader line; with another reader to pick it has a Change link that opens the choice. */
export function EngineChange({ ref, engines: all, left, owner = false, engine, onEngine }: Props) {
  const engines = engineChoices(all, left, owner);
  const another = otherChoices(all, left, engine, owner).length > 0;
  const [open, setOpen] = useState(false);
  const [focus, setFocus] = useState(0);
  const choice = useRef<HTMLDivElement>(null);
  const caps = all.find((e) => e.name === engine);

  useImperativeHandle(ref, () => ({
    open: () => {
      setOpen(true);
      setFocus((n) => n + 1);
    },
  }));

  useEffect(() => {
    if (focus > 0 && open) choice.current?.querySelector<HTMLElement>('[role="combobox"]')?.focus();
  }, [focus, open]);

  return (
    <div>
      <p className="my-2 text-sm">
        {caps ? copy.voice.reader(readerLabel(caps, owner)) : null}{" "}
        {another ? (
          <button type="button" className={button.quiet} onClick={() => setOpen(!open)} aria-expanded={open}>{copy.voice.change}</button>
        ) : null}
      </p>
      {open && another ? (
        <div ref={choice}>
          <Field>
            <FieldLabel>{copy.voice.readerField}</FieldLabel>
            <Select
              items={engines.map((e) => ({ value: e.name, label: readerLabel(e, owner) }))}
              value={engine}
              onValueChange={(next) => {
                if (next) {
                  onEngine(next);
                  setOpen(false);
                }
              }}
            >
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                {engines.map((e) => <SelectItem key={e.name} value={e.name}>{readerLabel(e, owner)}</SelectItem>)}
              </SelectContent>
            </Select>
          </Field>
        </div>
      ) : null}
    </div>
  );
}
