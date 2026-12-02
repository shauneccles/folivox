"""Smoke and behaviour tests for the perf tooling under scripts/perf (CPU only, no GPU, no studio, no network).

    uv run pytest scripts/perf/tests -q

Not in the default test run (pyproject's testpaths is tests/): these scripts are bench tooling, not Folivox.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import importlib.util
import json
import os
import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

import pytest

PERF = Path(__file__).resolve().parents[1]
ROOT = PERF.parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}

# In-container helpers with no CLI of their own, and benches of code that is not on this branch yet (perf-pipeline's
# warm servers and single encode): they are byte-compiled only.
NO_HELP = {"audiocpp/sigterm/post.py", "audiocpp/sigterm/ready.py",
           "bench/bench_warm.py", "bench/prove_single_encode.py"}
TOOLS = sorted(str(p.relative_to(PERF)) for p in PERF.rglob("*.py") if "tests" not in p.parts)
SHELL = sorted(str(p.relative_to(PERF)) for p in PERF.rglob("*.sh"))


def run(*args: str, env: dict | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([*args], capture_output=True, text=True, env=env or ENV, cwd=cwd, timeout=120)


@pytest.mark.parametrize("tool", TOOLS)
def test_python_tool_compiles_and_shows_help(tool):
    path = PERF / tool
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
    if tool in NO_HELP:
        return
    r = run(sys.executable, str(path), "--help")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip()


@pytest.mark.parametrize("script", SHELL)
def test_shell_script_parses(script):
    r = run("bash", "-n", str(PERF / script))
    assert r.returncode == 0, r.stderr


def test_no_personal_or_session_paths():
    bad = ("/home/", "claude-scratch", "/tmp/claude", "/mnt/c/Users")
    hits = [f"{p.relative_to(PERF)}: {b}" for p in PERF.rglob("*") if p.is_file() and p.suffix != ".pyc"
            and p.name != "test_perf_tools.py" for b in bad if b in p.read_text(encoding="utf-8", errors="replace")]
    assert hits == []


def test_phase1_lists_its_experiments_without_a_gpu():
    r = run(sys.executable, str(PERF / "bench/phase1.py"), "list")
    assert r.returncode == 0, r.stderr
    rows = [line.split(" ", 2) for line in r.stdout.splitlines()]
    assert ["c", "cv-f16", "--engine cosyvoice3"] in rows
    assert {row[0] for row in rows} >= {"a", "b", "c"}


def test_phase1_refuses_to_run_without_the_studio_guard(tmp_path):
    env = {**ENV, "FOLIVOX_PERF_DIR": str(tmp_path)}
    env.pop("FOLIVOX_JOBS_HEADER", None)
    r = run(sys.executable, str(PERF / "bench/phase1.py"), "exp", "c", env=env)
    assert r.returncode != 0
    assert "--jobs-header" in r.stderr


def write_codes(d: Path, rows: list[list[int]], wav: bytes) -> Path:
    (d / "wav").mkdir(parents=True)
    (d / "codes.txt").write_text("".join(" ".join(map(str, r)) + "\n" for r in rows))
    (d / "wav" / "f01.wav").write_bytes(wav)
    return d


def test_s2_token_check_passes_identical_codes_and_fails_a_changed_one(tmp_path):
    rows = [[2, 11, 12, 13, 14], [1, 21, 22]]
    ref = write_codes(tmp_path / "ref", rows, b"RIFF-a")
    same = write_codes(tmp_path / "same", rows, b"RIFF-a")
    other = write_codes(tmp_path / "other", [rows[0], [1, 21, 99]], b"RIFF-b")
    tool = str(PERF / "audiocpp/s2_token_check.py")
    ok = run(sys.executable, tool, str(ref), str(same))
    assert ok.returncode == 0 and "IDENTICAL" in ok.stdout and "bit-identical 1/1" in ok.stdout
    bad = run(sys.executable, tool, str(ref), str(other))
    assert bad.returncode == 1 and "DIFFERENT" in bad.stdout and "first differing call 1" in bad.stdout


def results_block(data: bytes) -> list[str]:
    """What qa-eval.dstack.yml prints at the end of a run."""
    blob = base64.b64encode(gzip.compress(data, mtime=0)).decode()
    return [f"==QA-EVAL-RESULTS-BEGIN bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}==",
            *(blob[i:i + 76] for i in range(0, len(blob), 76)), "==QA-EVAL-RESULTS-END=="]


def test_decode_results_round_trips_a_run_log_and_rejects_a_missing_page(tmp_path):
    data = json.dumps({"takes": [{"id": f"t{i}", "hyp": "a wolf " * 40} for i in range(30)]}).encode()
    lines = ["setup ...", *results_block(data), "done"]
    pages = [{"lines": [line + "\n" for line in lines[:5]]}, {"lines": [line + "\n" for line in lines[5:]]}]
    (tmp_path / "logs.json").write_text(json.dumps(pages))
    tool = str(PERF / "dstack/decode_results.py")
    r = run(sys.executable, tool, str(tmp_path / "logs.json"), "--out", str(tmp_path / "out.json"))
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "out.json").read_bytes() == data
    (tmp_path / "short.txt").write_text("\n".join(lines[:3] + lines[4:]))
    r = run(sys.executable, tool, str(tmp_path / "short.txt"), "--out", str(tmp_path / "x.json"))
    assert r.returncode == 1 and "missing or misordered" in r.stderr


def gguf(path: Path) -> Path:
    def s(text: str) -> bytes:
        b = text.encode()
        return struct.pack("<Q", len(b)) + b
    kv = s("general.architecture") + struct.pack("<I", 8) + s("fish")
    kv += s("fish.block_count") + struct.pack("<II", 4, 36)
    tensor = s("blk.0.attn_q.weight") + struct.pack("<I", 2) + struct.pack("<QQ", 2048, 512) + struct.pack("<IQ", 8, 0)
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 1, 2) + kv + tensor)
    return path


def test_gguf_list_reads_keys_and_tensors(tmp_path):
    r = run(sys.executable, str(PERF / "audiocpp/gguf_list.py"), str(gguf(tmp_path / "m.gguf")))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["KV general.architecture fish", "KV fish.block_count 36",
                                     "T blk.0.attn_q.weight (2048, 512) Q8_0"]


def test_nsys_s2_steps_reads_one_fast_step_between_top_k_launches(tmp_path):
    db = sqlite3.connect(tmp_path / "r.sqlite")
    db.execute("create table StringIds (id integer, value text)")
    db.executemany("insert into StringIds values (?, ?)", [(1, "exact_topk_kernel"), (2, "mul_mat_vec"), (3, "add")])
    db.execute("create table CUPTI_ACTIVITY_KIND_KERNEL "
               "(start, end, shortName, gridX, gridY, gridZ, blockX, blockY, blockZ)")
    t, rows = 0, []

    def kernel(name, dur):
        nonlocal t  # noqa: F824
        rows.append((t, t + dur, name, 1, 1, 1, 32, 1, 1))
        t += dur + 1

    for _frame in range(3):  # each frame: a slow step (over 1,000 kernels), then fast steps: top-k, 2 matmuls, an add
        kernel(1, 5)
        for _ in range(1200):
            kernel(3, 2)
        for _ in range(4):
            kernel(1, 5)
            kernel(2, 20)
            kernel(2, 20)
            kernel(3, 2)
    db.executemany("insert into CUPTI_ACTIVITY_KIND_KERNEL values (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    db.execute("create table CUPTI_ACTIVITY_KIND_MEMCPY (start, end, bytes, copyKind)")
    db.commit()
    r = run(sys.executable, str(PERF / "audiocpp/nsys_s2_steps.py"), str(tmp_path / "r.sqlite"))
    assert r.returncode == 0, r.stderr
    assert "fast step" in r.stdout and "mul_mat_vec" in r.stdout


@pytest.fixture
def fake_studio(tmp_path):
    """curl and docker stand-ins: STUDIO_JOBS is the job list curl returns, STUDIO_TOP what docker top prints."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "curl").write_text('#!/bin/sh\nprintf "%s" "$STUDIO_JOBS"\n')
    (bin_ / "docker").write_text('#!/bin/sh\nprintf "%s\\n" "$STUDIO_TOP"\n')
    for f in bin_.iterdir():
        f.chmod(0o755)
    (tmp_path / "hdr").write_text("x-folivox-token: test\n")
    return {**ENV, "PATH": f"{bin_}:{os.environ['PATH']}", "FOLIVOX_PERF_DIR": str(tmp_path),
            "STUDIO_TOP": "PID ARGS\n1 python -m folivox.ui"}


