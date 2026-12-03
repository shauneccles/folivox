import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { useLevel } from "./useLevel";

// Recording a voice in the browser, with the ring that shows the level and the time (out of MakeVoice).

const MIN_SECONDS = 10;
const MAX_SECONDS = 30;

function canRecord(): boolean {
  return typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
}

export function Recorder({ onFile }: { onFile: (file: File | null) => void }) {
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
        <p className="m-0 font-sans text-small font-medium text-muted-foreground">{copy.voice.script}</p>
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

