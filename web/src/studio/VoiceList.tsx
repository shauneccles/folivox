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

/** Each voice's name as listed: a name met again further down the list is numbered " (2)", " (3)". */
function numbered(order: Voice[]): Map<string, string> {
  const seen = new Map<string, number>();
  return new Map(order.map((v) => {
    const n = (seen.get(v.name) ?? 0) + 1;
    seen.set(v.name, n);
    return [v.id, n > 1 ? `${v.name} (${n})` : v.name];
  }));
}

/**
 * The voices in the order they are listed: the person's own usable voices, the usable ones in the book's language
 * (every usable one while no book is open), then under "More voices…" the usable ones in other languages and the
 * ones the reader cannot use. A chosen voice from another language stays with the first group, in view.
 */
export function voiceGroups(voices: Voice[], lang: string | undefined, chosen: string) {
  const usable = voices.filter((v) => v.usable);
  const near = (v: Voice) => v.mine || !lang || v.lang === lang || v.id === chosen;
  return {
    mine: languageFirst(usable.filter((v) => v.mine), lang),
    main: usable.filter((v) => !v.mine && near(v)),
    other: usable.filter((v) => !near(v)),
    unusable: voices.filter((v) => !v.usable),
  };
}

/** Each voice's name as the list shows it, numbered, with `chosen` the voice picked. */
export function voiceLabels(voices: Voice[], lang: string | undefined, chosen: string): Map<string, string> {
  const { mine, main, other, unusable } = voiceGroups(voices, lang, chosen);
  return numbered([...mine, ...main, ...other, ...unusable]);
}

interface Props {
  voices: Voice[];
  voice: string;
  onVoice: (id: string) => void;
  /** The open book's language: voices in it are listed first, the others wait under "More voices…". */
  lang?: string;
  /** The person looking: other people's voices (the owner sees them) say whose they are. */
  viewerId?: string;
}

/**
 * The usable voices as radios, and one button to hear the chosen one. Voices in other languages, with a sample each,
 * and the ones the reader cannot use, with why written once, sit behind "More voices…".
 */
export function VoiceList({ voices, voice, onVoice, lang, viewerId }: Props) {
  const api = useApi();
  const { mine, main, other, unusable } = voiceGroups(voices, lang, voice);
  const label = voiceLabels(voices, lang, voice);
  const chosen = voices.find((v) => v.id === voice && v.usable);
  const reasons = [...new Set(unusable.map((v) => v.reason).filter((r): r is string => !!r))];

  const details = (v: Voice) => (
    <span className="voice-name">
      <strong>{speaker({ ...v, name: label.get(v.id) ?? v.name })}</strong>{" "}
      <small>{[languageName(v.lang), genderName(v.gender)].filter(Boolean).join(" · ")}</small>
      {v.person_id && v.person && v.person_id !== viewerId ? <> <small>{copy.voice.heldBy(v.person.name)}</small></> : null}
    </span>
  );
  const row = (v: Voice, withSample: boolean) => (
    <li key={v.id}>
      <label>
        <Radio value={v.id}><RadioIndicator /></Radio>
        {details(v)}
      </label>
      {withSample ? <Sample src={api.voiceSample(v.id)} label={copy.voice.sample(label.get(v.id) ?? v.name)} stopLabel={copy.voice.stopSample(label.get(v.id) ?? v.name)} /> : null}
    </li>
  );

  return (
    <RadioGroup value={voice} onValueChange={(next) => onVoice(String(next))} aria-label={copy.voice.heading}>
      {mine.length > 0 ? (
        <>
          <h3>{copy.voice.yours}</h3>
          <ul>{mine.map((v) => row(v, false))}</ul>
        </>
      ) : null}
      {main.length > 0 ? (
        <>
          {mine.length > 0 ? <h3>{copy.voice.others}</h3> : null}
          <ul>{main.map((v) => row(v, false))}</ul>
        </>
      ) : null}
      <Sample
        src={chosen ? api.voiceSample(chosen.id) : ""}
        disabled={!chosen}
        label={chosen ? copy.voice.hear(label.get(chosen.id) ?? chosen.name) : copy.voice.sampleNone}
        stopLabel={chosen ? copy.voice.stopSample(label.get(chosen.id) ?? chosen.name) : undefined}
        text={chosen ? copy.voice.hear(label.get(chosen.id) ?? chosen.name) : copy.voice.sampleNone}
      />
      {other.length > 0 || unusable.length > 0 ? (
        <Collapsible className="more-voices">
          <CollapsibleTrigger>{copy.voice.more}</CollapsibleTrigger>
          <CollapsiblePanel>
            {other.length > 0 ? (
              <>
                <h3>{copy.voice.otherLanguages}</h3>
                <ul>{other.map((v) => row(v, true))}</ul>
              </>
            ) : null}
            {unusable.length > 0 ? (
              <>
                <h3>{copy.voice.notForReader}</h3>
                {reasons.map((r) => <p key={r}>{r}</p>)}
                <ul className="voices-off">{unusable.map((v) => <li key={v.id}>{details(v)}</li>)}</ul>
              </>
            ) : null}
          </CollapsiblePanel>
        </Collapsible>
      ) : null}
    </RadioGroup>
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
