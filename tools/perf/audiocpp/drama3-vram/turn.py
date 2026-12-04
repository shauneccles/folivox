#!/usr/bin/env python3
"""Host side of one Drama 3 VRAM GPU turn (2026-12-04), from drama3-cpu/turn.py (2026-12-03): the same locks, gate, studio
check and Windows samplers, plus --env NAME=VALUE (passed into the container) and the builds mounted from
$BIG_SCRATCH/audiocpp-src/d3v-bin (D3V_BIN). Below, the original description.

Host side of one Drama 3 re-sweep GPU turn (2026-12-03). Takes the three GPU locks in order (gpu_turn.sh), then
the commit gate, refuses to start while the live studio renders (wsl-gpu studio), samples Windows' GPU memory over
SSH (phase1.WinSampler) while a fresh container runs d3_sweep.py under timeout -k 10 540, and adds each config's
Windows shared/dedicated peaks and growth to its result.json. The container: the live studio image, --memory 24g,
--ulimit core=0, studio.slice, weights and Whisper from $BIG_SCRATCH/model-weights only, removed when it ends.

Usage: BIG_SCRATCH=... tools/perf/audiocpp/drama3-resweep/d3_turn.py --out /sb/results/rs-scan --fragments f002 l31:31 l27:27
(it re-runs itself under tools/perf/runs/gpu_turn.sh and $BIG_SCRATCH/commit-gate.sh unless W3_TURN_INNER=1; the gate takes --gpu: the locks come first, the gate checks memory only)
"""
import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PERF = HERE.parents[1]  # tools/perf, mounted as /perf
sys.path.insert(0, str(PERF / "bench"))
import phase1  # noqa: E402

BIG = Path(os.environ["BIG_SCRATCH"])
MW = BIG / "model-weights"


def main():
    if os.environ.get("D3V_TURN_INNER") != "1":
        # the brief's order (2026-12-04): the commit gate (--gpu: memory only) first, then the three locks, then the turn
        os.execvpe(str(BIG / "commit-gate.sh"), [str(BIG / "commit-gate.sh"), "--gpu", str(HERE / "gpu_turn.sh"),
                                                 sys.executable, __file__, *sys.argv[1:]],
                   {**os.environ, "D3V_TURN_INNER": "1"})
    st = subprocess.run(["wsl-gpu", "studio"], capture_output=True, text=True).stdout.strip()
    print(f"{datetime.now():%H:%M:%S} {st}", flush=True)
    if "none active" not in st:
        print("the live studio is rendering: no turn", flush=True)
        sys.exit(3)
    args = sys.argv[1:]
    SCRIPT = "../drama3-cpu/d3_cpu_sweep.py"
    extra_env = []
    while "--env" in args:
        i = args.index("--env")
        extra_env += ["-e", args[i + 1]]
        del args[i:i + 2]
    while "--vol" in args:  # another read-only mount, HOST:CONTAINER (the Folivox branch for d3_qa.py)
        i = args.index("--vol")
        extra_env += ["-v", args[i + 1] + ":ro"]
        del args[i:i + 2]
    if "--script" in args:
        i = args.index("--script")
        SCRIPT = args[i + 1]
        del args[i:i + 2]
    label, detail = "drama3-vram", ""
    for flag in ("--label", "--detail"):  # the NVRM ledger's row (nvrm-mark.sh), marked inside the gate and the locks
        if flag in args:
            i = args.index(flag)
            if flag == "--label":
                label = args[i + 1]
            else:
                detail = args[i + 1]
            del args[i:i + 2]
    out = args[args.index("--out") + 1].replace("/sb/", str(BIG / "perf-sandbox") + "/", 1)
    cmd = ["docker", "run", "--rm", "--name", f"d3v-{os.getpid()}", "--memory", "24g", "--ulimit", "core=0",
           "--cgroup-parent=studio.slice", "--cpu-shares", "8192", "--gpus", "all", "--network", "none",
           "--user", "1000:1000", "-v", f"{BIG / 'perf-sandbox'}:/sb", "-v", f"{PERF}:/perf:ro", "-v", f"{MW}:/mw:ro", "-v", f"{os.environ.get('D3V_BIN', str(BIG / 'audiocpp-src' / 'd3v-bin'))}:/w3bin:ro", *extra_env,
           "-v", f"{MW / 'fish-drama3'}:/data/share/folivox/engines/drama3-native-q3/weights:ro",
           "-v", f"{MW / 'whisper-large-v3-turbo'}:/data/cache/huggingface/hub/"
                 "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/local:ro",
           "-e", "FOLIVOX_NATIVE_THREADS=12", "-e", "HF_HUB_OFFLINE=1", "-e", "TMPDIR=/sb/tmp",
           "-e", "HOME=/sb/tmp", "-e", "XDG_CACHE_HOME=/sb/cache", "-e", "XDG_CONFIG_HOME=/sb/config",
           "-e", "NVIDIA_DRIVER_CAPABILITIES=compute,utility", "--entrypoint", "timeout", "homelab/folivox:fork",
           "-k", "10", "540", "/opt/folivox/bin/python", "-u", f"/perf/audiocpp/drama3-vram/{SCRIPT}", *args]
    commit = []
    stop_commit = threading.Event()

    def sample_commit():
        # Windows' committed memory in percent (the gate's measure) every 5 s, from powershell.exe in WSL
        ps = ("$o=Get-CimInstance Win32_OperatingSystem; [int](100*($o.TotalVirtualMemorySize-$o.FreeVirtualMemory)/"
              "$o.TotalVirtualMemorySize)")
        while not stop_commit.is_set():
            r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, text=True)
            if r.stdout.strip().isdigit():
                commit.append((datetime.now().strftime("%H:%M:%S"), int(r.stdout.strip())))
            stop_commit.wait(5)

    threading.Thread(target=sample_commit, daemon=True).start()
    win = phase1.WinSampler(os.path.expanduser("~/.config/homelab/win-ssh.env"), max_s=900)
    win.start()
    mark = str(BIG / "nvrm-mark.sh")
    subprocess.run([mark, label, "before", detail])
    rc = None
    try:
        rc = subprocess.run(cmd).returncode
    finally:
        # 124/137: the outer timeout -k 10 540 ended the container, perhaps inside a GPU call (the controller's rule)
        killed = rc in (124, 137)
        subprocess.run([mark, label, "after", ("TIMEOUT-KILL " if killed else "") + detail + f" rc={rc}"])
        if killed:
            print(f"{datetime.now():%H:%M:%S} TIMEOUT-KILL: the container hit the outer timeout (rc={rc})", flush=True)
        w = win.stop()
        stop_commit.set()
    series = w.get("series", [])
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
                            "dedicated_peak_mb": max(s[2] for s in sel), "samples": len(sel), "series": sel}
            cs = [c for c in commit if a <= c[0] <= b]
            if cs:
                r["windows"]["commit_pct_start"], r["windows"]["commit_pct_peak"] = cs[0][1], max(c[1] for c in cs)
                r["windows"]["commit_series"] = cs
            p.write_text(json.dumps(r, indent=1))
            print(f"{r['config']}: commit {r['windows'].get('commit_pct_start')} -> {r['windows'].get('commit_pct_peak')} %; windows shared {sel[0][1]} -> {r['windows']['shared_peak_mb']} MB "
                  f"(+{r['windows']['shared_growth_mb']}), dedicated peak {r['windows']['dedicated_peak_mb']} MB",
                  flush=True)
    sys.exit(rc)


if __name__ == "__main__":
    main()
