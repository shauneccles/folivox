import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiFailure, useApi } from "../api/client";
import type { CheckReport, CheckState, Light, Proposal } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { usePoll } from "../shell/usePoll";
import { followClip, waitWords } from "./followClip";
import { nowPlaying } from "./nowPlaying";
import { Sample } from "./VoiceList";

/** A check's result as a shape as well as a colour: ✓ in a circle, a half-filled circle, or ⚠ (the only red). */
export type Shape = "ok" | "maybe" | "fix" | "busy";
export const shapeOf = (light: Light): Shape => (light === "green" ? "ok" : light === "red" ? "fix" : "maybe");

export function StatusIcon({ shape, className = "size-6" }: { shape: Shape; className?: string }) {
  const common = { "aria-hidden": true, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, "data-shape": shape } as const;
  if (shape === "busy") {
    return (
      <svg {...common} strokeWidth={3} className={`${className} flex-none text-primary motion-safe:animate-spin`}>
        <circle cx="12" cy="12" r="9" opacity=".25" /><path d="M21 12a9 9 0 0 0-9-9" strokeLinecap="round" />
      </svg>
    );
  }
  if (shape === "ok") {
    return (
      <svg {...common} strokeLinecap="round" strokeLinejoin="round" className={`${className} flex-none text-primary`}>
        <circle cx="12" cy="12" r="9.5" /><path d="M8 12.5l2.7 2.7L16 9.8" />
      </svg>
    );
  }
  if (shape === "fix") {
    return (
      <svg {...common} strokeLinecap="round" strokeLinejoin="round" className={`${className} flex-none text-destructive`}>
        <path d="M12 3.5 2.8 19.5h18.4z" /><path d="M12 10v4.5M12 17.3v.2" />
      </svg>
    );
  }
  return (
    <svg {...common} className={`${className} flex-none text-muted-foreground`}>
      <circle cx="12" cy="12" r="9.5" /><path d="M12 2.5a9.5 9.5 0 0 1 0 19z" fill="currentColor" />
    </svg>
  );
}

/** One line of a report: its icon, its name and a word ("Sound · clean"), then whatever it says. */
export function LightRow({ shape, title, word, children }: { shape: Shape; title: string; word: string; children?: ReactNode }) {
  return (
    <div data-light={shape} className="grid grid-cols-[28px_minmax(0,1fr)] gap-2.5 px-3.5 py-3">
      <StatusIcon shape={shape} />
      <div className="min-w-0">
        <h4 className="m-0 font-sans text-sm font-semibold">{title} <span className="font-medium text-muted-foreground">· {word}</span></h4>
        {children}
      </div>
    </div>
  );
}

export function Lights({ children }: { children: ReactNode }) {
  return (
    <div aria-live="polite" className="grid overflow-hidden rounded-xl border border-border bg-card-elevated [&>*+*]:border-t [&>*+*]:border-border">
      {children}
    </div>
  );
}

const muted = "m-0 mt-0.5 text-sm text-muted-foreground";
const ORDER = ["clipped", "c50_db", "snr_db", "level_spread_db", "lead_s", "trail_s"];

/** The measure that sets the sound's light: the worst, in the order a listener notices them. */
export function worstMeasure(lights: Record<string, Light> | undefined): string | null {
  if (!lights) return null;
  return ORDER.find((m) => lights[m] === "red") ?? ORDER.find((m) => lights[m] === "amber") ?? null;
}

export const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
export const audioName = (file: string | null) => (file ?? "").replace(/\.flac$/, "");

/** The sound line: what the measures found, and for a red one a single tip and the way to a new recording. */
export function SoundRow({ report, fixes }: { report: CheckReport; fixes?: ReactNode }) {
  const light = report.sound.light;
  const m = worstMeasure(report.sound.lights);
  if (light === "unknown") return <LightRow shape="maybe" title={copy.check.sound} word={copy.check.notChecked}><p className={muted}>{copy.check.soundUnknown}</p></LightRow>;
  if (light === "green" || m === null) return <LightRow shape="ok" title={copy.check.sound} word={copy.check.clean}><p className={muted}>{copy.check.cleanText}</p></LightRow>;
  if (light === "amber") {
    return <LightRow shape="maybe" title={copy.check.sound} word={copy.check.couldBeCleaner}><p className={muted}>{copy.check.soundWhat[m]}.</p></LightRow>;
  }
  return (
    <LightRow shape="fix" title={copy.check.sound} word={copy.check.soundRed[m] ?? copy.check.couldBeCleaner}>
      <p className="m-0 mt-0.5 text-sm">{copy.check.soundWhat[m]}{copy.check.copied} {copy.check.tips[m]}</p>
      {fixes}
      <p className={muted}>{copy.check.addAnyway}</p>
    </LightRow>
  );
}

