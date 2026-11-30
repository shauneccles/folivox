import { useEffect, useState } from "react";

/** How loud the microphone is, 0 to 1. Without a stream or Web Audio it stays 0 and makes nothing. */
export function useLevel(stream: MediaStream | null): number {
  const [level, setLevel] = useState(0);

  useEffect(() => {
    if (!stream || typeof window.AudioContext === "undefined") return;
    const context = new window.AudioContext();
    // Safari can leave a context suspended until it is asked to run
    context.resume().catch(() => {});
    const analyser = context.createAnalyser();
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    let frame = 0;
    const sample = () => {
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const s of samples) sum += s * s;
      // speech sits well under full scale; round so a steady voice doesn't redraw every frame
      setLevel(Math.round(Math.min(1, Math.sqrt(sum / samples.length) * 4) * 20) / 20);
      frame = requestAnimationFrame(sample);
    };
    frame = requestAnimationFrame(sample);
    return () => {
      cancelAnimationFrame(frame);
      setLevel(0);
      context.close().catch(() => {});
    };
  }, [stream]);

  return level;
}
