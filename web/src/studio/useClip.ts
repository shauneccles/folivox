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
  /** Bumped by every press, stop and reset: an answer for an older one is dropped (and its clip cancelled). */
  const turn = useRef(0);
  const clipId = useRef<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const wasPlaying = useRef(false);
  /** A clip asked for ahead: its id while it waits or is made, the turn that asked, and what it made. */
  const early = useRef<{ id: string | null; turn: number; timer: number | undefined }>({ id: null, turn: 0, timer: undefined });
  const ready = useRef<{ say: string | null; phonemes?: string; url: string } | null>(null);

  /** Stop following the clip asked ahead without cancelling it: a press for the same sound joins it on the studio. */
  const leaveEarly = useCallback(() => {
    early.current.turn += 1;
    clearTimeout(early.current.timer);
    early.current.id = null;
  }, []);

  const forgetEarly = useCallback(() => {
    early.current.turn += 1;
    clearTimeout(early.current.timer);
    const id = early.current.id;
    early.current.id = null;
    if (id) api.cancelClip(id).catch(() => {});
  }, [api]);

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
    const mine = early.current.turn;
    const settle = (clip: ClipState) => {
      if (early.current.turn !== mine) {
        if (clip.state === "waiting" || clip.state === "making") api.cancelClip(clip.clip_id).catch(() => {});
        return;
      }
      early.current.id = null;
      if (clip.state === "done" && clip.url) {
        ready.current = { say, phonemes, url: clip.url };
      } else if (clip.state === "waiting" || clip.state === "making") {
        early.current.id = clip.clip_id;
        early.current.timer = window.setTimeout(() => { api.clipState(clip.clip_id).then(settle, () => {}); }, pollMs);
      }
    };
    api.clip({ ...body, say, ...(phonemes ? { phonemes } : {}), ahead: true }).then(settle, () => {});
  }, [api, forgetEarly, body.book_id, body.word, body.engine, body.voice, body.use, pollMs]); // eslint-disable-line react-hooks/exhaustive-deps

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
    api.clip({ ...body, say, ...(phonemes ? { phonemes } : {}) }).then(settle, fail);
  }, [api, forget, leaveEarly, key, body.book_id, body.word, body.engine, body.voice, body.use, pollMs]); // eslint-disable-line react-hooks/exhaustive-deps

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
