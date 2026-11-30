import { useEffect, useState } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Switch, SwitchThumb } from "@ui-sdk/react/switch";
import { useApi } from "../api/client";
import type { Voice } from "../api/types";
import { copy } from "../copy";
import { languageName } from "../studio/VoiceList";
import { failure } from "./Invite";

/** The owner's own voices, each with the switch that shares it with every guest. */
export function OwnVoices() {
  const api = useApi();
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    api.ownVoices().then(setVoices, () => { setLoadFailed(true); setError(copy.somethingWentWrong); });
  }, [api]);

  const mark = (id: string, shared: boolean) =>
    setVoices((all) => all && all.map((v) => (v.id === id ? { ...v, shared } : v)));

  async function share(v: Voice, shared: boolean) {
    setError(null);
    mark(v.id, shared);
    try {
      await api.shareVoice(v.id, shared);
    } catch (e) {
      mark(v.id, !shared);
      setError(failure(e));
    }
  }

  return (
    <section aria-labelledby="own-voices-heading" className="mb-6 rounded-xl border border-border bg-card p-4">
      <h2 id="own-voices-heading" className="m-0 font-serif text-lg font-medium">{copy.people.yourVoices}</h2>
      <p className="mb-4 mt-1 text-sm text-muted-foreground">{copy.people.yourVoicesNote}</p>
      {error ? <p role="alert" className="text-destructive">{error}</p> : null}
      {loadFailed ? null : voices === null ? (
        <p>{copy.loading}</p>
      ) : voices.length === 0 ? (
        <p>{copy.people.noVoices}</p>
      ) : (
        <ul className="m-0 grid list-none gap-2 p-0">
          {voices.map((v) => (
            <li key={v.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-card-elevated p-3">
              <span className="min-w-0">
                <strong className="block truncate font-medium">{v.name}</strong>
                <small className="text-muted-foreground">{[languageName(v.lang), copy.people.kinds[v.kind] ?? v.kind].join(" · ")}</small>
              </span>
              <Field>
                <FieldLabel className="inline-flex min-h-11 items-center gap-3">
                  <span aria-hidden="true">{v.shared === true ? copy.people.guestsCan : copy.people.onlyYou}</span>
                  <span className="sr-only">{copy.people.sharedFor(v.name)}</span>
                  <Switch checked={v.shared === true} onCheckedChange={(on) => void share(v, on)}>
                    <SwitchThumb />
                  </Switch>
                </FieldLabel>
              </Field>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
