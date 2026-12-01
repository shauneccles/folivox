import { useEffect, useState } from "react";
import { Dialog, DialogBackdrop, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { ApiFailure, useApi } from "../api/client";
import type { CheckReport, Light, Proposal, Rerender, Voice } from "../api/types";
import { copy } from "../copy";
import { Tick } from "../Tick";
import { button } from "../shell/buttons";
import { useMe } from "../shell/useMe";
import { audioName, clock, worstMeasure } from "./ClipCheck";
import { Sample } from "./VoiceList";

const EAR = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="mt-0.5 size-5 flex-none text-primary" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
    <path d="M4 15v-3a8 8 0 0 1 16 0v3" /><rect x="3" y="14" width="4.5" height="6.5" rx="1.5" /><rect x="16.5" y="14" width="4.5" height="6.5" rx="1.5" />
  </svg>
);

const failure = (e: unknown) => (e instanceof ApiFailure ? e.message : copy.somethingWentWrong);

/** What the studio found, in the note's words. */
function found(report: CheckReport): string[] {
  const open = report.proposals.filter((p) => p.state === "open");
  const out: string[] = [];
  if (open.some((p) => p.kind === "window")) out.push(copy.check.foundPart);
  if (open.some((p) => p.kind === "transcript")) out.push(report.transcript.diffs.length === 1 ? copy.check.foundWord : copy.check.foundWords);
  return out;
}

/**
 * The listen note under Your voices while one of the person's voices has a proposal waiting (wave 2, section 7.4):
 * one control, Look at it, which opens the proposal's sheet. Whatever is decided there, `onChanged` runs as the
 * sheet closes, so the voice list is read again.
 */
export function ProposalNote({ voices, onChanged }: { voices: Voice[]; onChanged: () => void }) {
  const api = useApi();
  const waiting = voices.find((v) => v.mine && (v.check?.open ?? 0) > 0) ?? null;
  const [report, setReport] = useState<CheckReport | null>(null);
  const [sheet, setSheet] = useState<{ voice: Voice; report: CheckReport | null } | null>(null);

  useEffect(() => {
    setReport(null);
    if (!waiting) return;
    let live = true;
    api.voiceCheck(waiting.id).then((c) => { if (live) setReport(c.report); }, () => {});
    return () => { live = false; };
  }, [api, waiting?.id, waiting?.check?.open]); // eslint-disable-line react-hooks/exhaustive-deps

  const what = report ? found(report) : [];
  return (
    <>
      {waiting ? (
        <div role="note" className="mt-3 flex items-start gap-2.5 rounded-xl bg-accent-soft px-3 py-2.5 text-sm">
          {EAR}
          <div className="min-w-0 grow">
            <p className="m-0">{what.length ? copy.check.note(waiting.name, what) : copy.check.noteShort(waiting.name)}</p>
            <button type="button" className={`${button.secondarySmall} mt-2`} onClick={() => setSheet({ voice: waiting, report })}>{copy.check.lookAt}</button>
          </div>
        </div>
      ) : null}
      <ProposalSheet open={sheet !== null} voice={sheet?.voice ?? null} report={sheet?.report ?? null}
        onClose={() => { setSheet(null); onChanged(); }} />
    </>
  );
}

const RANK: Record<Light, number> = { green: 0, amber: 1, red: 2, unknown: 3 };

/** Why the proposed part is better, in a few words: the measure that was worst in the clip and is better there. */
function why(report: CheckReport, p: Proposal): string | null {
  const m = worstMeasure(report.sound.lights);
  const theirs = p.sound?.lights?.[m ?? ""];
  if (m && theirs && RANK[theirs] < RANK[report.sound.lights[m] ?? "unknown"]) return copy.check.why[m] ?? null;
  return null;
}