/** "Sounds like you": the test lines' result, or why there is none yet. */
export function LikenessRow({ report, progress, title = copy.check.likeness, partBetter = false }: {
  report: CheckReport | null; progress: CheckState["progress"]; title?: string; partBetter?: boolean;
}) {
  const wait = progress?.wait;
  if (report === null || report.likeness.pending || !report.complete) {
    const later = wait && wait.reason === "other_reader";
    return (
      <LightRow shape={later ? "maybe" : "busy"} title={title} word={later ? copy.check.afterBook : copy.check.trying}>
        <p className={muted}>{later ? copy.check.afterBookText(wait.seconds ? Math.ceil(wait.seconds / 60) : null) : copy.check.carryOn}</p>
      </LightRow>
    );
  }
  const l = report.likeness;
  if (l.light === "green") return <LightRow shape="ok" title={title} word={copy.check.checked}><p className={muted}>{copy.check.likeText}</p></LightRow>;
  if (l.light === "amber") {
    return <LightRow shape="maybe" title={title} word={copy.check.littleUnlike}><p className={muted}>{partBetter ? copy.check.partBetter : copy.check.littleUnlikeText}</p></LightRow>;
  }
  if (l.light === "red") return <LightRow shape="fix" title={title} word={copy.check.unlike}><p className={muted}>{copy.check.unlikeText}</p></LightRow>;
  return <LightRow shape="maybe" title={title} word={copy.check.notChecked}>{l.reason ? <p className={muted}>{l.reason}</p> : null}</LightRow>;
}

/** What Add takes from the check: its token, the part of the file chosen, and the words. */
export interface Choice {
  token: string;
  /** A proposed part's id, "first", or null for the clip as it is. */
  window: string | null;
  /** The words chosen in the check; null: the words typed (or the script). */
  transcript: string | null;
  /** The typed words describe the whole file, not the clip Add keeps: send none, the server uses what it heard. */
  dropTyped: boolean;
}

type Decision = "heard" | "typed";

/** Up to `n` peaks of a recording, 0..1, read in the browser; flat while it can't (an old browser, a test). */
function usePeaks(file: File, n: number): number[] {
  const [peaks, setPeaks] = useState<number[]>(() => Array.from({ length: n }, () => 0.35));
  useEffect(() => {
    const Ctx = (globalThis as { OfflineAudioContext?: typeof OfflineAudioContext }).OfflineAudioContext;
    if (!Ctx || typeof file.arrayBuffer !== "function") return;
    let live = true;
    file.arrayBuffer().then((buf) => new Ctx(1, 1, 44100).decodeAudioData(buf)).then((audio) => {
      const x = audio.getChannelData(0);
      const step = Math.max(1, Math.floor(x.length / n));
      const out = Array.from({ length: n }, (_, i) => {
        let top = 0;
        for (let k = i * step; k < Math.min(x.length, (i + 1) * step); k += 8) top = Math.max(top, Math.abs(x[k]!));
        return top;
      });
      const max = Math.max(...out, 1e-6);
      if (live) setPeaks(out.map((p) => Math.max(0.08, p / max)));
    }).catch(() => { /* the flat strip stays */ });
    return () => { live = false; };
  }, [file, n]);
  return peaks;
}

/** A faint waveform of the whole file with the suggested part outlined. */
function Wave({ file, seconds, start, end }: { file: File; seconds: number; start: number; end: number }) {
  const peaks = usePeaks(file, 96);
  const from = Math.max(0, Math.min(1, start / seconds));
  const to = Math.max(from, Math.min(1, end / seconds));
  return (
    <>
      <div aria-hidden="true" className="relative mt-2 flex h-12 items-center gap-0.5 px-0.5">
        {peaks.map((p, i) => {
          const inside = i / peaks.length >= from && i / peaks.length < to;
          return <i key={i} className={`flex-1 rounded-sm ${inside ? "bg-primary" : "bg-input opacity-55"}`} style={{ height: `${Math.round(p * 100)}%` }} />;
        })}
        <span className="absolute -bottom-1 -top-1 rounded-lg border-2 border-primary" style={{ left: `${from * 100}%`, width: `${(to - from) * 100}%` }} />
      </div>
      <div className="mt-1 flex justify-between font-sans text-[0.8125rem] tabular-nums text-muted-foreground">
        <span>0:00</span><span>{`${clock(start)} – ${clock(end)}`}</span><span>{clock(seconds)}</span>
      </div>
    </>
  );
}

