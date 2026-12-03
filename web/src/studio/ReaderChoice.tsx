import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { ClipState, EngineCaps, Me, ReaderPick } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { readerName } from "../shell/readers";
import { followClip, waitWords } from "./followClip";
import { usePart } from "./useClip";
import { ClipButton } from "./WordRow";
import { TermsSheet } from "./TermsSheet";

export interface ReaderChoiceHandle {
  /** Opens Try another reader. */
  open(): void;
}

interface Props {
  ref?: Ref<ReaderChoiceHandle>;
  me: Me;
  /** The open book; null while none is (nothing to compare yet). */
  bookId: string | null;
  voice: string;
  /** The book's language: an online reader's sample is read in one of its own voices that speaks it. */
  lang?: string;
  /** The reader in use. */
  engine: string;
  /** The studio's pick for the book in this voice; null while it loads, without a book, or from an older server. */
  pick: ReaderPick | null;
  /** The reader in use is the studio's pick (not one the guest chose): its line says why. */
  studioPicked: boolean;
  /** The guest chose a reader (a card's Use this reader). */
  onEngine: (engine: string) => void;
  /** The guest accepted a reader's terms: what the studio knows of them is out of date. */
  onTermsAccepted?: () => void;
  pollMs?: number;
}

type Card =
  | { state: "waiting" }
  /** `wait`: why it waits, in words, while the studio is busy (review I4: a book being made, not a silent "Making") */
  | { state: "making"; wait?: string }
  | { state: "done"; url: string }
  | { state: "failed"; message: string }
  | { state: "terms" }
  | { state: "paid" };

function refusal(e: unknown): string {
  if (e instanceof Blocked) return e.problems[0]?.message ?? copy.readers.failed;
  if (e instanceof ApiFailure && e.said) return e.message;
  return copy.readers.failed;
}

/**
 * A guest's reader (reader choice, owner decision 2026-12-03): what it is good at, why the studio picked it, and Try
 * another reader, where each reader the guest may use reads the same line of their book in their voice. The samples are
 * made one after another through the clip lane, each card shown as its turn comes, and played only when pressed. A
 * reader whose terms are due can't be heard before they are accepted: its card offers the terms, and accepting picks
 * it. Model names are only under Details.
 */
