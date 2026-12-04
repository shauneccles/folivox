#!/usr/bin/env python3
"""Phase 1 bench driver (2026-12-01), run on the WSL host. Runs bench_native.py variants inside the perf-sandbox
container, one at a time, each under the shared GPU lock and the studio guard, and samples Windows' GPU shared memory
over SSH while a variant runs.

    tools/perf/bench/phase1.py list                      # the experiments and their variants
    tools/perf/bench/phase1.py exp c                     # run every variant of experiment c (skips finished ones)
    tools/perf/bench/phase1.py exp a --only d3-l28 --force
    tools/perf/bench/phase1.py exp q8 --layers 31 --only q8-d3-l31-t16 --only q8-d3-l31-t12   # a 16/12-thread pair
    tools/perf/bench/phase1.py run LABEL -- --engine fish-s2 ...   # one ad-hoc variant; args after -- go to bench_native.py

Flags and environment:
  --results DIR   host folder mounted at /sb in the sandbox (default $BIG_SCRATCH/perf-sandbox)
  --container     sandbox container (default perf-sandbox), started from homelab/folivox:fork, /data read-only
  --am5-lock FILE homelab's shared GPU lock (~/.local/state/homelab/am5-gpu.lock), always taken first
  --hs-lock FILE  homelab's hs-decide test lock (~/.cache/homelab-tests/hs-decide-gpu.lock), second
  --lock FILE     the GPU lock every perf agent shares (default $BIG_SCRATCH/perf-gpu.lock), third
  --passes N      passes for Drama 3 variants (default 3), in as few lock turns as --budget (540 s) allows
  --jobs-header   curl header file for the studio's /api/v2/jobs (never printed)
  --win-env       SSH settings for the Windows host (WIN_SSH_HOST, WIN_SSH_KEY)
  --force         re-run a variant whose result.json exists

Guard: before a variant starts, and every 30 s while it runs, the studio must have no active job (a state other than
done/error/cancelled/failed) and no audiocpp_server in narrate-folivox-1. A variant interrupted by a studio job is
stopped between requests (a stop file the bench checks before each request; nothing is killed mid-request), and run
again once the studio is idle.

GPU rules after the 2026-12-01 WSL GPU incident: no nvidia-smi polling (nvidia-smi once at a turn's start and end,
NVML in-process otherwise); a health check before every turn (dmesg must show no dxg bridge failures and nvidia-smi
must work, or the driver stops all GPU work); no request timeouts; and a variant silent for 12 minutes is reported as
hung and left alone (the driver exits without killing it).
Drama 3 variants wait (up to 5 min, lock held) for the GPU to fall under --d3-max-used MiB before they start.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
import shlex
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

BIG = os.environ.get("BIG_SCRATCH", "")
SLOTS = os.path.expanduser("~/.claude/skills/machine-load/slots.sh")
LIVE = "narrate-folivox-1"
IDLE_STATES = {"done", "error", "cancelled", "failed"}
V4 = "/sb/native/bin/v0.9.4/audiocpp_server"
V7 = "/sb/native/bin/v0.9.7/audiocpp_server"
D3 = ["--engine", "fish-drama3", "--subset", "drama3"]
D3W = [*D3, "--whisper", "float16"]  # Drama 3 as a render runs it: Whisper large-v3-turbo resident on the GPU
NSYS = "/nsysroot/s/opt/nvidia/nsight-systems/2026.5.2/target-linux-x64/nsys"

# experiment -> [(label, bench args, slots)]; Drama 3 holds 16 CPU threads, the others one
EXPERIMENTS: dict[str, list[tuple[str, list[str], int]]] = {
    "c": [  # GGML_CUDA_GRAPH_OPT and the graphs-off control, CosyVoice and S2 (Drama 3 in "a2")
        ("cv-f16", ["--engine", "cosyvoice3"], 1),
        ("cv-f16-graphopt", ["--engine", "cosyvoice3", "--env", "GGML_CUDA_GRAPH_OPT=1"], 1),
        ("cv-f16-nographs", ["--engine", "cosyvoice3", "--env", "GGML_CUDA_DISABLE_GRAPHS=1"], 1),
        ("s2", ["--engine", "fish-s2"], 1),
        ("s2-graphopt", ["--engine", "fish-s2", "--env", "GGML_CUDA_GRAPH_OPT=1"], 1),
        ("s2-nographs", ["--engine", "fish-s2", "--env", "GGML_CUDA_DISABLE_GRAPHS=1"], 1),
        ("s2-b", ["--engine", "fish-s2"], 1),  # the baseline again after the reboot: s2 ran beside other GPU tenants
        ("s2-graphopt-b", ["--engine", "fish-s2", "--env", "GGML_CUDA_GRAPH_OPT=1"], 1),  # A B A: s2-graphopt again
    ],
    "b": [
        ("cv-q8", ["--engine", "cosyvoice3", "--weight-type", "q8_0"], 1),
        ("cv-f16-b", ["--engine", "cosyvoice3"], 1),  # the baseline again, after q8: A B A order
    ],
    "a": [  # Drama 3 memory fit
        ("d3-base", D3, 12),
        ("d3-base-whisper", [*D3, "--whisper", "float16"], 12),
        ("d3-l26-whisper", [*D3, "--opt", "fish_drama3.cpu_expert_layers=26", "--whisper", "float16"], 12),
        ("d3-l28-whisper", [*D3, "--opt", "fish_drama3.cpu_expert_layers=28", "--whisper", "float16"], 12),
        ("d3-l30-whisper", [*D3, "--opt", "fish_drama3.cpu_expert_layers=30", "--whisper", "float16"], 12),
        ("d3-l32-whisper", [*D3, "--opt", "fish_drama3.cpu_expert_layers=32", "--whisper", "float16"], 12),
        ("d3-base-whisper-int8", [*D3, "--whisper", "int8_float16"], 12),
    ],
    "a2": [  # threads, cuda_perf and the graph switches at the best layer count (set by --layers)
        ("d3-L-base", [*D3W], 12),  # the 16-thread default at the same layer count, same session
        ("d3-L-t12", [*D3W, "--threads", "12"], 12),
        ("d3-L-cudaperf", [*D3W, "--opt", "fish_drama3.perf_mode=cuda_perf"], 12),
        ("d3-L-graphopt", [*D3W, "--env", "GGML_CUDA_GRAPH_OPT=1"], 12),
        ("d3-L-nographs", [*D3W, "--env", "GGML_CUDA_DISABLE_GRAPHS=1"], 12),
    ],
    "d": [  # Whisper QA alone on the bench takes of c and a (run after them)
        ("qa-float16", ["qa", "--compute-type", "float16", "--takes", "/sb/results/cv-f16/wav", "/sb/results/s2/wav",
                        "/sb/results/d3-base/r0/wav"], 2),
        ("qa-int8_float16", ["qa", "--compute-type", "int8_float16", "--takes", "/sb/results/cv-f16/wav",
                             "/sb/results/s2/wav", "/sb/results/d3-base/r0/wav"], 2),
    ],
    "e": [  # one nsys timeline per engine: f01 after the warm-up clip
        ("nsys-cv", ["--engine", "cosyvoice3", "--repeats", "1", "--max-fragments", "1", "--wrap",
                     f"{NSYS} profile -t cuda --cuda-graph-trace=node -f true --export sqlite -o /sb/nsys/nsys-cv"], 1),
        ("nsys-s2", ["--engine", "fish-s2", "--repeats", "1", "--max-fragments", "1", "--wrap",
                     f"{NSYS} profile -t cuda --cuda-graph-trace=node -f true --export sqlite -o /sb/nsys/nsys-s2"], 1),
        ("nsys-d3", ["--engine", "fish-drama3", "--repeats", "1", "--max-fragments", "1", "--wrap",
                     f"{NSYS} profile -t cuda --cuda-graph-trace=node -f true --export sqlite -o /sb/nsys/nsys-d3"], 12),
    ],
    "f": [  # audio.cpp v0.9.7 against v0.9.4
        ("v7-cv-f16", ["--engine", "cosyvoice3", "--server", V7], 1),
        ("v7-s2", ["--engine", "fish-s2", "--server", V7], 1),
        ("v7-d3-L", [*D3W, "--server", V7], 12),
        ("v7-d3-L-reuse", [*D3W, "--server", V7, "--opt", "fish_drama3.reuse_prefill=true",
                           "--opt", "fish_drama3.reuse_reference_prefill=true"], 12),
        # expert streaming (disk_experts, #1334; the option exists in v0.9.4 too) with every bank on the GPU side
        ("v7-d3-staged", [*D3W, "--server", V7, "--opt", "fish_drama3.disk_experts=true",
                          "--opt", "fish_drama3.pin_experts=true", "--opt", "fish_drama3.expert_cache_size=32",
                          "--opt", "fish_drama3.cpu_expert_layers=0"], 12),
    ],
}


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


class Guard:
    def __init__(self, header: str):
        self.header = header

    def busy(self) -> str | None:
        """Why the studio is busy, or None."""
        r = sh(["curl", "-s", "-m", "10", "-H", f"@{self.header}", "http://localhost:8765/api/v2/jobs"])
        try:
            jobs = json.loads(r.stdout).get("jobs", [])
        except ValueError:
            return "the jobs API did not answer"
        active = [j.get("id") for j in jobs if j.get("state") not in IDLE_STATES]
        if active:
            return f"studio job active: {active}"
        top = sh(["docker", "top", LIVE, "-eo", "pid,args"]).stdout
        if "audiocpp_server" in top:
            return "audiocpp_server running in the studio"
        # GPU tenants that don't take our locks: homelab's hs-decide test containers
        names = sh(["docker", "ps", "--format", "{{.Names}}"]).stdout.split()
        foreign = [n for n in names if n.startswith("hs-decide")]
        if foreign:
            return f"GPU test containers running outside the locks: {foreign}"
        return None

    def wait_idle(self):
        while (why := self.busy()):
            log(f"guard: {why}; waiting 60 s")
            time.sleep(60)


class WinSampler:
    """Get-Counter over SSH, one sample a second: adapter shared/dedicated usage and the largest per-process shared."""

    PS = ("$ErrorActionPreference='SilentlyContinue'; [Console]::Out.WriteLine('PID|'+$PID); [Console]::Out.Flush(); "
          "Get-Counter -Counter '\\GPU Adapter Memory(*)\\Shared Usage','\\GPU Adapter Memory(*)\\Dedicated Usage',"
          "'\\GPU Process Memory(*)\\Shared Usage' -SampleInterval 1 -MaxSamples {n} | ForEach-Object {{ "
          "$t=$_.Timestamp.ToString('o'); foreach($s in $_.CounterSamples){{ if($s.CookedValue -gt 0){{ "
          "[Console]::Out.WriteLine($t+'|'+$s.Path+'|'+[math]::Round($s.CookedValue/1MB,1)) }} }}; [Console]::Out.Flush() }}")

    def __init__(self, env_file: str, max_s: int = 5400):
        env = {}
        for line in Path(env_file).read_text().splitlines():
            line = line.strip().removeprefix("export ").strip()
            if "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                env[k] = v.strip().strip("'\"")
        enc = base64.b64encode(self.PS.format(n=max_s).encode("utf-16-le")).decode()
        self.cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR",
                    "-i", env["WIN_SSH_KEY"], env["WIN_SSH_HOST"], "powershell", "-NoProfile", "-EncodedCommand", enc]
        self.lines: list[str] = []
        self.ssh = self.cmd[:-4]  # ssh and its options, without the remote command

    def start(self):
        self.p = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.t = threading.Thread(target=self._read, daemon=True)
        self.t.start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line.rstrip())

    def stop(self) -> dict:
        # closing SSH leaves the remote PowerShell running on Windows: stop it by the PID it printed first
        pid = next((l.split("|")[1] for l in self.lines if l.startswith("PID|")), None)
        if pid and pid.strip().isdigit():
            stop = base64.b64encode(f"Stop-Process -Id {int(pid)} -Force".encode("utf-16-le")).decode()
            sh([*self.ssh, "powershell", "-NoProfile", "-EncodedCommand", stop], timeout=60)
        self.p.terminate()
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
        self.t.join(5)
        return summarise_win(self.lines)


def summarise_win(lines: list[str]) -> dict:
    by_t: dict[str, dict] = {}
    for line in lines:
        parts = line.split("|")
        if len(parts) != 3:
            continue
        t, path, mb = parts
        try:
            v = float(mb)
        except ValueError:
            continue
        s = by_t.setdefault(t, {"shared": {}, "dedicated": {}, "proc_shared": 0.0})
        p = path.lower()
        if "gpu adapter memory" in p:
            luid = p.split("(")[1].split(")")[0]
            s["shared" if p.endswith("shared usage") else "dedicated"][luid] = v
        elif "gpu process memory" in p:
            s["proc_shared"] = max(s["proc_shared"], v)
    if not by_t:
        return {"samples": 0}
    luids = {l for s in by_t.values() for l in s["dedicated"]}
    gpu = max(luids, key=lambda l: max(s["dedicated"].get(l, 0) for s in by_t.values())) if luids else None
    series = [(t, s["shared"].get(gpu, 0.0), s["dedicated"].get(gpu, 0.0), s["proc_shared"])
              for t, s in sorted(by_t.items())]
    shared = [x[1] for x in series]
    base = statistics.median(shared[:3])
    return {"samples": len(series), "adapter": gpu, "shared_baseline_mb": base, "shared_peak_mb": max(shared),
            "shared_growth_mb": round(max(shared) - base, 1), "dedicated_peak_mb": max(x[2] for x in series),
            "proc_shared_peak_mb": max(x[3] for x in series),
            "series": [(t[11:19], sh_, d, ps) for t, sh_, d, ps in series]}


BRIDGE_FAIL = ("create_process failed", "did not find packet", "iospace_region failed")
HANG_S = 720


def health() -> str | None:
    """Why GPU work must stop, or None: dxg bridge failures in dmesg, or nvidia-smi failing."""
    dm = sh(["dmesg"]).stdout
    bad = sum(1 for line in dm.splitlines() if any(p in line for p in BRIDGE_FAIL))
    if bad:
        return f"dmesg shows {bad} dxg bridge failure lines"
    if sh(["nvidia-smi", "-L"]).returncode != 0:
        return "nvidia-smi failed"
    return None


_NVML = None


def nvml_used_mib() -> int:
    """GPU memory used, read through NVML in this process (no new GPU process per sample)."""
    import ctypes

    global _NVML
    if _NVML is None:
        lib = ctypes.CDLL("libnvidia-ml.so.1")
        lib.nvmlInit_v2()
        h = ctypes.c_void_p()
        lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h))
        _NVML = (lib, h)
    lib, h = _NVML

    class Mem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
    m = Mem()
    lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m))
    return int(m.used // 2**20)


def nvml_power_w() -> float:
    """Board power in W, through NVML in this process."""
    import ctypes

    nvml_used_mib()  # initialises _NVML
    lib, h = _NVML
    mw = ctypes.c_uint()
    return mw.value / 1000 if lib.nvmlDeviceGetPowerUsage(h, ctypes.byref(mw)) == 0 else -1.0


def log(msg: str):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def gpu_state() -> dict:
    q = sh(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu,power.draw", "--format=csv,noheader,nounits"])
    apps = sh(["nvidia-smi", "--query-compute-apps=pid,process_name", "--format=csv,noheader"])
    holders, unread = [], []
    for name in sh(["docker", "ps", "--format", "{{.Names}}"]).stdout.split():
        # dockerd refuses ps output without a PID column, so "-eo args" alone failed for every container
        top = sh(["docker", "top", name, "-eo", "pid,args"])
        if top.returncode:
            unread.append(name)  # not read is not "no server": say so in the result
        elif "audiocpp_server" in top.stdout or "nsys" in top.stdout:
            holders.append(name)
    return {"gpu": q.stdout.strip(), "apps": apps.stdout.strip().splitlines(), "loadavg": os.getloadavg(),
            "containers_with_servers": holders, "containers_unread": unread}


_HELD = False  # True while run_group holds the locks for several variants


_HELD_STARTED = False  # a variant of the held group has run already


class NotIdle(Exception):
    """The GPU did not go idle (outside load) before a variant of a strict group."""


def take_locks(a, label: str, guard) -> list:
    """The GPU locks, always in this order: homelab's am5-gpu.lock, its hs-decide test lock, the perf lock."""
    guard.wait_idle()  # don't queue for the locks while a foreign GPU tenant runs
    files = []
    for p in (a.am5_lock, a.hs_lock, a.lock):
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        files.append(open(p, "a+"))
    log(f"{label}: waiting for the GPU locks")
    import signal

    def give_up(*_):
        raise SystemExit("GPU lock not free after 2 h")
    old = signal.signal(signal.SIGALRM, give_up)
    signal.alarm(7200)  # a blocking wait, like flock -w 7200: polling with LOCK_NB loses the race to blocked waiters
    try:
        for f in files:
            fcntl.flock(f, fcntl.LOCK_EX)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
    log(f"{label}: GPU locks held")
    return files


