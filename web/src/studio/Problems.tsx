import type { Problem } from "../api/types";
import { copy } from "../copy";
import { CLASSIC } from "../routes";

/** The fix actions the server names (src/folivox/ui/preflight.py); any other is shown as a plain note. */
export type Fix = keyof typeof copy.make.fixes;

export function isFix(code: string): code is Fix {
  return Object.hasOwn(copy.make.fixes, code);
}

interface Props {
  problems: Problem[];
  /** Whether this page can carry out the fix here; one it can't leaves the problem as a plain note. */
  can: (fix: Fix) => boolean;
  onFix: (fix: Fix) => void;
}

/** Every problem the check found, blocking ones first, each with its fix as a button where the page has one. */
export function Problems({ problems, can, onFix }: Props) {
  if (problems.length === 0) return null;
  const ordered = [...problems.filter((p) => p.blocking), ...problems.filter((p) => !p.blocking)];
  return (
    <ul className="problems" aria-label={copy.make.problems} aria-live="polite">
      {ordered.map((p) => {
        const fix = p.fix !== null && isFix(p.fix) && can(p.fix) ? p.fix : null;
        return (
          <li key={`${p.code}:${p.message}`} data-blocking={p.blocking ? "" : undefined}>
            {p.blocking ? null : <strong>{copy.make.note} </strong>}
            <span>{p.message}</span>{" "}
            {fix === "open_classic_keys" || fix === "open_classic" ? (
              <a href={CLASSIC}>{copy.make.fixes[fix]}</a>
            ) : fix ? (
              <button type="button" onClick={() => onFix(fix)}>{copy.make.fixes[fix]}</button>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
