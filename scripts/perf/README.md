# Performance and quality tooling

Benchmarks, profilers, eval sets and repro scripts from the 2026-11-30/12-01 performance and quality work on Folivox's
local engines (audio.cpp: CosyVoice 3, Fish S2, Fish Drama 3) and its Whisper quality control. They measure; none of
them changes the studio. Each area has its own README:

| Folder | What it holds |
| --- | --- |
| [bench/](bench/README.md) | engine benches with token and WAV identity, the pipeline regression bench, request-path trace, finishing-step bench, warm-server and job-overlap benches |
| [gpu/](gpu/README.md) | the studio guard, the nvidia-smi call counter, in-process GPU checks, Windows-side GPU readings |
| [audiocpp/](audiocpp/README.md) | audio.cpp source builds, the nsys step profiler, the S2 token-equality check, the MoE CPU microbench, the Folivox API smoke, the SIGTERM repro |
| [qa/](qa/README.md) | the QA eval sets (public-domain text), the Whisper/ASR benches, word-level and phoneme checks, scoring |
| [tags/](tags/README.md) | the expressive-tag spike and the auto-tagging spike with its hand-tagged gold sets |
| [voices/](voices/README.md) | the reference-clip quality calibration |
| [dstack/](dstack/README.md) | the QA eval as a rented-GPU dstack task, and its result decoder |

Smoke and behaviour tests (CPU only): `uv run pytest scripts/perf/tests -q`. They are outside the default test run.

## Where things run

Most tools run in a **sandbox container** made from the studio's image (`homelab/folivox:fork` here; any Folivox
image works), with the studio's data volume read-only at `/data`, a writable folder at `/sb`, the area's scripts
mounted read-only (at `/perf`, or the checkout at `/w`), no published ports, `--network none` and `--memory 32g`.
Nothing is written to the studio's volumes: `FOLIVOX_NATIVE_DIR` points the server log, reference cache and registry
into `/sb`. A typical sandbox (bench/README.md has the one each driver expects):

    docker run -d --name perf-sandbox --gpus all --memory 32g --network none --user 1000:1000 \
      -v narrate-data:/data:ro -v "$FOLIVOX_PERF_DIR/perf-sandbox:/sb" -v "$PWD/scripts/perf/bench:/perf:ro" \
      -e TMPDIR=/sb/tmp -e XDG_CACHE_HOME=/sb/cache -e XDG_CONFIG_HOME=/sb/config -e HF_HUB_OFFLINE=1 \
      --entrypoint sleep homelab/folivox:fork infinity

The memory limit is the studio's own (homelab's narrate compose file): Drama 3 keeps its CPU expert layers in host
RAM, about 20 GB, and on 2026-12-02 a perf-sandbox with no limit held 13.3 GB (17.3 GB at its peak) while WSL, at its
64 GB cap, pushed the Windows host to 98% commit. Past the limit the kernel reclaims the sandbox's own page cache
first, so a model read twice costs a re-read, not the rest of the machine's memory.

In-container paths (`/data/share/folivox/...`) follow the studio's data volume layout; the engines' `--server` and
model flags override them.

## Settings

| Variable | Default | Used by |
| --- | --- | --- |
| `FOLIVOX_PERF_DIR` | `$TALARIA_BIG_SCRATCH`, else `~/.cache/folivox-perf` | the sandboxes' host folders, the perf GPU lock, the guard's HOLD file |
| `FOLIVOX_JOBS_HEADER` | none | a curl header file with the studio's token, for the studio guard (never printed) |
| `FOLIVOX_STUDIO_URL` | `http://localhost:8765` | the studio guard |
| `FOLIVOX_STUDIO_CONTAINER` | `narrate-folivox-1` | the studio guard (no `audiocpp_server` may run in it) |
| `FOLIVOX_PERF_VOICE` | `/data/share/folivox/voices/owner` | the reference voice (`voice.flac` + `meta.json`) the benches clone; use a catalog voice to share results |
| `PERF_SLOTS` | `~/.claude/skills/machine-load/slots.sh` | phase1.py's CPU gate; skipped when the file is missing |
| `PERF_NSYS` | the sandbox's extracted Nsight Systems | phase1.py's nsys variants |
| `PERF_SANDBOX`, `PERF_CONTAINER` | per script | the bench turn scripts' sandbox folder and container |
| `PERF_HOLD_FILE` | `$FOLIVOX_PERF_DIR/HOLD` | while it exists, the studio guard reports busy |

## Safety rules (WSL2 GPU)

On 2026-12-01 the WSL2 GPU bridge (dxgkrnl) broke under GPU contention and an nvidia-smi sampler, and only a Windows
reboot mended it. Every GPU tool here follows these rules; keep them when you add one.

1. **The GPU locks, always in this order**: homelab's shared GPU lock (`~/.local/state/homelab/am5-gpu.lock`, the one
   homelab's `gpu-run` takes), homelab's test-gate lock (`~/.cache/homelab-tests/hs-decide-gpu.lock`), then the perf
   lock every perf agent shares (`$FOLIVOX_PERF_DIR/perf-gpu.lock`). Take them with `flock -w` (or `gpu-run`),
   hold them for one turn of at most about 10 minutes, and give them back between turns. phase1.py and
   bench_pipeline.py take them themselves; the shell turn scripts expect the caller to hold them.
2. **The studio first.** Start a run only when the studio has no active job and no `audiocpp_server` in its container
   (`gpu/guard.sh`); between requests, a run that finds a studio job stops and waits.
3. **No nvidia-smi polling.** On WSL every nvidia-smi call leaks NVIDIA RM objects on the host
   ([microsoft/WSL#42371](https://github.com/microsoft/WSL/issues/42371)). One sample at a turn's start and one at its
   end; NVML in-process otherwise; Windows' `nvidia-smi.exe` or `gpu/gpu-procs.ps1` for readings from outside.
   `gpu/nvidia-smi-shim.sh` counts the calls a run makes.
4. **A health check before every turn**: no `create_process failed`, `did not find packet` or
   `iospace_region failed` lines in dmesg. With any, stop all GPU work.
5. **Never kill a request.** No request timeouts (`FOLIVOX_SYNTH_TIMEOUT=0`); a run is stopped only between requests
   (a stop file it checks before each one); a run silent for too long is reported as hung and left alone. A GPU
   process killed inside a dxg call came 3.6 minutes before the bridge broke. The one exception is
   `audiocpp/sigterm/`, which exists to send SIGTERM during a request: run it only on purpose, alone on the GPU.

## Homelab tooling (not here)

The machine-level tools live in the owner's homelab repository and are not duplicated here: `gpu-run` (one GPU job at
a time under the shared lock, with the bridge checked before and after), `wsl-gpu` (the bridge meter, kernel-log
scan, capture, studio-idle check, recovery check), the Windows-side `wsl-gpu-capture.ps1` and `wsl-gpu-recover.ps1`,
their alert rules, and the dstack server with its `narrate` project (dstack/README.md).

## Data

Committed data is public-domain text only: Aesop (Townsend, 1867, Project Gutenberg #21), Krylov, La Fontaine,
Carroll, Alcott, Austen, and sentences written for the evals. Audio is never committed: every take set is rendered
again by the script that made it (qa/README.md, voices/README.md, tags/README.md say how).
