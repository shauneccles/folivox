import { useEffect, useState } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { useApi } from "../api/client";
import type { EngineCaps, Template, Voice } from "../api/types";
import { copy } from "../copy";
import { Tick } from "../Tick";
import { button } from "../shell/buttons";
import { shortReader } from "../shell/readers";
import { input, selectTrigger, stack } from "../shell/fields";
import { failure } from "./Invite";

interface Props {
  /** Every reader the studio has. */
  engines: EngineCaps[];
  value: Template;
  /** Whose settings these are; null for the template, which offers built-in voices only. */
  personId: string | null;
  /** Saves the settings; a refusal throws and its message is shown. */
  onSave: (settings: Template) => Promise<void>;
}

/** The settings of one guest, or of the template new guests start from. */
export function PersonEditor({ engines, value, personId, onSave }: Props) {
  const api = useApi();
  const [settings, setSettings] = useState<Template>(value);
  const [voices, setVoices] = useState<Voice[] | null>(null);
  /** The reader whose voice list `voices` is; Save waits until it is the chosen one. */
  const [loadedFor, setLoadedFor] = useState<string | null>(null);
  const [failedFor, setFailedFor] = useState<string | null>(null);
  const [allowance, setAllowance] = useState(String(value.allowance_usd));
  const [cleared, setCleared] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const change = (next: Partial<Template>) => {
    setSettings((s) => ({ ...s, ...next }));
    setSaved(false);
    setError(null);
  };

  // Offered: built-in voices and this person's own that the chosen reader can use. A chosen voice that is not
  // among them is cleared, with why when the reader said.
  const engine = settings.default_engine;
  useEffect(() => {
    setVoices(null);
    setFailedFor(null);
    if (!engine) return;
    let current = true;
    api.voices(engine).then(
      (list) => {
        if (!current) return;
        const mine = (v: Voice) => !v.person_id || v.person_id === personId;
        const offered = list.filter((v) => v.usable && mine(v));
        setVoices(offered);
        setLoadedFor(engine);
        setFailedFor(null);
        const chosen = settings.default_voice;
        if (chosen && !offered.some((v) => v.id === chosen)) {
          const found = list.find((v) => v.id === chosen && mine(v));
          setSettings((s) => ({ ...s, default_voice: "" }));
          setCleared(found && !found.usable && found.reason ? copy.people.voiceCleared(found.name, found.reason) : copy.people.voiceUnknownCleared);
        } else {
          setCleared(null);
        }
      },
      () => { if (current) setFailedFor(engine); },
    );
    return () => { current = false; };
    // the voice is judged against each new list only; picking a voice must not refetch
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, engine, personId]);
  /** Save waits only while the start reader's voices load; a list that failed saves with no voice. */
  const failed = !!engine && failedFor === engine;
  const voicesReady = !engine || loadedFor === engine || failed;
  const noVoices = !!engine && (failed || (loadedFor === engine && voices !== null && voices.length === 0));

  function toggle(name: string, on: boolean) {
    const ticked = on ? [...settings.engines, name] : settings.engines.filter((e) => e !== name);
    const first = engines.find((e) => ticked.includes(e.name))?.name ?? ""; // the first still ticked, as listed
    change({
      engines: ticked,
      ...(on || settings.default_engine !== name ? {} : { default_engine: first, default_voice: "" }),
    });
  }

  async function save() {
    setError(null);
    const usd = Number(allowance);
    if (allowance.trim() === "" || !Number.isFinite(usd) || usd < 0) {
      setError(copy.people.allowanceBad);
      return;
    }
    try {
      // a voice nobody could check against the reader's list is not sent: they pick one when they start
      await onSave({ ...settings, allowance_usd: usd, ...(failed ? { default_voice: "" } : {}) });
      setSaved(true);
    } catch (e) {
      setError(failure(e));
    }
  }

  const chosenEngines = engines.filter((e) => settings.engines.includes(e.name));
  // an owner-only reader is never offered; one given before the guard stays listed (ticked) so it can be taken away
  const offered = engines.filter((e) => e.guests !== "owner-only" || value.engines.includes(e.name));
  const tickLabel = (e: EngineCaps) =>
    e.guests === "owner-only" ? copy.people.ownerOnlyKept(e.label) : e.guests === "guest-with-terms" ? copy.people.withTerms(e.label) : e.label;
  const paidTicked = chosenEngines.some((e) => e.paid);
  return (
    <form noValidate className={stack} onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
        <legend className="mb-2 p-0 font-medium">{copy.people.editorEngines}</legend>
        {offered.map((e) => (
          <Tick key={e.name} checked={settings.engines.includes(e.name)} onChange={(on) => toggle(e.name, on)} label={tickLabel(e)} />
        ))}
      </fieldset>
      <Field>
        <FieldLabel>{copy.people.editorEngine}</FieldLabel>
        <Select
          items={chosenEngines.map((e) => ({ value: e.name, label: shortReader(e.label) }))}
          value={settings.default_engine || null}
          placeholder={copy.people.editorEnginePlaceholder}
          onValueChange={(next) => { if (next) change({ default_engine: next }); }}
        >
          <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
          <SelectContent>
            {chosenEngines.map((e) => <SelectItem key={e.name} value={e.name}>{shortReader(e.label)}</SelectItem>)}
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
          <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
          <SelectContent>
            {(voices ?? []).map((v) => <SelectItem key={v.id} value={v.id}>{v.name}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      {cleared ? <p role="status">{cleared}</p> : null}
      {noVoices ? <p>{copy.people.pickLater}</p> : null}
      <Tick checked={settings.may_design} onChange={(may_design) => change({ may_design })} label={copy.people.editorDescribe} />
      <Field>
        <FieldLabel>{copy.people.editorAllowance}</FieldLabel>
        <Input
          className={input}
          type="number"
          min={0}
          step="0.01"
          value={allowance}
          onChange={(e) => { setAllowance(e.currentTarget.value); setSaved(false); setError(null); }}
        />
      </Field>
      <Field>
        <FieldLabel>{copy.people.editorPeriod}</FieldLabel>
        <Select
          items={Object.entries(copy.people.periods).map(([v, label]) => ({ value: v, label }))}
          value={settings.allowance_period}
          onValueChange={(next) => { if (next === "once" || next === "month") change({ allowance_period: next }); }}
        >
          <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
          <SelectContent>
            {Object.entries(copy.people.periods).map(([v, label]) => <SelectItem key={v} value={v}>{label}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      <Tick checked={settings.deliver_abs} onChange={(deliver_abs) => change({ deliver_abs })} label={copy.people.editorDeliver} />
      {allowance.trim() !== "" && Number(allowance) === 0 && (settings.may_design || paidTicked) ? <p>{copy.people.noAllowance}</p> : null}
      {error ? <p role="alert" className="m-0 text-destructive">{error}</p> : null}
      {saved ? <p role="status" className="m-0 text-muted-foreground">{copy.people.saved}</p> : null}
      <button type="submit" className={`${button.primary} self-start`} disabled={!voicesReady}>{copy.people.save}</button>
    </form>
  );
}
