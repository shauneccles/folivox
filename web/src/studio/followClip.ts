import type { ClipState } from "../api/types";
import { copy } from "../copy";

/** A clip as the clip routes answer it (a word's sound, a reader's sample, a test line). */
export interface Followed {
  clip_id: string;
  state: string;
  wait?: { reason: string; seconds: number | null };
}

/** Why a clip waits, in words: "Ready after the current book, about 40 min." */
export function waitWords(wait: NonNullable<ClipState["wait"]> | NonNullable<Followed["wait"]>): string {
  const s = wait.seconds;
  if (s === null) return wait.reason === "other_reader" ? copy.words.waitOtherUnknown : copy.words.making;
  if (wait.reason === "fragment") return copy.words.waitFragment(s);
  if (wait.reason === "loading") return copy.words.waitLoading(s);
  if (wait.reason === "line") return copy.words.waitLine(s);
  return copy.words.waitOther(Math.max(1, Math.round(s / 60)));
}

function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((done) => {
    const timer = window.setTimeout(done, ms);
    signal?.addEventListener("abort", () => { clearTimeout(timer); done(); }, { once: true });
  });
}

/**
 * Follows a clip until it is made, fails or stops: its state is asked every `pollMs` while it waits or is made, and
 * `onWait` hears each of those states (a waiting one carries why, see waitWords). Gives back the last state, or null
 * once `signal` aborts; a clip still waiting or made then goes to `cancel`. The one loop for every clip (review I4).
 */
export async function followClip<T extends Followed>(
  first: T | Promise<T>,
  next: (clipId: string) => Promise<T>,
  { pollMs, onWait, signal, cancel }: { pollMs: number; onWait?: (clip: T) => void; signal?: AbortSignal; cancel?: (clipId: string) => void },
): Promise<T | null> {
  let clip = await first;
  for (;;) {
    const live = clip.state === "waiting" || clip.state === "making";
    if (signal?.aborted) {
      if (live) cancel?.(clip.clip_id);
      return null;
    }
    if (!live) return clip;
    onWait?.(clip);
    await pause(pollMs, signal);
    if (signal?.aborted) {
      cancel?.(clip.clip_id);
      return null;
    }
    clip = await next(clip.clip_id);
  }
}