/** ▶ With your choices: a test line made on the press, then played; made again when the choices change. */
function TryButton({ token, transcript, window, pollMs = 1000 }: { token: string; transcript: string; window: string | null; pollMs?: number }) {
  const api = useApi();
  const [made, setMade] = useState<string | null>(null);
  const [state, setState] = useState<"idle" | "making" | "failed">("idle");
  /** Why the line waits, in words (the studio is busy with a book), while it does. */
  const [wait, setWait] = useState<string | null>(null);
  const following = useRef<AbortController | null>(null);
  useEffect(() => () => following.current?.abort(), []);
  const asked = JSON.stringify([transcript, window]);
  useEffect(() => { following.current?.abort(); setMade(null); setState("idle"); }, [asked]);
  const id = `try-${token}-${made ?? ""}`;
  async function make() {
    setState("making");
    setWait(null);
    const ctl = new AbortController();
    following.current = ctl;
    try {
      // followed until it ends, as every clip is (review I4); leaving the page stops following it
      const line = await followClip(api.tryDraft(token, { transcript, window }), (cid) => api.tryState(token, cid), {
        pollMs, signal: ctl.signal, onWait: (l) => setWait(l.state === "waiting" && l.wait ? waitWords(l.wait) : null),
      });
      if (!line) return;
      setWait(null);
      if (line.state !== "done") throw new Error(line.error ?? "failed");
      setMade(line.clip_id);
      setState("idle");
      nowPlaying.play(`try-${token}-${line.clip_id}`); // asked for by the press that made it
    } catch {
      setState("failed");
    }
  }
  return (
    <>
      {made ? (
        <Sample id={id} src={api.tryAudio(token, made)} label={copy.check.withChoicesLabel} stopLabel={copy.check.stopLine} text={copy.check.withChoices} />
      ) : (
        <button type="button" aria-label={copy.check.withChoicesLabel} disabled={state === "making"} onClick={() => void make()}
          className="flex h-11 flex-none cursor-pointer items-center justify-center gap-1.5 rounded-full border border-border bg-card px-4 font-sans text-sm font-medium text-primary disabled:cursor-not-allowed disabled:opacity-(--disabled-opacity) sm:h-10">
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="currentColor"><path d="M8 5.5v13l11-6.5z" /></svg>
          {copy.check.withChoices}
        </button>
      )}
      {state === "making" ? <span role="status" className="order-last basis-full text-sm text-muted-foreground">{wait ?? copy.check.makingLine}</span> : null}
      {state === "failed" ? <span role="status" className="order-last basis-full text-sm text-muted-foreground">{copy.check.lineFailed}</span> : null}
    </>
  );
}

const small = (on: boolean) => (on ? button.primarySmall : button.secondarySmall);

/**
 * The check of a recording while a voice is made (wave 2, section 7.1-7.3): the file goes up as soon as it is chosen,
 * and the three lines fill in as each check ends. Every result is advice: the person's choices reach Add through
 * `onChoice`, and nothing here holds Add back.
 */
