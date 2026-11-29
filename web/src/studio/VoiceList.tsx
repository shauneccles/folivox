import { useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { ApiFailure, useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";

/** A sample button. The audio element exists only after a click, so nothing plays or loads by itself. */
export function Sample({ src, label, stopLabel }: { src: string; label: string; stopLabel?: string }) {
  const [on, setOn] = useState(false);
  return (
    <>
      <button type="button" aria-label={on ? stopLabel ?? label : label} aria-pressed={on} onClick={() => setOn(!on)}>
        {on ? "■" : "▶"}
      </button>
      {on ? <audio src={src} autoPlay onEnded={() => setOn(false)} /> : null}
    </>
  );
}

export function languageName(code: string): string {
  if (copy.voice.languages[code]) return copy.voice.languages[code];
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}

function genderName(g: string): string {
  return g === "f" ? copy.voice.female : g === "m" ? copy.voice.male : "";
}

interface Props {
  voices: Voice[];
  voice: string;
  onVoice: (id: string) => void;
  /** Called after a voice was renamed or deleted, so the list is fetched again. */
  onChanged: () => void;
}

export function VoiceList({ voices, voice, onVoice, onChanged }: Props) {
  const api = useApi();
  const [managing, setManaging] = useState(false);
  const usable = voices.filter((v) => v.usable);
  const mine = usable.filter((v) => v.mine);
  const others = usable.filter((v) => !v.mine);
  const unusable = voices.filter((v) => !v.usable);

  const row = (v: Voice) => (
    <li key={v.id}>
      <label>
        <Radio value={v.id} disabled={!v.usable}><RadioIndicator /></Radio>
        <strong>{v.name}</strong> {[languageName(v.lang), genderName(v.gender)].filter(Boolean).join(", ")}
      </label>
      {v.usable ? <Sample src={api.voiceSample(v.id)} label={copy.voice.sample(v.name)} stopLabel={copy.voice.stopSample(v.name)} /> : null}
      {!v.usable && v.reason ? <span> {v.reason}</span> : null}
      {managing && v.mine ? (
        <Manage
          voice={v}
          onChanged={(gone) => {
            if (gone && v.id === voice) onVoice("");
            onChanged();
          }}
        />
      ) : null}
    </li>
  );

  return (
    <RadioGroup value={voice} onValueChange={(next) => onVoice(String(next))} aria-label={copy.voice.heading}>
      {usable.length === 0 ? <p>{copy.voice.none}</p> : null}
      {mine.length > 0 ? (
        <>
          <h3>{copy.voice.yours}</h3>
          <ul>{mine.map(row)}</ul>
          <button type="button" onClick={() => setManaging(!managing)} aria-pressed={managing}>
            {managing ? copy.voice.doneManaging : copy.voice.manage}
          </button>
        </>
      ) : null}
      {others.length > 0 ? (
        <>
          {mine.length > 0 ? <h3>{copy.voice.others}</h3> : null}
          <ul>{others.map(row)}</ul>
        </>
      ) : null}
      {unusable.length > 0 ? (
        <Collapsible>
          <CollapsibleTrigger>{copy.voice.more}</CollapsibleTrigger>
          <CollapsiblePanel><ul>{unusable.map(row)}</ul></CollapsiblePanel>
        </Collapsible>
      ) : null}
    </RadioGroup>
  );
}

function Manage({ voice, onChanged }: { voice: Voice; onChanged: (gone: boolean) => void }) {
  const api = useApi();
  const [name, setName] = useState(voice.name);
  const [sure, setSure] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(work: () => Promise<unknown>, gone: boolean) {
    setError(null);
    try {
      await work();
      onChanged(gone);
    } catch (e) {
      setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    }
  }
  return (
    <div>
      <input aria-label={copy.voice.renameField(voice.name)} value={name} onChange={(e) => setName(e.currentTarget.value)} />
      <button type="button" disabled={!name.trim() || name.trim() === voice.name} onClick={() => run(() => api.renameVoice(voice.id, name.trim()), false)}>
        {copy.voice.rename}
      </button>
      <button type="button" onClick={() => (sure ? void run(() => api.deleteVoice(voice.id), true) : setSure(true))}>
        {sure ? copy.voice.removeSure : copy.voice.remove}
      </button>
      {error ? <p role="alert">{error}</p> : null}
    </div>
  );
}
