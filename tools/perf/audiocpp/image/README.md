# audiocpp-bench: prebuilt audio.cpp for rented GPUs

`ghcr.io/shauneccles/audiocpp-bench` (private) holds audio.cpp's server and CLI, prebuilt for several source variants, and the
Fish S2 bench scripts, so a rented box (homelab's dstack project `narrate`) pulls one image instead of compiling audio.cpp, about 21
minutes per CUDA build, on every host. Built on am5 by `build-and-push.sh` from `Dockerfile` and `variants.tsv` here (2026-12-02).

Current image (2026-12-02, 8 variants): `ghcr.io/shauneccles/audiocpp-bench:9c105c03-ff6ab5551f1d`, digest
`sha256:be5742eb1b41f75126222ad7643b76a17f4073cbb53562ff1b3436745b62dc01` (14 GB unpacked; about 35 minutes to push from am5).

## What is in it

- Base `nvcr.io/nvidia/cuda:12.8.1-runtime-ubuntu24.04` (digest-pinned in the Dockerfile): CUDA 12.8's cudart, cuBLAS, cuFFT and
  NCCL. The host's driver must run CUDA 12.8 (570 or newer). Python 3 with numpy and soundfile, and curl, from Ubuntu's archive.
- `/opt/audiocpp/<variant>/bin`: `audiocpp_server`, `audiocpp_cli`, the variant's own `model_specs`, and links to the CUDA
  libraries they load (the release's layout, one copy of each library in the image). Built with the release's CMake settings
  (upstream release.yml, linux-cuda-colab: CUDA archs 75;80;86;89;90, generic x86, static libstdc++, CUDA graphs on), as the studio
  build does. `/opt/audiocpp/variants.tsv` lists each variant's repo, ref, commit and patches with their sha256.
- The variants (`variants.tsv`):

  | variant | source |
  | --- | --- |
  | `main` | upstream 0xShug0/audio.cpp main 9c105c03 |
  | `main-s2fast` | main + our patches 0002-0006 (`docs/perf/2026-12-01/audiocpp-main/`, the studio's build) |
  | `fish-s2-cuda-fast-path` | shauneccles/audio.cpp branch (A) |
  | `fish-s2-fused-bf16-round` | shauneccles/audio.cpp branch (B) |
  | `bf16-static-cache-round-opt-in` | shauneccles/audio.cpp branch (C) |
  | `fish-s2-bucketed-attn` | shauneccles/audio.cpp branch: bucketed slow-step attention on main (cd3e5b64) |
  | `abc-merge` | shauneccles/audio.cpp 2325bd68: the octopus merge of A, B and C |
  | `fish-s2-bucketed-attn-on-patches` | shauneccles/audio.cpp branch: the bucket change on abc-merge (2d5c4163) |

- `/opt/audiocpp/assets/resources`: the source's sample voices (`b.wav` is the reference voice of every check; 48 MB).
- `/opt/bench` (on PATH): `full_suite.sh` (the cloud full test: every variant against main, step by step, holding the box on a
  failure; its header says how), `suite_summary.py`, `bundle_results.py`, `s2_bench.py` (bench_native.py's Fish S2 run without Folivox, with `b.wav` as the voice),
  `s2_pair.sh` and `cli_repro.sh` (the image's audiocpp_s2_pair.sh and audiocpp_cli_repro.sh, taking variant names),
  `s2_token_check.py`, `bench_native.py` (for its helpers) and `aesop_fragments.json` from `scripts/perf`, and `fetch_weights.sh`.
- No weights. `fetch_weights.sh` downloads Fish Audio S2 Pro q8_0 (6.3 GB) at run time from its public Hugging Face repository
  `audio-cpp/audio.cpp-gguf` (file `Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf`) at revision f861648c, the one Folivox's
  catalog pins, and checks the catalog's sha256. No token; the weights are under the Fish Audio Research License (research use).

Nothing private is in the image or goes to the box: no guest's book or voice, not the owner's voice.

## Using it from an agent

1. Copy `audiocpp-bench.dstack.yml`, give it its own `name`, set `CHECK` (`full`, `pair`, `repro` or `version`), `VARIANT_A`, `VARIANT_B` and
   `BENCH_ARGS`. Keep `image` and `registry_auth` as they are: the pull authenticates with narrate's `ghcr_user` and `ghcr_pull`
   secrets (homelab `ansible/host_vars/dstack.yml`).
2. `mcp__dstack__plan_run(project="narrate", spec_yaml=...)` for the offers and the worst case, then `submit_run` twice (the second
   with the confirm token). `full` takes the s2-batching branch's `tools/perf/audiocpp/s2_bucket_check.py` as the inline file
   `s2_bucket_check.py` for its bucket step; the other checks need none. On a `FAILED <step>` the box holds for SSH:
   `mise run dstack -- attach -p narrate <run>` from the homelab checkout, then `touch /workflow/results/CONTINUE` after a fix.
3. When it ends, save every `get_logs` page in order as a JSON list and decode it with the qa-asr-bench branch's decoder:
   `git show qa-asr-bench:tools/perf/runs/dstack/decode_results.py > /tmp/decode.py; python3 /tmp/decode.py logs.json --out results.json`.
   The result is one JSON object, each results file's path to its text: `pair-b.log` (with the identity verdict), `a/result.json`,
   `b/result.json`, `repro.log`.

Locally (any CUDA 12.8 host): `docker run --rm --gpus all -v /path/to/models:/models IMAGE s2_pair.sh /work/r a main b main-s2fast --max-fragments 6`.

## Building, and adding a variant

    ~/.claude/skills/machine-load/slots.sh -n 8 -- tools/perf/audiocpp/image/build-and-push.sh

builds what is missing and pushes. To add a variant once, for example the S2 bucketed-attention branch once it is pushed to the fork:

    ~/.claude/skills/machine-load/slots.sh -n 8 -- tools/perf/audiocpp/image/build-and-push.sh --variant fish-s2-bucketed-attn

(`--variant NAME=[OWNER/REPO@]REF`; OWNER/REPO defaults to shauneccles/audio.cpp and a bare REF is also the name.) To keep it in
every later build, add its line to `variants.tsv` instead, at the end. Only the new variant compiles: the others' images are reused
(`local/audiocpp-bench-variant:<name>-<key>`), and ccache, in a BuildKit cache mount every variant shares, holds ggml's CUDA kernels,
the bulk of a build, so a variant that changes a few files takes minutes, not the first build's half hour or more. The push sends only
the new variant's layer. The new tag is printed with its digest; put it in the spec's `image`.

- Tag: `<first variant's commit, 8>-<12 hex of a hash over the Dockerfile, the bench scripts, each variant's commit and patches>`.
  Same inputs, same tag; a moved branch gives a new one. Never only `latest`.
- `--no-push` builds only. `AUDIOCPP_BUILD_JOBS` (default 8, at most 8): nvcc's parallel compiles, at nice 15, as the PC stays in use.
- The build's own state is under `~/.cache/audiocpp-bench` (`AUDIOCPP_BENCH_CACHE`): a bare mirror of the commits and their trees.
- Pushing needs the gh token's `write:packages` scope (`gh auth refresh -h github.com -s write:packages`). The script logs in with
  `gh auth token` on stdin and checks after the push that the package is private; a first push of a user package is private.
- The studio's Dockerfile (homelab `ansible/files/am5/folivox/Dockerfile`) shares the devel base and its first apt layer; its stage
  keeps no objects, so its build cache gives no compile reuse beyond that.