def run_group(a, items: list) -> None:
    """Several variants back to back inside one hold of the locks (a pair A/B in the same GPU window)."""
    global _HELD, _HELD_STARTED
    todo = [t for t in items if not (Path(a.results) / "results" / t[0] / "result.json").exists() or a.force]
    if not todo:
        log(f"{'+'.join(t[0] for t in items)}: done already, skipped")
        return
    for attempt in range(8):
        files = take_locks(a, "+".join(t[0] for t in todo), Guard(a.jobs_header))
        _HELD, _HELD_STARTED = True, False
        try:
            for label, args, n in todo:
                run_variant(a, label, args, n)
                _HELD_STARTED = True
            return
        except NotIdle as e:
            log(f"{e}: GPU busy with an outside load; releasing the locks, retrying the group in 5 min")
            for label, _, _ in todo:  # a strict pair re-runs whole, so both halves share one GPU window
                d = Path(a.results) / "results" / label
                if (d / "result.json").exists():
                    d.rename(d.with_name(d.name + f".unpaired-{int(time.time())}"))
        finally:
            _HELD = _HELD_STARTED = False
            for f in reversed(files):
                fcntl.flock(f, fcntl.LOCK_UN)
                f.close()
        time.sleep(300)
    log("group gave up: the GPU never went idle")


