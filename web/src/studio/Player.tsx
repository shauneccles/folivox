import { useApi } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { Sample } from "./VoiceList";

/** A preview as it was asked for: the voice and reader it was made with stay with it, whatever is chosen since. */
export interface PreviewMade {
  entryId: string;
  voiceName: string;
  engineLabel: string;
  /** The chapter it reads: the first one chosen. */
  chapter: number;
}

/** The preview's state from the queue, and once it is made, a button that plays it (nothing plays before the click). */
export function Player({ made, entry }: { made: PreviewMade; entry: Entry | undefined }) {
  const api = useApi();
  const state = entry?.state ?? "waiting";
  return (
    <section aria-label={copy.make.previewHeading} className="player">
      <p>{copy.make.previewOf(made.voiceName, made.engineLabel)}</p>
      {state === "waiting" ? <p role="status">{entry?.status ?? copy.make.waiting}</p> : null}
      {state === "running" ? <p role="status">{copy.make.previewMaking}</p> : null}
      {state === "done" ? (
        <Sample
          src={api.jobChapter(made.entryId, made.chapter)}
          label={copy.make.playPreview(made.voiceName)}
          stopLabel={copy.make.stopPreview(made.voiceName)}
          text={copy.make.play}
        />
      ) : null}
      {state === "error" || state === "cancelled" ? <p role="alert">{entry?.error ?? copy.somethingWentWrong}</p> : null}
    </section>
  );
}
