import { useEffect, useState } from "react";
import { Dialog, DialogBackdrop, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { ApiFailure, useApi } from "../api/client";
import type { Terms } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { LicenceText } from "./LicenceText";

interface Props {
  /** The licence to accept (a reader's `terms.id`). */
  licenceId: string;
  /** The reader's name, as the heading says it. */
  reader: string;
  /** The line the licence asks to show ("Built with Fish Audio"). */
  attribution: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The guest accepted: the check runs again. */
  onAccepted: () => void;
}

/**
 * A reader's licence, read and accepted once before a guest's first book with it (owner decision 2026-12-02): the
 * owner's notice, the short version, then the full text the studio serves (with its attribution notice), and I accept.
 * What is accepted is the text shown: the server records its hash and asks again when the licence changes.
 */
export function TermsSheet({ licenceId, reader, attribution, open, onOpenChange, onAccepted }: Props) {
  const api = useApi();
  const [terms, setTerms] = useState<Terms | null>(null);
  /** Why the text couldn't be shown (the server's words when it said), else null. */
  const [failed, setFailed] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let live = true;
    setFailed(null);
    setError(null);
    api.terms(licenceId).then(
      (t) => { if (live) setTerms(t); },
      (e: unknown) => { if (live) setFailed(e instanceof ApiFailure && e.said ? e.message : copy.terms.failed); },
    );
    return () => { live = false; };
  }, [api, licenceId, open, reload]);

  async function accept() {
    if (!terms) return;
    setBusy(true);
    setError(null);
    try {
      await api.acceptTerms(terms.id, terms.sha256);
      onAccepted();
    } catch (e) {
      setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
      if (e instanceof ApiFailure && e.status === 409) setReload((n) => n + 1); // a newer text: shown again
    } finally {
      setBusy(false);
    }
  }

  const points = copy.terms.points[licenceId] ?? [];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogBackdrop />
      <DialogContent className="sm:max-w-[560px] max-sm:overflow-y-auto">
        <div aria-hidden="true" className="mx-auto -mt-3 mb-3 h-1 w-10 rounded-full bg-border sm:hidden" />
        <DialogTitle>{copy.terms.heading(reader)}</DialogTitle>
        <p className="m-0 mt-1 text-sm text-muted-foreground">{copy.terms.intro(reader)}</p>
        <div className="mt-3 rounded-lg border-l-[3px] border-input bg-muted p-3">
          <p className="m-0 font-medium">{copy.voice.personalUse(licenceId)}</p>
          <p className="m-0 mt-1">{copy.terms.check}</p>
        </div>
        <ul className="mb-0 mt-3 grid list-disc gap-1.5 pl-5">
          {points.map((p) => <li key={p}>{p}</li>)}
        </ul>
        {failed ? (
          <div className="mt-3 grid gap-2">
            <p className="m-0 text-sm text-destructive">{failed}</p>
            <button type="button" className={`${button.secondarySmall} w-fit`} onClick={() => setReload((n) => n + 1)}>{copy.terms.tryAgain}</button>
          </div>
        ) : terms === null ? (
          <p role="status" className="mb-0 mt-3 text-sm text-muted-foreground">{copy.terms.loading}</p>
        ) : (
          <details className="mt-3">
            <summary className="cursor-pointer font-medium">{copy.terms.full}</summary>
            <div role="region" aria-label={terms.name} tabIndex={0}
              className="mt-2 max-h-72 overflow-y-auto break-words rounded-lg border border-border p-3 text-sm">
              {terms.notice ? <p className="m-0 mb-3 italic">{terms.notice}</p> : null}
              <LicenceText text={terms.text} />
            </div>
          </details>
        )}
        {terms?.accepted && terms.accepted_at ? (
          <p className="mb-0 mt-3 text-sm text-muted-foreground">{copy.terms.accepted(terms.accepted_at.slice(0, 10))}</p>
        ) : null}
        {attribution ? <p className="mb-0 mt-3 text-sm text-muted-foreground">{attribution}</p> : null}
        {error ? <p role="alert" className="mb-0 mt-3 text-destructive">{error}</p> : null}
        <div className="mt-4 flex flex-wrap gap-2.5">
          <button type="button" className={`${button.primary} flex-1 basis-40`} disabled={terms === null || busy} onClick={() => void accept()}>
            {copy.terms.accept}
          </button>
          <button type="button" className={`${button.secondary} flex-1 basis-40`} onClick={() => onOpenChange(false)}>{copy.terms.notNow}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
