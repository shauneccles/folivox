import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { FileInput, FileInputDropzone, FileInputTrigger } from "@ui-sdk/react/file-input";
import { Input } from "@ui-sdk/react/input";
import { Radio, RadioGroup, RadioIndicator } from "@ui-sdk/react/radio";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import { Textarea } from "@ui-sdk/react/textarea";
import { ApiFailure, Blocked, useApi } from "../api/client";
import type { DesignEstimate, Entry, Me, Voice } from "../api/types";
import { copy } from "../copy";
import { Needs } from "../Needs";
import { Tick } from "../Tick";
import { button } from "../shell/buttons";
import { input, selectTrigger, stack, textarea } from "../shell/fields";
import { JOBS_POLL_MS, useJobs } from "../shell/useJobs";
import { DraftCheck, type Choice } from "./ClipCheck";
import { useLevel } from "./useLevel";
import { ManageVoices, Sample } from "./VoiceList";

const MIN_SECONDS = 10;
const MAX_SECONDS = 30;
/** How many candidates the server makes from one description. */
const TAKES = 3;


type Tab = "record" | "upload" | "describe" | "yours";

/** The languages a description can be made in: the ones a voice-design provider accepts. */
const DESIGN_LANGUAGES = ["en", "ru", "de", "fr", "es", "it", "zh", "ja", "ko"];

/** The server's own words: one sentence for a refusal, every reason for a blocked request. */
const failure = (e: unknown) =>
  e instanceof Blocked ? e.problems.map((p) => p.message).join(" ")
  : e instanceof ApiFailure ? e.message
  : copy.somethingWentWrong;

function canRecord(): boolean {
  return typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
}

interface Props {
  me: Me;
  engine: string;
  /** The design (a queue entry's id) whose takes wait to be kept; held by the caller, so closing the dialog keeps it. */
  design: string | null;
  onDesign: (entryId: string | null) => void;
  /** The person's own voices, for the "Your voices" tab. */
  mine: Voice[];
  /** A voice was renamed (null) or deleted (its id). */
  onChanged: (goneId: string | null) => void;
  /** The new voice, and anything the server noted about the recording. */
  onMade: (voice: Voice, warnings: string[]) => void;
  /** The Language the dialog starts with (English when absent, or not one the dialog offers). */
  defaultLang?: string;
  /** "button": an outline button; "tile": a card in the voice grid, as its last voice. */
  trigger?: "button" | "tile";
  /** The dialog opened (true) or closed. */
  onOpenChange?: (open: boolean) => void;
}

const MIC = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
    <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0013 0M12 17.5V21" />
  </svg>
);