def run_variant(a, label: str, bench_args: list[str], slots: int) -> dict | None:
    host_out = Path(a.results) / "results" / label
    if (host_out / "result.json").exists() and not a.force:
        log(f"{label}: done already, skipped")
        return None
    guard = Guard(a.jobs_header)
    files = [] if _HELD else take_locks(a, label, guard)
    hung_exit = False
    try:
        while True:
            guard.wait_idle()
            why = health()
            if why:
                log(f"GPU HEALTH CHECK FAILED: {why}; stopping all GPU work (message the controller)")
                raise SystemExit(2)
            want_mib = a.idle_mib if a.idle_gpu else (a.d3_max_used if "fish-drama3" in bench_args else None)
            if _HELD and _HELD_STARTED:  # the second half of a pair starts at once, in the same GPU window
                want_mib = None
            if want_mib is not None:
                t_wait = time.time()
                for _ in range(20 if a.idle_gpu else 5):  # up to 10 min (idle-gpu) or 5 min
                    used, watts = nvml_used_mib(), nvml_power_w()
                    if used <= want_mib and (not a.idle_gpu or watts <= a.idle_watts):
                        idle = {"idle": True}
                        break
                    log(f"{label}: GPU {used} MiB, {watts:.0f} W before the run (want <= {want_mib} MiB"
                        + (f", <= {a.idle_watts} W" if a.idle_gpu else "") + "); waiting 30 s")
                    time.sleep(30)
                else:
                    idle = {"idle": False}
                    if a.idle_strict and _HELD:
                        raise NotIdle(label)
                    log(f"{label}: GPU not idle after {time.time() - t_wait:.0f} s; running anyway, tagged")
                idle.update(used_mib=nvml_used_mib(), watts=round(nvml_power_w(), 1),
                            waited_s=round(time.time() - t_wait))
            else:
                idle = {"used_mib": nvml_used_mib(), "watts": round(nvml_power_w(), 1)}
            before = gpu_state()
            win = WinSampler(a.win_env)
            win.start()
            time.sleep(4)  # three baseline samples before the server starts
            stop_name = f"STOP-{label.replace('/', '_')}"
            stop_host = Path(a.results) / "tmp" / stop_name
            stop_host.parent.mkdir(parents=True, exist_ok=True)
            stop_host.unlink(missing_ok=True)
            extra = [] if bench_args[:1] == ["qa"] else ["--stop-file", f"/sb/tmp/{stop_name}"]
            cmd = [SLOTS, "-n", str(slots), "--", "docker", "exec", a.container, "/opt/folivox/bin/python", "-u",
                   "/perf/bench/bench_native.py", *bench_args, *extra, "--label", label, "--out", f"/sb/results/{label}"]
            log(f"{label}: {shlex.join(bench_args)}  [gpu {before['gpu']}; load {before['loadavg'][0]:.1f}; "
                f"apps {before['apps']}; servers in {before['containers_with_servers']}]")
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            interrupted = {"why": None}

            def watch():
                while proc.poll() is None:
                    time.sleep(30)
                    if proc.poll() is not None:
                        return
                    try:
                        size = server_log.stat().st_size
                    except OSError:
                        size = -1
                    if size != last["size"]:
                        last["size"], last["grew"] = size, time.time()
                    quiet = time.time() - last["t"]
                    if quiet > HANG_S and not last["slow"]:
                        # slow, or hung: either way end the turn between requests (the stop file), keep the locks
                        last["slow"] = True
                        stop_host.touch()
                        log(f"{label}: no bench output for {HANG_S // 60} min; stop file set (stops between "
                            "requests); waiting with the locks held")
                    if time.time() - last["grew"] > HANG_S and not last["hung"]:
                        last["hung"] = True
                        log(f"{label}: HUNG? the server log has not grown for {HANG_S // 60} min. Not killing it; "
                            "the locks stay held until it exits; no more GPU work after it (message the controller)")
                    if interrupted["why"]:
                        continue
                    why = guard.busy()
                    if why:
                        interrupted["why"] = why
                        log(f"{label}: studio became busy ({why}); stopping the variant between requests")
                        stop_host.touch()
            last = {"t": time.time(), "hung": False, "slow": False, "size": -1, "grew": time.time()}
            server_log = host_out / "native" / "logs" / "audiocpp_server.log"
            threading.Thread(target=watch, daemon=True).start()
            tail = []
            for line in proc.stdout:
                last["t"] = time.time()
                tail.append(line.rstrip())
                if line.startswith("SUMMARY") or '"rep": 0' in line and '"id": "f01"' in line:
                    log(f"{label}: {line.strip()[:400]}")
            rc = proc.wait()
            winres = win.stop()
            if last["hung"]:
                hung_exit = True
            stop_host.unlink(missing_ok=True)
            after = gpu_state()
            if interrupted["why"]:
                log(f"{label}: will run again once the studio is idle")
                time.sleep(60)
                continue
            break
        res_path = host_out / "result.json"
        if rc != 0 or not res_path.exists():
            (host_out).mkdir(parents=True, exist_ok=True)
            (host_out / "failed.txt").write_text("\n".join(tail[-200:]))
            (host_out / "windows.json").write_text(json.dumps({"windows": winres, "host_before": before,
                                                               "host_after": after}, indent=1))
            log(f"{label}: FAILED rc={rc}: " + " | ".join(tail[-6:]))
            return {"label": label, "failed": True, "tail": tail[-20:]}
        res = json.loads(res_path.read_text())
        res["windows"] = winres
        res["host_before"] = before
        res["host_after"] = after
        res["gpu_at_start"] = idle  # the outside load when the variant started (MiB, W), and whether it was idle
        res_path.write_text(json.dumps(res, indent=1))
        log(f"{label}: windows shared {winres.get('shared_baseline_mb')} -> {winres.get('shared_peak_mb')} MB, "
            f"dedicated peak {winres.get('dedicated_peak_mb')} MB")
        return res
    finally:
        for f in reversed(files):
            fcntl.flock(f, fcntl.LOCK_UN)
            f.close()
        if hung_exit:
            raise SystemExit(4)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["list", "exp", "run"])  # exp m: audio.cpp main+patches pairs (run_main_patched)
    ap.add_argument("name", nargs="?")
    ap.add_argument("--only", action="append")
    ap.add_argument("--layers", type=int, help="Drama 3 CPU expert layers for the a2/f variants marked L")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--idle-gpu", action="store_true",
                    help="before each variant, wait (up to 5 min, locks held) for <= --idle-mib and <= --idle-watts")
    ap.add_argument("--idle-mib", type=int, default=1000)
    ap.add_argument("--idle-strict", action="store_true",
                    help="in a pair group, a variant whose GPU never goes idle aborts the group; it is retried whole")
    ap.add_argument("--idle-watts", type=float, default=80)
    ap.add_argument("--passes", type=int, default=3, help="passes over the set for a Drama 3 variant (default 3)")
    ap.add_argument("--budget", type=float, default=540, help="seconds of requests a Drama 3 lock turn may use")
    ap.add_argument("--d3-max-used", type=int, default=2500,
                    help="MiB the GPU may hold before a Drama 3 variant starts (others' residents; default 2500)")
    ap.add_argument("--results", default=f"{BIG}/perf-sandbox")
    ap.add_argument("--container", default="perf-sandbox")
    ap.add_argument("--lock", default=f"{BIG}/perf-gpu.lock")
    ap.add_argument("--am5-lock", default=os.path.expanduser("~/.local/state/homelab/am5-gpu.lock"),
                    help="homelab's shared GPU lock, taken first")
    ap.add_argument("--hs-lock", default=os.path.expanduser("~/.cache/homelab-tests/hs-decide-gpu.lock"),
                    help="homelab's hs-decide test lock, taken second")
    ap.add_argument("--jobs-header", default=os.environ.get("FOLIVOX_JOBS_HEADER", ""))
    ap.add_argument("--win-env", default=os.path.expanduser("~/.config/homelab/win-ssh.env"))
    argv = sys.argv[1:]
    rest = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    a = ap.parse_args(argv)  # bench args after -- (for run); a REMAINDER positional would swallow --only and the rest
    a.rest = rest
    if a.cmd == "list":
        for k, vs in EXPERIMENTS.items():
            for label, args, n in vs:
                print(k, label, shlex.join(args))
        return
    if not a.jobs_header:
        raise SystemExit("--jobs-header (or FOLIVOX_JOBS_HEADER) is needed for the studio guard")
    if a.cmd == "run":
        run_variant(a, a.name, a.rest, 12 if "fish-drama3" in a.rest else 1)
        return
    if a.name == "m":
        run_main_patched(a)
        return
    if a.name == "q8":
        run_q8(a)
        return
    todo = []
    for label, args, n in EXPERIMENTS[a.name]:
        if a.only and label not in a.only and label.replace("-L", f"-l{a.layers}") not in a.only:
            continue
        if "-L" in label:
            if a.layers is None:
                raise SystemExit("--layers is needed for the variants marked L")
            label = label.replace("-L", f"-l{a.layers}")
            args = [*args, "--opt", f"fish_drama3.cpu_expert_layers={a.layers}"]
        todo.append((label, args, n))
    # Drama 3 variants: each lock turn runs as many of the variant's passes as fit a ~9-minute budget (bench
    # --budget), round-robin across the variants, and later turns top up to --passes passes; the turns' results are
    # merged into one result.json afterwards.
    split = [t for t in todo if "fish-drama3" in t[1] and "--repeats" not in t[1]]
    for t in todo:
        if t not in split:
            run_variant(a, *t)
    root = Path(a.results) / "results"
    for k in range(a.passes):
        for label, args, n in split:
            done = passes_done(root / label)
            if done >= a.passes or any((root / label).glob("r*/failed.txt")):
                continue
            run_variant(a, f"{label}/r{k}", [*args, "--repeats", str(a.passes - done), "--budget", str(a.budget)], n)
    for label, _, _ in split:
        merge(root / label)


