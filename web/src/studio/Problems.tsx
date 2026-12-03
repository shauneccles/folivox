import { useId } from "react";
import type { Problem } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { CLASSIC } from "../routes";
import { languageName } from "./VoiceList";

/** The fix actions the server names (src/folivox/ui/preflight.py); any other is shown as a plain note. */
export type Fix = keyof typeof copy.make.fixes;

export function isFix(code: string): code is Fix {
  return Object.hasOwn(copy.make.fixes, code);
}

interface Props {
  problems: Problem[];
  /** Whether this page can carry out the fix here; one it can't leaves the problem as a plain note. */
  can: (fix: Fix) => boolean;
  /** `problem`: the line whose fix was pressed (set_language carries its language). */
  onFix: (fix: Fix, problem: Problem) => void;
  /** A guest's fix for the reader says what their reader line says: Try another reader (review M11). */
  guest?: boolean;
}

/** Every problem the check found, blocking ones first, each with its fix as a button where the page has one. */
export function Problems({ problems, can, onFix, guest = false }: Props) {
  const heading = useId();
  if (problems.length === 0) return null;
  const ordered = [...problems.filter((p) => p.blocking), ...problems.filter((p) => !p.blocking)];
  return (
    <>
      <p id={heading} className="mt-3.5 mb-0 text-small font-semibold tracking-wide">{copy.make.problems}</p>
      <ul aria-labelledby={heading} aria-live="polite" className="m-0 mt-2 grid list-none gap-2 p-0">
        {ordered.map((p) => {
          const fix = p.fix !== null && isFix(p.fix) && can(p.fix) ? p.fix : null;
          return (
            <li key={`${p.code}:${p.message}`} data-blocking={p.blocking ? "" : undefined}
              className={`flex items-start gap-2.5 rounded-lg border-l-[3px] p-3 ${p.blocking ? "border-destructive bg-destructive-soft" : "border-input bg-muted"}`}>
              <Icon blocking={p.blocking} />
              <div className="min-w-0 flex-1">
                <p className="m-0">
                  {p.blocking ? null : <strong>{copy.make.note} </strong>}
                  <span>{p.message}</span>
                </p>
                {fix === "open_classic_keys" || fix === "open_classic" ? (
                  <a href={CLASSIC} className={`${p.blocking ? button.destructive : button.secondarySmall} mt-2 no-underline`}>{copy.make.fixes[fix]}</a>
                ) : fix ? (
                  <button type="button" onClick={() => onFix(fix, p)} className={`${p.blocking ? button.destructive : button.secondarySmall} mt-2`}>{label(fix, p, guest)}</button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** A fix's button: Use German names the language; a guest's reader fix says what their reader line says. */
function label(fix: Fix, p: Problem, guest: boolean): string {
  if (fix === "set_language" && p.lang) return copy.make.useLanguage(languageName(p.lang));
  return guest && fix === "pick_engine" ? copy.readers.tryAnother : copy.make.fixes[fix];
}

function Icon({ blocking }: { blocking: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"
      className={`mt-0.5 size-[18px] flex-none ${blocking ? "text-destructive" : "text-muted-foreground"}`}>
      <circle cx="12" cy="12" r="9" />
      <path d={blocking ? "M12 7.5v5M12 16h.01" : "M12 11v5M12 8h.01"} />
    </svg>
  );
}
