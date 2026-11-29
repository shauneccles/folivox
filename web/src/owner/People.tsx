import { useCallback, useEffect, useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { useApi } from "../api/client";
import type { Person, Template } from "../api/types";
import { copy } from "../copy";
import { useMe } from "../shell/useMe";
import { Invite, LinkShown, failure } from "./Invite";
import { PersonEditor } from "./PersonEditor";

/** How long "Removed <name>." stays, unless the next action clears it first. */
export const REMOVED_MS = 5000;

const yesNo = (on: boolean) => (on ? copy.people.yes : copy.people.no);

const settingsOf = (p: Template): Template => ({
  engines: p.engines, default_engine: p.default_engine, default_voice: p.default_voice, may_design: p.may_design,
  allowance_usd: p.allowance_usd, allowance_period: p.allowance_period, deliver_abs: p.deliver_abs,
});

export function People() {
  const api = useApi();
  const { me } = useMe();
  const [people, setPeople] = useState<Person[] | null>(null);
  const [template, setTemplate] = useState<Template | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Person | null>(null);
  const [removing, setRemoving] = useState<Person | null>(null);
  const [revoking, setRevoking] = useState(false);
  /** Who was just removed, said once after. */
  const [removedName, setRemovedName] = useState<string | null>(null);
  /** A link the server has just sent; held only while its dialog is open. */
  const [link, setLink] = useState<{ name: string; link: string } | null>(null);

  useEffect(() => {
    if (removedName === null) return;
    const timer = setTimeout(() => setRemovedName(null), REMOVED_MS);
    return () => clearTimeout(timer);
  }, [removedName]);
  /** The owner's next action: the last one's "Removed" line goes. */
  const acting = () => setRemovedName(null);

  const load = useCallback(async () => {
    try {
      setPeople((await api.people()).filter((p) => !p.revoked));
    } catch {
      setError(copy.somethingWentWrong);
    }
  }, [api]);

  useEffect(() => {
    void load();
    api.template().then(setTemplate, () => setError(copy.somethingWentWrong));
  }, [api, load]);

  /** Bumped by each request and each close, so only the latest link is shown and none after its dialog closed. */
  const linkRequest = useRef(0);
  async function relink(p: Person) {
    setError(null);
    acting();
    const mine = ++linkRequest.current;
    try {
      const made = await api.relink(p.id);
      if (linkRequest.current === mine) setLink({ name: p.name, link: made.link });
    } catch (e) {
      if (linkRequest.current === mine) setError(failure(e));
    }
  }

  async function revoke(p: Person) {
    setError(null);
    setRemovedName(null);
    setRevoking(true);
    try {
      await api.revoke(p.id);
      setRemoving(null);
      setRemovedName(p.name);
      await load();
    } catch (e) {
      setRemoving(null);
      setError(failure(e));
    } finally {
      setRevoking(false);
    }
  }

  const engines = me?.engines ?? [];
  const labelOf = (name: string) => engines.find((e) => e.name === name)?.label ?? name;
  /** "All readers" for someone who has every reader the studio has, else their readers' names. */
  const readersOf = (p: Person) =>
    engines.length > 0 && engines.every((e) => p.engines.includes(e.name)) ? copy.people.allReaders : p.engines.map(labelOf).join(", ");

  return (
    <>
      <h1>{copy.menu.people}</h1>
      {error ? <p role="alert">{error}</p> : null}
      {removedName ? <p role="status">{copy.people.removed(removedName)}</p> : null}
      <Invite onInvited={() => { acting(); void load(); }} />
      {people === null ? (
        <p>{copy.loading}</p>
      ) : people.length === 0 ? (
        <p>{copy.people.empty}</p>
      ) : (
        <div className="table-scroll people" role="region" aria-label={copy.people.list} tabIndex={0}>
          <p id="new-link-note" className="sr-only">{copy.people.newLinkNote}</p>
          <table>
            <thead>
              <tr>
                <th scope="col">{copy.people.name}</th>
                <th scope="col">{copy.people.readers}</th>
                <th scope="col">{copy.people.canDescribe}</th>
                <th scope="col">{copy.people.allowance}</th>
                <th scope="col">{copy.people.deliver}</th>
                <th scope="col">{copy.people.actions}</th>
              </tr>
            </thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.id}>
                  <th scope="row">{p.name}{p.role === "owner" ? ` (${copy.people.owner})` : ""}</th>
                  <td data-label={copy.people.readers}>{readersOf(p)}</td>
                  <td data-label={copy.people.canDescribe}>{yesNo(p.may_design)}</td>
                  <td data-label={copy.people.allowance}>{p.role === "owner" ? copy.people.noLimit : copy.people.allowanceLine(p.allowance_usd, p.allowance_period, p.spent)}</td>
                  <td data-label={copy.people.deliver}>{yesNo(p.deliver_abs)}</td>
                  <td data-label={copy.people.actions}>
                    {p.role === "owner" ? null : (
                      <>
                        <button type="button" aria-label={copy.people.editFor(p.name)} onClick={() => { acting(); setEditing(p); }}>{copy.people.edit}</button>
                        <button type="button" aria-label={copy.people.newLinkFor(p.name)} aria-describedby="new-link-note" title={copy.people.newLinkNote} onClick={() => void relink(p)}>{copy.people.newLink}</button>
                        <button type="button" aria-label={copy.people.removeFor(p.name)} onClick={() => { acting(); setRemoving(p); }}>{copy.people.remove}</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <section aria-labelledby="template-heading">
        <h2 id="template-heading">{copy.people.templateHeading}</h2>
        <p>{copy.people.templateNote}</p>
        {template ? (
          <PersonEditor engines={engines} personId={null} value={template} onSave={async (s) => { setTemplate(await api.putTemplate(s)); }} />
        ) : null}
      </section>

      <Dialog open={editing !== null} onOpenChange={(open) => { if (!open) setEditing(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{editing ? copy.people.editHeading(editing.name) : ""}</DialogTitle>
          {editing ? (
            <PersonEditor
              key={editing.id}
              engines={engines}
              personId={editing.id}
              value={settingsOf(editing)}
              onSave={async (s) => {
                await api.updatePerson(editing.id, s);
                setEditing(null);
                await load();
              }}
            />
          ) : null}
          <DialogClose>{copy.people.cancel}</DialogClose>
        </DialogContent>
      </Dialog>

      <Dialog open={removing !== null} onOpenChange={(open) => { if (!open) setRemoving(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{copy.people.removeHeading}</DialogTitle>
          <p>{removing ? copy.people.removeSure(removing.name) : ""}</p>
          <button type="button" disabled={revoking} onClick={() => removing && void revoke(removing)}>
            {removing ? copy.people.removeConfirm(removing.name) : ""}
          </button>
          <DialogClose>{copy.people.cancel}</DialogClose>
        </DialogContent>
      </Dialog>

      <Dialog open={link !== null} onOpenChange={(open) => { if (!open) { linkRequest.current += 1; setLink(null); } }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{link ? copy.people.linkHeading(link.name) : ""}</DialogTitle>
          {link ? <LinkShown link={link.link} /> : null}
          <DialogClose>{copy.people.done}</DialogClose>
        </DialogContent>
      </Dialog>
    </>
  );
}
