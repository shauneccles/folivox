# voices: reference-clip quality calibration

`clip_quality_calibrate.py` calibrates the edges of the reference-clip check (`folivox.voices.quality` and
`folivox.voices.likeness`) on the bundled catalog voices (public-domain LibriVox readers) and degraded copies of them:
noise, clipping, reverb, level spread, long lead or trail, a wrong transcript. Never a user's voice.

    python /w/scripts/perf/voices/clip_quality_calibrate.py make --out /sb/cal       # CPU: degraded copies, manifest
    python /w/scripts/perf/voices/clip_quality_calibrate.py sound --out /sb/cal      # CPU: the sound measures
    python /w/scripts/perf/voices/clip_quality_calibrate.py hear --out /sb/cal --budget 480      # GPU Whisper, or --device cpu
    python /w/scripts/perf/voices/clip_quality_calibrate.py likeness --out /sb/cal --budget 480  # GPU: CosyVoice 3 lines
    python /w/scripts/perf/voices/clip_quality_calibrate.py report --out /sb/cal     # CPU: distributions and edges

It runs in a sandbox with this checkout at `/w` (it needs the clip-quality code: `folivox.voices.quality`,
`folivox.voices.likeness` and its `likeness_texts.json`), the data volume read-only and no network. The GPU steps
run under the GPU locks in turns under `--budget` seconds and resume where they stopped. Outputs (`sound.json`,
`heard.json`, `renders.json`, `report.json` and the degraded WAVs) stay under `/sb/cal`; `make` regenerates the
audio from the catalog.
