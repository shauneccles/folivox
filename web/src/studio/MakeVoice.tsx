import { useEffect, useId, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { FileInput, FileInputDropzone, FileInputTrigger } from "@ui-sdk/react/file-input";
import { Input } from "@ui-sdk/react/input";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import { Textarea } from "@ui-sdk/react/textarea";
import { useApi, words } from "../api/client";
import type { Me, Voice } from "../api/types";
import { copy } from "../copy";
import { Needs } from "../Needs";
import { Tick } from "../Tick";
import { button } from "../shell/buttons";
import { input, stack, textarea } from "../shell/fields";
import { DraftCheck, type Choice } from "./ClipCheck";
import { ManageVoices } from "./VoiceList";
import { Describe } from "./Describe";
import { Recorder } from "./Recorder";
import { GenderField, LanguageField } from "./voiceFields";

type Tab = "record" | "upload" | "describe" | "yours";

/** The server's own words: one sentence for a refusal, every reason for a blocked request. */
const failure = (e: unknown) => words(e, copy.somethingWentWrong);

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

