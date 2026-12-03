import { useEffect, useId, useState } from "react";
import { DialogClose } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { Textarea } from "@ui-sdk/react/textarea";
import { useApi, words } from "../api/client";
import type { DesignEstimate, Entry, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { Needs } from "../Needs";
import { Tick } from "../Tick";
import { button } from "../shell/buttons";
import { input, stack, textarea } from "../shell/fields";
import { JOBS_POLL_MS, useJobs } from "../shell/useJobs";
import { Sample } from "./VoiceList";
import { Failure } from "../shell/Failure";
import { GenderField, LanguageField } from "./voiceFields";

// A voice made from a description: priced, queued and paid for like a render, its takes heard and one kept
// (out of MakeVoice).

/** How many candidates the server makes from one description. */
const TAKES = 3;

/** The languages a description can be made in: the ones a voice-design provider accepts. */
const DESIGN_LANGUAGES = ["en", "ru", "de", "fr", "es", "it", "zh", "ja", "ko"];

/** The server's own words: one sentence for a refusal, every reason for a blocked request. */
const failure = (e: unknown) => words(e, copy.somethingWentWrong);

export function Describe({ me, design, onDesign, onKept }: {
  me: Me; design: string | null; onDesign: (entryId: string | null) => void; onKept: (voice: Voice) => void;
}) {
  const api = useApi();
  const [description, setDescription] = useState("");
  const [lang, setLang] = useState("en");
  const [estimate, setEstimate] = useState<DesignEstimate | null>(null);
  const [agreed, setAgreed] = useState(false);
  const [entry, setEntry] = useState<Entry | null>(null);
  const [take, setTake] = useState("0");
  const [name, setName] = useState("");
  const [gender, setGender] = useState("");
  const [error, setError] = useState<string | null>(null);
  /** The design request is on its way. */
  const [making, setMaking] = useState(false);
  const priceNeeds = useId();
  const makeNeeds = useId();
  const keepNeeds = useId();

  // A design held from before the dialog was closed: its entry is read from the queue again.
  useEffect(() => {
    if (!design || entry) return;
    let live = true;
    api.jobs().then(
      (all) => {
        if (!live) return;
        const found = all.find((e) => e.id === design);
        if (found) setEntry(found);
        else onDesign(null); // the studio no longer has it
      },
      () => { if (live) setError(copy.somethingWentWrong); },
    );
    return () => { live = false; };
  }, [api, design, entry]); // eslint-disable-line react-hooks/exhaustive-deps

  // A design that ended without takes is not held.
  useEffect(() => {
    if (entry && (entry.state === "error" || entry.state === "cancelled")) onDesign(null);
  }, [entry?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const free = estimate?.usd === 0;
  const left = me.allowance.left;
  const over = estimate?.usd != null && left !== null && estimate.usd > left;
  const watching = entry !== null && (entry.state === "waiting" || entry.state === "running");

  function ask(change: () => void) {
    change();
    setEstimate(null);
    setAgreed(false);
  }

  async function price() {
    setError(null);
    try {
      setEstimate(await api.designEstimate({ description: description.trim(), lang }));
    } catch (e) {
      setError(failure(e));
    }
  }

  async function make() {
    setError(null);
    setMaking(true);
    try {
      const made = await api.design({ description: description.trim(), lang, confirm_cost: true });
      setEntry(made);
      onDesign(made.id);
    } catch (e) {
      setError(failure(e));
    } finally {
      setMaking(false);
    }
  }

  /** Lets go of the held design without keeping it, so a new one can be described. */
  function another() {
    setEntry(null);
    setError(null);
    setEstimate(null);
    setAgreed(false);
    onDesign(null);
  }

  async function keep() {
    if (!entry) return;
    setError(null);
    try {
      onKept(await api.keepDesign(entry.id, Number(take), name.trim(), gender || undefined));
    } catch (e) {
      setError(failure(e));
      throw e; // keeps the dialog open
    }
  }

  return (
    <div className={stack}>
      {entry === null && !design ? (
        <>
          <Field>
            <FieldLabel>{copy.voice.description}</FieldLabel>
            <Textarea className={textarea} value={description} onChange={(e) => ask(() => setDescription(e.currentTarget.value))} />
          </Field>
          <LanguageField value={lang} only={DESIGN_LANGUAGES} onChange={(l) => ask(() => setLang(l))} />
          <button type="button" className={button.secondary} disabled={!description.trim()} onClick={price}
            aria-describedby={description.trim() ? undefined : priceNeeds}>{copy.voice.checkPrice}</button>
          <Needs id={priceNeeds} text={description.trim() ? null : copy.needs([copy.voice.needDescription])} />
          {estimate ? (
            <>
              <p role="status">
                {estimate.usd === null ? copy.voice.priceUnknown : copy.voice.price(estimate.usd)}
                {left !== null ? ` · ${copy.voice.left(left)}` : ""}
              </p>
              {!free ? (
                <Tick checked={agreed} onChange={setAgreed} label={copy.voice.confirmCost} />
              ) : null}
              <button type="button" className={button.primary} disabled={(!free && !agreed) || over || making} onClick={make}
                aria-describedby={!free && !agreed && !over ? makeNeeds : undefined}>{copy.voice.makeVoices}</button>
              <Needs id={makeNeeds} text={!free && !agreed && !over ? copy.needs([copy.voice.needAgree]) : null} />
              {over && left !== null ? <span role="status">{copy.voice.overAllowance(left)}</span> : null}
            </>
          ) : null}
        </>
      ) : null}
      {watching ? <Watch entryId={entry.id} onEntry={setEntry} /> : null}
      {entry?.state === "waiting" ? <p role="status">{copy.voice.waiting}</p> : null}
      {entry?.state === "running" ? <p role="status">{copy.voice.making}</p> : null}
      {entry && (entry.state === "error" || entry.state === "cancelled") ? (
        <>
          {/* the one failure wording, the raw text under Details for the owner only (batch 2 re-check) */}
          <Failure cause={entry.cause ?? (entry.state === "cancelled" ? "stopped" : "failed")} raw={entry.error} owner={me.role === "owner"} />
          <button type="button" className={button.secondary} onClick={another}>{copy.voice.another}</button>
        </>
      ) : null}
      {entry?.state === "done" ? (
        <>
          <RadioGroup value={take} onValueChange={(t) => setTake(String(t))} aria-label={copy.voice.takes}>
            {Array.from({ length: TAKES }, (_, i) => (
              <div key={i} className="flex items-center justify-between gap-3 rounded-lg border border-border bg-card-elevated px-3 py-2">
                <label className="flex items-center gap-2"><Radio value={String(i)}><RadioIndicator /></Radio>{copy.voice.take(i + 1)}</label>
                <Sample id={`take-${entry.id}-${i}`} src={api.designTake(entry.id, i)} label={copy.voice.sample(copy.voice.take(i + 1))} stopLabel={copy.voice.stopSample(copy.voice.take(i + 1))} />
              </div>
            ))}
          </RadioGroup>
          <Field>
            <FieldLabel>{copy.voice.keepName}</FieldLabel>
            <Input className={input} value={name} onChange={(e) => setName(e.currentTarget.value)} />
          </Field>
          <GenderField value={gender} onChange={setGender} />
          <DialogClose className={button.primary} action={keep} disabled={!name.trim()} aria-describedby={name.trim() ? undefined : keepNeeds}>{copy.voice.keep}</DialogClose>
          <Needs id={keepNeeds} text={name.trim() ? null : copy.needs([copy.voice.needName])} />
          <button type="button" className={button.secondary} onClick={another}>{copy.voice.another}</button>
        </>
      ) : null}
      {error ? <p role="alert" className="text-destructive">{error}</p> : null}
    </div>
  );
}

/** Asks the queue how the voice is coming along until it runs or ends; the entry's events answer 409 while it waits. */
function Watch({ entryId, onEntry }: { entryId: string; onEntry: (entry: Entry) => void }) {
  const feed = useJobs(JOBS_POLL_MS); // the studio page's one /jobs poll (review M17)
  useEffect(() => {
    const found = feed?.entries.find((e) => e.id === entryId);
    if (found) onEntry(found);
  }, [feed]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