export function MakeVoice({ me, engine, design, onDesign, mine, onChanged, onMade, defaultLang, trigger = "button", onOpenChange }: Props) {
  const api = useApi();
  const startLang = defaultLang && defaultLang in copy.voice.languages ? defaultLang : "en";
  /** The server's word: turned on, something left to pay with, and a provider to ask. */
  const canDesign = me.can_describe;
  const [open, setOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [tab, setTab] = useState<Tab>("record");
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [gender, setGender] = useState("");
  const [lang, setLang] = useState(startLang);
  const [consent, setConsent] = useState(false);
  /** What is said in an uploaded recording (a recording made here says the script it showed). */
  const [transcript, setTranscript] = useState("");
  const [error, setError] = useState<string | null>(null);
  /** What the person chose in the recording's check (null: no check, or not yet). */
  const [choice, setChoice] = useState<Choice | null>(null);
  /** Counts the files chosen, so each new one is checked afresh. */
  const [fileN, setFileN] = useState(0);
  const needsId = useId();
  /** Bumped on every open and close, so the parts that keep their own state start empty each time. */
  const [session, setSession] = useState(0);

  // The last Your voices voice went, or a person has nothing left to design with: the tab is gone, so leave it.
  useEffect(() => {
    if ((tab === "yours" && mine.length === 0) || (tab === "describe" && !canDesign)) setTab("record");
  }, [tab, mine.length, canDesign]);

  // Paid takes are not lost with the dialog: a design held, or finished and not yet kept, is where it opens.
  useEffect(() => {
    if (open && design) setTab("describe");
  }, [open, design]);

  async function findWaitingDesign() {
    if (!canDesign || design) return;
    try {
      const waiting = (await api.jobs()).filter((e) => e.kind === "voice" && e.pid === me.id && e.state === "done" && e.kept === null);
      const latest = waiting.at(-1);
      if (latest) onDesign(latest.id);
    } catch {
      // the Describe tab still works; the takes are found the next time the dialog opens
    }
  }

  function reset(next: boolean) {
    setOpen(next);
    onOpenChange?.(next);
    if (next) void findWaitingDesign();
    setTab("record");
    setFile(null);
    setName("");
    setGender("");
    setLang(startLang);
    setConsent(false);
    setTranscript("");
    setError(null);
    setChoice(null);
    setSession((n) => n + 1);
  }

  function chooseFile(next: File | null) {
    setFile(next);
    setChoice(null);
    if (next) setFileN((n) => n + 1);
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
    const said = tab === "record" ? copy.voice.scriptText : transcript.trim();
    const words = choice?.transcript ?? (choice?.dropTyped ? "" : said);    if (words) form.append("transcript", words);
    if (choice) form.append("check", choice.token);
    if (choice?.window) form.append("window", choice.window);
    setAdding(true);
    try {
      const voice = await api.createVoice(form);
      setFile(null);
      setName("");
      setConsent(false);
      onMade(voice, voice.warnings ?? []);
    } catch (e) {
      setError(failure(e));
      throw e; // keeps the dialog open
    } finally {
      setAdding(false);
    }
  }

  /** An older server doesn't say; its words stay optional. */
  const needsWords = me.transcriber === false;
  const missing = [
    ...(file ? [] : [tab === "record" ? copy.voice.needRecord : copy.voice.needUpload]),
    ...(name.trim() ? [] : [copy.voice.needName]),
    ...(consent ? [] : [copy.voice.needConsent]),
    ...(tab === "upload" && needsWords && !transcript.trim() ? [copy.voice.needTranscript] : []),
  ];
  return (
    <Dialog onOpenChange={(next) => reset(next)}>
      <DialogTrigger className={trigger === "tile"
        ? "flex min-h-14 w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-input bg-transparent px-3.5 py-2.5 font-sans text-sm font-medium text-foreground hover:bg-muted"
        : `${button.secondary} mt-4`}>
        {MIC}
        {copy.voice.make}
      </DialogTrigger>
      <DialogBackdrop />
      <DialogContent className="max-sm:gap-0 max-sm:overflow-hidden max-sm:p-0">
        {/* On a phone the body scrolls and the footer stays under it; from sm up both wrappers vanish and the dialog scrolls as before. */}
        <div className="max-sm:flex max-sm:min-h-0 max-sm:flex-1 max-sm:flex-col max-sm:overflow-y-auto max-sm:p-6 sm:contents">
        <DialogTitle>{copy.voice.makeHeading}</DialogTitle>
        <Tabs
          value={tab}
          onValueChange={(next) => {
            if (!next) return;
            setTab(next as Tab);
            chooseFile(null);
            setError(null);
          }}
        >
          <TabsList aria-label={copy.voice.makeHeading}>
            <TabsTab value="record">{copy.voice.record}</TabsTab>
            <TabsTab value="upload">{copy.voice.upload}</TabsTab>
            {canDesign ? <TabsTab value="describe">{copy.voice.describe}</TabsTab> : null}
            {mine.length > 0 ? <TabsTab value="yours">{copy.voice.yourVoicesTab}</TabsTab> : null}
          </TabsList>
          <TabsPanel value="record"><Recorder key={session} onFile={chooseFile} /></TabsPanel>
          <TabsPanel value="upload" className={stack}>
            <p className="m-0 text-sm text-muted-foreground">{copy.voice.uploadNeeds}</p>
            <FileInput
              accept=".wav,.mp3,.m4a,.ogg,.opus,.flac,.webm"
              value={file ? [file] : []}
              onValueChange={(f) => chooseFile(f[0] ?? null)}
              onReject={() => setError(copy.voice.badAudio)}
            >
              <FileInputDropzone className="flex flex-col items-center gap-3 rounded-xl border border-border bg-muted p-5 text-center text-muted-foreground">
                <p className="m-0 font-sans text-sm">{copy.voice.dropAudio}</p>
                <FileInputTrigger className={button.secondary}>{copy.voice.chooseAudio}</FileInputTrigger>
              </FileInputDropzone>
            </FileInput>
            {file ? <p className="m-0 font-sans text-sm font-medium">{copy.voice.chosenFile(file.name)}</p> : null}
            <Field>
              <FieldLabel>{needsWords ? copy.voice.transcriptNeeded : copy.voice.transcript}</FieldLabel>
              <Textarea className={textarea} value={transcript} onChange={(e) => setTranscript(e.currentTarget.value)} />
              {needsWords ? <p className="m-0 text-sm text-muted-foreground">{copy.voice.transcriptWhy}</p> : null}
            </Field>
          </TabsPanel>
          {canDesign ? (
            <TabsPanel value="describe">
              <Describe key={session} me={me} design={design} onDesign={onDesign}
                onKept={(v) => { onDesign(null); onMade(v, []); }} />
            </TabsPanel>
          ) : null}
          {mine.length > 0 ? (
            <TabsPanel value="yours"><ManageVoices voices={mine} onChanged={onChanged} /></TabsPanel>
          ) : null}
        </Tabs>
        {file && (tab === "record" || tab === "upload") ? (
          <DraftCheck key={fileN} file={file} typed={tab === "record" ? copy.voice.scriptText : transcript.trim()} lang={lang} engine={engine}
            script={tab === "record"} onChoice={setChoice}
            onRecordAgain={() => { setTab("record"); chooseFile(null); setSession((n) => n + 1); }}
            onUploadAnother={() => { setTab("upload"); chooseFile(null); }} />
        ) : null}
        {tab === "record" || tab === "upload" ? (
          <div className={`${stack} mt-5 border-t border-border pt-5`}>
            <Field>
              <FieldLabel>{copy.voice.name}</FieldLabel>
              <Input className={input} value={name} onChange={(e) => setName(e.currentTarget.value)} />
            </Field>
            <GenderField value={gender} onChange={setGender} />
            <LanguageField value={lang} onChange={setLang} />
            <Tick checked={consent} onChange={setConsent} label={copy.voice.consent} />
          </div>
        ) : null}
        </div>
        <div className="max-sm:flex-none max-sm:border-t max-sm:border-border max-sm:bg-background max-sm:px-6 max-sm:pb-4 max-sm:pt-3 sm:contents">
        {tab === "record" || tab === "upload" ? (
          <div className={`${stack} sm:-mt-1`}>
            {error ? <p role="alert" className="m-0 text-destructive">{error}</p> : null}
            <DialogClose className={`${button.primary} w-full`} action={add} disabled={missing.length > 0 || adding} aria-describedby={missing.length ? needsId : undefined}>
              {adding ? copy.voice.adding : copy.voice.add}
            </DialogClose>
            <Needs id={needsId} text={missing.length ? copy.needs(missing) : null} />
          </div>
        ) : null}
        <DialogClose className={`${button.quiet} mt-3 w-full`}>{copy.voice.cancel}</DialogClose>
        </div>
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
        <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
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
  /** Seconds in the take just made, or null before one. */
  const [took, setTook] = useState<number | null>(null);
  const [refused, setRefused] = useState(false);
  const counted = useRef(0);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const microphone = useRef<MediaStream | null>(null);
  const level = useLevel(stream);

  useEffect(() => {
    if (!recording) return;
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [recording]);

  useEffect(() => { counted.current = seconds; }, [seconds]);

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
    setTook(null);
    setRefused(false);
    try {
      const mic = await navigator.mediaDevices.getUserMedia({ audio: true });
      microphone.current = mic;
      const r = new MediaRecorder(mic);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => chunks.push(e.data);
      r.onstop = () => {
        mic.getTracks().forEach((t) => t.stop());
        const type = r.mimeType || "audio/webm";
        const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "m4a" : "webm";
        onFile(new File(chunks, `recording.${ext}`, { type }));
        setStream(null);
        setRecording(false);
        setTook(counted.current);
      };
      recorder.current = r;
      setSeconds(0);
      r.start();
      setStream(mic);
      setRecording(true);
    } catch (e) {
      // the person (or the browser's policy) said no, or there is no microphone
      const name = (e as { name?: string } | null)?.name;
      if (name === "NotAllowedError" || name === "SecurityError") setRefused(true);
      else setAvailable(false);
    }
  }

  if (refused) return <p role="status">{copy.voice.micRefused}</p>;
  if (!available) return <p role="status">{copy.voice.noRecording}</p>;
  return (
    <div className="flex flex-col gap-5">
      <div className="rounded-xl border border-border bg-muted p-4">
        <p className="m-0 font-sans text-[0.8125rem] font-medium text-muted-foreground">{copy.voice.script}</p>
        <blockquote className="m-0 mt-2 font-serif text-lg leading-relaxed">{copy.voice.scriptText}</blockquote>
      </div>
      <div className="flex flex-col items-center gap-2">
        {recording ? (
          <>
            <RecordRing level={level}>
              <button type="button" aria-label={copy.voice.stopRecording} disabled={seconds < MIN_SECONDS}
                onClick={() => recorder.current?.stop()}
                className="grid size-16 cursor-pointer place-items-center rounded-full border-0 bg-primary text-primary-foreground disabled:cursor-not-allowed disabled:opacity-(--disabled-opacity)">
                <span aria-hidden="true" className="size-4 rounded-sm bg-current" />
              </button>
            </RecordRing>
            <p role="status" className="m-0 font-sans text-sm font-semibold">{copy.voice.recording(seconds)}</p>
            {seconds < MIN_SECONDS ? <p className="m-0 font-sans text-sm text-muted-foreground">{copy.voice.tooShort}</p> : null}
          </>
        ) : (
          <button type="button" onClick={start} className={button.primary}>{took === null ? copy.voice.startRecording : copy.voice.recordAgain}</button>
        )}
        {took !== null ? <p role="status" className="m-0 font-sans text-sm text-muted-foreground">{copy.voice.gotIt(took)}</p> : null}
      </div>
    </div>
  );
}

const RING_RADIUS = 52;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

/** The stop button in a soft circle that swells with the voice, inside a ring that fills over 30 seconds. */
function RecordRing({ level, children }: { level: number; children: ReactNode }) {
  const [elapsed, setElapsed] = useState(0);
  // Its own clock, from when it appears, so only the ring redraws between the whole seconds.
  useEffect(() => {
    const began = performance.now();
    let frame = requestAnimationFrame(function tick() {
      setElapsed((performance.now() - began) / 1000);
      frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  const share = Math.min(1, elapsed / MAX_SECONDS);
  const turn = (MIN_SECONDS / MAX_SECONDS) * 2 * Math.PI;
  return (
    <div className="relative grid size-[116px] place-items-center">
      <svg data-slot="record-ring" aria-hidden="true" viewBox="0 0 120 120" className="absolute inset-0 -rotate-90">
        <circle cx="60" cy="60" r={RING_RADIUS} fill="none" stroke="var(--ui-border)" strokeWidth="5" />
        <circle cx="60" cy="60" r={RING_RADIUS} fill="none" stroke="var(--ui-primary)" strokeWidth="5" strokeLinecap="round"
          strokeDasharray={RING_LENGTH} strokeDashoffset={RING_LENGTH * (1 - share)} />
        <circle data-slot="record-ring-tick" cx={60 + RING_RADIUS * Math.cos(turn)} cy={60 + RING_RADIUS * Math.sin(turn)} r="3.5"
          fill="var(--ui-background)" stroke="var(--ui-primary)" strokeWidth="1.5" />
      </svg>
      <span aria-hidden="true" className="absolute inset-[22px] rounded-full bg-primary/20 motion-safe:scale-(--level)"
        style={{ "--level": 1 + level * 0.25 } as CSSProperties} />
      <span className="relative">{children}</span>
    </div>
  );
}

function Describe({ me, design, onDesign, onKept }: {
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
          <p role="alert" className="text-destructive">{entry.error ?? copy.somethingWentWrong}</p>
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
