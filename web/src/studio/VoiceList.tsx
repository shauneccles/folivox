import { useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { ApiFailure, useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";

/** A sample button. The audio element exists only after a click, so nothing plays or loads by itself. */
export function Sample({ src, label, stopLabel, text, disabled }: {
  src: string; label: string; stopLabel?: string; text?: string; disabled?: boolean;
}) {
  const [on, setOn] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <>
      <button type="button" aria-label={on ? stopLabel ?? label : label} aria-pressed={on} disabled={disabled}
        onClick={() => { setFailed(false); setOn(!on); }}>
        {on ? "■" : "▶"}{text ? ` ${text}` : ""}
      </button>
      {on ? <audio src={src} autoPlay onEnded={() => setOn(false)} onError={() => { setOn(false); setFailed(true); }} /> : null}
      {failed ? <span role="alert">{copy.make.clipFailed}</span> : null}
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

/** The speaker part of a name that starts with its own language and gender ("Russian female · RussLib" -> "RussLib"). */
function speaker(v: Voice): string {
  const lead = `${languageName(v.lang)} ${genderName(v.gender)} · `.toLowerCase();
  return v.name.toLowerCase().startsWith(lead) ? v.name.slice(lead.length) : v.name;
}

/** The book's language first; the server's order otherwise. */
function languageFirst(voices: Voice[], lang?: string): Voice[] {
  return lang ? [...voices.filter((v) => v.lang === lang), ...voices.filter((v) => v.lang !== lang)] : voices;
}

interface Props {
  voices: Voice[];
  voice: string;
  onVoice: (id: string) => void;
  /** The open book's language: voices in it are listed first. */
  lang?: string;
  /** The person looking: other people's voices (the owner sees them) say whose they are. */
  viewerId?: string;
}

/**
 * The usable voices as radios, and one button to hear the chosen one. The other voices, with a sample each, sit
 * behind "More voices…".
 */
export function VoiceList({ voices, voice, onVoice, lang, viewerId }: Props) {
  const api = useApi();
  const usable = voices.filter((v) => v.usable);
  const mine = languageFirst(usable.filter((v) => v.mine), lang);
  const others = languageFirst(usable.filter((v) => !v.mine), lang);
  const unusable = voices.filter((v) => !v.usable);
  const chosen = voices.find((v) => v.id === voice);

  const row = (v: Voice, withSample: boolean) => (
    <li key={v.id}>
      <label>
        <Radio value={v.id} disabled={!v.usable}><RadioIndicator /></Radio>
        <span className="voice-name">
          <strong>{speaker(v)}</strong> <small>{[languageName(v.lang), genderName(v.gender)].filter(Boolean).join(" · ")}</small>
          {v.person_id && v.person && v.person_id !== viewerId ? <> <small>{copy.voice.heldBy(v.person.name)}</small></> : null}
        </span>
      </label>
      {withSample ? <Sample src={api.voiceSample(v.id)} label={copy.voice.sample(v.name)} stopLabel={copy.voice.stopSample(v.name)} /> : null}
      {!v.usable && v.reason ? <span> {v.reason}</span> : null}
    </li>
  );

  return (
    <>
      <RadioGroup value={voice} onValueChange={(next) => onVoice(String(next))} aria-label={copy.voice.heading}>
        {usable.length === 0 ? <p>{copy.voice.none}</p> : null}
        {mine.length > 0 ? (
          <>
            <h3>{copy.voice.yours}</h3>
            <ul>{mine.map((v) => row(v, false))}</ul>
          </>
        ) : null}
        {others.length > 0 ? (
          <>
            {mine.length > 0 ? <h3>{copy.voice.others}</h3> : null}
            <ul>{others.map((v) => row(v, false))}</ul>
          </>
        ) : null}
        <Sample
          src={chosen ? api.voiceSample(chosen.id) : ""}
          disabled={!chosen}
          label={chosen ? copy.voice.hear(chosen.name) : copy.voice.sampleNone}
          stopLabel={chosen ? copy.voice.stopSample(chosen.name) : undefined}
          text={chosen ? copy.voice.hear(chosen.name) : copy.voice.sampleNone}
        />
        {unusable.length > 0 ? (
          <Collapsible>
            <CollapsibleTrigger>{copy.voice.more}</CollapsibleTrigger>
            <CollapsiblePanel><ul>{unusable.map((v) => row(v, true))}</ul></CollapsiblePanel>
          </Collapsible>
        ) : null}
      </RadioGroup>
    </>
  );
}

/** Rename and delete for a person's own voices (the "Your voices" tab of the dialog). */
export function ManageVoices({ voices, onChanged }: { voices: Voice[]; onChanged: (goneId: string | null) => void }) {
  return (
    <ul>
      {voices.map((v) => <li key={v.id}><Manage voice={v} onChanged={(gone) => onChanged(gone ? v.id : null)} /></li>)}
    </ul>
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
      <Field>
        <FieldLabel>{copy.voice.renameField(voice.name)}</FieldLabel>
        <Input value={name} onChange={(e) => setName(e.currentTarget.value)} />
      </Field>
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
