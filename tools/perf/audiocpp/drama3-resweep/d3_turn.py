#!/usr/bin/env python3
"""Host side of one Drama 3 re-sweep GPU turn (2026-12-03). Takes the three GPU locks in order (gpu_turn.sh), then
the commit gate, refuses to start while the live studio renders (wsl-gpu studio), samples Windows' GPU memory over
SSH (phase1.WinSampler) while a fresh container runs d3_sweep.py under timeout -k 10 540, and adds each config's
Windows shared/dedicated peaks and growth to its result.json. The container: the live studio image, --memory 24g,
--ulimit core=0, studio.slice, weights and Whisper from $BIG_SCRATCH/model-weights only, removed when it ends.

Usage: BIG_SCRATCH=... tools/perf/audiocpp/drama3-resweep/d3_turn.py --out /sb/results/rs-scan --fragments f002 l31:31 l27:27
(it re-runs itself under tools/perf/runs/gpu_turn.sh and $BIG_SCRATCH/commit-gate.sh unless D3_TURN_INNER=1)
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PERF = HERE.parents[1]  # tools/perf, mounted as /perf
sys.path.insert(0, str(PERF / "bench"))
import phase1  # noqa: E402

BIG = Path(os.environ["BIG_SCRATCH"])


class WslSampler(phase1.WinSampler):
    """phase1's sampler, plus the WSL VM's own GPU memory (the vmwp processes' dedicated and shared usage), so that
    Drama 3's and Whisper's footprint can be told from what Windows programs hold of the card at the same time."""

    # Get-Counter expands a wildcard once, when it starts: a CUDA context created later is a new process-memory
    # instance it would never read, so the counters are read afresh every second.
    PS = ("$ErrorActionPreference='SilentlyContinue'; [Console]::Out.WriteLine('PID|'+$PID); [Console]::Out.Flush(); "
          "$vm=@(Get-Process vmwp | ForEach-Object {{ 'pid_'+$_.Id+'_' }}); for($i=0; $i -lt {n}; $i++){{ "
          "$c=Get-Counter -Counter '\\GPU Adapter Memory(*)\\Shared Usage','\\GPU Adapter Memory(*)\\Dedicated Usage',"
          "'\\GPU Process Memory(*)\\Shared Usage','\\GPU Process Memory(*)\\Dedicated Usage'; "
          "$t=$c.Timestamp.ToString('o'); foreach($s in $c.CounterSamples){{ $p=$s.Path; "
          "if($s.CookedValue -gt 0 -and ($p -like '*adapter memory*' -or ($vm | Where-Object {{ $p -like ('*'+$_+'*') }}))){{ "
          "[Console]::Out.WriteLine($t+'|'+$p+'|'+[math]::Round($s.CookedValue/1MB,1)) }} }}; [Console]::Out.Flush(); "
          "Start-Sleep -Milliseconds 500 }}")


def wsl_series(lines):
    """[(HH:MM:SS, adapter shared MB, adapter dedicated MB, WSL dedicated MB, WSL shared MB)], from WslSampler."""
    by_t = {}
    for line in lines:
        parts = line.split("|")
        if len(parts) != 3:
            continue
        t, path, mb = parts
        try:
            v = float(mb)
        except ValueError:
            continue
        s = by_t.setdefault(t[11:19], {"as": {}, "ad": {}, "vd": 0.0, "vs": 0.0})
        p = path.lower()
        if "gpu adapter memory" in p:
            luid = p.split("(")[1].split(")")[0]
            s["as" if p.endswith("shared usage") else "ad"][luid] = v
        elif p.endswith("dedicated usage"):
            s["vd"] += v
        else:
            s["vs"] += v
    return [(t, max(s["as"].values(), default=0), max(s["ad"].values(), default=0), round(s["vd"], 1),
             round(s["vs"], 1)) for t, s in sorted(by_t.items())]
MW = BIG / "model-weights"


def main():
    if os.environ.get("D3_TURN_INNER") != "1":
        os.execvpe(str(PERF / "runs" / "gpu_turn.sh"), [str(PERF / "runs" / "gpu_turn.sh"), str(BIG / "commit-gate.sh"), sys.executable,
                                               __file__, *sys.argv[1:]], {**os.environ, "D3_TURN_INNER": "1"})
    st = subprocess.run(["wsl-gpu", "studio"], capture_output=True, text=True).stdout.strip()
    print(f"{datetime.now():%H:%M:%S} {st}", flush=True)
    if "none active" not in st:
        print("the live studio is rendering: no turn", flush=True)
        sys.exit(3)
    args = sys.argv[1:]
    out = args[args.index("--out") + 1].replace("/sb/", str(BIG / "perf-sandbox") + "/", 1)
    cmd = ["docker", "run", "--rm", "--name", f"rs-{os.getpid()}", "--memory", "24g", "--ulimit", "core=0",
           "--cgroup-parent=studio.slice", "--cpu-shares", "8192", "--gpus", "all", "--network", "none",
           "--user", "1000:1000", "-v", f"{BIG / 'perf-sandbox'}:/sb", "-v", f"{PERF}:/perf:ro",
           "-v", f"{MW / 'fish-drama3'}:/data/share/folivox/engines/drama3-native-q3/weights:ro",
           "-v", f"{MW / 'whisper-large-v3-turbo'}:/data/cache/huggingface/hub/"
                 "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/local:ro",
           "-e", "FOLIVOX_NATIVE_THREADS=12", "-e", "HF_HUB_OFFLINE=1", "-e", "TMPDIR=/sb/tmp",
           "-e", "HOME=/sb/tmp", "-e", "XDG_CACHE_HOME=/sb/cache", "-e", "XDG_CONFIG_HOME=/sb/config",
           "-e", "NVIDIA_DRIVER_CAPABILITIES=compute,utility", "--entrypoint", "timeout", "homelab/folivox:fork",
           "-k", "10", "540", "/opt/folivox/bin/python", "-u", "/perf/audiocpp/drama3-resweep/d3_sweep.py", *args]
    win = WslSampler(os.path.expanduser("~/.config/homelab/win-ssh.env"), max_s=900)
    win.start()
    try:
        rc = subprocess.run(cmd).returncode
    finally:
        win.stop()
    series = wsl_series(win.lines)
    for p in sorted(Path(out).glob("*/result.json")):
        r = json.loads(p.read_text())
        if "windows" in r or "started" not in r:
            continue
        a = datetime.fromtimestamp(r["started"]).strftime("%H:%M:%S")
        b = datetime.fromtimestamp(r.get("ended", r["started"])).strftime("%H:%M:%S")
        sel = [s for s in series if a <= s[0] <= b]
        if sel:
            r["windows"] = {"shared_start_mb": sel[0][1], "shared_peak_mb": max(s[1] for s in sel),
                            "shared_growth_mb": round(max(s[1] for s in sel) - sel[0][1], 1),
                            "dedicated_peak_mb": max(s[2] for s in sel),
                            "wsl_dedicated_start_mb": sel[0][3], "wsl_dedicated_peak_mb": max(s[3] for s in sel),
                            "wsl_shared_start_mb": sel[0][4], "wsl_shared_peak_mb": max(s[4] for s in sel),
                            "wsl_total_peak_mb": max(s[3] + s[4] for s in sel),
                            "others_dedicated_mb": [min(s[2] - s[3] for s in sel), max(s[2] - s[3] for s in sel)],
                            "samples": len(sel), "series": sel}
            p.write_text(json.dumps(r, indent=1))
            w = r["windows"]
            print(f"{r['config']}: windows shared {w['shared_start_mb']} -> {w['shared_peak_mb']} MB "
                  f"(+{w['shared_growth_mb']}), dedicated peak {w['dedicated_peak_mb']} MB; WSL dedicated "
                  f"{w['wsl_dedicated_start_mb']} -> {w['wsl_dedicated_peak_mb']}, WSL shared {w['wsl_shared_start_mb']} "
                  f"-> {w['wsl_shared_peak_mb']}, WSL total peak {w['wsl_total_peak_mb']} MB; Windows programs "
                  f"{w['others_dedicated_mb'][0]}-{w['others_dedicated_mb'][1]} MB dedicated", flush=True)
    sys.exit(rc)


if __name__ == "__main__":
    main()
