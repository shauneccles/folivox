import { useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { ApiFailure, useApi } from "../api/client";
import { copy } from "../copy";

export const failure = (e: unknown) => (e instanceof ApiFailure ? e.message : copy.somethingWentWrong);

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

  async function create() {
    setError(null);
    try {
      const made = await api.invite(name.trim());
      setLink(made.link);
      onInvited();
    } catch (e) {
      setError(failure(e));
    }
  }

  return (
    <Dialog onOpenChange={() => { setName(""); setLink(null); setError(null); }}>
      <DialogTrigger>{copy.people.invite}</DialogTrigger>
      <DialogBackdrop />
      <DialogContent>
        <DialogTitle>{copy.people.inviteHeading}</DialogTitle>
        {link === null ? (
          <>
            <Field>
              <FieldLabel>{copy.people.inviteName}</FieldLabel>
              <Input value={name} onChange={(e) => setName(e.currentTarget.value)} />
            </Field>
            {error ? <p role="alert">{error}</p> : null}
            <button type="button" disabled={!name.trim()} onClick={create}>{copy.people.inviteCreate}</button>
          </>
        ) : (
          <LinkShown link={link} />
        )}
        <DialogClose>{link === null ? copy.people.cancel : copy.people.done}</DialogClose>
      </DialogContent>
    </Dialog>
  );
}