export function ReaderChoice({ ref, me, bookId, voice, lang, engine, pick, studioPicked, onEngine, onTermsAccepted, pollMs = 1500 }: Props) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  /** The made cards by book, voice and line: a new voice shows its own, and its old ones come back with it. */
  const [made, setMade] = useState<Record<string, Record<string, Card>>>({});
  const scope = `${bookId ?? ""}|${voice}|${pick?.line ?? ""}`;
  const cards = made[scope] ?? {};
  const madeNow = useRef(made);
  madeNow.current = made;
  const [accepted, setAccepted] = useState<string[]>([]);
  const [terms, setTerms] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const retry = useRef(new Set<string>());
  /** A paid sample being made, seen through even when the panel asks again; what comes next waits for it. */
  const inflight = useRef<Promise<void> | null>(null);
  const panel = useRef<HTMLElement>(null);
  const caps = (name: string) => me.engines.find((e) => e.name === name);
  const due = (r: ReaderPick["readers"][number]) => r.terms === "due" && !accepted.includes(r.engine) && !caps(r.engine)?.terms?.accepted;
  const readers = pick?.readers ?? [];
  /** What the readers to compare are, as a dependency: a new pick object for the same readers is the same. */
  const readersKey = readers.map((r) => `${r.engine}:${r.terms}`).join(",");
  const trait = readerName(engine, caps(engine), false);

  useImperativeHandle(ref, () => ({ open: () => { setOpen(true); requestAnimationFrame(() => panel.current?.focus()); } }));

  // the samples, one after another: each asked when the one before it is made (or failed), polled while it is made
  useEffect(() => {
    if (!open || !bookId) return;
    let live = true;
    /** The free sample being followed: closing the panel stops it and cancels the clip. */
    let following: AbortController | null = null;
    const here = scope;
    const book = bookId;
    const put = (name: string, card: Card) => setMade((all) => ({ ...all, [here]: { ...all[here], [name]: card } }));
    const set = (name: string, card: Card) => { if (live) put(name, card); };
    const making = (clip: ClipState): Card => ({ state: "making", wait: clip.state === "waiting" && clip.wait ? waitWords(clip.wait) : undefined });
    /** A paid sample is seen through to its end, whatever happens to the panel: it may be billed already, so it is
     *  never cancelled, and its card always ends made or failed. */
    async function seeThrough(name: string): Promise<void> {
      put(name, { state: "making" });
      try {
        const own = (await api.voices(name)).filter((v) => v.usable); // its own voices, in the book's language
        const said = (own.find((v) => v.lang === lang) ?? own[0])?.id ?? "";
        const clip = (await followClip(api.clip({ book_id: book, word: "", say: null, engine: name, voice: said, sample: true }),
          (id) => api.clipState(id), { pollMs, onWait: (c) => put(name, making(c)) }))!; // never aborted: seen through
        if (clip.state === "done" && clip.url) put(name, { state: "done", url: clip.url });
        else put(name, { state: "failed", message: clip.state === "error" && clip.error ? clip.error : copy.readers.failed });
      } catch (e) {
        put(name, { state: "failed", message: refusal(e) });
      }
    }
    async function make(name: string): Promise<void> {
      if (caps(name)?.paid) {
        const run = seeThrough(name);
        inflight.current = run;
        await run;
        if (inflight.current === run) inflight.current = null;
        return;
      }
      set(name, { state: "making" });
      const ctl = new AbortController();
      following = ctl;
      try {
        const clip = await followClip(api.clip({ book_id: book, word: "", say: null, engine: name, voice, sample: true }),
          (id) => api.clipState(id), {
            pollMs, signal: ctl.signal, onWait: (c) => set(name, making(c)),
            cancel: (id) => { api.cancelClip(id).catch(() => {}); },
          });
        following = null;
        if (!clip || !live) return;
        if (clip.state === "done" && clip.url) set(name, { state: "done", url: clip.url });
        else set(name, { state: "failed", message: clip.state === "error" && clip.error ? clip.error : copy.readers.failed });
      } catch (e) {
        following = null;
        set(name, { state: "failed", message: refusal(e) });
      }
    }
    void (async () => {
      if (inflight.current) await inflight.current; // a paid sample still being made: the rest wait behind it
      for (const r of readers) {
        if (!live) return;
        const had = madeNow.current[here]?.[r.engine];
        if (had?.state === "done") continue;
        if (due(r)) { set(r.engine, { state: "terms" }); continue; }
        if (r.paid && !retry.current.has(r.engine)) { // costs money: made only when the guest asks
          if (!had) set(r.engine, { state: "paid" });
          continue;
        }
        if (had?.state === "failed" && !retry.current.has(r.engine)) continue;
        retry.current.delete(r.engine);
        await make(r.engine);
      }
    })();
    return () => {
      live = false;
      following?.abort();
    };
  }, [open, round, api, scope, readersKey, accepted]); // eslint-disable-line react-hooks/exhaustive-deps

  /** Keeps only this scope's made cards (a closed panel asks again for what wasn't made). */
  function keep(only: (name: string, card: Card) => boolean) {
    setMade((all) => ({ ...all, [scope]: Object.fromEntries(Object.entries(all[scope] ?? {}).filter(([n, c]) => only(n, c))) }));
  }

  function close() {
    setOpen(false);
    keep((_, c) => c.state === "done");
  }

  /** Try again on one card: only that one is asked again. */
  function again(name: string) {
    retry.current.add(name);
    setRound((n) => n + 1);
  }

  const finished = readers.filter((r) => cards[r.engine] && cards[r.engine]!.state !== "making" && cards[r.engine]!.state !== "waiting").length;
  const makingAt = readers.findIndex((r) => cards[r.engine]?.state === "making");
  // a card waiting on its terms or on the guest's ask (a paid one) is not ready to hear
  const heard = readers.filter((r) => cards[r.engine]?.state === "done").length;
  const makingCard = makingAt >= 0 ? cards[readers[makingAt]!.engine] : undefined;
  const waitsFor = makingCard?.state === "making" ? makingCard.wait : undefined;
  const progress = makingAt >= 0 ? [copy.readers.making(makingAt + 1, readers.length), waitsFor].filter(Boolean).join(" ")
    : finished === readers.length && readers.length > 0 ? (heard === readers.length ? copy.readers.allReady : copy.readers.someReady(heard, readers.length))
    : "";
  const why = pick?.pick?.engine === engine ? (pick.pick.why === "dialogue" ? copy.readers.dialogue : copy.readers.why[engine]) : undefined;
  const listed = readers.length ? readers.map((r) => r.engine) : [engine];
  const now = caps(engine);
  const termsCaps = terms ? caps(terms) : undefined;

  return (
    <div className="my-2">
      <p className="m-0 text-sm">{copy.readers.reader(trait)}</p>
      {studioPicked && why ? <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.readers.picked(why)}</p> : null}
      {now?.attribution ? <p className="m-0 mt-1 text-sm text-muted-foreground">{now.attribution}</p> : null}
      {now?.terms ? <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.voice.personalUse(now.terms.id)}</p> : null}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {readers.length > 1 && !open ? (
          <button type="button" className={button.secondarySmall} aria-expanded={false} onClick={() => setOpen(true)}>{copy.readers.tryAnother}</button>
        ) : null}
      </div>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-muted-foreground">{copy.readers.details}</summary>
        <ul className="m-0 mt-1 grid list-none gap-0.5 p-0 text-muted-foreground">
          {listed.map((n) => <li key={n}>{copy.readers.model(readerName(n, caps(n), false), caps(n)?.label ?? n)}</li>)}
        </ul>
      </details>
      {open ? (
        <section ref={panel} tabIndex={-1} aria-label={copy.readers.panel} className="mt-3 rounded-xl border border-border bg-card p-3 outline-none">
          <p className="m-0 text-sm text-muted-foreground">{copy.readers.panelIntro(readers.some((r) => r.paid))}</p>
          <blockquote className="m-0 mt-1 border-l-[3px] border-input pl-3 font-serif">{pick?.line}</blockquote>
          <p role="status" aria-live="polite" className="m-0 mt-2 min-h-5 text-sm text-muted-foreground">{progress}</p>
          <ul className="m-0 mt-2 grid list-none gap-2 p-0">
            {readers.map((r) => {
              const card = cards[r.engine];
              if (!card || card.state === "waiting") return null; // a card shows when its turn comes
              return (
                <ReaderCard key={r.engine} engine={r.engine} trait={readerName(r.engine, caps(r.engine), false)} card={card} inUse={r.engine === engine}
                  paid={!!r.paid}
                  onUse={() => onEngine(r.engine)} onTerms={() => setTerms(r.engine)} onAgain={() => again(r.engine)} />
              );
            })}
          </ul>
          <button type="button" className={`${button.quiet} mt-2`} onClick={close}>{copy.readers.close}</button>
        </section>
      ) : null}
      {termsCaps?.terms ? (
        <TermsSheet licenceId={termsCaps.terms.id} attribution={termsCaps.attribution ?? null}
          open={terms !== null} onOpenChange={(o) => { if (!o) setTerms(null); }}
          onAccepted={() => {
            const name = termsCaps.name;
            setTerms(null);
            setAccepted((a) => [...a, name]); // its sample can be made now; choosing it stays Use this reader
            keep((n) => n !== name);
            onTermsAccepted?.();
          }} />
      ) : null}
    </div>
  );
}