function ProposalSheet({ open, voice, report: given, onClose }: {
  open: boolean; voice: Voice | null; report: CheckReport | null; onClose: () => void;
}) {
  const api = useApi();
  const [report, setReport] = useState<CheckReport | null>(given);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [offer, setOffer] = useState<Rerender | null>(null);

  useEffect(() => {
    setReport(given); setError(null); setOffer(null); setBusy(false);
    if (!open || !voice || given) return;
    let live = true;
    api.voiceCheck(voice.id).then((c) => { if (live) setReport(c.report); }, (e: unknown) => { if (live) setError(failure(e)); });
    return () => { live = false; };
  }, [open, voice?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const props = report?.proposals.filter((p) => p.state === "open") ?? [];
  const words = props.find((p) => p.kind === "transcript");
  const part = props.find((p) => p.kind === "window");
  const withChange = (part ?? words)?.render ?? null;

  async function decide(accept: boolean) {
    if (!voice) return;
    setError(null);
    setBusy(true);
    try {
      if (accept) setOffer((await api.acceptProposal(voice.id, "all")).rerender);
      else {
        await api.dismissProposal(voice.id, "all");
        onClose();
      }
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogBackdrop />
      <DialogContent>
        <DialogTitle>{voice ? copy.check.sheetTitle(voice.name) : ""}</DialogTitle>
        {offer === null ? (
          <>
            <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.check.nothingChanges}</p>
            <ul className="m-0 mt-4 grid list-none gap-1.5 p-0">
              {words && report ? (
                <li className="rounded-lg bg-muted px-2.5 py-2 text-sm">
                  {copy.check.yourWords}{" "}
                  {report.transcript.diffs.map((d, i) => (
                    <span key={i}>
                      {i > 0 ? ", " : null}
                      {d.typed ? <del className="text-muted-foreground">{d.typed}</del> : null}{d.typed && d.heard ? " " : null}
                      {d.heard ? <ins className="rounded bg-accent-soft px-1 font-semibold no-underline">{d.heard}</ins> : null}
                    </span>
                  ))}
                </li>
              ) : null}
              {part && report && part.start !== null && part.end !== null ? (
                <li className="rounded-lg bg-muted px-2.5 py-2 text-sm">
                  {copy.check.partInstead(clock(part.start), clock(part.end), Math.round(report.sound.seconds), why(report, part))}
                </li>
              ) : null}
            </ul>
            {voice && report ? (
              <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
                {report.renders.includes("now-0.flac") ? (
                  <Sample id={`now-${voice.id}`} src={api.checkAudio(voice.id, "now-0")} label={copy.check.asNowLabel} stopLabel={copy.check.stopLine} text={copy.check.asNow} />
                ) : null}
                {withChange ? (
                  <Sample id={`change-${voice.id}`} src={api.checkAudio(voice.id, audioName(withChange))} label={copy.check.withChangeLabel} stopLabel={copy.check.stopLine} text={copy.check.withChange} />
                ) : null}
              </div>
            ) : null}
            {error ? <p role="alert" className="m-0 mt-3 text-sm text-destructive">{error}</p> : null}
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" className={button.primarySmall} disabled={busy || !voice} onClick={() => void decide(true)}>{copy.check.useBetter}</button>
              <button type="button" className={button.quiet} disabled={busy || !voice} onClick={() => void decide(false)}>{copy.check.keepMine}</button>
            </div>
          </>
        ) : voice ? (
          <Remake voice={voice} offer={offer} onClose={onClose} />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

/**
 * Making the person's books again with the changed voice (wave 2, section 7.5, Q8): they decide alone, with the
 * estimated time on the graphics card; the jobs join the end of the queue. A paid reader asks for the price first.
 */
function Remake({ voice, offer, onClose }: { voice: Voice; offer: Rerender; onClose: () => void }) {
  const api = useApi();
  const { me } = useMe();
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [queued, setQueued] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const n = offer.books.length;
  if (n === 0) {
    return (
      <>
        <p role="status" className="m-0 mt-2 text-sm">{copy.check.nowBetter(voice.name)}</p>
        <button type="button" className={`${button.secondarySmall} mt-4`} onClick={onClose}>{copy.check.close}</button>
      </>
    );
  }
  const free = offer.usd === 0;
  const left = me?.allowance.left ?? null;

  async function make() {
    setError(null);
    setBusy(true);
    try {
      const got = await api.rerender(voice.id, offer.books.map((b) => b.book_id), !free);
      const first = got.problems && Object.values(got.problems)[0]?.[0];
      if (got.jobs.length === 0) {
        setError(first ? first.message : copy.somethingWentWrong);
        return;
      }
      const places = got.jobs.map((j) => j.position).filter((p): p is number => typeof p === "number");
      setQueued(copy.check.queued(got.jobs.length, places.length ? Math.min(...places) : offer.ahead + 1));
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }

  if (queued) {
    return (
      <>
        <p role="status" className="m-0 mt-2 text-sm">{queued}</p>
        <button type="button" className={`${button.secondarySmall} mt-4`} onClick={onClose}>{copy.check.close}</button>
      </>
    );
  }
  return (
    <>
      <p className="m-0 mt-2 text-sm font-semibold">{copy.check.remakeAsk(voice.name)}</p>
      <p className="m-0 mt-1 text-sm text-muted-foreground">
        {free ? copy.check.remakeFree(n, copy.check.time(offer.gpu_seconds))
          : offer.usd === null ? copy.check.remakeUnknown(n) : copy.check.remakePaid(n, offer.usd, left)}
      </p>
      {free ? null : (
        <div className="mt-3"><Tick checked={agreed} onChange={setAgreed} label={offer.usd === null ? copy.check.agreeUnknown : copy.check.agree(offer.usd)} /></div>
      )}
      {error ? <p role="alert" className="m-0 mt-3 text-sm text-destructive">{error}</p> : null}
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" className={button.primarySmall} disabled={busy || (!free && !agreed)} onClick={() => void make()}>{copy.check.makeAgain}</button>
        <button type="button" className={button.quiet} onClick={onClose}>{copy.check.notNow}</button>
      </div>
    </>
  );
}
