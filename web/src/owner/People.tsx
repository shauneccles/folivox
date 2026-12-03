import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle } from "@ui-sdk/react/dialog";
import { useApi } from "../api/client";
import type { Person, Template } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { Avatar } from "../shell/status";
import { useMe } from "../shell/useMe";
import { Invite, LinkShown, failure } from "./Invite";
import { OwnVoices } from "./OwnVoices";
import { PersonEditor } from "./PersonEditor";
import { ReaderOrder } from "./ReaderOrder";

/** How long "Removed <name>." stays, unless the next action clears it first. */
export const REMOVED_MS = 5000;

const yesNo = (on: boolean) => (on ? copy.people.yes : copy.people.no);

const settingsOf = (p: Template): Template => ({
  engines: p.engines, default_engine: p.default_engine, default_voice: p.default_voice, may_design: p.may_design,
  allowance_usd: p.allowance_usd, allowance_period: p.allowance_period, deliver_abs: p.deliver_abs,
});

/** One value of a person's row, with its small column name above (the column header already names it for screen
 *  readers). With no label the line stays, empty, so the values line up. */
function Cell({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <td role="cell" className="flex min-w-0 flex-col text-sm">
      <span aria-hidden="true" className="min-h-4 text-small font-medium text-muted-foreground">{label}</span>
      {children}
    </td>
  );
}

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
  /** The person the last invite made, marked in the list until the next invite or until the page is left. */
  const [invitedId, setInvitedId] = useState<string | null>(null);

  useEffect(() => {
    if (removedName === null) return;
    const timer = setTimeout(() => setRemovedName(null), REMOVED_MS);
    return () => clearTimeout(timer);
  }, [removedName]);
  /** The owner's next action: the last one's "Removed" line goes. */
  const acting = () => setRemovedName(null);

  const load = useCallback(async () => {
    try {
      const live = (await api.people()).filter((p) => !p.revoked);
      setPeople(live.sort((a, b) => (a.role === "owner" ? 0 : 1) - (b.role === "owner" ? 0 : 1) || b.created - a.created));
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
    <div className="mx-auto max-w-[1040px] px-4 pb-10">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 font-serif text-3xl font-medium">{copy.people.heading(people?.length ?? null)}</h1>
        <Invite onInvited={(made) => { acting(); setInvitedId(made.id); void load(); }} />
      </div>
      {error ? <p role="alert" className="text-destructive">{error}</p> : null}
      {removedName ? <p role="status" className="text-muted-foreground">{copy.people.removed(removedName)}</p> : null}
      <OwnVoices />

      {people === null ? (
        <p>{copy.loading}</p>
      ) : people.length === 0 ? (
        <p>{copy.people.empty}</p>
      ) : (
        <div role="region" aria-label={copy.people.list} tabIndex={0} className="rounded-xl">
          <p id="new-link-note" className="sr-only">{copy.people.newLinkNote}</p>
          {/* the roles keep table semantics under the display overrides */}
          <table role="table" className="block w-full">
            <thead role="rowgroup" className="sr-only">
              <tr role="row">
                <th role="columnheader" scope="col">{copy.people.name}</th>
                <th role="columnheader" scope="col">{copy.people.readers}</th>
                <th role="columnheader" scope="col">{copy.people.canDescribe}</th>
                <th role="columnheader" scope="col">{copy.people.allowance}</th>
                <th role="columnheader" scope="col">{copy.people.deliver}</th>
                <th role="columnheader" scope="col">{copy.people.joined()}</th>
                <th role="columnheader" scope="col">{copy.people.actions}</th>
              </tr>
            </thead>
            <tbody role="rowgroup" className="grid gap-3">
              {people.map((p) => (
                /* the roles keep table semantics under the display overrides; from sm up the name and the actions share
                   the first line and the facts sit under them, in an even grid */
                <tr role="row" key={p.id} data-new={p.id === invitedId ? "" : undefined} className={`grid grid-cols-1 items-start gap-x-6 gap-y-3 rounded-xl ${p.id === invitedId ? "bg-accent-soft" : "bg-card-elevated"} p-4 shadow-elevated sm:grid-cols-2 lg:grid-cols-5`}>
                  <th role="rowheader" scope="row" className="flex min-h-9 min-w-0 items-center gap-3 text-left font-normal sm:row-start-1 lg:col-span-3">
                    <Avatar name={p.name} />
                    <span className="min-w-0 font-semibold">
                      {p.name}{p.role === "owner" ? ` (${copy.people.owner})` : ""}
                      {p.id === invitedId ? <span className="sr-only"> {copy.people.isNew}</span> : null}
                    </span>
                  </th>
                  <Cell label={copy.people.readers}>{readersOf(p)}</Cell>
                  <Cell label={copy.people.canDescribe}>{yesNo(p.may_design)}</Cell>
                  <Cell label={copy.people.allowance}>
                    {p.role === "owner" ? copy.people.noLimit : copy.people.allowanceLine(p.allowance_usd, p.allowance_period, p.spent)}
                    {p.role !== "owner" && p.cast_spent ? <span className="block text-small text-muted-foreground">{copy.people.castSpent(p.cast_spent)}</span> : null}
                    {p.role !== "owner" && p.cast_over_cap ? <span className="block text-small text-destructive">{copy.people.castOverCap(p.cast_over_cap)}</span> : null}
                  </Cell>
                  <Cell label={copy.people.deliver}>{yesNo(p.deliver_abs)}</Cell>
                  <Cell>{copy.people.joined(p.created)}</Cell>
                  <td role="cell" className="flex flex-wrap items-center gap-2 max-sm:empty:hidden sm:row-start-1 sm:justify-end lg:col-span-2">
                    {p.role === "owner" ? null : (
                      <>
                        <button type="button" className={button.secondarySmall} aria-label={copy.people.editFor(p.name)} onClick={() => { acting(); setEditing(p); }}>{copy.people.edit}</button>
                        <button type="button" className={button.secondarySmall} aria-label={copy.people.newLinkFor(p.name)} aria-describedby="new-link-note" title={copy.people.newLinkNote} onClick={() => void relink(p)}>{copy.people.newLink}</button>
                        <button type="button" className={`${button.quiet} text-destructive enabled:hover:bg-destructive-soft`} aria-label={copy.people.removeFor(p.name)} onClick={() => { acting(); setRemoving(p); }}>{copy.people.remove}</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <section aria-labelledby="template-heading" className="mt-6 rounded-xl border border-border bg-card p-4">
        <h2 id="template-heading" className="m-0 font-serif text-lg font-medium">{copy.people.templateHeading}</h2>
        <p className="mb-4 mt-1 text-sm text-muted-foreground">{copy.people.templateNote}</p>
        {template ? (
          <PersonEditor engines={engines} personId={null} value={template} onSave={async (s) => { setTemplate(await api.putTemplate(s)); }} />
        ) : null}
      </section>
      <ReaderOrder engines={engines} />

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
          <DialogClose className={`${button.quiet} mt-4`}>{copy.people.cancel}</DialogClose>
        </DialogContent>
      </Dialog>

      <Dialog open={removing !== null} onOpenChange={(open) => { if (!open) setRemoving(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{copy.people.removeHeading}</DialogTitle>
          <p className="mb-4 mt-2">{removing ? copy.people.removeSure(removing.name) : ""}</p>
          <button type="button" className={button.destructive} disabled={revoking} onClick={() => removing && void revoke(removing)}>
            {removing ? copy.people.removeConfirm(removing.name) : ""}
          </button>
          <DialogClose className={`${button.quiet} mt-4`}>{copy.people.cancel}</DialogClose>
        </DialogContent>
      </Dialog>

      <Dialog open={link !== null} onOpenChange={(open) => { if (!open) { linkRequest.current += 1; setLink(null); } }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{link ? copy.people.linkHeading(link.name) : ""}</DialogTitle>
          {link ? <LinkShown link={link.link} /> : null}
          <DialogClose className={`${button.quiet} mt-4`}>{copy.people.done}</DialogClose>
        </DialogContent>
      </Dialog>
    </div>
  );
}
