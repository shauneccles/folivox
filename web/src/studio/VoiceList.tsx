import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { ApiFailure, useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { input, selectTrigger } from "../shell/fields";
import { nowPlaying, usePlaying } from "./nowPlaying";

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/**
 * A round play button. The audio element exists only while this id is the one playing, so nothing loads by itself and
 * only one sample sounds at a time. The progress bar and the time appear with it; the time waits for the clip's length.
 */
export function Sample({ id, src, label, stopLabel, text, disabled, failedText = copy.voice.sampleFailed }: {
  id: string; src: string; label: string; stopLabel?: string; text?: string; disabled?: boolean;
  /** Said, politely, when the clip doesn't play. */
  failedText?: string;
}) {
  const on = usePlaying() === id;
  const [failed, setFailed] = useState(false);
  const [at, setAt] = useState(0);
  const [length, setLength] = useState<number | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const fail = () => { nowPlaying.stop(id); setFailed(true); };
  useEffect(() => () => nowPlaying.stop(id), [id]);
  useEffect(() => { if (!on) { setAt(0); setLength(null); } }, [on]);
  // started here rather than by autoplay, so a browser that refuses to play is heard of; a stop before it starts
  // rejects too, and is no failure
  useEffect(() => {
    if (!on) return;
    let current = true;
    audio.current?.play()?.catch(() => { if (current) fail(); });
    return () => { current = false; };
  }, [on]); // eslint-disable-line react-hooks/exhaustive-deps
  const known = length !== null && Number.isFinite(length) && length > 0;
  const share = known ? Math.min(100, Math.round((at / length) * 100)) : 0;
  return (
    <>
      <button type="button" aria-label={on ? stopLabel ?? label : label} aria-pressed={on} disabled={disabled}
        onClick={() => { setFailed(false); if (on) nowPlaying.stop(id); else nowPlaying.play(id); }}
        className={`flex flex-none cursor-pointer items-center justify-center gap-1.5 border border-border font-sans text-sm font-medium disabled:cursor-not-allowed disabled:opacity-(--disabled-opacity) rounded-full ${text ? "h-11 px-4 sm:h-10" : "size-11 sm:size-10"} ${on ? "border-primary bg-primary text-primary-foreground" : "bg-card text-primary"}`}>
        <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="currentColor">
          {on ? <path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" /> : <path d="M8 5.5v13l11-6.5z" />}
        </svg>
        {text}
      </button>
      {on ? (
        <audio ref={audio} src={src}
          onTimeUpdate={(e) => setAt(e.currentTarget.currentTime)}
          onLoadedMetadata={(e) => setLength(e.currentTarget.duration)}
          onEnded={() => nowPlaying.stop(id)}
          onError={fail} />
      ) : null}
      {on ? (
        <div className="order-last flex basis-full items-center gap-3">
          <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={share}
            className="h-1 flex-1 overflow-hidden rounded-full bg-border">
            <div className="h-full bg-primary" style={{ width: `${share}%` }} />
          </div>
          {known ? <span className="font-sans text-[0.8125rem] tabular-nums text-muted-foreground">{clock(at)} / {clock(length)}</span> : null}
        </div>
      ) : null}
      {failed ? <span role="status" className="order-last basis-full text-sm text-muted-foreground">{failedText}</span> : null}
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

const LIBRIVOX = /\s*\(LibriVox\)$/i;

/** The speaker part of a name that starts with its own language and gender ("Russian female · RussLib" -> "RussLib"),
 *  without the "(LibriVox)" the built-in voices end with (the owner reads that once, see VoiceList). */
function speaker(v: Voice): string {
  const lead = `${languageName(v.lang)} ${genderName(v.gender)} · `.toLowerCase();
  const name = v.name.toLowerCase().startsWith(lead) ? v.name.slice(lead.length) : v.name;
  return name.replace(LIBRIVOX, "");
}

/** The book's language first; the server's order otherwise. */
function languageFirst(voices: Voice[], lang?: string): Voice[] {
  return lang ? [...voices.filter((v) => v.lang === lang), ...voices.filter((v) => v.lang !== lang)] : voices;
}

/** Each voice's name as listed: names that more than one voice shows are numbered in list order, "Naf 1", "Naf 2". */
function numbered(order: Voice[]): Map<string, string> {
  const names = order.map(speaker);
  const total = new Map<string, number>();
  for (const name of names) total.set(name, (total.get(name) ?? 0) + 1);
  const seen = new Map<string, number>();
  return new Map(order.map((v, i) => {
    const name = names[i]!;
    const n = (seen.get(name) ?? 0) + 1;
    seen.set(name, n);
    return [v.id, total.get(name)! > 1 ? `${name} ${n}` : name];
  }));
}

/**
 * The voices in the order they are listed: the person's own usable voices, the voices the owner shares with every
 * guest, the usable ones in the book's language
 * (every usable one while no book is open), then under "More voices…" the usable ones in other languages and the
 * ones the reader cannot use. A chosen voice from another language stays with the first group, in view.
 */
export function voiceGroups(voices: Voice[], lang: string | undefined, chosen: string) {
  const usable = voices.filter((v) => v.usable);
  const near = (v: Voice) => v.mine || v.shared || !lang || v.lang === lang || v.id === chosen;
  return {
    mine: languageFirst(usable.filter((v) => v.mine), lang),
    studio: languageFirst(usable.filter((v) => v.shared && !v.mine), lang),
    main: usable.filter((v) => !v.mine && !v.shared && near(v)),
    other: usable.filter((v) => !near(v)),
    unusable: voices.filter((v) => !v.usable),
  };
}

/** Each voice's name as the list shows it (the speaker, numbered, without "(LibriVox)"), with `chosen` the voice picked. */
export function voiceLabels(voices: Voice[], lang: string | undefined, chosen: string): Map<string, string> {
  const { mine, studio, main, other, unusable } = voiceGroups(voices, lang, chosen);
  return numbered([...mine, ...studio, ...main, ...other, ...unusable]);
}

const CARD = "border-border bg-card has-[[role=radio][aria-checked=true]]:border-primary has-[[role=radio][aria-checked=true]]:bg-accent-soft";
const GRID = "m-0 grid list-none grid-cols-1 gap-2 p-0 @[34rem]:grid-cols-2";
const HEADING = "mb-2 mt-4 font-sans text-sm font-medium text-muted-foreground";

interface Props {
  voices: Voice[];
  voice: string;
  onVoice: (id: string) => void;
  /** The open book's language: voices in it are listed first, the others wait under "More voices…". */
  lang?: string;
  /** The person looking: other people's voices (the owner sees them) say whose they are. */
  viewerId?: string;
  /** The owner is told once that the built-in voices are LibriVox readers; a guest is not. */
  guest?: boolean;
  /** Shown as the last card of the last grid listed. */
  tile?: ReactNode;
  /** Shown under the person's own voices (the listen note of a voice's proposal). */
  note?: ReactNode;
}

/**
 * The usable voices as cards, each a radio with its own play button. Behind "More voices…": a Language choice with
 * that language's usable voices, a sample each, and one line per reason saying how many voices the reader can't use.
 */
export function VoiceList({ voices, voice, onVoice, lang, viewerId, guest = false, tile, note }: Props) {
  const api = useApi();
  const { mine, studio, main, other, unusable } = voiceGroups(voices, lang, voice);
  const label = voiceLabels(voices, lang, voice);
  const credit = !guest && voices.some((x) => x.usable && LIBRIVOX.test(x.name));
  const last = main.length > 0 ? "main" : studio.length > 0 ? "studio" : mine.length > 0 ? "mine" : "none";
  // the tile sits last in the grid but isn't one of the radios: the wrapper owns it, so it is read after the group
  const tileId = useId();
  const end = (grid: string) => (tile && last === grid ? <li key="tile" id={tileId} role="none">{tile}</li> : null);
  const reasons = new Map<string | null, number>(); // why the reader can't use a voice -> how many
  for (const v of unusable) reasons.set(v.reason, (reasons.get(v.reason) ?? 0) + 1);
  // the other languages, the chosen voice's among them, so the choice stays put when a voice in it is picked
  const languages = [...new Set(voices.filter((v) => v.usable && !v.mine && !v.shared && lang && v.lang !== lang).map((v) => v.lang))];
  const [picked, setPicked] = useState<string | null>(null);
  const otherLang = picked !== null && languages.includes(picked) ? picked : languages[0];

  const details = (v: Voice) => (
    <span className="min-w-0">
      <strong className="block truncate font-medium">{label.get(v.id) ?? v.name}</strong>{" "}
      <small className="text-muted-foreground">{[languageName(v.lang), genderName(v.gender)].filter(Boolean).join(" · ")}</small>
      {v.person_id && v.person && v.person_id !== viewerId ? <> <small className="text-muted-foreground">{copy.voice.heldBy(v.person.name)}</small></> : null}
    </span>
  );
  const row = (v: Voice) => (
    <li key={v.id} className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border p-2.5 ${CARD}`}>
      <Sample id={`voice-${v.id}`} src={api.voiceSample(v.id)} label={copy.voice.sample(label.get(v.id) ?? v.name)} stopLabel={copy.voice.stopSample(label.get(v.id) ?? v.name)} />
      <label className="flex min-w-0 flex-1 cursor-pointer items-center justify-between gap-3 self-stretch">
        {details(v)}
        <Radio value={v.id}>
          <RadioIndicator />
        </Radio>
      </label>
    </li>
  );

  return (
    <div className="@container" aria-owns={tile ? tileId : undefined}>
      <RadioGroup value={voice} onValueChange={(next) => onVoice(String(next))} aria-label={copy.voice.heading}>
        {/* with no usable voice the tile keeps this grid, so deleting the last one from the tile's dialog keeps it open */}
        {mine.length > 0 || (tile && last === "none") ? (
          <>
            {mine.length > 0 ? <h3 className={HEADING}>{copy.voice.yours}</h3> : null}
            <ul role={mine.length > 0 ? undefined : "none"} className={GRID}>{mine.map(row)}{end("mine")}{end("none")}</ul>
            {mine.length > 0 ? note : null}
          </>
        ) : null}
        {studio.length > 0 ? (
          <>
            <h3 className={HEADING}>{copy.voice.studioVoices}</h3>
            <ul className={GRID}>{studio.map(row)}{end("studio")}</ul>
          </>
        ) : null}
        {main.length > 0 ? (
          <>
            {mine.length > 0 || studio.length > 0 ? <h3 className={HEADING}>{copy.voice.others}</h3> : null}
            <ul className={GRID}>{main.map(row)}{end("main")}</ul>
          </>
        ) : null}
        {credit ? <p className="m-0 mt-2 text-[0.8125rem] text-muted-foreground">{copy.voice.librivox}</p> : null}
        {languages.length > 0 || unusable.length > 0 ? (
          <Collapsible>
            <CollapsibleTrigger className="mt-3 flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 font-sans text-sm font-medium text-muted-foreground hover:text-foreground">
              <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round">
                <circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z" />
              </svg>
              {copy.voice.more}
            </CollapsibleTrigger>
            <CollapsiblePanel>
              {otherLang !== undefined ? (
                <>
                  <Field>
                    <FieldLabel>{copy.voice.language}</FieldLabel>
                    <Select items={languages.map((l) => ({ value: l, label: languageName(l) }))} value={otherLang}
                      onValueChange={(next) => { if (next) setPicked(String(next)); }}>
                      <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
                      <SelectContent>
                        {languages.map((l) => <SelectItem key={l} value={l}>{languageName(l)}</SelectItem>)}
                      </SelectContent>
                    </Select>
                  </Field>
                  <ul className={GRID}>{other.filter((v) => v.lang === otherLang).map(row)}</ul>
                </>
              ) : null}
              {[...reasons].map(([reason, n]) => <p key={reason ?? ""}>{copy.voice.cantUseCount(n, reason)}</p>)}
            </CollapsiblePanel>
          </Collapsible>
        ) : null}
      </RadioGroup>
    </div>
  );
}

/** Rename and delete for a person's own voices (the "Your voices" tab of the dialog). */
export function ManageVoices({ voices, onChanged }: { voices: Voice[]; onChanged: (goneId: string | null) => void }) {
  return (
    <ul className="m-0 grid list-none gap-3 p-0">
      {voices.map((v) => <li key={v.id} className="rounded-lg bg-muted p-3"><Manage voice={v} onChanged={(gone) => onChanged(gone ? v.id : null)} /></li>)}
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
    <div className="grid gap-3">
      <Field>
        <FieldLabel>{copy.voice.renameField(voice.name)}</FieldLabel>
        <Input className={input} value={name} onChange={(e) => setName(e.currentTarget.value)} />
      </Field>
      <button type="button" className={button.secondarySmall} disabled={!name.trim() || name.trim() === voice.name} onClick={() => run(() => api.renameVoice(voice.id, name.trim()), false)}>
        {copy.voice.rename}
      </button>
      <button type="button" className={sure ? button.destructive : button.quiet} onClick={() => (sure ? void run(() => api.deleteVoice(voice.id), true) : setSure(true))}>
        {sure ? copy.voice.removeSure : copy.voice.remove}
      </button>
      {error ? <p role="alert" className="m-0 text-destructive">{error}</p> : null}
    </div>
  );
}
