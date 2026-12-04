import { useEffect, useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { Blocked, useApi, words } from "../api/client";
import type { Me, TagVocabulary, ToneList, ToneModel, ToneTag } from "../api/types";
import { amount, copy, price } from "../copy";
import { useAnnounce } from "../shell/useAnnounce";
import { button } from "../shell/buttons";
import { input } from "../shell/fields";
import { usePoll } from "../shell/usePoll";
import { readerInSentence } from "../shell/readers";
import { AddTag } from "./AddTag";
import { ListenNote } from "./Marked";
import { ClipAudio, ClipButton } from "./WordRow";
import { useClip } from "./useClip";

const placeOf = (t: ToneTag) => ({ chapter: t.chapter, b: t.b, at: t.at, tag: t.tag });

/** The sparkle of the model's button. */
function Sparkle() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinejoin="round" className="size-4 flex-none">
      <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" />
      <path d="M19 15l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z" />
    </svg>
  );
}

/** Who suggested a tag, in words: the rules (with the words that led to it) or the book's model. */
function suggestedBy(item: ToneTag, modelLabel: string | null): string {
  if (item.by === "model") return modelLabel ? copy.tones.suggestedByModel(modelLabel, item.why) : copy.tones.suggestedByAModel(item.why);
  if (item.by === "rules") return copy.tones.suggestedByRules(item.why);
  return copy.tones.suggestedBy(item.why);
}

/** What one model run over the chapter costs, in words (the server's `why` is one of its plain sentences). */
function modelLine(m: ToneModel): string {
  if (m.why) return m.why;
  if (m.usd === null) return copy.tones.modelLineUnpriced(m.label);
  if (m.usd === 0) return copy.tones.modelLineFree(m.label);
  return copy.tones.modelLine(m.label, price(m.usd), m.left === null ? null : amount(m.left));
}

/**
 * One tag in its sentence, as a chip before its word: Use or Not this one for a suggestion, Remove for a tag in use,
 * and the sentence heard with the tag or without it.
 */
function ToneRow({ item, bookId, engine, voice, reader, pollMs, modelLabel, onAction, announce }: {
  item: ToneTag; bookId: string; engine: string; voice: string; reader: string; pollMs: number; modelLabel: string | null;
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
          className={`mx-0.5 inline-flex items-center rounded-full border px-2 text-small font-medium ${!item.used_here ? "border-input text-muted-foreground line-through" : suggested ? "border-dashed border-primary/60 text-primary" : "border-primary bg-primary text-primary-foreground"}`}>
          {item.tag}
        </span>{" "}
        {item.after}
      </p>
      {suggested ? <p className="m-0 mt-1 text-small text-muted-foreground">{suggestedBy(item, modelLabel)}</p> : null}
      {!item.used_here ? <p className="m-0 mt-1 text-small text-muted-foreground">{copy.tones.notUsed(reader)}</p> : null}
      {item.used_here && item.own_sound ? <p className="m-0 mt-1 text-small text-muted-foreground">{copy.tones.ownSound(reader, item.own_sound)}</p> : null}
      {/* at most three controls a row (owner ruling, 2026-12-02): a suggestion's "without" and Not this one are in More */}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <ClipButton clip={withTag} label={copy.tones.hearWith(item.tag)} stopLabel={copy.tones.stop} onStart={() => withTag.start(null)} />
        <span aria-hidden="true" className="hidden text-sm sm:inline">{copy.tones.withTag}</span>
        {suggested ? (
          <>
            <button type="button" className={button.primarySmall} onClick={() => onAction(item, "accept")}>{copy.tones.use}</button>
            <Menu>
              <MenuTrigger className={button.quiet} aria-label={copy.tones.moreFor(item.tag, item.word)}>{copy.make.moreText}</MenuTrigger>
              <MenuContent align="end">
                <MenuItem value="without" onSelect={() => (without.phase === "playing" ? without.stop() : without.start(null))}>
                  {without.phase === "playing" ? copy.tones.stop : copy.tones.hearWithout}
                </MenuItem>
                <MenuItem value="dismiss" onSelect={() => onAction(item, "dismiss")}>{copy.tones.notThis}</MenuItem>
              </MenuContent>
            </Menu>
            <ClipAudio clip={without} />
          </>
        ) : (
          <>
            <ClipButton clip={without} label={copy.tones.hearWithout} stopLabel={copy.tones.stop} onStart={() => without.start(null)} />
            <span aria-hidden="true" className="hidden text-sm sm:inline">{copy.tones.withoutTag}</span>
            <button type="button" className={button.quiet} onClick={() => onAction(item, "remove")}>{copy.tones.remove}</button>
          </>
        )}
      </div>
      {failure ? <p className="m-0 mt-1 text-sm text-destructive">{failure}</p> : null}
    </li>
  );
}

