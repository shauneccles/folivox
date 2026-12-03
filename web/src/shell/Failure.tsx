import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import type { FailureCause } from "../api/types";
import { copy } from "../copy";

/** A failure's cause in words, the same for the guest and the owner (review I5): the server classifies it once
 *  (folivox.ui.plain.cause). An older server sends no cause: the general line. */
export function failureWords(cause: FailureCause | null | undefined): string {
  return copy.failure.causes[cause ?? "failed"] ?? copy.failure.causes.failed!;
}

/** Why a job failed, in the words of its cause. The owner also reads the raw text under Details; a guest never does.
 *  Only the pill of a failed row is red. */
export function Failure({ cause, raw, owner }: { cause: FailureCause | null | undefined; raw: string | null; owner: boolean }) {
  return (
    <div className="flex items-start gap-2.5">
      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"
        className="mt-0.5 size-[18px] flex-none text-muted-foreground">
        <circle cx="12" cy="12" r="9" /><path d="M12 7.5v5M12 16h.01" />
      </svg>
      <div className="min-w-0 flex-1 text-foreground">
        <p className="m-0">{failureWords(cause)}</p>
        {owner && raw ? (
          <Collapsible>
            <CollapsibleTrigger className="flex min-h-9 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">
              {copy.failure.details}
            </CollapsibleTrigger>
            <CollapsiblePanel>
              <p className="m-0 break-words font-mono text-sm">{raw}</p>
            </CollapsiblePanel>
          </Collapsible>
        ) : null}
      </div>
    </div>
  );
}