function ReaderCard({ engine, trait, card, inUse, paid, onUse, onTerms, onAgain }: {
  engine: string; trait: string; card: Card; inUse: boolean; paid: boolean; onUse: () => void; onTerms: () => void; onAgain: () => void;
}) {
  const url = card.state === "done" ? card.url : "";
  const clip = usePart(`reader:${engine}`, url);
  const shown = card.state === "making" ? { ...clip, phase: "making" as const } : clip;
  return (
    <li className="flex flex-wrap items-center gap-3 rounded-lg bg-card-elevated p-3 shadow-elevated">
      {card.state === "done" || card.state === "making" ? (
        <ClipButton clip={shown} label={copy.readers.play(trait)} stopLabel={copy.readers.stop(trait)} onStart={() => clip.start(null)}
          disabled={card.state !== "done"} reason={card.state === "making" ? copy.readers.makingOne : undefined} />
      ) : null}
      <div className="min-w-0 flex-1 basis-48">
        <h3 className="m-0 text-base font-medium">{trait}</h3>
        {copy.readers.about[engine] ? <p className="m-0 text-sm text-muted-foreground">{copy.readers.about[engine]}</p> : null}
        {paid ? <p className="m-0 text-sm">{copy.readers.costs}</p> : null}
        {card.state === "terms" ? <p className="m-0 text-sm">{copy.readers.termsFirst}</p> : null}
        {card.state === "failed" ? <p role="alert" className="m-0 text-sm text-destructive">{card.message}</p> : null}
      </div>
      {card.state === "terms" ? (
        <button type="button" className={button.secondarySmall} onClick={onTerms}>{copy.readers.readTerms}</button>
      ) : card.state === "paid" ? (
        <button type="button" className={button.secondarySmall} aria-label={copy.readers.hear(trait)} onClick={onAgain}>{copy.readers.hearText}</button>
      ) : card.state === "failed" ? (
        <button type="button" className={button.secondarySmall} onClick={onAgain}>{copy.readers.tryAgain}</button>
      ) : null}
      {card.state === "terms" ? null : inUse ? (
        <span className="text-sm text-muted-foreground">{copy.readers.inUse}</span>
      ) : (
        <button type="button" className={button.secondarySmall} onClick={onUse}>{copy.readers.use}</button>
      )}
    </li>
  );
}
