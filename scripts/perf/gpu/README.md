# gpu: guard and GPU readings

| Tool | Purpose |
| --- | --- |
| `guard.sh HEADER_FILE` | exit 0 when the studio is idle (no active job, no `audiocpp_server` in its container, no HOLD file), 1 when busy; never prints the token |
| `nvidia-smi-shim.sh` | put first on a sandbox's PATH as `nvidia-smi`: logs each call (time, arguments) to `$NVSMI_LOG`, then runs the real one; shows how many calls a run made |
| `gpu_checks.py whisper` | Whisper on CUDA in this process: VRAM (NVML) loaded, after a transcription and after `close()` |
| `gpu_checks.py selftest-miss|selftest-hit` | one fresh process's `whisper_device()` with the kept CUDA self-test deleted or kept (needs perf-pipeline's self-test cache) |
| `gpu-procs.ps1` | Windows-side GPU memory and engine use per process, from the performance counters (no nvidia-smi) |

Run `guard.sh` before each run and between runs; `FOLIVOX_STUDIO_URL`, `FOLIVOX_STUDIO_CONTAINER` and
`PERF_HOLD_FILE` move it. `gpu_checks.py` runs inside a sandbox under the GPU locks (`bench/overlap_turn.sh` calls
it). `gpu-procs.ps1` is read-only:

    powershell.exe -NoProfile -File "$(wslpath -w scripts/perf/gpu/gpu-procs.ps1)"

The lock wrapper (`gpu-run`) and the WSL bridge tools (`wsl-gpu`, its capture and recovery scripts) live in the
owner's homelab repository; see [../README.md](../README.md#homelab-tooling-not-here). Nsight Compute (ncu) kernel
replay did not work on WSL2 here even with GPU performance counters opened to all users; Nsight Systems did
(audiocpp/README.md).