@pytest.mark.parametrize("jobs, top, hold, code", [
    ({"jobs": [{"state": "done"}, {"state": "cancelled"}]}, None, False, 0),
    ({"jobs": [{"state": "done"}, {"state": "rendering"}]}, None, False, 1),
    ({"jobs": []}, "PID ARGS\n9 /data/share/folivox/native/bin/audiocpp_server --port 1", False, 1),
    ({"jobs": []}, None, True, 1),
])
def test_studio_guard(fake_studio, tmp_path, jobs, top, hold, code):
    env = {**fake_studio, "STUDIO_JOBS": json.dumps(jobs)}
    if top:
        env["STUDIO_TOP"] = top
    if hold:
        (tmp_path / "HOLD").touch()
    r = run("sh", str(PERF / "gpu/guard.sh"), str(tmp_path / "hdr"), env=env)
    assert r.returncode == code, r.stdout + r.stderr
    assert "test" not in r.stdout + r.stderr  # the token is never printed


# .wslconfig's memory=64GB on the AM5: a container allowed this much can take every byte WSL has.
WSL_BYTES = 64 * 2**30
UNITS = {"b": 1, "k": 2**10, "m": 2**20, "g": 2**30}


@pytest.fixture
def docker_calls(tmp_path, monkeypatch):
    """A docker stand-in that knows no container (ps lists none, inspect fails) and writes each call's arguments to
    a log, one call a line, tab-separated. Returns a reader of the docker run calls' --memory in bytes (None: none)."""
    bin_ = tmp_path / "docker-bin"
    bin_.mkdir()
    log = tmp_path / "docker.log"
    (bin_ / "docker").write_text('#!/bin/sh\nIFS="$(printf \'\\t\')"\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\n'
                                 '[ "$1" = inspect ] && exit 1\nexit 0\n')
    (bin_ / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    monkeypatch.setenv("DOCKER_LOG", str(log))

    def limits() -> list[int | None]:
        out = []
        for args in (line.split("\t") for line in log.read_text().splitlines()):
            if args[0] != "run":
                continue
            given = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("--memory", "-m")]
            given += [a.split("=", 1)[1] for a in args if a.startswith("--memory=")]
            out.append(int(given[0][:-1]) * UNITS[given[0][-1].lower()] if given else None)
        return out
    return limits


