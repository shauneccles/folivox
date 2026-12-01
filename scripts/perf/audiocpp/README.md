# audiocpp: builds, profiling and checks for audio.cpp

Used to find and verify the Fish S2 fast-path patches (about 26% faster per request on CUDA, token-identical) and to
reproduce a server crash. GPU steps take the GPU locks and run one turn at a time ([../README.md](../README.md)).

| Tool | Purpose |
| --- | --- |
| `build_audiocpp.sh VARIANT SRC BUILD OUT [JOBS]` | build `audiocpp_server` from any audio.cpp tree in a CUDA 12.8 container (`audiocpp-build.Dockerfile`): `release` repeats the upstream release recipe, `tuned` adds sm_86 only and a Zen 4/5 CPU backend |
| `audiocpp_build_branches.sh SRC BUILD OUT [--cli] NAME:REF...` | release builds of several git refs in one incremental build folder (and `audiocpp_cli` with `--cli`) |
| `audiocpp_dump_hook.py CHECKOUT` | adds the local `AUDIOCPP_FISH_DUMP_CODES` hook to a checkout (measurement builds only): each generate call appends its codes to a file |
| `s2_token_check.py REF CAND...` | the token-equality check: compares the code dumps and WAV takes of two or more bench runs with the same seeds; exit 0 only when identical |
| `audiocpp_sandbox.sh SB_DIR` | creates the `audiocpp-sandbox` bench container (studio image, data read-only, `SB_DIR` at `/sb`, `scripts/perf` at `/perf`) |
| `audiocpp_s2_pair.sh SB_DIR LABEL_A BIN_A LABEL_B BIN_B` | paired Fish S2 A/B: two `bench/bench_native.py` runs back to back with code dumps, then `s2_token_check.py`; guards first (`audiocpp_gpu_guard.sh`) |
| `audiocpp_cli_repro.sh SB_DIR MAIN BRANCH...` | runs the upstream PR bodies' reproduce command (two CLI builds, one seed, sha256 of both WAVs) in the sandbox |
| `audiocpp_gpu_guard.sh` | sourced by the two above: dmesg health, no homelab test container on the GPU, one nvidia-smi reading, defer when the card is already loaded (`PAIR_MAX_MIB`, `PAIR_MAX_W`) |
| `nsys_top.py REPORT.sqlite RESULT.json` | one request's GPU busy/idle time, gap histogram, top kernels and memcpys from an nsys export, mapped from a bench result's timestamps; `--bytes-per-step` turns kernel time into bandwidth |
| `nsys_s2_steps.py`, `nsys_seq.py`, `nsys_slow.py` | Fish S2 per-step kernel mix (fast and slow AR steps between `exact_topk_kernel` launches) from an nsys export |
| `moe_cpu_bench.cpp`, `moe_cpu_bench.sh` | CPU microbench of Drama 3's MoE expert matmuls (Q3_K, `ggml_mul_mat_id`) against two builds' ggml CPU libraries; no GPU |
| `gguf_list.py MODEL.gguf` | a GGUF file's metadata and tensors (name, shape, type), pure Python |
| `audiocpp_folivox_smoke.py --server BIN --out DIR` | the server API and options Folivox's branches use (reference cache slots, tag-aware chunking, unload, CosyVoice f16), PASS/FAIL per check |
| `sigterm/` | the reproduction of audio.cpp issue [#1478](https://github.com/0xShug0/audio.cpp/issues/1478): SIGTERM during a request crashes the server |

## Running

    scripts/perf/audiocpp/build_audiocpp.sh release ~/src/audio.cpp "$FOLIVOX_PERF_DIR/build/main" "$FOLIVOX_PERF_DIR/sb/bin/main"
    scripts/perf/audiocpp/audiocpp_sandbox.sh "$FOLIVOX_PERF_DIR/sb"
    flock -w 7200 ~/.local/state/homelab/am5-gpu.lock flock -w 7200 ~/.cache/homelab-tests/hs-decide-gpu.lock \
      flock -w 7200 "$FOLIVOX_PERF_DIR/perf-gpu.lock" \
      scripts/perf/audiocpp/audiocpp_s2_pair.sh "$FOLIVOX_PERF_DIR/sb" main main patched patched
    python3 scripts/perf/audiocpp/nsys_top.py nsys-s2.sqlite results/nsys-s2/result.json --fragment f01

Nsight Systems: `nsys profile -t cuda --cuda-graph-trace=node --export sqlite` works under WSL2 as an ordinary user
(phase1.py's nsys variants run it inside the sandbox, `PERF_NSYS`). Nsight Compute replay did not.

Token identity needs a measurement build: run `audiocpp_dump_hook.py` on a local branch of the checkout, build it, and
pass `--env AUDIOCPP_FISH_DUMP_CODES=<out>/codes.txt` to `bench_native.py` (`audiocpp_s2_pair.sh` does this). The hook
is never part of an upstream branch.

## SIGTERM repro (sigterm/)

`batch.sh "<version> <mode> <tag> [delay]" ...` starts a throwaway container (`IMG`, default the studio image, core
dumps off) with `REPRO_DIR` at `/repro`, and runs `repro.sh` once per argument after the studio guard. `REPRO_DIR`
holds `run/` (this folder's files plus upstream's `assets/resources/b.wav`), one folder per server build
(`v0.9.7/audiocpp_server` and its libraries) and `logs/`. Modes: `busy` (SIGTERM `delay` seconds into the long
request), `busygdb` (the same under gdb, with the image from `Dockerfile`), `idle` and `finish` (controls).

**This one breaks the never-kill rule on purpose**: it kills a server in the middle of a GPU request. Run it only when
you mean to, with the GPU otherwise idle and the locks held, and never on a host whose GPU bridge is unhealthy.

## Inputs and outputs

Inputs: an audio.cpp checkout, the studio's models under `/data` (read-only), the reference voice
(`FOLIVOX_PERF_VOICE`). Outputs: binaries and `SHA256SUMS` under the output folder, bench results and logs under the
sandbox folder. Nothing here is committed with results.
