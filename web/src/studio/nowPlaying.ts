import { useSyncExternalStore } from "react";

let playing: string | null = null;
const listeners = new Set<() => void>();

function set(id: string | null) {
  if (playing === id) return;
  playing = id;
  listeners.forEach((l) => l());
}

/** The id of the one sample playing now (null: none), so starting a sample stops the one before it. */
export const nowPlaying = {
  play: (id: string) => set(id),
  /** Stops `id`'s sample; with no id, whatever plays. */
  stop: (id?: string) => { if (id === undefined || playing === id) set(null); },
  get: () => playing,
  subscribe: (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; },
};

export function usePlaying(): string | null {
  return useSyncExternalStore(nowPlaying.subscribe, nowPlaying.get);
}
