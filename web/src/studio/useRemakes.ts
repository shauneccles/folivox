import { useCallback, useEffect, useSyncExternalStore } from "react";
import { useApi } from "../api/client";
import { usePoll } from "../shell/usePoll";
import type { Remake } from "../api/types";

/** The states whose strip still changes: the page asks for them again while one is shown. */
export const LIVE_REMAKE = new Set(["soon", "ask", "waiting", "running"]);

let items: Remake[] = [];
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

/** The person's re-makes, shared by every strip on the page (Your audiobooks, Words to check, the review sheet). */
export const remakeStore = {
  get: () => items,
  subscribe: (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; },
  set: (next: Remake[]) => { items = next; emit(); },
  /** A re-make a save just started (the word route's answer), shown at once. */
  add: (r: Remake | null | undefined) => {
    if (!r) return;
    items = [...items.filter((x) => x.id !== r.id && !(x.word.toLowerCase() === r.word.toLowerCase() && LIVE_REMAKE.has(x.state))), r];
    emit();
  },
  /** For tests: forget every re-make. */
  reset: () => { items = []; emit(); },
};

/** Undo, cancel and confirm a re-make, then ask for the list again; no polling of its own (a strip uses it). */
export function useRemakeActions() {
  const api = useApi();
  const refresh = useCallback(() => Promise.resolve().then(() => api.remakes()).then(remakeStore.set, () => {}), [api]);
  const act = useCallback(async (id: string, action: "undo" | "cancel" | "confirm") => {
    await api.remakeAction(id, action);
    await refresh();
  }, [api, refresh]);
  return {
    undo: (id: string) => act(id, "undo"),
    cancel: (id: string) => act(id, "cancel"),
    confirm: (id: string) => act(id, "confirm"),
    add: remakeStore.add,
    refresh,
  };
}

/**
 * The person's automatic re-makes (Wave 2, Q3), asked for when the page shows them and every `pollMs` while one is
 * soon, asked about, waiting or running. Undo, cancel and confirm answer at once and ask again.
 */
export function useRemakes(pollMs = 1000) {
  const list = useSyncExternalStore(remakeStore.subscribe, remakeStore.get);
  const live = list.some((r) => LIVE_REMAKE.has(r.state));
  const actions = useRemakeActions();
  const { refresh } = actions;
  // asked once when shown, and through usePoll while one is live: it stops with the session (review I4)
  useEffect(() => { if (!live) void refresh(); }, [refresh, live]);
  usePoll(refresh, pollMs, live);
  return { items: list, ...actions };
}
