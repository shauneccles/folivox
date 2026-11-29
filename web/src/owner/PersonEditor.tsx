import { useEffect, useState } from "react";
import { Checkbox, CheckboxIndicator } from "@ui-sdk/react/checkbox";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { useApi } from "../api/client";
import type { EngineCaps, Template, Voice } from "../api/types";
import { copy } from "../copy";
import { failure } from "./Invite";

interface Props {
  /** Every reader the studio has. */
  engines: EngineCaps[];
  value: Template;
  /** Saves the settings; a refusal throws and its message is shown. */
  onSave: (settings: Template) => Promise<void>;
}

/** The settings of one guest, or of the template new guests start from. */
export function PersonEditor({ engines, value, onSave }: Props) {
  const api = useApi();
  const [settings, setSettings] = useState<Template>(value);
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [cleared, setCleared] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const change = (next: Partial<Template>) => {
    setSettings((s) => ({ ...s, ...next }));
    setSaved(false);
  };

  // Only voices the chosen reader can use are offered; one chosen earlier that it cannot use is cleared, with why.
  const engine = settings.default_engine;
  useEffect(() => {
    setVoices(null);
    if (!engine) return;
    let current = true;
    api.voices(engine).then(
      (list) => {
        if (!current) return;
        setVoices(list.filter((v) => v.usable));
        const chosen = list.find((v) => v.id === settings.default_voice);
        if (chosen && !chosen.usable) {
          setSettings((s) => ({ ...s, default_voice: "" }));
          setCleared(copy.people.voiceCleared(chosen.name, chosen.reason ?? ""));
        } else {
          setCleared(null);
        }
      },
      () => { if (current) setError(copy.somethingWentWrong); },
    );
    return () => { current = false; };
    // the voice is judged against each new list only; picking a voice must not refetch
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, engine]);

  function toggle(name: string, on: boolean) {
    const engines = on ? [...settings.engines, name] : settings.engines.filter((e) => e !== name);
    change({
      engines,
      ...(on || settings.default_engine !== name ? {} : { default_engine: engines[0] ?? "", default_voice: "" }),
    });
  }

  async function save() {
    setError(null);
    try {
      await onSave(settings);
      setSaved(true);
    } catch (e) {
      setError(failure(e));
    }
  }

  const chosenEngines = engines.filter((e) => settings.engines.includes(e.name));
  return (
    <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <fieldset>
        <legend>{copy.people.editorEngines}</legend>
        {engines.map((e) => (
            <label key={e.name}>
              <Checkbox checked={settings.engines.includes(e.name)} onCheckedChange={(c) => toggle(e.name, c === true)}>
                <CheckboxIndicator>✓</CheckboxIndicator>
              </Checkbox>
              {e.label}
            </label>
        ))}
      </fieldset>
      <Field>
        <FieldLabel>{copy.people.editorEngine}</FieldLabel>
        <Select
          items={chosenEngines.map((e) => ({ value: e.name, label: e.label }))}
          value={settings.default_engine || null}
          placeholder={copy.people.editorEnginePlaceholder}
          onValueChange={(next) => { if (next) change({ default_engine: next }); }}
        >
          <SelectTrigger><SelectValue /></SelectTrigger>
          <SelectContent>
            {chosenEngines.map((e) => <SelectItem key={e.name} value={e.name}>{e.label}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      <Field>
        <FieldLabel>{copy.people.editorVoice}</FieldLabel>
        <Select
          items={(voices ?? []).map((v) => ({ value: v.id, label: v.name }))}
          value={settings.default_voice || null}
          placeholder={voices === null && engine ? copy.people.editorVoicesLoading : copy.people.editorVoicePlaceholder}
          onValueChange={(next) => { if (next) change({ default_voice: next }); }}
        >
          <SelectTrigger><SelectValue /></SelectTrigger>
          <SelectContent>
            {(voices ?? []).map((v) => <SelectItem key={v.id} value={v.id}>{v.name}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      {cleared ? <p role="status">{cleared}</p> : null}
      <label>
        <Checkbox checked={settings.may_design} onCheckedChange={(c) => change({ may_design: c === true })}>
          <CheckboxIndicator>✓</CheckboxIndicator>
        </Checkbox>
        {copy.people.editorDescribe}
      </label>
      <Field>
        <FieldLabel>{copy.people.editorAllowance}</FieldLabel>
        <Input
          type="number"
          min={0}
          step="0.01"
          value={String(settings.allowance_usd)}
          onChange={(e) => {
            const usd = Number(e.currentTarget.value);
            if (Number.isFinite(usd) && usd >= 0) change({ allowance_usd: usd });
          }}
        />
      </Field>
      <Field>
        <FieldLabel>{copy.people.editorPeriod}</FieldLabel>
        <Select
          items={Object.entries(copy.people.periods).map(([v, label]) => ({ value: v, label }))}
          value={settings.allowance_period}
          onValueChange={(next) => { if (next === "once" || next === "month") change({ allowance_period: next }); }}
        >
          <SelectTrigger><SelectValue /></SelectTrigger>
          <SelectContent>
            {Object.entries(copy.people.periods).map(([v, label]) => <SelectItem key={v} value={v}>{label}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      <label>
        <Checkbox checked={settings.deliver_abs} onCheckedChange={(c) => change({ deliver_abs: c === true })}>
          <CheckboxIndicator>✓</CheckboxIndicator>
        </Checkbox>
        {copy.people.editorDeliver}
      </label>
      {error ? <p role="alert">{error}</p> : null}
      {saved ? <p role="status">{copy.people.saved}</p> : null}
      <button type="submit">{copy.people.save}</button>
    </form>
  );
}
