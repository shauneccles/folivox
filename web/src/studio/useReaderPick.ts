import { useEffect, useState } from "react";
import { useApi } from "../api/client";
import type { Me, ReaderPick } from "../api/types";

/** The reader a guest chose for a book (a card of Try another reader), kept in this browser per person and book. */
const readerKept = {
  key: (personId: string, bookId: string) => `folivox.reader.${personId}.${bookId}`,
  get(personId: string, bookId: string): string | null {
    try { return localStorage.getItem(this.key(personId, bookId)); } catch { return null; }
  },
  set(personId: string, bookId: string, engine: string) {
    try { localStorage.setItem(this.key(personId, bookId), engine); } catch { /* not kept: the studio picks next time */ }
  },
};

/**
 * A guest's reader for the open book (reader choice, owner decision 2026-12-03): the studio's pick once the voice is
 * known, unless they chose one for this book; the owner picks by name, so nothing is asked for them. Out of App's
 * Studio (review, structure), which holds only the steps.
 */
export function useReaderPick({ me, bookId, lang, engine, voice, setEngine, bookEngine = null, onSave }: {
  me: Me; bookId: string | null; lang: string | undefined; engine: string; voice: string; setEngine: (engine: string) => void;
  /** The reader saved with the book (null: none); it wins over the one kept in this browser. */
  bookEngine?: string | null;
  /** Saves a reader the guest chose with the book. */
  onSave?: (engine: string) => void;
}) {
  const api = useApi();
  /** The studio's pick of reader for the open book in the chosen voice, and the readers to compare. */
  const [pick, setPick] = useState<ReaderPick | null>(null);
  /** The reader in use is the studio's pick, not one the guest chose: a new voice picks again. */
  const [studioPicked, setStudioPicked] = useState(true);
  /** The last catalog voice: a guest's readers are compared in it, also while an online reader reads in its own. */
  const [localVoice, setLocalVoice] = useState("");
  /** The pick is being asked for: Make waits for the reader it will use. */
  const [picking, setPicking] = useState(false);
  /** The book whose readers have answered (or failed to): its saved reader was taken, or it isn't offered now. */
  const [settledFor, setSettledFor] = useState<string | null>(null);
  const guest = me.role !== "owner";
  const local = me.engines.find((e) => e.name === engine)?.local !== false;
  useEffect(() => { if (local && voice) setLocalVoice(voice); }, [local, voice]);
  const compareVoice = local ? voice : localVoice;
  /** The first studio reader that is ready, by name: a guest's readers are compared in its voices (none: no pick is asked). */
  const studioReader = me.engines.find((e) => e.local !== false && e.ready)?.name ?? null;
  /** What the pick depends on in /me: the guest's readers, whether each runs, and the allowance left. A /me read again
   *  (on each window focus) asks the pick again only when one of them changed (re-review N5). */
  const readersKey = JSON.stringify([me.engines.map((e) => [e.name, e.ready, e.why]), me.allowance?.left ?? null]);
  // a guest who starts on an online reader has no studio voice yet: their readers are compared in their start voice
  // when it is a studio one, else the first studio voice that can be used for the book's language
  useEffect(() => {
    if (!guest || !bookId || local || localVoice || !studioReader) return;
    let live = true;
    api.voices(studioReader).then((list) => {
      if (!live) return;
      const usable = list.filter((v) => v.usable);
      const first = usable.find((v) => v.id === me.default_voice) ?? usable.find((v) => v.lang === lang) ?? usable[0];
      if (first) setLocalVoice(first.id);
    }, () => {});
    return () => { live = false; };
  }, [api, guest, bookId, local, localVoice, lang, studioReader, me.default_voice]);
  useEffect(() => {
    if (!guest || !bookId || !compareVoice) {
      setPick(null);
      setPicking(false);
      // a guest with no studio reader is never asked for a pick: nothing is coming, so the book's saved voice is
      // settled as when the readers answer without its reader (re-review N4)
      if (guest && bookId && !studioReader) setSettledFor(bookId);
      return;
    }
    let live = true;
    setPicking(true);
    Promise.resolve().then(() => api.readers(bookId, compareVoice)).then(
      (p) => {
        if (!live) return;
        setPicking(false);
        setPick(p);
        setSettledFor(bookId);
        // the book's saved reader, else the one this browser kept for it (a book from before readers were saved)
        const kept = [bookEngine, readerKept.get(me.id, bookId)].find((e) => e && p.readers.some((r) => r.engine === e)) ?? null;
        if (kept) {
          setEngine(kept);
          setStudioPicked(false);
        } else if (p.pick) {
          setEngine(p.pick.engine);
          setStudioPicked(true);
        } else setStudioPicked(true); // nothing chosen for this book: the next pick is the studio's
      },
      () => { if (live) { setPick(null); setPicking(false); setSettledFor(bookId); } },
    );
    return () => { live = false; };
  }, [api, guest, bookId, compareVoice, studioReader, readersKey, me.id]);

  function chosen(next: string) {
    setEngine(next);
    setStudioPicked(false);
    if (bookId) readerKept.set(me.id, bookId, next);
    onSave?.(next);
  }


  return { pick, studioPicked, picking, compareVoice, chosen, settledFor };
}