MAIN = "/sb/native/bin/main-patched/audiocpp_server"  # audio.cpp main 9c105c03 + S2 patches 2-6, release build


def run_main_patched(a) -> None:
    """Experiment m: audio.cpp main+patches against v0.9.4, each pair back to back in one lock hold, in both orders
    (labels ending -ba ran main first). CosyVoice and S2: 3 passes each. Drama 3 at --layers (default 30) with Whisper resident: one pass of each per hold, the order
    alternating (A B, B A, A B), merged afterwards."""
    L = a.layers or 30
    d3 = [*D3W, "--opt", f"fish_drama3.cpu_expert_layers={L}", "--repeats", "1"]
    cv4, cvm = ["--engine", "cosyvoice3", "--server", V4], ["--engine", "cosyvoice3", "--server", MAIN]
    s24, s2m = ["--engine", "fish-s2", "--server", V4], ["--engine", "fish-s2", "--server", MAIN]
    groups = [  # each pair in both orders (A-B, then B-A), so an outside load falls on both sides alike
        [("m-v4-cv-f16", cv4, 1), ("m-cv-f16", cvm, 1)],
        [("m-cv-f16-ba", cvm, 1), ("m-v4-cv-f16-ba", cv4, 1)],
        [("m-v4-s2", s24, 1), ("m-s2", s2m, 1)],
        [("m-s2-ba", s2m, 1), ("m-v4-s2-ba", s24, 1)],
    ]
    for k in range(a.passes):
        pair = [(f"m-v4-d3-l{L}/r{k}", [*d3, "--server", V4], 12), (f"m-d3-l{L}/r{k}", [*d3, "--server", MAIN], 12)]
        groups.append(pair if k % 2 == 0 else pair[::-1])
    for g in groups:
        if a.only and not any(t[0].split("/")[0] in a.only for t in g):
            continue
        run_group(a, g)
    root = Path(a.results) / "results"
    for name in (f"m-v4-d3-l{L}", f"m-d3-l{L}"):
        merge(root / name)


