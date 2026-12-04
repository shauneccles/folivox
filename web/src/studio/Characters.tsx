import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { useEffect, useId, useImperativeHandle, useRef, useState, type Ref } from "react";
import { useApi, words } from "../api/client";
import type { BookVoices, Cast, CastCharacter, CastEstimate, CastPlace, CastRunState, KeptVoice, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { input } from "../shell/fields";
import { dollars } from "../shell/format";
import { Progress } from "../shell/Progress";
import { readerInSentence } from "../shell/readers";
import { share } from "../shell/status";
import { usePoll } from "../shell/usePoll";
import { Tick } from "../Tick";
import { useClip } from "./useClip";
import { voiceLabels } from "./VoiceList";
import { ClipButton } from "./WordRow";

// Characters (phase 3 of the port): who speaks in the book, found by a paid model run, and the voice each reads in.
// One button on the Voice step with a status line; the panel holds the run, the cast and One voice or The cast.

/** What the Make step's fixes ask of the panel. */
export interface CharactersHandle {
  /** Opens the panel, at a character when one is named (its fold opened, its voice picker focused). */
  open(speaker?: number | null): void;
}

/** Ruling 12: the owner always sees Characters; a guest with an allowance does, even with nothing left of it. */
export function charactersFor(me: Me): boolean {
  return me.role === "owner" || me.allowance.usd > 0;
}

/** The status line under Characters…: how a run goes, else what the cast is, else what to do. */
export function castStatus(cast: Cast | null, run: CastRunState | null): string {
  if (run?.state === "running") {
    const stage = copy.cast.stage[run.stage ?? ""] ?? copy.cast.working;
    return copy.cast.running(stage, share(run.done, run.total), run.spent_now ?? run.spent_total ?? 0, run.cap ?? null);
  }
  if (!cast || cast.characters.length === 0) return copy.cast.findThem;
  return copy.cast.status(cast.characters.length, cast.characters.filter((c) => !c.voice).length, cast.doubts);
}

/** How many voices read the book by its cast: the narrator's, Everyone else's and each character's own. */
export function castVoices(cast: Cast, narrator: string): number {
  const everyone = cast.everyone_else.voice || narrator; // counted only when it reads someone (review m6)
  return new Set([narrator, ...cast.characters.map((c) => c.voice || everyone)]).size;
}

interface Props {
  ref?: Ref<CharactersHandle>;
  me: Me;
  bookId: string;
  /** The book is the person's own: they may find who speaks and give voices. The owner on a guest's book only looks. */
  ownBook: boolean;
  engine: string;
  /** The narrator's voice: Everyone else's until it has its own. */
  voice: string;
  /** The chosen chapters (1-based): Mark the chosen chapters marks these. */
  chapters: number[];
  bookVoices: BookVoices;
  onBookVoices: (voices: BookVoices) => void;
  /** How many voices the cast reads with, as it becomes known (Make with N voices). */
  onCastVoices: (n: number) => void;
  pollMs?: number;
}

export function Characters({ ref, me, bookId, ownBook, engine, voice, chapters, bookVoices, onBookVoices, onCastVoices, pollMs = 2000 }: Props) {
  const api = useApi();
  const [cast, setCast] = useState<Cast | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [run, setRun] = useState<CastRunState | null>(null);
  const [open, setOpen] = useState(false);
  /** The run's state was read since the panel opened (its spend line, a stop at the cap). */
  const [fresh, setFresh] = useState(false);
  const [reload, setReload] = useState(0);
  const [focusOn, setFocusOn] = useState<number | null>(null);
  const status = useId();

  useEffect(() => {
    let live = true;
    setLoadFailed(false);
    api.cast(bookId, engine).then(
      (c) => { if (!live) return; setCast(c); setRun((r) => (r?.state === "running" ? r : c.run)); },
      () => { if (live) setLoadFailed(true); },
    );
    return () => { live = false; };
  }, [api, bookId, engine, reload]);

  useEffect(() => { if (cast) onCastVoices(castVoices(cast, voice)); }, [cast, voice]); // eslint-disable-line react-hooks/exhaustive-deps

  const running = run?.state === "running";
  usePoll(async () => {
    const next = await api.castState(bookId);
    setRun(next);
    setFresh(true);
  }, pollMs, running || (open && !fresh));

  // a run that ended has found characters: the cast is read again
  const was = useRef(run?.state);
  useEffect(() => {
    if (was.current === "running" && run && run.state !== "running") setReload((n) => n + 1);
    was.current = run?.state;
  }, [run?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  function show(speaker: number | null = null) {
    setFresh(false);
    setFocusOn(speaker);
    setOpen(true);
  }
  useImperativeHandle(ref, () => ({ open: (speaker) => show(speaker ?? null) }));

  return (
    <div className="mt-4">
      <button type="button" className={button.secondary} aria-describedby={status} onClick={() => show()}>{copy.cast.button}</button>
      <p id={status} className="m-0 mt-1 text-sm text-muted-foreground">{loadFailed ? copy.cast.failedLoad : castStatus(cast, run)}</p>
      {open ? (
        <Panel me={me} bookId={bookId} ownBook={ownBook} engine={engine} voice={voice} chapters={chapters} bookVoices={bookVoices}
          onBookVoices={onBookVoices} cast={cast} setCast={setCast} run={run} setRun={setRun} focusOn={focusOn}
          onFocused={() => setFocusOn(null)} pollMs={pollMs} onClose={() => setOpen(false)} />
      ) : null}
    </div>
  );
}

interface PanelProps {
  me: Me;
  bookId: string;
  ownBook: boolean;
  engine: string;
  voice: string;
  chapters: number[];
  bookVoices: BookVoices;
  onBookVoices: (voices: BookVoices) => void;
  cast: Cast | null;
  setCast: (update: (c: Cast | null) => Cast | null) => void;
  run: CastRunState | null;
  setRun: (run: CastRunState) => void;
  focusOn: number | null;
  onFocused: () => void;
  pollMs: number;
  onClose: () => void;
}

/** The panel: a full-height sheet on a phone, a wide dialog above (Ruling 14). */
function Panel(p: PanelProps) {
  const { cast } = p;
  return (
    <Dialog open onOpenChange={(o) => { if (!o) p.onClose(); }}>
      <DialogBackdrop />
      <DialogContent className="sm:w-full sm:max-w-[760px] max-sm:h-[100dvh] max-sm:max-h-none max-sm:gap-0 max-sm:overflow-hidden max-sm:p-0">
        <div className="max-sm:flex max-sm:min-h-0 max-sm:flex-1 max-sm:flex-col max-sm:overflow-y-auto max-sm:p-6 sm:contents">
          <DialogTitle className="font-serif">{copy.cast.heading}</DialogTitle>
          <RunCard {...p} />
          {cast && p.ownBook && p.run?.state !== "running" ? <Places {...p} cast={cast} /> : null}
          {cast === null ? <p role="status" className="text-sm text-muted-foreground">{copy.loading}</p>
            : cast.characters.length === 0 ? (p.run?.state === "running" ? null
              : <p className="text-sm text-muted-foreground">{p.run && p.run.state !== "idle" ? copy.cast.noneSoFar : copy.cast.noCast}</p>)
            : <CastList {...p} cast={cast} />}
          <DialogClose className={`${button.quiet} mt-3 w-full`}>{copy.cast.close}</DialogClose>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ---- the run ---------------------------------------------------------------------------------------------------

function RunCard({ me, bookId, ownBook, chapters: chosen, cast, run, setRun }: PanelProps) {
  const api = useApi();
  // Mark them again (Task 20): after a split change the run is for the chapters holding the moved marks, under the
  // same cap and allowance rules as any run
  const moved = cast?.stale_chapters ?? [];
  /** "Find who speaks again…" was asked for: the chosen chapters, whatever else is offered (review L3). */
  const [again, setAgain] = useState(false);
  const offer = moved.length > 0 && !again;
  const owner = me.role === "owner";
  const [est, setEst] = useState<CastEstimate | null>(null);
  const [estError, setEstError] = useState<string | null>(null);
  const [batch, setBatch] = useState(true);
  const [cap, setCap] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const capId = useId();
  const capHint = useId();
  const running = run?.state === "running";
  const ended = run?.state === "done" || run?.state === "cancelled" || run?.state === "error";

  const atCap = ended && (run?.cap_reached || run?.reason === "cost_cap");
  // the way the cap box is for: going on at the cap goes on with that run's way, else marking the chosen chapters
  const primary: "preview" | "best" = atCap && run?.task === "preview" ? "preview" : "best";
  // a raise goes on with the run that stopped, its own chapters, so its spend counts against its cap (review M1)
  const chapters = atCap && run?.chapters ? run.chapters : offer ? moved : chosen;
  useEffect(() => {
    if (!ownBook) return;
    let live = true;
    api.castEstimate(bookId, primary, chapters).then(
      (e) => { if (live) setEst(e); },
      (e: unknown) => { if (live) setEstError(words(e, copy.somethingWentWrong)); },
    );
    return () => { live = false; };
  }, [api, bookId, ownBook, chapters.join(","), run?.state, primary]); // eslint-disable-line react-hooks/exhaustive-deps

  // the most the server takes for each way: what that run spent and holds plus what is left, net of other holds
  // (review H1). The page never works it out itself; null: no limit (the owner).
  const ceiling = (mode: "preview" | "best"): number | null => est?.cap_max_by_mode?.[mode] ?? est?.cap_max ?? null;
  const bound = ceiling(primary);
  // what the run this cap is for has spent already (the server's figure): a cap must be above it, finished or not
  const spentHere = est?.spent ?? (atCap ? run?.spent_total ?? 0 : 0);
  const nothingLeft = est !== null && bound !== null && bound <= spentHere + 1e-9;
  const prefill = est === null || est.cap_prefill === null ? "" : dollars(est.cap_prefill);
  const [lowered, setLowered] = useState<number | null>(null);
  useEffect(() => { setCap((c) => c || prefill); }, [prefill]);
  // a cap held in the box follows a lower ceiling (a sample spent some of what was left), and says so (review M1)
  useEffect(() => {
    if (bound === null || cap === "" || !(Number(cap) > bound + 1e-9)) return;
    setCap(dollars(Math.max(bound, 0)));
    setLowered(bound);
  }, [bound]); // eslint-disable-line react-hooks/exhaustive-deps
  const capUsd = Number(cap);
  const within = (mode: "preview" | "best") => { const b = ceiling(mode); return b === null || capUsd <= b + 1e-9; };
  const capOk = cap !== "" && Number.isFinite(capUsd) && capUsd > 0 && within(primary) && capUsd > spentHere;

  function capChanged(text: string) {
    const n = Number(text);
    if (text !== "" && bound !== null && Number.isFinite(n) && n > bound + 1e-9) {
      setCap(dollars(Math.max(bound, 0)));
      setLowered(bound);
      return;
    }
    setCap(text);
    setLowered(null);
  }

  async function start(mode: "preview" | "best") {
    setError(null);
    setBusy(true);
    try {
      const withBatch = mode === "best" && batch && !!est?.batch;
      await api.startCast(bookId, { mode, chapters, batch: withBatch, max_cost: capUsd });
      setRun({ state: "running", task: mode, cap: capUsd, spent_now: run?.cap_reached ? run.spent_total ?? 0 : 0 });
    } catch (e) {
      setError(words(e, copy.somethingWentWrong));
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    setError(null);
    try {
      await api.stopCast(bookId);
    } catch (e) {
      setError(words(e, copy.somethingWentWrong));
    }
  }

  const key = (mode: "preview" | "best") => (mode === "preview" ? "preview" : batch && est?.batch ? "best_batch" : "best");
  const estimate = (mode: "preview" | "best") => {
    const k = key(mode);
    const secs = est?.secs[k];
    return secs === undefined ? "" : copy.cast.estimate(secs, est?.usd[k] ?? null, est?.usd_max[k] ?? null);
  };
  const off = busy || !capOk || nothingLeft || est === null;
  const left = est?.left ?? null;
  const found = (cast?.characters.length ?? 0) > 0;
  const findAgain = (
    <button type="button" className={`${button.secondarySmall} mt-2 self-start`} onClick={() => setAgain(true)}>{run?.task === "preview" ? copy.cast.markNext : copy.cast.again}</button>
  );
  const endLine = !ended ? null : atCap ? copy.cast.capReached : run?.state === "done" ? copy.cast.done
    : run?.state === "error" ? copy.cast.failed : copy.cast.stopped;

  return (
    <section aria-labelledby={`${capId}-h`} className="mt-3 rounded-lg border border-border bg-card p-3.5">
      <h3 id={`${capId}-h`} className="m-0 text-base font-semibold">{copy.cast.findHeading}</h3>
      {running ? (
        <div className="mt-2">
          <Progress label={copy.cast.working} value={share(run?.done, run?.total) ?? undefined} />
          <p className="m-0 mt-1 text-sm">{castStatus(cast, run)}</p>
          <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.cast.keepsGoing}</p>
          <button type="button" className={`${button.secondarySmall} mt-2`} onClick={stop}>{copy.cast.stop}</button>
        </div>
      ) : !ownBook ? (
        <p className="m-0 mt-2 text-sm text-muted-foreground">{copy.cast.notYours}</p>
      ) : (
        <>
          {endLine ? <p role="status" className="m-0 mt-2 text-sm">{endLine}</p> : null}
          {ended && run?.spend_line ? <p className="m-0 mt-1 text-sm font-medium">{run.spend_line}</p> : null}
          {owner && run?.state === "error" && run.message ? <p className="m-0 mt-1 text-sm text-muted-foreground">{run.message}</p> : null}
          {offer && !atCap ? <p className="m-0 mt-2 text-sm">{copy.cast.moved(moved.length)}</p> : null}
          {found && !atCap && !again && !offer ? findAgain : <>
          {estError ? <p role="alert" className="m-0 mt-2 text-sm text-destructive">{estError}</p> : null}
          {cast?.first_run && est ? (
            <p className="m-0 mt-2 text-sm text-muted-foreground">{copy.cast.privacy(est.sent_to ?? copy.cast.anOnlineService)}</p>
          ) : null}
          {owner && est?.label ? <p className="m-0 mt-1 text-small text-muted-foreground">{copy.cast.model(est.label)}</p> : null}
          {est?.batch && !atCap ? <div className="mt-2"><Tick checked={batch} onChange={setBatch} label={copy.cast.batch} /></div> : null}
          <div className="mt-2 flex flex-col gap-1">
            <label htmlFor={capId} className="text-sm font-medium">{copy.cast.cap}</label>
            <input id={capId} type="number" inputMode="decimal" min={1} step={1} className={`${input} max-w-40`} value={cap}
              aria-invalid={!capOk || undefined} aria-describedby={capHint}
              onChange={(e) => capChanged(e.currentTarget.value)} onBlur={() => { if (cap === "" || !(capUsd > 0)) setCap(prefill); }} />
            <p id={capHint} className={`m-0 text-small ${capOk ? "text-muted-foreground" : "text-destructive"}`}>
              {cap === "" || !(capUsd > 0) ? copy.cast.capNeeded : lowered !== null ? copy.cast.capLowered(lowered)
                : !nothingLeft && capUsd <= spentHere ? copy.cast.capAboveSpent(spentHere) : ""}
            </p>
          </div>
          {nothingLeft ? <p className="m-0 mt-1 text-sm text-destructive">{copy.cast.nothingLeft}</p> : null}
          {!owner && est && left !== null ? <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.cast.guestSpend(est.cast_spent ?? 0, Math.max(left, 0))}</p> : null}
          {error ? <p role="alert" className="m-0 mt-2 text-sm text-destructive">{error}</p> : null}
          <div className="mt-3 flex flex-wrap gap-2.5">
            {atCap ? (
              <button type="button" className={`${button.primary} flex-1 basis-48`} disabled={off} onClick={() => start(run?.task ?? "best")}>{copy.cast.raise}</button>
            ) : offer ? (
              <button type="button" className={`${button.primary} h-auto min-h-11 flex-1 basis-48 flex-col py-1.5`} disabled={off} onClick={() => start("best")}>
                <span>{copy.cast.markAgain}</span>
                {est ? <span className="text-small font-normal">{estimate("best")}</span> : null}
              </button>
            ) : (
              <>
                <button type="button" className={`${button.secondary} h-auto min-h-11 flex-1 basis-48 flex-col py-1.5`} disabled={off || !within("preview")} onClick={() => start("preview")}>
                  <span>{copy.cast.sample}</span>
                  {est ? <span className="text-small font-normal text-muted-foreground">{estimate("preview")}</span> : null}
                </button>
                <button type="button" className={`${button.primary} h-auto min-h-11 flex-1 basis-48 flex-col py-1.5`} disabled={off} onClick={() => start("best")}>
                  <span>{copy.cast.markChosen}</span>
                  {est ? <span className="text-small font-normal">{estimate("best")}</span> : null}
                </button>
              </>
            )}
          </div>
          {found && !atCap && offer ? findAgain : null}
          </>}
        </>
      )}
    </section>
  );
}

// ---- places to check -------------------------------------------------------------------------------------------

/** Task 19: the places in doubt one at a time ("Who says this?"), the paragraph in parts with a speaker for each, then
 *  Sounds right or Next. Each answer is saved at once, and the count under Characters… follows. */
function Places({ bookId, cast, setCast }: PanelProps & { cast: Cast }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [places, setPlaces] = useState<CastPlace[] | null>(null);
  const [at, setAt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picks, setPicks] = useState<{ at: string; speakers: number[] }>({ at: "", speakers: [] });
  const heading = useId();

  useEffect(() => {
    if (!open) return;
    let live = true;
    api.castPlaces(bookId).then((p) => { if (live) setPlaces(p); }, (e: unknown) => { if (live) setError(words(e, copy.somethingWentWrong)); });
    return () => { live = false; };
  }, [api, bookId, open]);

  if (!open) {
    return cast.doubts > 0 ? (
      <button type="button" className={`${button.secondarySmall} mt-3 min-h-11 self-start`} onClick={() => setOpen(true)}>{copy.cast.places(cast.doubts)}</button>
    ) : null;
  }

  async function settle(body: Parameters<typeof api.settlePlace>[1]) {
    setError(null);
    setBusy(true);
    try {
      const left = await api.settlePlace(bookId, body);
      setPlaces(left);
      setAt((i) => Math.min(i, Math.max(left.length - 1, 0))); // the settled place is gone: the next one is at its index
      setCast((c) => c && ({ ...c, doubts: left.length }));
    } catch (e) {
      setError(words(e, copy.cast.saveFailed));
    } finally {
      setBusy(false);
    }
  }

  const place = places?.[at];
  // each part's speaker as chosen here, saved together with Sounds right (review L2): a place often has two wrong
  const here = place ? `${place.chapter}:${place.b}` : "";
  const speakers = picks.at === here ? picks.speakers : place?.parts.map((p) => p.speaker) ?? [];
  const changed = !!place && speakers.some((sp, i) => sp !== place.parts[i]?.speaker);
  return (
    <section aria-labelledby={heading} className="mt-3 rounded-lg border border-border bg-card p-3.5">
      {places === null ? <p role="status" className="m-0 text-sm text-muted-foreground">{error ?? copy.loading}</p>
        : !place ? <p role="status" id={heading} className="m-0 text-sm">{copy.cast.allChecked}</p> : (
        <>
          <p className="m-0 flex gap-2 text-small text-muted-foreground"><span>{copy.cast.placeOf(at + 1, places.length)}</span><span aria-hidden="true">·</span><span>{copy.cast.inChapter(place.chapter + 1)}</span></p>
          <h3 id={heading} className="m-0 mt-1 text-base font-semibold">{copy.cast.whoSays}</h3>
          <p className="m-0 mt-1 text-sm text-muted-foreground">{place.why}</p>
          <ol className="m-0 mt-2 grid list-none gap-2 p-0">
            {place.parts.map((part, i) => (
              <li key={`${place.chapter}-${place.b}-${i}`} className="grid gap-1 sm:grid-cols-[1fr_14rem] sm:items-center">
                <span className="font-serif">{part.text}</span>
                <select aria-label={copy.cast.whoSaysPart(i + 1)} className={`${input} min-w-0`} value={String(speakers[i] ?? part.speaker)} disabled={busy}
                  onChange={(e) => { const v = Number(e.currentTarget.value); setPicks({ at: here, speakers: speakers.map((sp, j) => (j === i ? v : sp)) }); }}>
                  <option value="0">{copy.cast.narrator}</option>
                  {cast.characters.map((c) => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
                </select>
              </li>
            ))}
          </ol>
          {error ? <p role="alert" className="m-0 mt-2 text-sm text-destructive">{error}</p> : null}
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className={button.secondarySmall} disabled={busy} onClick={() => void settle(changed ? { chapter: place.chapter, b: place.b, speakers } : { chapter: place.chapter, b: place.b, action: "fine" })}>{copy.cast.soundsRight}</button>
            <button type="button" className={button.quiet} disabled={busy || places.length < 2} onClick={() => setAt((i) => (i + 1) % places.length)}>{copy.cast.next}</button>
          </div>
        </>
      )}
    </section>
  );
}

// ---- the cast --------------------------------------------------------------------------------------------------

interface Choice { id: string; name: string; builtIn: boolean }

/** The voices to pick from: your own, then shared, then built-in. Voices kept in the Fish Audio account are the
 *  owner's own (marked when not shared), and shared ones for a guest. */
function choices(voices: Voice[], kept: KeptVoice[], owner: boolean): { label: string; items: Choice[] }[] {
  const names = voiceLabels(voices, undefined, "");
  const item = (v: Voice): Choice => ({ id: v.id, name: names.get(v.id) ?? v.name, builtIn: v.kind === "bundled" });
  const keptItems = kept.map((k) => ({ id: `fish:${k.id}`, name: owner && !k.shared ? `${k.name} (${copy.cast.notShared})` : k.name, builtIn: false }));
  return [
    { label: copy.cast.yours, items: [...voices.filter((v) => v.mine).map(item), ...(owner ? keptItems : [])] },
    { label: copy.cast.shared, items: [...voices.filter((v) => !v.mine && v.kind !== "bundled").map(item), ...(owner ? [] : keptItems)] },
    { label: copy.cast.builtIn, items: voices.filter((v) => !v.mine && v.kind === "bundled").map(item) },
  ];
}

function VoicePicker({ label, value, valueName, empty, groups, fish, onChange, pickerRef }: {
  label: string; value: string; valueName: string; empty: string; groups: { label: string; items: Choice[] }[]; fish: boolean;
  onChange: (voice: string) => void; pickerRef?: (el: HTMLSelectElement | null) => void;
}) {
  const known = groups.some((g) => g.items.some((c) => c.id === value));
  return (
    <select ref={pickerRef} aria-label={label} className={`${input} min-w-0`} value={value} onChange={(e) => onChange(e.currentTarget.value)}>
      <option value="">{empty}</option>
      {value && !known ? <option value={value}>{valueName || value}</option> : null}
      {groups.map((g) => (g.items.length ? (
        <optgroup key={g.label} label={g.label}>
          {g.items.map((c) => <option key={c.id} value={c.id}>{fish && c.builtIn ? `${c.name} (${copy.cast.notForFish})` : c.name}</option>)}
        </optgroup>
      ) : null))}
    </select>
  );
}

function CastList({ me, bookId, ownBook, engine, voice, bookVoices, onBookVoices, cast, setCast, focusOn, onFocused, pollMs }: PanelProps & { cast: Cast }) {
  const api = useApi();
  const owner = me.role === "owner";
  const [voices, setVoices] = useState<Voice[]>([]);
  const [kept, setKept] = useState<KeptVoice[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [folded, setFolded] = useState(true);
  const pickers = useRef(new Map<number, HTMLSelectElement>());
  const heading = useId();
  const caps = me.engines.find((e) => e.name === engine);
  // built-in voices this local reader can't read (its licence: the Fish readers, unless the owner allows them)
  const fish = !!caps && caps.local && !caps.voice_kinds.includes("bundled");
  const readsKept = !!cast.reads_kept;

  useEffect(() => {
    if (!ownBook) return;
    let live = true;
    api.voices(engine).then((v) => { if (live) setVoices(v); }, () => {});
    if (readsKept) api.keptVoices("fish").then((k) => { if (live) setKept(k); }, () => {});
    else setKept([]);
    return () => { live = false; };
  }, [api, engine, ownBook, readsKept]);

  const main = cast.characters.filter((c) => !c.minor && !c.shared);
  const minor = cast.characters.filter((c) => c.minor || c.shared);

  // a fix named a character: its fold opens, and its voice picker takes the focus once the dialog has placed its own
  useEffect(() => {
    if (focusOn === null) return;
    const c = cast.characters.find((x) => x.id === focusOn);
    if (c && (c.minor || c.shared) && folded) { setFolded(false); return; }
    let tries = 0;
    const timer = setInterval(() => {
      const el = pickers.current.get(focusOn);
      tries += 1;
      el?.focus(); // in a fold still opening it can't take the focus yet: tried again
      if (document.activeElement === el || tries > 20) { clearInterval(timer); onFocused(); }
    }, 50);
    return () => clearInterval(timer);
  }, [focusOn, folded, cast]); // eslint-disable-line react-hooks/exhaustive-deps

  const groups = choices(voices, kept, owner);

  async function change(c: CastCharacter, changes: { voice?: string; gender?: CastCharacter["gender"]; age?: string }) {
    setError(null);
    try {
      const saved = await api.patchCharacter(bookId, c.id, changes, engine);
      setCast((now) => now && ({ ...now, characters: now.characters.map((x) => (x.id !== c.id ? x : {
        ...x, ...changes, ...saved, unsure: x.unsure.filter((u) => !(u in changes)) })) }));
    } catch (e) {
      setError(words(e, copy.cast.saveFailed));
    }
  }

  async function everyone(next: string) {
    setError(null);
    try {
      const saved = await api.patchEveryoneElse(bookId, next);
      setCast((now) => now && ({ ...now, everyone_else: saved }));
    } catch (e) {
      setError(words(e, copy.cast.saveFailed));
    }
  }

  async function readBy(next: BookVoices) {
    setError(null);
    try {
      await api.putBookSettings(bookId, { voices: next });
      onBookVoices(next);
    } catch (e) {
      setError(words(e, copy.cast.saveFailed));
    }
  }

  const ee = cast.everyone_else;
  const n = castVoices(cast, voice);
  const row = (c: CastCharacter) => (
    <CharacterRow key={c.id} c={c} me={me} bookId={bookId} ownBook={ownBook} engine={engine} voice={c.voice || ee.voice || voice}
      groups={groups} fish={fish} pollMs={pollMs} onChange={(changes) => change(c, changes)}
      readsThem={copy.cast.readsThem(readerInSentence(engine, caps, owner))}
      pickerRef={(el) => { if (el) pickers.current.set(c.id, el); else pickers.current.delete(c.id); }} />
  );
  return (
    <section aria-labelledby={heading} className="mt-4">
      <h3 id={heading} className="m-0 text-base font-semibold">{copy.cast.castHeading}</h3>
      {!ownBook ? <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.cast.readOnly}</p> : (
        <fieldset className="m-0 mt-2 border-0 p-0">
          <legend className="text-sm font-medium">{copy.cast.readBy}</legend>
          <div className="mt-1 flex flex-wrap gap-x-4">
            {(["one", "cast"] as const).map((v) => (
              <label key={v} className="flex min-h-11 cursor-pointer items-center gap-2 text-sm">
                <input type="radio" name={`${heading}-by`} checked={bookVoices === v} onChange={() => readBy(v)} />
                {v === "one" ? copy.cast.oneVoice : copy.cast.theCast(n)}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {error ? <p role="alert" className="m-0 mt-2 text-sm text-destructive">{error}</p> : null}
      <ul className="m-0 mt-2 list-none p-0">
        <li className="border-b border-border py-2.5">
          <div className="min-w-0">
            <p className="m-0 font-medium">{copy.cast.everyoneElse}</p>
            <p className="m-0 text-small text-muted-foreground">{copy.cast.everyoneElseLine}</p>
          </div>
          {ownBook ? (
            <div className="mt-2"><VoicePicker label={copy.cast.voiceFor(copy.cast.everyoneElse)} value={ee.voice} valueName={ee.voice_name}
              empty={copy.cast.narratorVoice} groups={groups} fish={fish} onChange={everyone} /></div>
          ) : <span className="text-sm">{ee.voice_name || copy.cast.narratorVoice}</span>}
          {ee.warning ? <p role="status" className="m-0 mt-1 text-sm text-destructive">{ee.warning} {copy.cast.narratorReads}</p> : null}
        </li>
        {main.map(row)}
      </ul>
      {minor.length ? (
        <Collapsible open={!folded} onOpenChange={(o) => setFolded(!o)} className="mt-2">
          <CollapsibleTrigger className="flex min-h-11 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">
            {copy.cast.minor(minor.length)}
          </CollapsibleTrigger>
          <CollapsiblePanel>
            {minor.some((c) => c.shared) ? <p className="m-0 text-small text-muted-foreground">{copy.cast.groupsLine}</p> : null}
            <ul className="m-0 list-none p-0">{minor.map(row)}</ul>
          </CollapsiblePanel>
        </Collapsible>
      ) : null}
    </section>
  );
}

const AGES = ["child", "young", "adult", "old"];

function CharacterRow({ c, me, bookId, ownBook, engine, voice, groups, fish, pollMs, onChange, readsThem, pickerRef }: {
  c: CastCharacter; me: Me; bookId: string; ownBook: boolean; engine: string;
  /** The voice the character is read in: their own, else Everyone else's, else the narrator's. */
  voice: string;
  groups: { label: string; items: Choice[] }[]; fish: boolean; pollMs: number;
  onChange: (changes: { voice?: string; gender?: CastCharacter["gender"]; age?: string }) => void;
  readsThem: string; pickerRef: (el: HTMLSelectElement | null) => void;
}) {
  const clip = useClip(`cast:${bookId}:${c.id}`, { book_id: bookId, word: "", engine, voice, line: { speaker: c.id } }, pollMs);
  const age = c.age === "?" ? "" : c.age;
  const guess = (what: "gender" | "age") => (c.unsure.includes(what) && ownBook ? (
    <button type="button" aria-label={copy.cast.keepGuess(c.name, copy.cast.what[what])}
      className="cursor-pointer rounded-full border border-dashed border-input bg-transparent px-2 py-0.5 font-sans text-small text-muted-foreground max-sm:min-h-11"
      onClick={() => onChange(what === "gender" ? { gender: c.gender } : { age })}>{copy.cast.guess}</button>
  ) : null);
  return (
    <li className="border-b border-border py-2.5" data-speaker={c.id}>
      <div className="flex items-center gap-2.5">
        <ClipButton clip={clip} label={copy.cast.hear(c.name)} stopLabel={copy.cast.stopHear(c.name)} onStart={() => clip.start(null)} />
        <div className="min-w-0 flex-1">
          <p className="m-0 font-medium">{c.name}</p>
          <p className="m-0 text-small text-muted-foreground">{copy.cast.lines(c.lines)}{c.aliases.length ? ` · ${c.aliases.join(", ")}` : ""}</p>
        </div>
        {ownBook ? null : <span className="text-sm">{c.voice_name || copy.cast.everyoneElseVoice}</span>}
      </div>
      {ownBook ? (
        <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
          <div className="col-span-2 sm:col-span-1">
            <VoicePicker label={copy.cast.voiceFor(c.name)} value={c.voice} valueName={c.voice_name} empty={copy.cast.everyoneElseVoice}
              groups={groups} fish={fish} onChange={(v) => onChange({ voice: v })} pickerRef={pickerRef} />
          </div>
          <span className="flex min-w-0 items-center gap-1">
            <select aria-label={copy.cast.gender(c.name)} className={`${input} min-w-0 flex-1 sm:w-auto`} value={c.gender}
              onChange={(e) => onChange({ gender: e.currentTarget.value as CastCharacter["gender"] })}>
              {Object.entries(copy.cast.genders).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            {guess("gender")}
          </span>
          <span className="flex min-w-0 items-center gap-1">
            <select aria-label={copy.cast.age(c.name)} className={`${input} min-w-0 flex-1 sm:w-auto`} value={age} onChange={(e) => onChange({ age: e.currentTarget.value })}>
              {Object.entries(copy.cast.ages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              {age && !AGES.includes(age) ? <option value={age}>{age}</option> : null}
            </select>
            {guess("age")}
          </span>
        </div>
      ) : null}
      {clip.status ? <p role="status" className="m-0 mt-1 text-small text-muted-foreground">{clip.status}</p> : null}
      {c.warning ? <p role="status" className="m-0 mt-1 text-sm text-destructive">{c.warning} {readsThem}</p> : null}
    </li>
  );
}
