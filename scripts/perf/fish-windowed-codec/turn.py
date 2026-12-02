#!/usr/bin/env python3
"""One GPU turn for the wave-3 windowed-codec checks: run a list of jobs, one container each, in order.

Usage (under the three GPU locks, after the dmesg check; see turn.sh):
    turn.py PLAN.json OUT_DIR

Environment: WC_SRC, WC_WEIGHTS, and WC_BINS for the plans' bins folders (base, c1, c2, -m and -t builds).
PLAN.json: [{"name": ..., "bins": DIR, "exe": "audiocpp_cli"|"fish_codes_parity_probe", "args": [...], "win": bool}].
Each job's stdout+stderr goes to OUT_DIR/NAME.log; [TIMING] lines and, with "win", Windows' GPU shared-memory
growth (phase1.py's WinSampler over SSH, one sample a second) go to OUT_DIR/NAME.json. One NVML read of the card's
used memory is taken before each job (no polling); the jobs take their own NVML reads around the codec decode
(AUDIOCPP_MEAS_NVML, measurement-only patch).
"""
import importlib.util, json, os, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("phase1", HERE.parent / "phase1.py")
phase1 = importlib.util.module_from_spec(spec); spec.loader.exec_module(phase1)

SRC = os.environ["WC_SRC"]  # an audio.cpp checkout: assets/resources/b.wav is the reference voice
WEIGHTS = os.environ["WC_WEIGHTS"]  # model-weights folder: s2pro-q8/, fish-drama3/
INPUTS = str(HERE / "inputs")
IMAGE = "local/audiocpp-build:12.8-2404"
BRIDGE_FAIL = re.compile(r"create_process failed|did not find packet|iospace_region failed")


def dmesg_ok() -> bool:
    out = subprocess.run(["dmesg"], capture_output=True, text=True).stdout
    return not BRIDGE_FAIL.search(out)


TURN_BUDGET_S = 540  # every GPU process ends inside the locks: the turn stays under 10 minutes


def main():
    turn_start = time.time()
    plan = json.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    for job in plan:
        if not dmesg_ok():
            print("dmesg shows GPU bridge failures; stopping", flush=True); sys.exit(3)
        name = job["name"]
        left = int(TURN_BUDGET_S - (time.time() - turn_start))
        limit = min(job.get("timeout", 420), left)
        if limit < 60:
            print(f"{name}: skipped, {left} s left in the turn", flush=True); continue
        used_before = phase1.nvml_used_mib()
        cmd = ["docker", "run", "--rm", "--ulimit", "core=0", "--gpus", "all", "--memory", job.get("memory", "16g"), "--entrypoint", "", "-u", "1000:1000",
               "-e", "HOME=/tmp", "-e", "TMPDIR=/tmp", "-e", "AUDIOCPP_MEAS_NVML=1", "-e", "LD_LIBRARY_PATH=/bins",
               "-v", f"{SRC}:/src:ro", "-v", f"{os.path.expandvars(job['bins'])}:/bins:ro", "-v", f"{WEIGHTS}:/w:ro",
               "-v", f"{INPUTS}:/in:ro", "-v", f"{out}:/out", "-w", "/src", IMAGE,
               # the hard limit sits inside the container, on the GPU process itself
               "timeout", "-k", "10", str(limit), f"/bins/{job['exe']}", *job["args"]]
        win = phase1.WinSampler(os.path.expanduser("~/.config/homelab/win-ssh.env"), max_s=900) if job.get("win") else None
        if win:
            win.start(); time.sleep(4)  # three baseline samples
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=limit + 30)
        wall = time.time() - t0
        winres = win.stop() if win else None
        (out / f"{name}.log").write_text(p.stdout + p.stderr)
        timing = {}
        for line in (p.stdout + p.stderr).splitlines():
            m = re.match(r"\[TIMING[^\]]*\]\s+(\S+)\s+(\S+)", line)
            if m:
                timing.setdefault(m.group(1), []).append(float(m.group(2)) if re.match(r"^-?[0-9.eE+-]+$", m.group(2)) else m.group(2))
        res = {"name": name, "exit": p.returncode, "container_wall_s": round(wall, 2), "nvml_used_mib_before_job": used_before,
               "timing": timing, "win": winres, "job": job}
        (out / f"{name}.json").write_text(json.dumps(res, indent=1))
        codec = timing.get("fish_audio.codec_decode_ms") or timing.get("drama3.codec_ms")
        shared = (winres or {}).get("shared_growth_mb")
        print(f"{name}: exit={p.returncode} wall={wall:.1f}s codec_ms={codec} nvml={timing.get('meas.nvml_used_mib.before_codec')}->{timing.get('meas.nvml_used_mib.after_codec')} shared_growth_mb={shared}", flush=True)


if __name__ == "__main__":
    main()
