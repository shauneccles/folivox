import { useState } from "react";
import { ApiFailure, useApi } from "../api/client";
import type { Audit, AuditRow, Light } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { Avatar, PILL } from "../shell/status";
import { useMe } from "../shell/useMe";
import { usePoll } from "../shell/usePoll";
import { StatusIcon, shapeOf } from "../studio/ClipCheck";

type Standing = keyof typeof copy.check.pills;

function standing(row: AuditRow): Standing {
  if (row.state === "waiting" || row.state === "running") return "checking";
  if (row.state === "failed") return "failed";
  if (row.remaking > 0) return "remaking";
  if (row.open > 0) return "waiting";
  if (row.lights === null) return "none";
  return "good";
}

function line(row: AuditRow, s: Standing): string {
  switch (s) {
    case "checking": return copy.check.checking;
    case "failed": return copy.check.failed;
    case "remaking": return copy.check.remaking(row.remaking, row.position);
    case "waiting": return copy.check.waitingFor(row.person.name);
    case "none": return copy.check.notYet;
    default: return copy.check.nothing;
  }
}

/**
 * The owner's Voice check page (wave 2, section 7.6): every recorded voice's three results as icon and word, and where
 * it stands. There is nothing to approve here: proposals and re-making books are each person's own decisions (Q8).
 */
export function VoiceCheck({ pollMs = 3000 }: { pollMs?: number }) {
  const api = useApi();
  const { me } = useMe();
  const [audit, setAudit] = useState<Audit | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  usePoll(async () => { setAudit(await api.audit()); }, pollMs);

  async function all() {
    setError(null);
    try {
      const got = await api.startAudit(true);
      setSaid(copy.check.queuedAudit(got.queued));
      setAudit(await api.audit());
    } catch (e) {
      setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    }
  }

  const results = (lights: Record<string, Light> | null) => (
    <div className="grid gap-0.5">
      {(["transcript", "sound", "likeness"] as const).map((k) => (
        <span key={k} className="flex items-center gap-1 whitespace-nowrap text-[0.8125rem]">
          <StatusIcon shape={lights ? shapeOf(lights[k] ?? "unknown") : "maybe"} className="size-4" />
          {k === "transcript" ? copy.check.words : k === "sound" ? copy.check.sound : copy.check.likenessThem}
        </span>
      ))}
    </div>
  );

  return (
    <div className="mx-auto max-w-[1040px] px-4 pb-10">
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <h1 className="m-0 grow font-serif text-3xl font-medium">{copy.check.page}</h1>
        <button type="button" className={button.secondarySmall} onClick={() => void all()}>{copy.check.checkAll}</button>
      </div>
      {audit ? (
        <p className="m-0 text-sm text-muted-foreground">
          {audit.checked_at ? copy.check.lastChecked(copy.check.when(audit.checked_at)) : copy.check.neverChecked}
        </p>
      ) : null}
      <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.check.pageWhy}</p>
      {said ? <p role="status" className="m-0 mt-2 text-sm">{said}</p> : null}
      {error ? <p role="alert" className="m-0 mt-2 text-sm text-destructive">{error}</p> : null}
      {audit === null ? <p>{copy.loading}</p> : audit.voices.length === 0 ? <p>{copy.check.noVoices}</p> : (
        <table role="table" aria-label={copy.check.voicesChecked} className="mt-4 block w-full">
          <tbody role="rowgroup" className="grid gap-3">
            {audit.voices.map((row) => {
              const s = standing(row);
              const who = row.person.id === me?.id ? copy.check.you : row.person.name;
              return (
                <tr role="row" key={row.id} className="grid items-center gap-x-4 gap-y-2 rounded-xl border border-border bg-card p-3 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
                  <td role="cell" className="flex min-w-0 items-center gap-3">
                    <Avatar name={row.person.name} />
                    <div className="min-w-0">
                      <b>{who}</b> · {row.name}
                      <br /><span className="text-[0.8125rem] text-muted-foreground">{line(row, s)}</span>
                    </div>
                  </td>
                  <td role="cell">{results(row.lights as Record<string, Light> | null)}</td>
                  <td role="cell">
                    <span className={`${PILL} ${s === "failed" ? "bg-destructive-soft text-destructive" : s === "none" ? "bg-muted text-muted-foreground" : "bg-accent-soft text-primary"}`}>{copy.check.pills[s]}</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
