import { useImperativeHandle, useRef, useState, type Ref } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { selectTrigger } from "../shell/fields";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";

export interface EngineChangeHandle {
  /** Opens the choice of reader and puts the focus on it. */
  open(): void;
}

/** A reader's name in the choice: one that can't run yet says what it lacks. */
export function readerLabel(e: EngineCaps): string {
  if (e.ready) return e.label;
  return e.local ? copy.voice.notSetUp(e.label) : copy.voice.needsKey(e.label);
}

interface Props {
  ref?: Ref<EngineChangeHandle>;
  /** Every reader, those that can't run yet too, labelled with what they lack. */
  engines: EngineCaps[];
  engine: string;
  onEngine: (engine: string) => void;
}

/** The readers to switch to: every one but the one in use. */
export function otherChoices(engines: EngineCaps[], engine: string): EngineCaps[] {
  return engines.filter((e) => e.name !== engine);
}

/** The reader line. With another reader to pick it is the choice itself, a Select named Reader; with none, the
 *  reader's full name. */
export function EngineChange({ ref, engines, engine, onEngine }: Props) {
  const another = otherChoices(engines, engine).length > 0;
  const [open, setOpen] = useState(false);
  const field = useRef<HTMLDivElement>(null);
  const caps = engines.find((e) => e.name === engine);

  useImperativeHandle(ref, () => ({
    open: () => {
      field.current?.querySelector<HTMLElement>('[role="combobox"]')?.focus();
      setOpen(true);
    },
  }));

  if (!another) {
    return caps ? <p className="my-2 text-sm text-muted-foreground">{copy.voice.reader(readerLabel(caps))}</p> : null;
  }
  return (
    <div ref={field} className="my-2">
      <Field>
        <FieldLabel>{copy.voice.readerField}</FieldLabel>
        <Select
          items={engines.map((e) => ({ value: e.name, label: readerLabel(e) }))}
          value={engine}
          open={open}
          onOpenChange={setOpen}
          onValueChange={(next) => { if (next) onEngine(next); }}
        >
          <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
          <SelectContent>
            {engines.map((e) => <SelectItem key={e.name} value={e.name}>{readerLabel(e)}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
    </div>
  );
}