# bench: engine and pipeline benches

| Tool | What it measures | Where it runs |
| --- | --- | --- |
| `bench_native.py` | one audio.cpp engine on the fixed Aesop fragment set: warm clip, wall time per pass, RTF, server stage timings, VRAM (NVML), optional Whisper resident; writes `result.json` and the first pass's WAV takes | sandbox, GPU |
| `phase1.py` | the Phase 1 driver: runs `bench_native.py` variants one at a time under the three locks and the studio guard, samples Windows' shared GPU memory over SSH; `phase1.py list` prints the experiments (no GPU) | host |
| `phase1_report.py` | Markdown tables from the Phase 1 `result.json` files | host, CPU |
| `bench_finish.py` | the finishing step (loudness, AAC, m4b) on a 10-minute chapter: current vs numpy gain vs two-pass loudnorm vs m4b copy | sandbox, CPU |
| `bench_pipeline.py` | the pipeline regression bench: a public-domain mini-book (`Aesop - Fables for the Bench.txt`) rendered per engine, the stage breakdown from `folivox.timing`, `--compare` two runs, `--profile` under py-spy | host (drives Docker), GPU |
| `speedscope_top.py` | top self/inclusive functions of a py-spy speedscope profile | anywhere, CPU |
| `request_path.py` | where one fragment's time goes between Folivox and the server, and RTF against fragment length (`request_path_fragments.json`, built by `make_request_path_fragments.py`) | sandbox, GPU |
| `bench_render.py`, `batch.sh`, `turn.sh` | one CosyVoice 3 render of 13 Aesop fragments with QA and outbox, A/B over code versions | sandbox, GPU |
| `bench_warm.py`, `warm_turn.sh` | second-job start with warm servers and queue look-ahead | sandbox, GPU; needs perf-pipeline's `folivox.ui.warm` |
| `bench_overlap.py`, `overlap_turn.sh` | job overlap: the gap between two queued renders, overlap on and off | sandbox, GPU |
| `prove_single_encode.py` | old vs new m4b on the same chapters: timing, packets, loudness, chapter marks | sandbox, CPU; needs perf-pipeline's `aac_seconds` |
| `abs_deliver_latency.py` | finished m4b to "delivered" through homelab's `abs_deliver.py`, against a **test** Audiobookshelf (never the live library) | host, CPU |

## Running

The Phase 1 sandbox (`phase1.py` expects the container `perf-sandbox` with these mounts; `/nsysroot` only for the nsys
variants):

    mkdir -p "$FOLIVOX_PERF_DIR/perf-sandbox"
    docker run -d --name perf-sandbox --gpus all --memory 32g --network none --user 1000:1000 \
      -v narrate-data:/data:ro -v "$FOLIVOX_PERF_DIR/perf-sandbox:/sb" -v "$PWD/scripts/perf/bench:/perf:ro" \
      -e TMPDIR=/sb/tmp -e XDG_CACHE_HOME=/sb/cache -e XDG_CONFIG_HOME=/sb/config -e HF_HUB_OFFLINE=1 \
      -e FOLIVOX_NATIVE_THREADS=16 --entrypoint sleep homelab/folivox:fork infinity
    FOLIVOX_JOBS_HEADER=~/.config/folivox/jobs.hdr scripts/perf/bench/phase1.py exp c
    scripts/perf/bench/phase1.py run my-s2 -- --engine fish-s2 --env GGML_CUDA_GRAPH_OPT=1
    scripts/perf/bench/phase1_report.py

`bench_pipeline.py` makes and removes its own sandbox (`--sandbox`, `--image`, `--src` for the code under test).
The shell turn scripts take their sandbox folder and container from `PERF_SANDBOX`/`PERF_CONTAINER` or their
arguments; their headers give the call, made with the locks held:

    flock -w 7200 ~/.local/state/homelab/am5-gpu.lock flock -w 7200 ~/.cache/homelab-tests/hs-decide-gpu.lock \
      flock -w 7200 "$FOLIVOX_PERF_DIR/perf-gpu.lock" sh scripts/perf/bench/turn.sh "$FOLIVOX_JOBS_HEADER" "base src-base" "head src-head"

## Inputs and outputs

Inputs: the studio's installed engines and models under `/data` (read-only), the reference voice
(`FOLIVOX_PERF_VOICE`), `aesop_fragments.json` (13 abridged fables), `request_path_fragments.json` (8 passages cut at
5 limits), `Aesop - Fables for the Bench.txt`. Outputs: `result.json`/`results/<label>.json` and WAV takes under
the sandbox's `/sb`, one JSON line per run from the turn scripts. Results are never committed with the tools.

## Safety

See [../README.md](../README.md#safety-rules-wsl2-gpu). `phase1.py` takes the three locks in order, checks the bridge
before every turn, keeps each turn inside `--budget`, stops a variant between requests when a studio job appears,
and leaves a hung variant alone. `bench_native.py` honours `--stop-file` before each request and sets no request
timeout.
