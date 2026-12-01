import { useCallback, useEffect, useRef, useState } from "react";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { ClipBody, ClipState } from "../api/types";
import { copy } from "../copy";
import { nowPlaying, usePlaying } from "./nowPlaying";

export type ClipPhase = "idle" | "making" | "waiting" | "playing" | "failed";

function waitWords(wait: NonNullable<ClipState["wait"]>): string {
  const s = wait.seconds;
  if (s === null) return wait.reason === "other_reader" ? copy.words.waitOtherUnknown : copy.words.making;
  if (wait.reason === "fragment") return copy.words.waitFragment(s);
  if (wait.reason === "loading") return copy.words.waitLoading(s);
  if (wait.reason === "line") return copy.words.waitLine(s);
  return copy.words.waitOther(Math.max(1, Math.round(s / 60)));
}

function refusal(e: unknown): string {
  if (e instanceof ApiFailure) {
    if (e.status === 429) return copy.words.tooMany;
    return e.said ? e.message : copy.words.failed;
  }
  if (e instanceof Blocked) return e.problems[0]?.message ?? copy.words.failed;
  return copy.words.failed;
}

/**
 * One sound of a word: asked for once per press, polled while it waits or is made, played through nowPlaying when its
 * url arrives. A press while it waits or is made cancels it. A new reader, voice, book or word forgets it.
 */
export function useClip(key: string, body: Omit<ClipBody, "say">, pollMs: number) {
  const api = useApi();
  const playing = usePlaying() === key;
  const [state, setState] = useState<{ phase: "idle" | "making" | "waiting" | "failed"; status: string; url: string | null }>(
    { phase: "idle", status: "", url: null });
  /** Bumped by every press, stop and reset: an answer for an older one is dropped (and its clip cancelled). */
  const turn = useRef(0);
  const clipId = useRef<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const wasPlaying = useRef(false);

  const forget = useCallback(() => {
    turn.current += 1;
    clearTimeout(timer.current);
    const id = clipId.current;
    clipId.current = null;
    if (id) api.cancelClip(id).catch(() => {});
    return id;
  }, [api]);

  useEffect(() => {
    if (wasPlaying.current && !playing) setState({ phase: "idle", status: "", url: null });
    wasPlaying.current = playing;
  }, [playing]);

  useEffect(() => () => { forget(); nowPlaying.stop(key); }, [forget, key]);
  useEffect(() => {
    forget();
    nowPlaying.stop(key);
    setState({ phase: "idle", status: "", url: null });
  }, [body.book_id, body.word, body.engine, body.voice]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = useCallback((say: string | null) => {
    forget();
    nowPlaying.stop(key);
    const mine = turn.current;
    const settle = (clip: ClipState) => {
      if (turn.current !== mine) {
        if (clip.state === "waiting" || clip.state === "making") api.cancelClip(clip.clip_id).catch(() => {});
        return;
      }
      if (clip.state === "done" && clip.url) {
        clipId.current = null;
        setState({ phase: "idle", status: "", url: clip.url });
        nowPlaying.play(key);
      } else if (clip.state === "waiting" || clip.state === "making") {
        clipId.current = clip.clip_id;
        const waiting = clip.state === "waiting" && clip.wait;
        setState({ phase: clip.state, status: waiting ? waitWords(clip.wait!) : copy.words.making, url: null });
        timer.current = window.setTimeout(() => {
          api.clipState(clip.clip_id).then(settle, fail);
        }, pollMs);
      } else if (clip.state === "error") {
        clipId.current = null;
        setState({ phase: "failed", status: clip.error || copy.words.failed, url: null });
      } else {
        clipId.current = null;
        setState({ phase: "idle", status: "", url: null });
      }
    };
    const fail = (e: unknown) => {
      if (turn.current !== mine) return;
      clipId.current = null;
      setState({ phase: "failed", status: refusal(e), url: null });
    };
    setState({ phase: "making", status: copy.words.making, url: null });
    api.clip({ ...body, say }).then(settle, fail);
  }, [api, forget, key, body.book_id, body.word, body.engine, body.voice, pollMs]); // eslint-disable-line react-hooks/exhaustive-deps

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
  return { phase, status: phase === "playing" ? "" : state.status, url: playing ? state.url : null, start, stop, broke };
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
  return { phase, status: failed ? copy.words.failed : "", url: playing ? url : null, start, stop, broke };
}