/** A direction written in the book's own text, as a chip in its sentence, and what the reader does with it. It is the
 *  book's text, so it has no Use or Remove; a reader that has no tag for it leaves it out rather than read it aloud. */
function TypedRow({ item, reader }: { item: ToneTag; reader: string }) {
  return (
    <li role="group" aria-label={copy.tones.rowLabel(item.tag, item.word)} data-state="typed" className="border-b border-border py-3 last:border-b-0">
      <p className="m-0 text-sm">
        {item.before}{item.before ? " " : null}
        <span aria-label={copy.tones.chip(item.tag)}
          className={`mx-0.5 inline-flex items-center rounded-full border px-2 text-small font-medium ${item.used_here ? "border-primary text-primary" : "border-input text-muted-foreground line-through"}`}>
          {item.tag}
        </span>{" "}
        {item.after}
      </p>
      <p className="m-0 mt-1 text-small text-muted-foreground">
        {item.used_here ? copy.tones.typedUsed(reader, item.given ?? null)
          : item.left_out === "poem" ? copy.tones.typedInPoem
          : item.left_out === "off" ? copy.tones.typedTagsOff
          : item.paired ? copy.tones.typedPairedLeftOut(reader) : copy.tones.typedLeftOut(reader)}
      </p>
    </li>
  );
}

/**
 * A chapter's tone tags: suggestions a person can use or turn down, the tags in use, each heard with and without.
 * Closed until opened. Nothing a suggestion says reaches the audio until it is used. The book's owner may also ask the
 * book's markup model, with its price shown (owner decision Q4); `ownBook` defaults to whether the list names them.
 */