def run_q8(a) -> None:
    """Experiment q8 (2026-12-02): Drama 3 on the shipped build (main+patches) with Whisper int8_float16 resident at
    --layers (the count the int8-aware sizing picks), one turn of 3 passes; then 12 against 16 threads as two pairs,
    one in each order (labels ending -ba ran 12 first), each pair in one hold of the locks."""
    L = a.layers or 29
    base = [*D3, "--whisper", "int8_float16", "--opt", f"fish_drama3.cpu_expert_layers={L}", "--server", MAIN,
            "--repeats", "3", "--budget", "540"]
    groups = [[(f"q8-d3-l{L}", base, 12)],
              [(f"q8-d3-l{L}-t16", [*base, "--threads", "16"], 12), (f"q8-d3-l{L}-t12", [*base, "--threads", "12"], 12)],
              [(f"q8-d3-l{L}-t12-ba", [*base, "--threads", "12"], 12),
               (f"q8-d3-l{L}-t16-ba", [*base, "--threads", "16"], 12)]]
    for g in groups:
        if a.only and not any(t[0] in a.only for t in g):
            continue
        run_group(a, g)


def passes_done(folder: Path) -> int:
    n = 0
    for p in folder.glob("r*/result.json"):
        r = json.loads(p.read_text())
        n += len({x["rep"] for x in r.get("runs", [])})
    return n


