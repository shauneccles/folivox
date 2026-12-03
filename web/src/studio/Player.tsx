import { useEffect, useRef } from "react";
import { useApi } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { Failure } from "../shell/Failure";
import { Progress } from "../shell/Progress";
import { Sample } from "./VoiceList";

/** A preview as it was asked for: the voice and reader it was made with stay with it, whatever is chosen since. */
export interface PreviewMade {
  entryId: string;
  voiceName: string;
  engineLabel: string;
}

/** A preview renders only its first chosen chapter, and the server numbers a job's chapter files from 1. */
const PREVIEW_FILE = 1;

/**
 * The preview's state from the queue, and once it is made, a button that plays it (nothing plays before the click).
 * `entry` undefined: the queue no longer lists it, so it has ended without a clip to play.
 */
export function Player({ made, entry, owner = false }: { made: PreviewMade; entry: Entry | undefined; owner?: boolean }) {
  const api = useApi();
  const state = entry?.state;
  const box = useRef<HTMLElement>(null);
  // a new preview (the parent keys the player by it) is brought into view and takes the focus
  useEffect(() => {
    box.current?.scrollIntoView?.({ block: "nearest" });
    box.current?.focus();
  }, []);
  return (
    <section ref={box} tabIndex={-1} aria-label={copy.make.previewHeading} className="mt-4 flex flex-wrap items-center gap-3 rounded-lg bg-muted p-3">
      <p className="m-0 min-w-0 flex-1 basis-full text-sm text-muted-foreground">{copy.make.previewOf(made.voiceName, made.engineLabel)}</p>
      {state === "waiting" ? <p role="status" className="m-0">{entry?.status ?? copy.make.waiting}</p> : null}
      {state === "running" ? (
        <div className="flex basis-full flex-col gap-2">
          <p role="status" className="m-0">{copy.make.previewMaking}</p>
          <Progress label={copy.make.previewMaking} />
        </div>
      ) : null}
      {state === "done" ? (
        <Sample
          id={`preview-${made.entryId}`}
          src={api.jobChapter(made.entryId, PREVIEW_FILE)}
          label={copy.make.playPreview(made.voiceName)}
          stopLabel={copy.make.stopPreview(made.voiceName)}
          failedText={copy.make.clipFailed}
        />
      ) : null}
      {state === "cancelled" ? <p role="status" className="m-0">{copy.make.stoppedLine}</p> : null}
      {/* as the rows say it: the cause's words, not raw and red (review M15) */}
      {state === "error" ? <div role="alert" className="basis-full"><Failure cause={entry?.cause} raw={entry?.error ?? null} owner={owner} /></div> : null}
      {state === undefined ? <p role="status" className="m-0">{copy.make.previewGone}</p> : null}
    </section>
  );
}