export function DraftCheck({ file, typed, lang, engine, script, onChoice, onRecordAgain, onUploadAnother, pollMs = 1500 }: {
  file: File;
  /** The words typed, or the script read. */
  typed: string;
  lang: string;
  engine: string;
  /** A recording made here, of the script. */
  script: boolean;
  onChoice: (choice: Choice | null) => void;
  onRecordAgain: () => void;
  onUploadAnother: () => void;
  pollMs?: number;
}) {
  const api = useApi();
  const [run, setRun] = useState(0);
  const [token, setToken] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [checkedWords, setCheckedWords] = useState(typed);
  const [check, setCheck] = useState<CheckState | null>(null);
  const [failed, setFailed] = useState(false);
  const [decisions, setDecisions] = useState<Record<number, Decision>>({});
  const [allHeard, setAllHeard] = useState(false);
  const [merged, setMerged] = useState<string | null>(null);
  const [part, setPart] = useState<string | null>(null);
  const over = useRef(false);

  useEffect(() => {
    let live = true;
    over.current = false;
    setToken(null); setCheck(null); setFailed(false); setDecisions({}); setAllHeard(false); setMerged(null); setPart(null);
    setCheckedWords(typed);
    const form = new FormData();
    form.append("file", file);
    form.append("transcript", typed);
    form.append("lang", lang);
    form.append("engine", engine);
    (async () => {
      try {
        const got = await api.checkDraft(form);
        if (!live) return;
        setToken(got.token);
        setSeconds(got.seconds);
        await look(got.token).catch(() => {}); // the first answer now, not at the next tick
      } catch {
        if (live) setFailed(true);
      }
    })();
    return () => { live = false; };
  }, [file, run]); // eslint-disable-line react-hooks/exhaustive-deps

  async function look(at: string) {
    if (over.current) return;
    try {
      const got = await api.draft(at);
      setCheck(got);
      if (got.state === "failed") { over.current = true; setFailed(true); }
      if (got.state === "done") over.current = true;
    } catch (e) {
      if (e instanceof ApiFailure && e.status === 404) over.current = true; // added, or gone
      throw e;
    }
  }

  usePoll(async () => { if (token) await look(token); }, pollMs);

  const report = check?.report ?? null;
  const diffs = report?.transcript.diffs ?? [];
  const mergeable = !!report?.transcript.mergeable && !script;
  const window = report?.proposals.find((p) => p.kind === "window" && p.state === "open") ?? null;
  const long = seconds > 30;

  // the chosen differences, as the server writes them into the typed words
  const chosen = mergeable ? Object.entries(decisions).filter(([, d]) => d === "heard").map(([i]) => Number(i)).sort((a, b) => a - b) : [];
  const chosenKey = JSON.stringify(chosen);
  useEffect(() => {
    if (!token || !report) return;
    if (allHeard && !report.transcript.mergeable) { setMerged(report.transcript.heard); return; }
    const use = allHeard ? diffs.map((_, i) => i) : chosen;
    if (use.length === 0) { setMerged(null); return; }
    let live = true;
    api.draftTranscript(token, use).then((r) => { if (live) setMerged(r.transcript); }, () => { if (live) setMerged(null); });
    return () => { live = false; };
  }, [token, chosenKey, allHeard, report?.stamp]); // eslint-disable-line react-hooks/exhaustive-deps

  const windowId = part === "first" || part === null ? part : window?.id === part ? part : null;
  useEffect(() => {    onChoice(token && !failed ? { token, window: windowId, transcript: windowId && windowId !== "first" ? null : merged, dropTyped: long || (!!windowId && windowId !== "first") } : null);
  }, [token, failed, windowId, merged, long]); // eslint-disable-line react-hooks/exhaustive-deps

  if (failed) {
    return (
      <div className="mt-4 rounded-xl border border-border p-3.5">
        <p role="alert" className="m-0 text-sm text-destructive">{copy.check.couldntRun}</p>
        <button type="button" className={`${button.secondarySmall} mt-3`} onClick={() => setRun((n) => n + 1)}>{copy.check.checkAgain}</button>
      </div>
    );
  }

  const decide = (i: number, d: Decision) => setDecisions((all) => ({ ...all, [i]: d }));
  const changed = !script && typed.trim() !== checkedWords.trim() && !long;
  const again = <button type="button" className={`${button.secondarySmall} mt-2`} onClick={() => setRun((n) => n + 1)}>{copy.check.checkAgain}</button>;

  function wordsRow() {
    if (!report) return <LightRow shape="busy" title={copy.check.words} word={copy.check.listening} />;
    const t = report.transcript;
    if (t.light === "unknown" && !t.heard) return <LightRow shape="maybe" title={copy.check.words} word={copy.check.notChecked}><p className={muted}>{copy.check.noListen}</p></LightRow>;
    if (t.light === "unknown") {
      return (
        <LightRow shape="maybe" title={copy.check.words} word={copy.check.fromRecording}>
          <p className={muted}>{copy.check.heardWords(t.heard)}</p>
          {changed ? <><p className={muted}>{copy.check.changedWords}</p>{again}</> : null}
        </LightRow>
      );
    }
    if (t.light === "green" || diffs.length === 0) {
      return (
        <LightRow shape="ok" title={copy.check.words} word={copy.check.checked}>
          <p className={muted}>{script ? copy.check.wordsScript : copy.check.wordsTyped}</p>
          {changed ? <><p className={muted}>{copy.check.changedWords}</p>{again}</> : null}
        </LightRow>
      );
    }
    return (
      <LightRow shape={shapeOf(t.light)} title={copy.check.words} word={copy.check.toLookAt(diffs.length)}>
        <p className={muted}>{script ? copy.check.differScript(diffs.length) : copy.check.differ(diffs.length)}</p>
        {changed ? <><p className={muted}>{copy.check.changedWords}</p>{again}</> : null}
        <ul className="m-0 mt-2 grid list-none gap-1.5 p-0">
          {diffs.map((d, i) => (
            <li key={i} className="rounded-lg bg-muted px-2.5 py-2 text-sm">
              {script ? <p className="m-0">{copy.check.saidWhere(d.heard, d.typed)}</p> : (
                <p className="m-0">
                  {d.typed ? <del className="text-muted-foreground">{d.typed}</del> : null}{d.typed && d.heard ? " " : null}
                  {d.heard ? <ins className="rounded bg-accent-soft px-1 font-semibold no-underline">{d.heard}</ins> : null}
                </p>
              )}
              {!script && !d.typed ? <p className={muted}>{copy.check.extra}</p> : null}
              {!script && !d.heard ? <p className={muted}>{copy.check.missing}</p> : null}
              {mergeable ? (
                <div className="mt-1.5 flex flex-wrap gap-2">
                  <button type="button" aria-pressed={decisions[i] === "heard"} className={small(decisions[i] === "heard")} onClick={() => decide(i, "heard")}>
                    {!d.typed ? copy.check.add(d.heard) : !d.heard ? copy.check.takeOut(d.typed) : copy.check.use(d.heard)}
                  </button>
                  <button type="button" aria-pressed={decisions[i] === "typed"} className={decisions[i] === "typed" ? button.primarySmall : button.quiet} onClick={() => decide(i, "typed")}>
                    {!d.typed ? copy.check.leaveOut : copy.check.keep(d.typed)}
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
        {mergeable ? null : (
          <button type="button" aria-pressed={allHeard} className={`${small(allHeard)} mt-2`} onClick={() => setAllHeard((on) => !on)}>{copy.check.useHeard}</button>
        )}
      </LightRow>
    );
  }

  const fixes = (
    <div className="mt-2 flex flex-wrap gap-2">
      <button type="button" className={button.secondarySmall} onClick={onRecordAgain}>{copy.check.recordAgain}</button>
      <button type="button" className={button.quiet} onClick={onUploadAnother}>{copy.check.uploadAnother}</button>
    </div>
  );
  const better = (p: Proposal | null) => {
    const rank = { green: 0, amber: 1, red: 2, unknown: 3 } as Record<string, number>;
    return !!p?.likeness?.light && !!report && rank[p.likeness.light]! < rank[report.likeness.light]!;
  };
  const choices = merged !== null || (windowId !== null && windowId !== "first");
  return (
    <div className="mt-4">
      <Lights>
        {wordsRow()}
        {report ? <SoundRow report={report} fixes={fixes} /> : <LightRow shape="busy" title={copy.check.sound} word={copy.check.measuring} />}
        <LikenessRow report={report} progress={check?.progress ?? null} partBetter={better(window)} />
      </Lights>
      {window && token && window.start !== null && window.end !== null ? (
        <section className="mt-4">
          <h4 className="m-0 font-sans text-sm font-semibold">{copy.check.clearest}</h4>
          <p className={muted}>{copy.check.fileIs(Math.round(seconds))}</p>
          <Wave file={file} seconds={seconds} start={window.start} end={window.end} />
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
            <Sample id={`part-${token}`} src={api.draftAudio(token, audioName(window.clip))} label={copy.check.hearPartLabel} stopLabel={copy.check.stopPart} text={copy.check.hearPart} />
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" aria-pressed={windowId === window.id} className={small(windowId === window.id)} onClick={() => setPart(window.id)}>{copy.check.usePart}</button>
            {seconds > 16 ? (
              <button type="button" aria-pressed={windowId === "first"} className={windowId === "first" ? button.primarySmall : button.quiet} onClick={() => setPart("first")}>{copy.check.useFirst}</button>
            ) : null}
          </div>
        </section>
      ) : null}
      {choices && token && report?.renders.includes("now-0.flac") ? (
        <section className="mt-4">
          <h4 className="m-0 font-sans text-sm font-semibold">{copy.check.difference}</h4>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
            <TryButton token={token} transcript={(windowId && windowId !== "first" ? window?.transcript : merged) ?? typed} window={windowId} />
            <Sample id={`was-${token}`} src={api.draftAudio(token, "now-0")} label={copy.check.asWasLabel} stopLabel={copy.check.stopLine} text={copy.check.asWas} />
          </div>
        </section>
      ) : null}
    </div>
  );
}
