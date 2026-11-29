import { Checkbox, CheckboxIndicator } from "@ui-sdk/react/checkbox";
import { Field, FieldLabel } from "@ui-sdk/react/field";

interface Props {
  checked: boolean | "indeterminate";
  onChange: (on: boolean) => void;
  label: string;
}

/** A checkbox named by its Field's label, which also takes a click. The UI SDK's stylesheet draws the tick or dash. */
export function Tick({ checked, onChange, label }: Props) {
  return (
    <Field>
      <FieldLabel>
        <Checkbox checked={checked} onCheckedChange={(on) => onChange(on === true)}>
          <CheckboxIndicator />
        </Checkbox>
        {label}
      </FieldLabel>
    </Field>
  );
}
