import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";

export interface EngineChangeHandle {
  /** Opens the choice of reader and puts the focus on it. */
  open(): void;
}

interface Props {
  ref?: Ref<EngineChangeHandle>;
  engines: EngineCaps[];
  engine: string;
  onEngine: (engine: string) => void;
}

/** The reader line; with more than one reader to pick from it has a Change link that opens the choice. */
export function EngineChange({ ref, engines, engine, onEngine }: Props) {
  const [open, setOpen] = useState(false);
  const [focus, setFocus] = useState(0);
  const choice = useRef<HTMLDivElement>(null);
  const caps = engines.find((e) => e.name === engine);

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
        {caps ? copy.voice.reader(caps.label, caps.paid, caps.local) : null}{" "}
        {engines.length > 1 ? (
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}>{copy.voice.change}</button>
        ) : null}
      </p>
      {open && engines.length > 1 ? (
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
