import { useEffect, useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { useMe } from "../shell/useMe";
import { EngineChange } from "./EngineChange";
import { MakeVoice } from "./MakeVoice";
import { Pronunciations } from "./Pronunciations";
import { VoiceList } from "./VoiceList";

interface Props {
  engine: string;
  voice: string;
  onEngine: (engine: string) => void;
  onVoice: (voice: string) => void;
  bookId: string | null;
}

export function VoiceStep({ engine, voice, onEngine, onVoice, bookId }: Props) {
  const api = useApi();
  const { me } = useMe();
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [warnings, setWarnings] = useState<string[]>([]);

  useEffect(() => {
    let live = true;
    setFailed(false);
    api.voices(engine).then(
      (v) => { if (live) setVoices(v); },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [api, engine, reload]);

  // A voice the reader cannot use stays chosen: it shows why, and the preflight blocks until the person picks another.
  const chosen = voices?.find((v) => v.id === voice);
  return (
    <section aria-labelledby="voice-step">
      <h2 id="voice-step">{copy.voice.heading}</h2>
      {me ? <EngineChange engines={me.engines} engine={engine} onEngine={onEngine} /> : null}
      {failed ? <p role="alert">{copy.somethingWentWrong}</p> : null}
      {chosen && !chosen.usable && chosen.reason ? <p role="alert">{copy.voice.cantUse(chosen.name, chosen.reason)}</p> : null}
      {voices === null ? (
        failed ? null : <p role="status">{copy.voice.loading}</p>
      ) : (
        <VoiceList voices={voices} voice={voice} onVoice={onVoice} onChanged={() => setReload((n) => n + 1)} />
      )}
      {warnings.map((w) => <p key={w} role="status">{w}</p>)}
      {me ? (
        <MakeVoice
          me={me}
          engine={engine}
          onMade={(v, w) => {
            setWarnings(w);
            setReload((n) => n + 1);
            onVoice(v.id);
          }}
        />
      ) : null}
      <Collapsible>
        <CollapsibleTrigger>{copy.pron.heading}</CollapsibleTrigger>
        <CollapsiblePanel keepMounted>
          {bookId ? <Pronunciations bookId={bookId} /> : null}
        </CollapsiblePanel>
      </Collapsible>
    </section>
  );
}
