import type { ReactNode } from "react";
import type { CheckReport, CheckState, Light } from "../api/types";
import { copy } from "../copy";

// The light parts of a voice check (review, structure: out of ClipCheck), shown by the check while a voice is made,
// by a voice proposal and by the owner's Voice check page.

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

export const muted = "m-0 mt-0.5 text-sm text-muted-foreground";
const ORDER = ["clipped", "c50_db", "snr_db", "level_spread_db", "lead_s", "trail_s"];

/** The measure that sets the sound's light: the worst, in the order a listener notices them. */
export function worstMeasure(lights: Record<string, Light> | undefined): string | null {
  if (!lights) return null;
  return ORDER.find((m) => lights[m] === "red") ?? ORDER.find((m) => lights[m] === "amber") ?? null;
}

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