export function Tones({ bookId, engine, voice, me, ownBook, pollMs = 1000 }: {
  bookId: string; engine: string; voice: string; me: Me; ownBook?: boolean; pollMs?: number;
}) {
  const api = useApi();
  const [chapter, setChapter] = useState(0);
  const [list, setList] = useState<ToneList | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [announced, announce] = useAnnounce();
  useEffect(() => { setChapter(0); setList(null); }, [bookId]);
  useEffect(() => {
    let live = true;
    api.tones(bookId, chapter, engine).then(
      (l) => { if (live) { setList(l); setFailed(null); } },
      () => { if (live) setFailed(copy.somethingWentWrong); },
    );
    return () => { live = false; };
  }, [api, bookId, chapter, engine, reload]);

  const reason = (e: unknown) => words(e, copy.tones.failed);

  const own = ownBook ?? (list?.person ? list.person.id === me.id : list !== null);
  const [model, setModel] = useState<ToneModel | null>(null);
  const [asking, setAsking] = useState(false);
  const [modelNote, setModelNote] = useState<string | null>(null);
  const [modelReload, setModelReload] = useState(0);
  useEffect(() => {
    if (!own) {
      setModel(null);
      return;
    }
    let live = true;
    Promise.resolve().then(() => api.tonesModel(bookId, chapter)).then(
      (m) => { if (live) setModel(m); },
      () => { if (live) setModel(null); }, // no model button when it can't be asked about
    );
    return () => { live = false; };
  }, [api, bookId, chapter, own, modelReload]);
  // the model's run is asked about while it runs, through usePoll: it stops with the session (review I4)
  usePoll(async () => {
    if (!asking) return;
    const s = await api.tonesModelState(bookId);
    if (s.state === "running") return;
    setAsking(false);
    if (s.state === "done") announce(copy.tones.suggested(s.stats?.suggested ?? 0));
    else if (s.state === "cancelled" && s.reason !== "cost_cap") announce(copy.tones.stopped);
    else setModelNote(s.state === "cancelled" ? copy.tones.capReached : copy.tones.failed); // never the raw error
    setReload((n) => n + 1);
    setModelReload((n) => n + 1);
  }, pollMs, asking);

  async function askModel() {
    setModelNote(null);
    setFailed(null);
    try {
      await api.startTonesModel(bookId, chapter);
      setAsking(true);
    } catch (e) {
      if (e instanceof Blocked) setModelNote(e.problems.map((p) => p.message).join(" ")); // the plain words, no red
      else setFailed(reason(e));
    }
  }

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

  const [vocab, setVocab] = useState<TagVocabulary | null>(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.tagVocabulary(engine)).then((v) => { if (live) setVocab(v); }, () => { if (live) setVocab(null); });
    return () => { live = false; };
  }, [api, engine]);

  const caps = me.engines.find((e) => e.name === engine);
  const owner = me.role === "owner";
  // a sentence names the reader: the owner's by name, a guest's "this reader", never its trait (review I2)
  const reader = readerInSentence(engine, caps, owner);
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
          {own && model ? (
            asking ? (
              <>
                <button type="button" className={button.secondary} disabled><Sparkle />{copy.tones.asking(model.label)}</button>
                <button type="button" className={button.quiet} onClick={() => void api.cancelTonesModel(bookId).catch(() => undefined)}>{copy.tones.stopModel}</button>
              </>
            ) : (
              <button type="button" className={button.secondary} disabled={!!model.why || !list || list.stale} onClick={() => void askModel()}>
                <Sparkle />{copy.tones.suggestModel(model.label)}
              </button>
            )
          ) : null}
        </div>
        <AddTag bookId={bookId} chapter={chapter} engine={engine} voice={voice} pollMs={pollMs} guest={!owner} disabled={!list || list.stale}
          onAdded={(tag, word) => { announce(copy.tones.added(tag, word)); setReload((n) => n + 1); }} />
        {own && model ? <p className="my-2 text-sm text-muted-foreground">{modelLine(model)}</p> : null}
        {modelNote ? <p className="my-2 text-sm text-muted-foreground">{modelNote}</p> : null}
        {failed ? <p role="alert" className="my-2 text-sm text-destructive">{failed}</p> : null}
        {list?.stale ? <p className="my-2 text-sm">{copy.tones.stale}</p> : null}
        {list && !list.stale && items.length === 0 ? <p className="my-2 text-sm">{copy.tones.none}</p> : null}
        <ul data-tones="" className="m-0 list-none p-0">
          {items.map((t) => (t.state === "typed" ? (
            <TypedRow key={`${bookId}:${t.chapter}:${t.b}:${t.at}:typed`} item={t} reader={reader} />
          ) : (
            <ToneRow key={`${bookId}:${t.chapter}:${t.b}:${t.at}:${t.tag}`} item={t} bookId={bookId} engine={engine} voice={voice}
              reader={reader} pollMs={pollMs} modelLabel={model?.label ?? null} onAction={(i, a) => void act(i, a)} announce={announce} />
          )))}
        </ul>
        {/* a reader that takes any words as a tag (vocab.free, tts/tags.py) gets no note about what it acts on */}
        {vocab && !vocab.free && items.some((t) => !t.used_here) ? (
          <div className="mt-3">
            <ListenNote>
              <p className="m-0">{!owner ? copy.tones.readerNoteGuest(vocab.groups.flatMap((g) => g.tags))
                : engine === "cosyvoice3" ? copy.tones.readerNoteCosy : copy.tones.readerNote(reader, vocab.groups.flatMap((g) => g.tags))}</p>
            </ListenNote>
          </div>
        ) : null}
        <p aria-live="polite" className="sr-only">{announced}</p>
      </CollapsiblePanel>
    </Collapsible>
  );
}
