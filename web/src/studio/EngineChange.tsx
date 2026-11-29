import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";

export interface EngineChangeHandle {
  /** Opens the choice of reader and puts the focus on it. */
  open(): void;
}

/** The readers a person may pick: a paid one is left out once their allowance is spent (`left` 0; null: no limit). */
export function engineChoices(engines: EngineCaps[], left: number | null): EngineCaps[] {
  return left === 0 ? engines.filter((e) => !e.paid) : engines;
}

interface Props {
  ref?: Ref<EngineChangeHandle>;
  engines: EngineCaps[];
  /** What is left of the person's allowance; null: no limit. */
  left: number | null;
  engine: string;
  onEngine: (engine: string) => void;
}

/** The readers a person could switch to: the choices other than the one in use (the current reader may be paid and
 *  no longer offered, so a lone free reader still counts). */
export function otherChoices(engines: EngineCaps[], left: number | null, engine: string): EngineCaps[] {
  return engineChoices(engines, left).filter((e) => e.name !== engine);
}

/** The reader line; with another reader to pick it has a Change link that opens the choice. */
export function EngineChange({ ref, engines: all, left, engine, onEngine }: Props) {
  const engines = engineChoices(all, left);
  const another = otherChoices(all, left, engine).length > 0;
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
      <p>
        {caps ? copy.voice.reader(caps.label) : null}{" "}
        {another ? (
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}>{copy.voice.change}</button>
        ) : null}
      </p>
      {open && another ? (
        <div ref={choice}>
          <Field>
            <FieldLabel>{copy.voice.readerField}</FieldLabel>
            <Select
              items={engines.map((e) => ({ value: e.name, label: e.label }))}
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
                {engines.map((e) => <SelectItem key={e.name} value={e.name}>{e.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </Field>
        </div>
      ) : null}
    </div>
  );
}