def merge(folder: Path) -> None:
    """One result.json from the per-turn passes r0, r1, r2 of a split variant."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("bench_native", Path(__file__).with_name("bench_native.py"))
    bn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bn)
    parts = [json.loads(p.read_text()) for p in sorted(folder.glob("r*/result.json"))]
    if not parts:
        return
    runs = []
    for k, p in enumerate(parts):
        runs += [{**r, "rep": k * 10 + r["rep"]} for r in p["runs"]]
    first = parts[0]
    peaks: dict = {}
    for p in parts:
        for ph, v in p.get("vram_peak_mib", {}).items():
            peaks[ph] = max(peaks.get(ph, 0), v)
    wins = [p.get("windows", {}) for p in parts]
    merged = {**{k: v for k, v in first.items() if k not in ("runs", "vram_samples", "windows")},
              "label": folder.name, "repeats": len({r["rep"] for r in runs}), "lock_turns": len(parts), "turns": [p.get("started") for p in parts],
              "load_s": statistics.median(p["load_s"] for p in parts), "vram_peak_mib": peaks,
              "vram_before_mib": [p.get("host_before", {}).get("gpu", "") for p in parts],
              "windows": {"shared_growth_mb": max((w.get("shared_growth_mb", 0) for w in wins), default=None),
                          "shared_peak_mb": max((w.get("shared_peak_mb", 0) for w in wins), default=None),
                          "per_turn": [{k: w.get(k) for k in ("shared_baseline_mb", "shared_peak_mb",
                                                               "dedicated_peak_mb")} for w in wins]},
              "runs": runs, "summary": bn.summarise(runs)}
    (folder / "result.json").write_text(json.dumps(merged, indent=1))
    log(f"{folder.name}: merged {len(parts)} passes: {merged['summary']['pass_wall_s']}")


if __name__ == "__main__":
    main()
