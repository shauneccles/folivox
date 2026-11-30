import { useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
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

/** The speaker part of a name that starts with its own language and gender ("Russian female · RussLib" -> "RussLib");
 *  for a guest, without the "(LibriVox)" the built-in voices end with. */
function speaker(v: Voice, guest: boolean): string {
  const lead = `${languageName(v.lang)} ${genderName(v.gender)} · `.toLowerCase();
  const name = v.name.toLowerCase().startsWith(lead) ? v.name.slice(lead.length) : v.name;
  return guest ? name.replace(/\s*\(LibriVox\)$/i, "") : name;
}

/** The book's language first; the server's order otherwise. */
function languageFirst(voices: Voice[], lang?: string): Voice[] {
  return lang ? [...voices.filter((v) => v.lang === lang), ...voices.filter((v) => v.lang !== lang)] : voices;
}

/** Each voice's name as listed: a name met again further down the list is numbered " (2)", " (3)". */
function numbered(order: Voice[], guest: boolean): Map<string, string> {
  const seen = new Map<string, number>();
  return new Map(order.map((v) => {
    const name = speaker(v, guest);
    const n = (seen.get(name) ?? 0) + 1;
    seen.set(name, n);
    return [v.id, n > 1 ? `${name} (${n})` : name];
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

/** Each voice's name as the list shows it (the speaker, numbered; a guest's without "(LibriVox)"), with `chosen` the
 *  voice picked. */
export function voiceLabels(voices: Voice[], lang: string | undefined, chosen: string, guest = false): Map<string, string> {
  const { mine, main, other, unusable } = voiceGroups(voices, lang, chosen);
  return numbered([...mine, ...main, ...other, ...unusable], guest);
}

interface Props {
  voices: Voice[];
  voice: string;
  /** `pressed`: chosen by a click or Space, not by the arrow keys moving through the list. Pressing the chosen voice
   *  reports it again, pressed (the group's own change skips a value that didn't change). */
  onVoice: (id: string, pressed: boolean) => void;
  /** The open book's language: voices in it are listed first, the others wait under "More voices…". */
  lang?: string;
  /** The person looking: other people's voices (the owner sees them) say whose they are. */
  viewerId?: string;
  /** A guest reads the built-in voices' names without "(LibriVox)". */
  guest?: boolean;
}

/**
 * The usable voices as radios, and one button to hear the chosen one. Behind "More voices…": a Language choice with
 * that language's usable voices, a sample each, and one line per reason saying how many voices the reader can't use.
 */
export function VoiceList({ voices, voice, onVoice, lang, viewerId, guest = false }: Props) {
  const api = useApi();
  const { mine, main, other, unusable } = voiceGroups(voices, lang, voice);
  const label = voiceLabels(voices, lang, voice, guest);
  const chosen = voices.find((v) => v.id === voice && v.usable);
  const reasons = new Map<string | null, number>(); // why the reader can't use a voice -> how many
  for (const v of unusable) reasons.set(v.reason, (reasons.get(v.reason) ?? 0) + 1);
  // the other languages, the chosen voice's among them, so the choice stays put when a voice in it is picked
  const languages = [...new Set(voices.filter((v) => v.usable && !v.mine && lang && v.lang !== lang).map((v) => v.lang))];
  const [picked, setPicked] = useState<string | null>(null);
  const otherLang = picked !== null && languages.includes(picked) ? picked : languages[0];

  const details = (v: Voice) => (
    <span className="voice-name">
      <strong>{label.get(v.id) ?? v.name}</strong>{" "}
      <small>{[languageName(v.lang), genderName(v.gender)].filter(Boolean).join(" · ")}</small>
      {v.person_id && v.person && v.person_id !== viewerId ? <> <small>{copy.voice.heldBy(v.person.name)}</small></> : null}
    </span>
  );
  const row = (v: Voice, withSample: boolean) => (
    <li key={v.id}>
      <label>
        <Radio value={v.id} onClick={() => { if (v.id === voice) onVoice(v.id, true); }}
          onKeyDown={(e) => { if (e.key === " " && v.id === voice) onVoice(v.id, true); }}>
          <RadioIndicator />
        </Radio>
        {details(v)}
      </label>
      {withSample ? <Sample src={api.voiceSample(v.id)} label={copy.voice.sample(label.get(v.id) ?? v.name)} stopLabel={copy.voice.stopSample(label.get(v.id) ?? v.name)} /> : null}
    </li>
  );

  return (
    <RadioGroup value={voice} onValueChange={(next, how) => onVoice(String(next), how.reason === "item-press")} aria-label={copy.voice.heading}>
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
      {languages.length > 0 || unusable.length > 0 ? (
        <Collapsible className="more-voices">
          <CollapsibleTrigger>{copy.voice.more}</CollapsibleTrigger>
          <CollapsiblePanel>
            {otherLang !== undefined ? (
              <>
                <Field>
                  <FieldLabel>{copy.voice.language}</FieldLabel>
                  <Select items={languages.map((l) => ({ value: l, label: languageName(l) }))} value={otherLang}
                    onValueChange={(next) => { if (next) setPicked(String(next)); }}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {languages.map((l) => <SelectItem key={l} value={l}>{languageName(l)}</SelectItem>)}
                    </SelectContent>
                  </Select>
                </Field>
                <ul>{other.filter((v) => v.lang === otherLang).map((v) => row(v, true))}</ul>
              </>
            ) : null}
            {[...reasons].map(([reason, n]) => <p key={reason ?? ""}>{copy.voice.cantUseCount(n, reason)}</p>)}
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
