import { useEffect, useRef, useState } from "react";
import { Checkbox, CheckboxIndicator } from "@ui-sdk/react/checkbox";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { FileInput, FileInputDropzone, FileInputTrigger } from "@ui-sdk/react/file-input";
import { Input } from "@ui-sdk/react/input";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import { Textarea } from "@ui-sdk/react/textarea";
import { ApiFailure, useApi } from "../api/client";
import type { DesignEstimate, Entry, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { usePoll } from "../shell/usePoll";
import { ManageVoices, Sample } from "./VoiceList";

const MIN_SECONDS = 10;
const MAX_SECONDS = 30;
/** How many candidates the server makes from one description. */
const TAKES = 3;

type Tab = "record" | "upload" | "describe" | "yours";

/** The languages a description can be made in: the ones a voice-design provider accepts. */
const DESIGN_LANGUAGES = ["en", "ru", "de", "fr", "es", "it", "zh", "ja", "ko"];

const failure = (e: unknown) => (e instanceof ApiFailure ? e.message : copy.somethingWentWrong);

function canRecord(): boolean {
  return typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
}

interface Props {
  me: Me;
  engine: string;
  /** The person's own voices, for the "Your voices" tab. */
  mine: Voice[];
  /** A voice was renamed (null) or deleted (its id). */
  onChanged: (goneId: string | null) => void;
  /** The new voice, and anything the server noted about the recording. */
  onMade: (voice: Voice, warnings: string[]) => void;
}

export function MakeVoice({ me, engine, mine, onChanged, onMade }: Props) {
  const api = useApi();
  const [tab, setTab] = useState<Tab>("record");
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [gender, setGender] = useState("");
  const [lang, setLang] = useState("en");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** Bumped on every open and close, so the parts that keep their own state start empty each time. */
  const [session, setSession] = useState(0);

  function reset() {
    setTab("record");
    setFile(null);
    setName("");
    setGender("");
    setLang("en");
    setConsent(false);
    setError(null);
    setSession((n) => n + 1);
  }

  async function add() {
    if (!file) return;
    setError(null);
    const form = new FormData();
    form.append("file", file);
    form.append("name", name.trim());
    form.append("gender", gender);
    form.append("lang", lang);
    form.append("engine", engine);
    form.append("consent", "true");
    try {
      const voice = await api.createVoice(form);
      setFile(null);
      setName("");
      setConsent(false);
      onMade(voice, voice.warnings ?? []);
    } catch (e) {
      setError(failure(e));
      throw e; // keeps the dialog open
    }
  }

  return (
    <Dialog onOpenChange={reset}>
      <DialogTrigger>{copy.voice.make}</DialogTrigger>
      <DialogBackdrop />
      <DialogContent>
        <DialogTitle>{copy.voice.makeHeading}</DialogTitle>
        <Tabs
          value={tab}
          onValueChange={(next) => {
            if (!next) return;
            setTab(next as Tab);
            setFile(null);
            setError(null);
          }}
        >
          <TabsList aria-label={copy.voice.makeHeading}>
            <TabsTab value="record">{copy.voice.record}</TabsTab>
            <TabsTab value="upload">{copy.voice.upload}</TabsTab>
            {me.may_design ? <TabsTab value="describe">{copy.voice.describe}</TabsTab> : null}
            {mine.length > 0 ? <TabsTab value="yours">{copy.voice.yourVoicesTab}</TabsTab> : null}
          </TabsList>
          <TabsPanel value="record"><Recorder key={session} onFile={setFile} /></TabsPanel>
          <TabsPanel value="upload">
            <FileInput
              accept=".wav,.mp3,.m4a,.ogg,.opus,.flac,.webm"
              value={file ? [file] : []}
              onValueChange={(f) => setFile(f[0] ?? null)}
              onReject={() => setError(copy.voice.badAudio)}
            >
              <FileInputDropzone>
                <p>{copy.voice.dropAudio}</p>
                <FileInputTrigger>{copy.voice.chooseAudio}</FileInputTrigger>
              </FileInputDropzone>
            </FileInput>
          </TabsPanel>
          {me.may_design ? (
            <TabsPanel value="describe">
              <Describe key={session} me={me} onMade={(v) => onMade(v, [])} />
            </TabsPanel>
          ) : null}
          {mine.length > 0 ? (
            <TabsPanel value="yours"><ManageVoices voices={mine} onChanged={onChanged} /></TabsPanel>
          ) : null}
        </Tabs>
        {tab === "record" || tab === "upload" ? (
          <>
            <Field>
              <FieldLabel>{copy.voice.name}</FieldLabel>
              <Input value={name} onChange={(e) => setName(e.currentTarget.value)} />
            </Field>
            <GenderField value={gender} onChange={setGender} />
            <LanguageField value={lang} onChange={setLang} />
            <label>
              <Checkbox checked={consent} onCheckedChange={(c) => setConsent(c === true)}>
                <CheckboxIndicator>✓</CheckboxIndicator>
              </Checkbox>
              {copy.voice.consent}
            </label>
            {error ? <p role="alert">{error}</p> : null}
            <DialogClose action={add} disabled={!file || !name.trim() || !consent}>{copy.voice.add}</DialogClose>
          </>
        ) : null}
        <DialogClose>{copy.voice.cancel}</DialogClose>
      </DialogContent>
    </Dialog>
  );
}

function GenderField({ value, onChange }: { value: string; onChange: (g: string) => void }) {
  return (
    <Field>
      <FieldLabel>{copy.voice.gender}</FieldLabel>
      <RadioGroup value={value} onValueChange={(g) => onChange(String(g))}>
        <label><Radio value="f"><RadioIndicator /></Radio>{copy.voice.female}</label>
        <label><Radio value="m"><RadioIndicator /></Radio>{copy.voice.male}</label>
      </RadioGroup>
    </Field>
  );
}

function LanguageField({ value, onChange, only }: { value: string; onChange: (l: string) => void; only?: string[] }) {
  const entries = Object.entries(copy.voice.languages).filter(([code]) => !only || only.includes(code));
  return (
    <Field>
      <FieldLabel>{copy.voice.language}</FieldLabel>
      <Select
        items={entries.map(([v, label]) => ({ value: v, label }))}
        value={value}
        onValueChange={(next) => { if (next) onChange(next); }}
      >
        <SelectTrigger><SelectValue /></SelectTrigger>
        <SelectContent>
          {entries.map(([v, label]) => <SelectItem key={v} value={v}>{label}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
  );
}

/** Records 10 to 30 seconds from the microphone; where the browser cannot, it points to Upload. */
function Recorder({ onFile }: { onFile: (file: File | null) => void }) {
  const [available, setAvailable] = useState(canRecord());
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [done, setDone] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const microphone = useRef<MediaStream | null>(null);

  useEffect(() => {
    if (!recording) return;
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [recording]);

  useEffect(() => {
    if (recording && seconds >= MAX_SECONDS) recorder.current?.stop();
  }, [recording, seconds]);

  // Going away stops the microphone without handing a late recording to the form.
  useEffect(() => () => {
    const r = recorder.current;
    microphone.current?.getTracks().forEach((t) => t.stop());
    if (!r) return;
    r.onstop = null;
    r.ondataavailable = null;
    if (r.state !== "inactive") r.stop();
  }, []);

  async function start() {
    onFile(null);
    setDone(false);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      microphone.current = stream;
      const r = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => chunks.push(e.data);
      r.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const type = r.mimeType || "audio/webm";
        const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "m4a" : "webm";
        onFile(new File(chunks, `recording.${ext}`, { type }));
        setRecording(false);
        setDone(true);
      };
      recorder.current = r;
      setSeconds(0);
      r.start();
      setRecording(true);
    } catch {
      setAvailable(false); // no microphone, or the person said no
    }
  }

  if (!available) return <p role="status">{copy.voice.noRecording}</p>;
  return (
    <div>
      <p>{copy.voice.script}</p>
      <blockquote>{copy.voice.scriptText}</blockquote>
      {recording ? (
        <>
          <p role="status">{copy.voice.recording(seconds)}</p>
          {seconds < MIN_SECONDS ? <p>{copy.voice.tooShort}</p> : null}
          <button type="button" disabled={seconds < MIN_SECONDS} onClick={() => recorder.current?.stop()}>
            {copy.voice.stopRecording}
          </button>
        </>
      ) : (
        <button type="button" onClick={start}>{copy.voice.startRecording}</button>
      )}
      {done ? <p role="status">{copy.voice.recorded}</p> : null}
    </div>
  );
}

function Describe({ me, onMade }: { me: Me; onMade: (voice: Voice) => void }) {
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

  const free = estimate?.usd === 0;
  const left = me.allowance.left;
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
    try {
      setEntry(await api.design({ description: description.trim(), lang, confirm_cost: true }));
    } catch (e) {
      setError(failure(e));
    }
  }

  async function keep() {
    if (!entry) return;
    setError(null);
    try {
      onMade(await api.keepDesign(entry.id, Number(take), name.trim(), gender || undefined));
    } catch (e) {
      setError(failure(e));
      throw e; // keeps the dialog open
    }
  }

  return (
    <div>
      {entry === null ? (
        <>
          <Field>
            <FieldLabel>{copy.voice.description}</FieldLabel>
            <Textarea value={description} onChange={(e) => ask(() => setDescription(e.currentTarget.value))} />
          </Field>
          <LanguageField value={lang} only={DESIGN_LANGUAGES} onChange={(l) => ask(() => setLang(l))} />
          <button type="button" disabled={!description.trim()} onClick={price}>{copy.voice.checkPrice}</button>
          {estimate ? (
            <>
              <p role="status">
                {estimate.usd === null ? copy.voice.priceUnknown : copy.voice.price(estimate.usd)}
                {left !== null ? ` · ${copy.voice.left(left)}` : ""}
              </p>
              {!free ? (
                <label>
                  <Checkbox checked={agreed} onCheckedChange={(c) => setAgreed(c === true)}>
                    <CheckboxIndicator>✓</CheckboxIndicator>
                  </Checkbox>
                  {copy.voice.confirmCost}
                </label>
              ) : null}
              <button type="button" disabled={!free && !agreed} onClick={make}>{copy.voice.makeVoices}</button>
            </>
          ) : null}
        </>
      ) : null}
      {watching ? <Watch entryId={entry.id} onEntry={setEntry} /> : null}
      {entry?.state === "waiting" ? <p role="status">{copy.voice.waiting}</p> : null}
      {entry?.state === "running" ? <p role="status">{copy.voice.making}</p> : null}
      {entry && (entry.state === "error" || entry.state === "cancelled") ? <p role="alert">{entry.error ?? copy.somethingWentWrong}</p> : null}
      {entry?.state === "done" ? (
        <>
          <RadioGroup value={take} onValueChange={(t) => setTake(String(t))} aria-label={copy.voice.takes}>
            {Array.from({ length: TAKES }, (_, i) => (
              <div key={i}>
                <label><Radio value={String(i)}><RadioIndicator /></Radio>{copy.voice.take(i + 1)}</label>
                <Sample src={api.designTake(entry.id, i)} label={copy.voice.sample(copy.voice.take(i + 1))} stopLabel={copy.voice.stopSample(copy.voice.take(i + 1))} />
              </div>
            ))}
          </RadioGroup>
          <Field>
            <FieldLabel>{copy.voice.keepName}</FieldLabel>
            <Input value={name} onChange={(e) => setName(e.currentTarget.value)} />
          </Field>
          <GenderField value={gender} onChange={setGender} />
          <DialogClose action={keep} disabled={!name.trim()}>{copy.voice.keep}</DialogClose>
        </>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}
    </div>
  );
}

/** Asks the queue how the voice is coming along until it runs or ends; the entry's events answer 409 while it waits. */
function Watch({ entryId, onEntry }: { entryId: string; onEntry: (entry: Entry) => void }) {
  const api = useApi();
  usePoll(async () => {
    const found = (await api.jobs()).find((e) => e.id === entryId);
    if (found) onEntry(found);
  }, 2000);
  return null;
}
