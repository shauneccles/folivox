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

/** A reader's name in the owner's choice, with where it runs and what it costs; one that can't run yet says what it
 *  lacks instead. */
export function readerLabel(e: EngineCaps): string {
  if (e.ready) return copy.voice.where(e.label, e.local);
  return e.local ? copy.voice.notSetUp(e.label) : copy.voice.needsKey(e.label);
}

interface Props {
  ref?: Ref<EngineChangeHandle>;
  engines: EngineCaps[];
  engine: string;
  onEngine: (engine: string) => void;
}

/** The readers the owner could switch to: every one but the one in use, ready or not (each is labelled). */
export function otherChoices(engines: EngineCaps[], engine: string): EngineCaps[] {
  return engines.filter((e) => e.name !== engine);
}

/** The owner's note under CosyVoice 3: what its other weights would trade (perf bench, 2026-12-01). */
function WeightsNote({ engine }: { engine: string }) {
  if (engine !== "cosyvoice3") return null;
  return <p className="mt-1 text-sm text-muted-foreground">{copy.voice.cosyvoiceWeights}</p>;
}

/** Under the chosen reader: what it is good at, as a guest's card says it, and the line its licence asks to show
 *  ("Built with Fish Audio"). */
function Notes({ caps, engine }: { caps: EngineCaps | undefined; engine: string }) {
  const about = copy.readers.about[engine];
  return (
    <>
      {about ? <p className="mt-1 text-sm text-muted-foreground">{about}</p> : null}
      {caps?.attribution ? <p className="mt-1 text-sm text-muted-foreground">{caps.attribution}</p> : null}
      <WeightsNote engine={engine} />
    </>
  );
}

/** The owner's reader line (a guest compares readers by ear in ReaderChoice, review M1). With another reader to pick
 *  it is the choice itself, a Select named Reader; with none, the reader's name. */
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
    if (!caps) return null;
    return (
      <div className="my-2">
        <p className="text-sm text-muted-foreground">{copy.voice.reader(readerLabel(caps))}</p>
        <Notes caps={caps} engine={engine} />
      </div>
    );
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
      <Notes caps={caps} engine={engine} />
    </div>
  );
}
