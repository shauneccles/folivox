import { useCallback, useEffect, useRef, useState } from "react";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { ClipBody, ClipState } from "../api/types";
import { copy } from "../copy";
import { followClip, waitWords } from "./followClip";
import { nowPlaying, usePlaying } from "./nowPlaying";

export type ClipPhase = "idle" | "making" | "waiting" | "playing" | "failed";

function refusal(e: unknown): string {
  if (e instanceof ApiFailure) {
    if (e.status === 429) return e.said ? e.message : copy.words.tooMany; // the studio's words carry the real wait
    return e.said ? e.message : copy.words.failed;
  }
  if (e instanceof Blocked) return e.problems[0]?.message ?? copy.words.failed;
  return copy.words.failed;
}

/**
 * One sound of a word: asked for once per press, polled while it waits or is made, played through nowPlaying when its
 * url arrives. A press while it waits or is made cancels it. A new reader, voice, book or word forgets it.
 * `prefetch` asks for it ahead, quietly (it plays nothing and shows nothing; one the studio skips is no failure); a
 * press for the same way then plays what was made at once, or joins the clip still being made.
 */
export function useClip(key: string, body: Omit<ClipBody, "say">, pollMs: number) {
  const api = useApi();
  const playing = usePlaying() === key;
  const [state, setState] = useState<{ phase: "idle" | "making" | "waiting" | "failed"; status: string; url: string | null }>(
    { phase: "idle", status: "", url: null });
  /** The pressed clip being followed: aborted by every press, stop and reset (an older answer is then dropped). */
  const run = useRef<AbortController | null>(null);
  const clipId = useRef<string | null>(null);
  const wasPlaying = useRef(false);
  /** A clip asked for ahead: its follow, its id while it waits or is made, and whether leaving it keeps it. */
  const early = useRef<{ ctl: AbortController | null; id: string | null; keep: boolean }>({ ctl: null, id: null, keep: false });
  const ready = useRef<{ say: string | null; phonemes?: string; url: string } | null>(null);
  /** Clips already cancelled here, so a follow that ends on one doesn't cancel it again. */
  const gone = useRef(new Set<string>());
  const cancel = useCallback((id: string) => {
    if (gone.current.has(id)) return;
    gone.current.add(id);
    api.cancelClip(id).catch(() => {});
  }, [api]);

  /** Stop following the clip asked ahead without cancelling it: a press for the same sound joins it on the studio. */
  const leaveEarly = useCallback(() => {
    early.current.keep = true;
    early.current.ctl?.abort();
    early.current = { ctl: null, id: null, keep: false };
  }, []);

  const forgetEarly = useCallback(() => {
    const { ctl, id } = early.current;
    early.current = { ctl: null, id: null, keep: false };
    ctl?.abort();
    if (id) cancel(id);
  }, [cancel]);

  const forget = useCallback(() => {
    run.current?.abort();
    run.current = null;
    const id = clipId.current;
    clipId.current = null;
    if (id) cancel(id);
    return id;
  }, [cancel]);

  useEffect(() => {
    if (wasPlaying.current && !playing) setState({ phase: "idle", status: "", url: null });
    wasPlaying.current = playing;
  }, [playing]);

  useEffect(() => () => { forget(); forgetEarly(); nowPlaying.stop(key); }, [forget, forgetEarly, key]);
  useEffect(() => {
    forget();
    forgetEarly();
    ready.current = null;
    nowPlaying.stop(key);
    setState({ phase: "idle", status: "", url: null });
  }, [body.book_id, body.word, body.engine, body.voice, body.use]); // eslint-disable-line react-hooks/exhaustive-deps

  const prefetch = useCallback((say: string | null, phonemes?: string) => {
    forgetEarly();
    const mine = { ctl: new AbortController(), id: null as string | null, keep: false };
    early.current = mine;
    followClip(api.clip({ ...body, say, ...(phonemes ? { phonemes } : {}), ahead: true }), (id) => api.clipState(id), {
      pollMs, signal: mine.ctl.signal,
      cancel: (id) => { if (!mine.keep) cancel(id); },
      onWait: (clip) => { mine.id = clip.clip_id; },
    }).then((clip) => {
      if (!clip || mine.ctl.signal.aborted) return;
      mine.id = null;
      if (clip.state === "done" && clip.url) ready.current = { say, phonemes, url: clip.url };
    }, () => {});
  }, [api, cancel, forgetEarly, body.book_id, body.word, body.engine, body.voice, body.use, pollMs]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = useCallback((say: string | null, phonemes?: string) => {
    forget();
    nowPlaying.stop(key);
    const made = ready.current;
    if (made && made.say === say && made.phonemes === phonemes) {
      setState({ phase: "idle", status: "", url: made.url });
      nowPlaying.play(key);
      return;
    }
    leaveEarly();
    const ctl = new AbortController();
    run.current = ctl;
    setState({ phase: "making", status: copy.words.making, url: null });
    followClip(api.clip({ ...body, say, ...(phonemes ? { phonemes } : {}) }), (id) => api.clipState(id), {
      pollMs, signal: ctl.signal, cancel,
      onWait: (clip) => {
        clipId.current = clip.clip_id;
        const waiting = clip.state === "waiting" && clip.wait;
        setState({ phase: clip.state as "waiting" | "making", status: waiting ? waitWords(clip.wait!) : copy.words.making, url: null });
      },
    }).then((clip) => {
      if (!clip || ctl.signal.aborted) return;
      clipId.current = null;
      if (clip.state === "done" && clip.url) {
        setState({ phase: "idle", status: "", url: clip.url });
        nowPlaying.play(key);
      } else if (clip.state === "error") {
        setState({ phase: "failed", status: clip.error || copy.words.failed, url: null });
      } else {
        setState({ phase: "idle", status: "", url: null });
      }
    }, (e: unknown) => {
      if (ctl.signal.aborted) return;
      clipId.current = null;
      setState({ phase: "failed", status: refusal(e), url: null });
    });
  }, [api, cancel, forget, leaveEarly, key, body.book_id, body.word, body.engine, body.voice, body.use, pollMs]); // eslint-disable-line react-hooks/exhaustive-deps

  const stop = useCallback(() => {
    forget();
    nowPlaying.stop(key);
    setState({ phase: "idle", status: "", url: null });
  }, [forget, key]);

  /** The browser could not play the sound. */
  const broke = useCallback(() => {
    nowPlaying.stop(key);
    setState({ phase: "failed", status: copy.words.failed, url: null });
  }, [key]);

  const phase: ClipPhase = playing && state.url ? "playing" : state.phase;
  return { phase, status: phase === "playing" ? "" : state.status, url: playing ? state.url : null, start, stop, broke, prefetch };
}

export type Clip = ReturnType<typeof useClip>;

/**
 * A part of a finished render, played from its own take (Wave 2, Q1): a sample through nowPlaying, so one sound plays
 * at a time and nothing before a click. Shaped as a Clip, for ClipButton.
 */
export function usePart(key: string, url: string): Clip {
  const playing = usePlaying() === key;
  const [failed, setFailed] = useState(false);
  useEffect(() => () => nowPlaying.stop(key), [key]);
  const start = useCallback(() => { setFailed(false); nowPlaying.play(key); }, [key]);
  const stop = useCallback(() => nowPlaying.stop(key), [key]);
  const broke = useCallback(() => { nowPlaying.stop(key); setFailed(true); }, [key]);
  const phase: ClipPhase = playing ? "playing" : failed ? "failed" : "idle";
  return { phase, status: failed ? copy.words.failed : "", url: playing ? url : null, start, stop, broke, prefetch: () => {} };
}