def start_audiocpp_sandbox(tmp_path):
    return run("bash", str(PERF / "audiocpp/audiocpp_sandbox.sh"), str(tmp_path / "sb"), env=dict(os.environ))


def start_sigterm_repro(tmp_path):
    (tmp_path / "hdr").write_text("x-folivox-token: test\n")
    env = {**os.environ, "REPRO_DIR": str(tmp_path / "repro"), "FOLIVOX_JOBS_HEADER": str(tmp_path / "hdr")}
    return run("bash", str(PERF / "audiocpp/sigterm/batch.sh"), env=env)


def start_pipeline_sandbox(tmp_path):
    spec = importlib.util.spec_from_file_location("bench_pipeline", PERF / "bench/bench_pipeline.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    bench.ensure_container("perf-observe-test", "homelab/folivox:fork", tmp_path / "sb", ROOT)
    return subprocess.CompletedProcess([], 0, "", "")


@pytest.mark.parametrize("start", [start_audiocpp_sandbox, start_sigterm_repro, start_pipeline_sandbox])
def test_a_sandbox_starts_under_a_memory_limit_below_wsls(docker_calls, tmp_path, start):
    """Each sandbox an audio.cpp server runs in is started with a limit under WSL's whole memory. On 2026-12-02 the
    perf-sandbox (the recipe in README.md) held 13.3 GB with none (docker stats: limit 62.79 GiB, all of WSL) while
    the Windows host reached 98% commit."""
    r = start(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    limits = docker_calls()
    assert limits, "no docker run"
    assert all(limit is not None and limit < WSL_BYTES for limit in limits), limits
