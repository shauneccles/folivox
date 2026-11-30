import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { copy } from "../copy";

const CAUSES: [RegExp, string][] = [
  [/native (runtime|engine).*not installed/i, copy.failure.nativeMissing],
  [/out of memory|OutOfMemoryError/i, copy.failure.outOfMemory],
  // a status only after HTTP, status or code: "line 401" or "403 chunks" is no key trouble
  [/api key|\b(?:HTTP(?:\/[\d.]+)?|status(?: code)?|code)[\s:=]*40[13]\b|unauthori[sz]ed|forbidden/i, copy.failure.noKey],
  [/rate limit|quota|credits|\b429\b|too many requests/i, copy.failure.busy],
];

/** The causes a guest may be told in plain words: not the owner's, which name the graphics card, keys and the classic studio. */
const GUEST_CAUSES: [RegExp, string][] = [
  [/out of memory|OutOfMemoryError/i, copy.failure.guestOom],
];

/** A failure's raw text in words for a person: the first known cause it names, else a general line. */
export function plainFailure(raw: string): string {
  return CAUSES.find(([pattern]) => pattern.test(raw))?.[1] ?? copy.failure.unknown;
}

/** Why a job failed. The owner reads the plain words, with the raw text under Details; a guest reads a plain known
 *  cause, else the server's words as they are, which it already made plain; never the raw text or Details. Only the pill of a failed row is red. */
export function Failure({ raw, owner }: { raw: string | null; owner: boolean }) {
  return (
    <div className="flex items-start gap-2.5">
      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"
        className="mt-0.5 size-[18px] flex-none text-muted-foreground">
        <circle cx="12" cy="12" r="9" /><path d="M12 7.5v5M12 16h.01" />
      </svg>
      <div className="min-w-0 flex-1 text-foreground">
        {owner ? (
          <>
            <p className="m-0">{plainFailure(raw ?? "")}</p>
            {raw ? (
              <Collapsible>
                <CollapsibleTrigger className="flex min-h-9 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">
                  {copy.failure.details}
                </CollapsibleTrigger>
                <CollapsiblePanel>
                  <p className="m-0 break-words font-mono text-[0.8125rem]">{raw}</p>
                </CollapsiblePanel>
              </Collapsible>
            ) : null}
          </>
        ) : (
          <p className="m-0">{GUEST_CAUSES.find(([pattern]) => pattern.test(raw ?? ""))?.[1] ?? raw ?? copy.somethingWentWrong}</p>
        )}
      </div>
    </div>
  );
}
