import { useId, useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { ApiFailure, useApi } from "../api/client";
import { copy } from "../copy";
import { Needs } from "../Needs";

/** The server's refusal in the owner's words; a message that names a field is never shown as it is. */
export function failure(e: unknown): string {
  if (!(e instanceof ApiFailure)) return copy.somethingWentWrong;
  const m = e.message;
  if (m.startsWith("default_engine")) return copy.people.refuseEngine;
  if (m.startsWith("engines")) return copy.people.refuseEngines;
  if (m.startsWith("allowance_usd")) return copy.people.refuseAllowance;
  if (m.startsWith("allowance_period")) return copy.people.refusePeriod;
  if (/^[a-z]+(_[a-z]+)*( must|:)|^Can't change:/.test(m)) return copy.somethingWentWrong;
  return m;
}

/** A fresh sign-in link, shown the one time the server sends it; it is never kept past this component's life. */
export function LinkShown({ link }: { link: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <>
      <Field>
        <FieldLabel>{copy.people.link}</FieldLabel>
        <Input value={link} readOnly onFocus={(e) => e.currentTarget.select()} />
      </Field>
      {navigator.clipboard ? (
        <button
          type="button"
          onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true), () => setCopied(false))}
        >
          {copy.people.copy}
        </button>
      ) : null}
      {copied ? <span role="status">{copy.people.copied}</span> : null}
      <p>{copy.people.linkNote}</p>
    </>
  );
}

/** Asks for a name, makes the person, and shows their link once. */
export function Invite({ onInvited }: { onInvited: () => void }) {
  const api = useApi();
  const [name, setName] = useState("");
  const [link, setLink] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** Bumped each time the dialog opens or closes, so an answer that arrives after that is dropped. */
  const session = useRef(0);
  const needs = useId();

  async function create() {
    if (busy || !name.trim()) return;
    const mine = session.current;
    setError(null);
    setBusy(true);
    try {
      const made = await api.invite(name.trim());
      onInvited(); // the person exists whether or not the dialog is still open
      if (session.current === mine) setLink(made.link);
    } catch (e) {
      if (session.current === mine) setError(failure(e));
    } finally {
      if (session.current === mine) setBusy(false);
    }
  }

  return (
    <Dialog onOpenChange={() => { session.current += 1; setName(""); setLink(null); setError(null); setBusy(false); }}>
      <DialogTrigger>{copy.people.invite}</DialogTrigger>
      <DialogBackdrop />
      <DialogContent>
        <DialogTitle>{copy.people.inviteHeading}</DialogTitle>
        {link === null ? (
          <form onSubmit={(e) => { e.preventDefault(); void create(); }}>
            <Field>
              <FieldLabel>{copy.people.inviteName}</FieldLabel>
              <Input value={name} onChange={(e) => setName(e.currentTarget.value)} />
            </Field>
            {error ? <p role="alert">{error}</p> : null}
            <button type="submit" disabled={busy || !name.trim()} aria-describedby={name.trim() ? undefined : needs}>
              {copy.people.inviteCreate}
            </button>
            <Needs id={needs} text={name.trim() ? null : copy.needs([copy.people.needName])} />
          </form>
        ) : (
          <LinkShown link={link} />
        )}
        <DialogClose>{link === null ? copy.people.cancel : copy.people.done}</DialogClose>
      </DialogContent>
    </Dialog>
  );
}
