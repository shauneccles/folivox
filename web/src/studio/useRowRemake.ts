import { useState } from "react";
import { Blocked, useApi } from "../api/client";
import type { Entry, Remake } from "../api/types";
import { copy } from "../copy";
import { useReaderInSentence } from "../shell/readers";
import { share } from "../shell/status";
import { useRemakeActions } from "./useRemakes";

/**
 * A book row's re-make state (Wave 2): whether a re-make of it is live (`child`), its line while it runs, the strip of a
 * re-make not running, the last re-make that failed or was stopped, and the choices the row's More offers for them.
 * Split out of Audiobooks (review, structure), so the row holds only its layout.
 */
export function useRowRemake(entry: Entry, child: Entry | null, remakes: Remake[], onEntry: (entry: Entry) => void) {
  const api = useApi();
  const remaking = entry.state === "done" && child !== null;
  const strip = remakes.find((r) => child !== null && r.entries.includes(child.id)) ?? remakes.at(-1) ?? null;
  const childMade = child ? share(child.job?.done_chars, child.job?.total_chars) : null;
  const what = child?.remake ?? null;
  const remakeLine = !remaking || !what ? null
    // the whole book again with a voice's better recording: its place in line, then how far it is
    : !("word" in what) ? (child!.state === "waiting" ? child!.status ?? copy.make.waiting : copy.make.making(childMade))
    : what.word === "" ? copy.listen.remaking(Math.floor(((childMade ?? 0) / 100) * what.parts), what.parts)
    : child!.state === "waiting" ? copy.remake.waiting(what.word, what.parts)
    : copy.remake.running(what.word, what.say, strip && strip.entries.includes(child!.id) ? strip.done : 0, what.parts);
  // the re-make's status line on the row when no render of it is live: settling, asking a paid reader, done, stopped
  // or failed. Its own Undo only; its other choices are in the row's More (owner ruling, 2026-12-02)
  // a re-make waiting with no render of this book is held behind another change of the book (re-review N2)
  const rowStrip = !remaking && strip && strip.state !== "running" ? strip : null;
  const last = entry.state === "done" && !remaking ? entry.last_remake ?? null : null;
  /** Try again on a paid reader: its price, asked before it is spent (re-review m1). */
  const [retry, setRetry] = useState<{ usd: number | null; engine: string } | null>(null);
  const readerSaid = useReaderInSentence();
  const lastLine = !last ? null
    : retry ? (retry.usd ? copy.listen.againPaid(retry.usd, readerSaid(retry.engine)) : copy.listen.againPaidUnknown(readerSaid(retry.engine)))
    : last.voice ? copy.listen.failedVoice
    : last.state === "dropped" ? (last.word ? copy.listen.droppedRemake(last.word) : copy.listen.droppedRetake)
    : last.word ? copy.listen.failedRemake(last.word)
    : last.state === "unpaid" ? copy.listen.unpaidRetake
    : last.state === "cancelled" ? copy.listen.stoppedRetake : copy.listen.failedRetake;
  const remakeActions = useRemakeActions();
  const choices: { label: string; run: () => Promise<unknown> }[] = [];
  if (rowStrip?.state === "ask") {
    choices.push({ label: rowStrip.usd != null ? copy.remake.confirm(rowStrip.usd) : copy.remake.confirmUnknown, run: () => remakeActions.confirm(rowStrip.id) });
    choices.push({ label: copy.remake.notNow, run: () => remakeActions.cancel(rowStrip.id) });
  } else if (rowStrip?.state === "error" || rowStrip?.state === "cancelled") {
    choices.push({ label: copy.remake.tryAgain, run: () => remakeActions.confirm(rowStrip.id) });
  } else if (rowStrip?.state === "waiting") {
    choices.push({ label: copy.remake.cancel, run: () => remakeActions.cancel(rowStrip.id) });
  } else if (rowStrip?.state === "done") {
    choices.push({ label: copy.remake.putBack, run: async () => {
      remakeActions.add((await api.putWord(rowStrip.book_id, rowStrip.word, rowStrip.before, rowStrip.scope)).remake);
    } });
  }
  if (last && !last.word && !last.voice && last.keys.length && !rowStrip) {
    if (retry) {
      choices.push({ label: copy.listen.againConfirm(retry.usd), run: async () => {
        setRetry(null);
        onEntry(await api.retake(entry.id, last.keys, true));
      } });
      choices.push({ label: copy.listen.notNow, run: async () => setRetry(null) });
    } else {
      choices.push({ label: copy.remake.tryAgain, run: async () => {
        try {
          onEntry(await api.retake(entry.id, last.keys));
        } catch (e) {
          if (!(e instanceof Blocked && e.problems.some((p) => p.code === "confirm_cost"))) throw e;
          setRetry({ usd: typeof e.detail.usd === "number" ? e.detail.usd : null, engine: String(e.detail.engine ?? "") });
        }
      } });
    }
  }
  return { remaking, strip, rowStrip, remakeLine, lastLine, choices };
}
