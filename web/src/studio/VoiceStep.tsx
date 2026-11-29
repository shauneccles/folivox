import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { useMe } from "../shell/useMe";
import { EngineChange, type EngineChangeHandle } from "./EngineChange";
import { MakeVoice } from "./MakeVoice";
import { VoiceList } from "./VoiceList";

/** What the make step's fixes ask of this step. */
export interface VoiceStepHandle {
  /** Opens the choice of reader (when there is one to make). */
  pickEngine(): void;
  /** Puts the focus on the chosen voice, or the first one that can be picked. */
  pickVoice(): void;
}

interface Props {
  ref?: Ref<VoiceStepHandle>;
  engine: string;
  voice: string;
  onEngine: (engine: string) => void;
  onVoice: (voice: string) => void;
  /** The chosen voice's name, reported as it becomes known; empty while it isn't. */
  onVoiceName?: (name: string) => void;
  /** The open book's language. */
  lang?: string;
}

export function VoiceStep({ ref, engine, voice, onEngine, onVoice, onVoiceName, lang }: Props) {
  const api = useApi();
  const { me } = useMe();
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [warnings, setWarnings] = useState<string[]>([]);
  /** The design whose takes wait to be kept, held here so closing the dialog does not lose them. */
  const [design, setDesign] = useState<string | null>(null);
  /** A voice the page chose for the person (null: none). */
  const autoPicked = useRef<string | null>(null);
  /** The person has picked, or made, a voice themselves, so the page leaves the choice alone. */
  const picked = useRef(false);
  /** Voices have been listed once, so the page's own choice has had its chance. */
  const listedOnce = useRef(false);

  useEffect(() => {
    let live = true;
    setFailed(false);
    setVoices(null); // the old reader's answers must not be shown for the new one
    api.voices(engine).then(
      (v) => { if (live) setVoices(v); },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [api, engine, reload]);

  // A new person has no voice yet, and a default the reader cannot use is no choice: the page picks the first usable
  // voice, in the book's language when it can, and the radio shows it. Once the person picks, or the reader changes
  // under a voice they have, the choice is left alone (the preflight says what is wrong with it).
  useEffect(() => {
    if (voices === null || picked.current) return;
    const usable = voices.filter((v) => v.usable);
    const current = voices.find((v) => v.id === voice);
    const mine = !listedOnce.current ? !current?.usable : voice === "" || voice === autoPicked.current;
    listedOnce.current = true;
    if (!mine) return;
    const next = (usable.find((v) => v.lang === lang) ?? usable[0])?.id;
    if (next && next !== voice) {
      autoPicked.current = next;
      onVoice(next);
    }
  }, [voices, lang]); // eslint-disable-line react-hooks/exhaustive-deps

  // A voice the reader cannot use stays chosen: it shows why, and the preflight blocks until the person picks another.
  const chosen = voices?.find((v) => v.id === voice);
  const chosenName = chosen?.name ?? "";
  useEffect(() => { onVoiceName?.(chosenName); }, [chosenName]); // eslint-disable-line react-hooks/exhaustive-deps

  const section = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const engineChange = useRef<EngineChangeHandle>(null);
  useImperativeHandle(ref, () => ({
    pickEngine: () => engineChange.current?.open(),
    pickVoice: () => {
      const radios = Array.from(section.current?.querySelectorAll<HTMLElement>('[role="radio"]') ?? []).filter(
        (r) => !r.hasAttribute("disabled") && r.getAttribute("aria-disabled") !== "true" && !r.closest("[hidden]"));
      (radios.find((r) => r.getAttribute("aria-checked") === "true") ?? radios[0] ?? heading.current)?.focus();
    },
  }));

  return (
    <section ref={section} aria-labelledby="voice-step">
      <h2 id="voice-step" ref={heading} tabIndex={-1}>{copy.voice.heading}</h2>
      {me ? <EngineChange ref={engineChange} engines={me.engines} left={me.allowance.left} engine={engine} onEngine={onEngine} /> : null}
      {failed ? <p role="alert">{copy.somethingWentWrong}</p> : null}
      {chosen && !chosen.usable && chosen.reason ? <p role="alert">{copy.voice.cantUse(chosen.name, chosen.reason)}</p> : null}
      {voices === null ? (
        failed ? null : <p role="status">{copy.voice.loading}</p>
      ) : (
        <VoiceList voices={voices} voice={voice} lang={lang} viewerId={me?.id}
          onVoice={(id) => { picked.current = true; onVoice(id); }} />
      )}
      {warnings.map((w) => <p key={w} role="status">{w}</p>)}
      {me ? (
        <MakeVoice
          me={me}
          engine={engine}
          design={design}
          onDesign={setDesign}
          mine={(voices ?? []).filter((v) => v.mine)}
          onChanged={(gone) => {
            if (gone !== null && gone === voice) onVoice("");
            setReload((n) => n + 1);
          }}
          onMade={(v, w) => {
            setWarnings(w);
            setReload((n) => n + 1);
            picked.current = true;
            onVoice(v.id);
          }}
        />
      ) : null}
    </section>
  );
}
