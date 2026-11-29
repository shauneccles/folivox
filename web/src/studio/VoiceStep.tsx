import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { useMe } from "../shell/useMe";
import { EngineChange, type EngineChangeHandle } from "./EngineChange";
import { MakeVoice } from "./MakeVoice";
import { Pronunciations } from "./Pronunciations";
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
  bookId: string | null;
  /** The chosen voice's name, reported as it becomes known; empty while it isn't. */
  onVoiceName?: (name: string) => void;
}

export function VoiceStep({ ref, engine, voice, onEngine, onVoice, bookId, onVoiceName }: Props) {
  const api = useApi();
  const { me } = useMe();
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [warnings, setWarnings] = useState<string[]>([]);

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
      {me ? <EngineChange ref={engineChange} engines={me.engines} engine={engine} onEngine={onEngine} /> : null}
      {failed ? <p role="alert">{copy.somethingWentWrong}</p> : null}
      {chosen && !chosen.usable && chosen.reason ? <p role="alert">{copy.voice.cantUse(chosen.name, chosen.reason)}</p> : null}
      {voices === null ? (
        failed ? null : <p role="status">{copy.voice.loading}</p>
      ) : (
        <VoiceList voices={voices} voice={voice} onVoice={onVoice} />
      )}
      {warnings.map((w) => <p key={w} role="status">{w}</p>)}
      {me ? (
        <MakeVoice
          me={me}
          engine={engine}
          mine={(voices ?? []).filter((v) => v.mine)}
          onChanged={(gone) => {
            if (gone !== null && gone === voice) onVoice("");
            setReload((n) => n + 1);
          }}
          onMade={(v, w) => {
            setWarnings(w);
            setReload((n) => n + 1);
            onVoice(v.id);
          }}
        />
      ) : null}
      {bookId ? (
        <Collapsible>
          <CollapsibleTrigger>{copy.pron.heading}</CollapsibleTrigger>
          <CollapsiblePanel keepMounted><Pronunciations bookId={bookId} /></CollapsiblePanel>
        </Collapsible>
      ) : null}
    </section>
  );
}
