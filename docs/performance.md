# Performance: where a render's time goes, and the regression bench

## Stage timings

Every render and preview records where its wall time went (`src/folivox/timing.py`). The stages, in order:

| Stage | What it covers |
|---|---|
| `queue` | waiting in the studio's queue (studio only) |
| `spawn` | starting the render process: interpreter and imports, before the render's first line (studio only) |
| `setup` | preflight checks, opening the journal, auditing saved takes |
| `asr_load` | loading Whisper for QA (for a native reader on its own thread, beside the server's start and the first fragment) |
| `asr_wait` | the render waiting for that load, at the first QA or a voice without a transcript |
| `voice` | loading the reference voice (and transcribing it when it has no transcript) |
| `plan` | cutting the text into fragments |
| `model_load` | starting the TTS engine (the audio.cpp server, a Fish worker) |
| `synth` | waiting for the engine, every take |
| `post` | trimming, peak limit and fades of each take |
| `qa` | Whisper and the score, every take |
| `save` | the take's FLAC (fsynced) and its journal row |
| `loudness` | building a chapter: concatenation, its loudness measured, one gain and peak limiter pass (ffmpeg) |
| `encode` | a chapter's AAC for the delivery outbox (a chapter of 10 minutes or more in up to four parts at once) |
| `mux` | the m4b (its own AAC encode) or the MP3s |
| `deliver` | marking the outbox's book.json done |
| `teardown` | stopping the engine |
| `idle` | wall time no stage covered |

Stages that overlap (a chapter built on another thread while the next fragment synthesises) count once in `idle`.
The summary also gives the fragments and takes made, the seconds spent on retakes (`retake_seconds`), the audio made,
`rtf` (wall / audio), `synth_rtf` (synth / audio) and the per-fragment spread of synthesis and QA (mean, p50, p90,
max). Delivery to Audiobookshelf (the homelab's abs-deliver service polls the outbox) happens outside Folivox and is
not included.

Where to read them:

- **journal**: table `runs` in `<work dir>/journal.sqlite`, one row per render (`started`, `ended`, `kind`, `state`
  done/cancelled/error, `timings` JSON); table `take_stages` keeps each take's synthesis and QA seconds.
  `sqlite3 journal.sqlite "SELECT state, timings FROM runs ORDER BY id DESC LIMIT 1"`
- **studio log**: one `job timings` line per job, e.g.
  `wall 69.8 s · queue 0.4 · spawn 3.0 · asr 2.8 · model 7.5 · synth 43.0 · qa 6.8 · save 0.5 · loudness 3.7 · encode 2.7 · mux 2.5 · idle 0.2 · 18 fragments, 19 takes · RTF 0.295`
- **API**: the owner's `GET /api/v2/jobs` entries carry `timings` (kept on the entry after a restart); the classic
  job summary has it too. Guests never see it.
- **CLI**: `folivox render` prints the same line at the end (`Time: …`).

The cost is two clock reads and a list append per stage, and one SQLite row per render.

## The regression bench

`tools/perf/bench/bench_pipeline.py` renders a fixed public-domain mini-book (`tools/perf/bench/Aesop - Fables for
the Bench.txt`: four of Townsend's Aesop fables, about 3,000 characters, 18 fragments) with each engine in a sandbox
container, three times by default, and prints the median of each stage and the RTF. Run it on the GPU host before and
after a change that could affect speed:

```bash
tools/perf/bench/bench_pipeline.py --engines cosyvoice3,fish-s2 --label after --jobs-header <curl header file>
tools/perf/bench/bench_pipeline.py --src <checkout of the base> --label before --jobs-header <curl header file>
tools/perf/bench/bench_pipeline.py --compare <sandbox>/results/before.json <sandbox>/results/after.json
tools/perf/bench/bench_pipeline.py --engines fish-drama3 --chapters 1 --repeats 1    # Drama 3 is slow: one chapter
tools/perf/bench/bench_pipeline.py --profile          # one more render under py-spy --nonblocking (speedscope JSON)
```

The sandbox is a container from the studio's image with the checkout's `src/` mounted over the installed package, the
studio's data volume read-only, a writable folder (`--sandbox`, default `$FOLIVOX_PERF_DIR/perf-observe-sandbox`, `~/.cache/folivox-perf` unless set),
the GPU and no published ports. It never writes to the studio's volumes. Before each engine it waits until the studio
has no active job and no audio.cpp server, then holds the shared GPU locks (`--lock`, comma-separated and taken in that order, default
`$FOLIVOX_PERF_DIR/perf-gpu.lock`; put a machine-wide lock first when other GPU users take one) for one render at a time, and
gives it back with no server left running. Each render records the GPU memory in use when it started
(`vram_used_at_start_mib` in the results), since another process on the card changes the numbers. Timings taken
without the lock, or beside a studio job, are not comparable.

On WSL the bench reads the kernel log before each render, inside the lock, and stops all GPU work (exit 2) if it finds
the dxg faults that marked the 2026-12-01 GPU bridge failure (`create_process failed`, `did not find packet`,
`iospace_region failed`). Leave the card alone then: no driver, WSL or container restarts. It never kills a render
mid-request: leftover servers are stopped only after the render has ended, and `--cleanup` stops the container only
when every render has ended. The profile uses py-spy's `--nonblocking` mode, which never stops the render (its
default, and `--native`, ptrace-stop it 50 times a second, interrupting GPU calls); Python frames only. Each render's own nvidia-smi calls are counted
(`nvidia_smi_calls`; a shim in the sandbox logs them), since on WSL every short-lived nvidia-smi leaks host driver
objects (microsoft/WSL#42371); the bench itself runs one, on the host, before each render. Routine `dxgkio_escape: Ioctl failed: -22` lines are not faults.

Reading the results: compare medians, not single runs; a change smaller than the spread (the `[min .. max]` the table
prints) is noise. `host_wall` includes the CLI's start-up, `wall` is the render alone.
