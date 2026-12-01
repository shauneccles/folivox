import { useCallback, useEffect, useRef, useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { ApiFailure, useApi } from "../api/client";
import type { Me, ToneList, ToneTag } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { input } from "../shell/fields";
import { shortReader } from "../shell/readers";
import { ClipButton } from "./WordRow";
import { useClip } from "./useClip";

const placeOf = (t: ToneTag) => ({ chapter: t.chapter, b: t.b, at: t.at, tag: t.tag });

/**
 * One tag in its sentence, as a chip before its word: Use or Not this one for a suggestion, Remove for a tag in use,
 * and the sentence heard with the tag or without it.
 */
function ToneRow({ item, bookId, engine, voice, reader, pollMs, onAction, announce }: {
  item: ToneTag; bookId: string; engine: string; voice: string; reader: string; pollMs: number;
  onAction: (item: ToneTag, action: "accept" | "dismiss" | "remove") => void; announce: (text: string) => void;
}) {
  const key = `tone:${item.chapter}:${item.b}:${item.at}:${item.tag}`;
  const base = { book_id: bookId, word: "", engine, voice };
  const withTag = useClip(`${key}:with`, { ...base, tone: { ...placeOf(item), with: true } }, pollMs);
  const without = useClip(`${key}:without`, { ...base, tone: { ...placeOf(item), with: false } }, pollMs);
  const failure = [withTag, without].find((c) => c.phase === "failed")?.status;
  const progress = [withTag, without].find((c) => c.phase === "making" || c.phase === "waiting")?.status ?? "";
  const spoken = failure ?? progress;
  useEffect(() => { if (spoken) announce(spoken); }, [spoken]); // eslint-disable-line react-hooks/exhaustive-deps
  const suggested = item.state === "suggested";
  return (
    <li role="group" aria-label={copy.tones.rowLabel(item.tag, item.word)} data-state={item.state}
      className="border-b border-border py-3 last:border-b-0">
      <p className="m-0 text-sm">
        {item.before}{item.before ? " " : null}
        <span aria-label={copy.tones.chip(item.tag)}
          className={`mx-0.5 inline-flex items-center rounded-full border px-2 text-xs font-medium ${suggested ? "border-dashed border-primary/60 text-primary" : "border-primary bg-primary text-primary-foreground"}`}>
          {item.tag}
        </span>{" "}
        {item.after}
      </p>
      {suggested ? <p className="m-0 mt-1 text-xs text-muted-foreground">{copy.tones.suggestedBy(item.why)}</p> : null}
      {!item.used_here ? <p className="m-0 mt-1 text-xs text-muted-foreground">{copy.tones.notUsed(reader)}</p> : null}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <ClipButton clip={withTag} label={copy.tones.hearWith(item.tag)} stopLabel={copy.tones.stop} onStart={() => withTag.start(null)} />
        <ClipButton clip={without} label={copy.tones.hearWithout} stopLabel={copy.tones.stop} onStart={() => without.start(null)} />
        {suggested ? (
          <>
            <button type="button" className={button.primarySmall} onClick={() => onAction(item, "accept")}>{copy.tones.use}</button>
            <button type="button" className={button.quiet} onClick={() => onAction(item, "dismiss")}>{copy.tones.notThis}</button>
          </>
        ) : (
          <button type="button" className={button.quiet} onClick={() => onAction(item, "remove")}>{copy.tones.remove}</button>
        )}
      </div>
      {failure ? <p className="m-0 mt-1 text-sm text-destructive">{failure}</p> : null}
    </li>
  );
}

/**
 * A chapter's tone tags: suggestions a person can use or turn down, the tags in use, each heard with and without.
 * Closed until opened. Nothing a suggestion says reaches the audio until it is used.
 */
export function Tones({ bookId, engine, voice, me, pollMs = 1000 }: {
  bookId: string; engine: string; voice: string; me: Me; pollMs?: number;
}) {
  const api = useApi();
  const [chapter, setChapter] = useState(0);
  const [list, setList] = useState<ToneList | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [announced, setAnnounced] = useState("");
  const speak = useRef<number | undefined>(undefined);
  const announce = useCallback((text: string) => {
    clearTimeout(speak.current);
    setAnnounced("");
    speak.current = window.setTimeout(() => setAnnounced(text), 50);
  }, []);
  useEffect(() => () => clearTimeout(speak.current), []);
  useEffect(() => { setChapter(0); setList(null); }, [bookId]);
  useEffect(() => {
    let live = true;
    api.tones(bookId, chapter, engine).then(
      (l) => { if (live) { setList(l); setFailed(null); } },
      () => { if (live) setFailed(copy.somethingWentWrong); },
    );
    return () => { live = false; };
  }, [api, bookId, chapter, engine, reload]);

  const reason = (e: unknown) => (e instanceof ApiFailure && e.said ? e.message : copy.tones.failed);

  async function suggest() {
    setBusy(true);
    try {
      const { added } = await api.suggestTones(bookId, chapter);
      announce(copy.tones.suggested(added));
      setReload((n) => n + 1);
    } catch (e) {
      setFailed(reason(e));
    } finally {
      setBusy(false);
    }
  }

  async function act(item: ToneTag, action: "accept" | "dismiss" | "remove") {
    try {
      await api.toneAction(bookId, action, placeOf(item));
      announce(action === "accept" ? copy.tones.used(item.tag) : action === "dismiss" ? copy.tones.dismissed(item.tag) : copy.tones.removed(item.tag));
      setReload((n) => n + 1);
    } catch (e) {
      setFailed(reason(e));
    }
  }

  const caps = me.engines.find((e) => e.name === engine);
  const reader = caps ? shortReader(caps.label) : engine;
  const items = list?.items ?? [];
  return (
    <Collapsible className="mt-4">
      <CollapsibleTrigger className="flex min-h-11 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">
        {items.length > 0 ? copy.tones.headingCount(items.length) : copy.tones.heading}
      </CollapsibleTrigger>
      <CollapsiblePanel keepMounted>
        <p className="my-2 text-sm text-muted-foreground">{copy.tones.intro}</p>
        <div className="flex flex-wrap items-end gap-2">
          {list && list.chapters > 1 ? (
            <label className="flex flex-col gap-1 text-sm">
              {copy.tones.chapter}
              <select className={input} value={chapter} onChange={(e) => setChapter(Number(e.currentTarget.value))}>
                {Array.from({ length: list.chapters }, (_, i) => (
                  <option key={i} value={i}>{i === chapter ? copy.tones.chapterName(i + 1, list.title) : copy.tones.chapterName(i + 1, "")}</option>
                ))}
              </select>
            </label>
          ) : null}
          <button type="button" className={button.secondary} disabled={busy || !list || list.stale} onClick={() => void suggest()}>
            {busy ? copy.tones.suggesting : copy.tones.suggest}
          </button>
        </div>
        {failed ? <p role="alert" className="my-2 text-sm text-destructive">{failed}</p> : null}
        {list?.stale ? <p className="my-2 text-sm">{copy.tones.stale}</p> : null}
        {list && !list.stale && items.length === 0 ? <p className="my-2 text-sm">{copy.tones.none}</p> : null}
        <ul data-tones="" className="m-0 list-none p-0">
          {items.map((t) => (
            <ToneRow key={`${bookId}:${t.chapter}:${t.b}:${t.at}:${t.tag}`} item={t} bookId={bookId} engine={engine} voice={voice}
              reader={reader} pollMs={pollMs} onAction={(i, a) => void act(i, a)} announce={announce} />
          ))}
        </ul>
        <p aria-live="polite" className="sr-only">{announced}</p>
      </CollapsiblePanel>
    </Collapsible>
  );
}
