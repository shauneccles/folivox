import { useState } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";

interface Props {
  engines: EngineCaps[];
  engine: string;
  onEngine: (engine: string) => void;
}

/** The reader line; with more than one reader to pick from it has a Change link that opens the choice. */
export function EngineChange({ engines, engine, onEngine }: Props) {
  const [open, setOpen] = useState(false);
  const caps = engines.find((e) => e.name === engine);
  return (
    <div>
      <p>
        {caps ? copy.voice.reader(caps.label, caps.paid, caps.local) : null}{" "}
        {engines.length > 1 ? (
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}>{copy.voice.change}</button>
        ) : null}
      </p>
      {open && engines.length > 1 ? (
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
      ) : null}
    </div>
  );
}
