import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { copy } from "../copy";
import { selectTrigger } from "../shell/fields";

// The Gender and Language fields of a new voice, recorded, uploaded or described.

export function GenderField({ value, onChange }: { value: string; onChange: (g: string) => void }) {
  return (
    <Field>
      <FieldLabel>{copy.voice.gender}</FieldLabel>
      <RadioGroup value={value} onValueChange={(g) => onChange(String(g))}>
        <label><Radio value="f"><RadioIndicator /></Radio>{copy.voice.female}</label>
        <label><Radio value="m"><RadioIndicator /></Radio>{copy.voice.male}</label>
      </RadioGroup>
    </Field>
  );
}

export function LanguageField({ value, onChange, only }: { value: string; onChange: (l: string) => void; only?: string[] }) {
  const entries = Object.entries(copy.voice.languages).filter(([code]) => !only || only.includes(code));
  return (
    <Field>
      <FieldLabel>{copy.voice.language}</FieldLabel>
      <Select
        items={entries.map(([v, label]) => ({ value: v, label }))}
        value={value}
        onValueChange={(next) => { if (next) onChange(next); }}
      >
        <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
        <SelectContent>
          {entries.map(([v, label]) => <SelectItem key={v} value={v}>{label}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
  );
}

/** Records 10 to 30 seconds from the microphone; where the browser cannot, it points to Upload. */
