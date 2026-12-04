"""tools/perf/bench/bench_pipeline.py reads what a render records (folivox.timing) and sums up its repeats."""

import importlib.util
import json
from pathlib import Path

from folivox import timing
from folivox.journal import Journal, Take

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "perf" / "bench" / "bench_pipeline.py"


def load():
    spec = importlib.util.spec_from_file_location("bench_pipeline", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_with(synth):
    now = [0.0]
    t = timing.Timings(clock=lambda: now[0])
    t.add("model_load", 0.0, 2.0)
    t.add("synth", 2.0, 2.0 + synth)
    t.fragment(synth, 0.0, 30.0, 1)
    now[0] = 2.0 + synth + 1.0
    t.stop()
    return t.summary()


def test_the_bench_reads_a_journals_runs_and_takes_the_median(tmp_path):
    bench = load()
    runs = []
    for i, synth in enumerate((5.0, 9.0, 6.0)):
        work = tmp_path / f"r{i}" / "work"
        j = Journal(work / "Book.folivox")
        j.add_run(0.0, "render", "done", run_with(synth))
        j.close()
        runs.append({"exit": 0, "host_wall": 10.0 + synth, **bench.read_journal(work)})
    s = bench.summarize(runs)
    assert s["stages"]["synth"] == {"median": 6.0, "min": 5.0, "max": 9.0}
    assert s["stages"]["model_load"]["median"] == 2.0 and s["stages"]["idle"]["median"] == 1.0
    assert s["rtf"]["median"] == round(9.0 / 30.0, 4) and s["host_wall_median"] == 16.0
    json.dumps(s)  # written to the results file


def test_a_journal_from_before_the_timings_still_gives_rtf(tmp_path):
    bench = load()
    work = tmp_path / "work"
    j = Journal(work / "Book.folivox")
    j.db.execute("DROP TABLE runs")
    j.record(Take("k1", 20.0, None, None, 1, 4.0))
    j.record(Take("k2", 10.0, None, None, 2, 3.0))
    j.close()
    got = bench.read_journal(work)
    assert got == {"takes_only": {"fragments": 2, "audio": 30.0, "synth_seconds": 7.0, "takes": 3}}
    s = bench.summarize([{"exit": 0, "host_wall": 15.0, **got}])
    assert s["rtf"]["median"] == 0.5



# dmesg as it read on am5 on 2026-12-01: escape -22 is routine noise after every boot; the last two lines are the
# incident (a CUDA process killed mid-call at 00:15 UTC, then no process could open the GPU from 00:19).
HEALTHY = """[Tue Dec  1 11:47:02 2026] misc dxg: dxgk: dxgkio_query_adapter_info: Ioctl failed: -2
[Tue Dec  1 11:47:02 2026] misc dxg: dxgk: dxgkio_escape: Ioctl failed: -22
"""
BROKEN = HEALTHY + """[Tue Dec  1 11:15:47 2026] misc dxg: dxgk: process_completion_packet: did not find packet to complete
[Tue Dec  1 11:19:24 2026] misc dxg: dxgk: dxgvmb_send_create_process: create_process failed -75
"""


def test_routine_dxg_noise_is_not_a_gpu_fault_but_the_incidents_lines_are():
    bench = load()
    assert bench.gpu_fault(HEALTHY) is None
    why = bench.gpu_fault(BROKEN)
    assert why.startswith("2 dxg fault(s)") and "create_process failed -75" in why


def test_the_bench_renders_nothing_once_the_gpu_bridge_is_broken(tmp_path, monkeypatch):
    bench = load()
    rendered = []
    monkeypatch.setattr(bench, "gpu_fault", lambda dmesg=None: bench.DXG_FAULTS[0])
    monkeypatch.setattr(bench, "prepare", lambda sb: None)
    monkeypatch.setattr(bench, "ensure_container", lambda *a: None)
    monkeypatch.setattr(bench, "studio_busy", lambda *a: None)
    monkeypatch.setattr(bench, "render", lambda *a, **k: rendered.append(a))
    monkeypatch.setattr(bench, "free_gpu", lambda name: rendered.append(("free", name)))
    monkeypatch.setattr("sys.argv", ["bench", "--sandbox", str(tmp_path), "--lock", str(tmp_path / "lock")])
    assert bench.main() == 2
    assert rendered == []


def test_the_profile_never_stops_the_render_mid_gpu_call(tmp_path, monkeypatch):
    bench = load()
    seen = []

    def fake_sh(cmd, check=True, **kw):
        seen.append(cmd)
        return bench.subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(bench, "sh", fake_sh)
    a = bench.argparse.Namespace(sandbox=tmp_path, voice="/v", voice_text_file=None, qa=True, chapters=None)
    bench.render("box", tmp_path / "runs" / "x", "cosyvoice3", a, profile="/sb/tools/bin/py-spy")
    line = next(c for c in seen if c[:2] == ["docker", "exec"])[-1]
    assert "py-spy record --nonblocking" in line and "--native" not in line


def test_the_bench_counts_the_nvidia_smi_calls_a_render_makes(tmp_path, monkeypatch):
    bench = load()
    bench.prepare(tmp_path)
    shim = (tmp_path / "tools" / "shim" / "nvidia-smi")
    assert shim.stat().st_mode & 0o111 and "FOLIVOX_SMI_LOG" in shim.read_text()
    run_dir = tmp_path / "runs" / "x"
    seen = []

    def fake_sh(cmd, check=True, **kw):  # the render: three nvidia-smi calls through the shim's log
        seen.append(cmd)
        if cmd[:2] == ["docker", "exec"]:
            (run_dir / "nvidia-smi.log").write_text("1.0 -L\n2.0 --query-gpu=memory.total\n3.0 -L\n")
        return bench.subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(bench, "sh", fake_sh)
    a = bench.argparse.Namespace(sandbox=tmp_path, voice="/v", voice_text_file=None, qa=True, chapters=None)
    r = bench.render("box", run_dir, "cosyvoice3", a)
    assert r["nvidia_smi_calls"] == 3
    assert "PATH=/sb/tools/shim:$PATH" in seen[-1][-1]
    assert bench.summarize([{**r, "exit": 0}])["nvidia_smi_calls"]["median"] == 3


def test_finding_and_stopping_a_leftover_process_without_ps(tmp_path):
    import subprocess
    import sys

    bench = load()
    marker = f"audiocpp_server-standin-{tmp_path.name}"
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", marker])
    try:
        def run(pattern, *term):
            return subprocess.run([sys.executable, "-c", bench.FIND, pattern, *term], capture_output=True,
                                  text=True, check=True).stdout.splitlines()

        assert [line.split()[0] for line in run(marker)] == [str(proc.pid)]
        assert run(marker + "-nothing") == []
        run(marker, "term")
        assert proc.wait(timeout=10) == -15  # SIGTERM, never SIGKILL
    finally:
        proc.kill()


def test_the_bench_holds_every_gpu_lock_in_order_and_gives_them_back(tmp_path):
    import fcntl
    import os

    bench = load()
    first, second = tmp_path / "homelab" / "hs-decide-gpu.lock", tmp_path / "perf-gpu.lock"

    def held(path):  # another process's view: can it take the lock now?
        fd = os.open(path, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True
        finally:
            os.close(fd)

    lock = bench.GpuLock(f"{first},{second}")
    with lock:
        assert lock.paths == [str(first), str(second)]
        assert held(first) and held(second)
    assert not held(first) and not held(second)


def test_the_default_lock_is_the_perf_folders(monkeypatch, tmp_path):
    """tools/perf takes one lock unless --lock names more (a machine-wide one first, where other GPU users take it)."""
    bench = load()
    seen = {}
    monkeypatch.setenv("FOLIVOX_PERF_DIR", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["bench", "--compare", "a", "b"])
    monkeypatch.setattr(bench, "compare", lambda *a: "")
    real = bench.argparse.ArgumentParser.parse_args

    def capture(self, *a, **k):
        ns = real(self, *a, **k)
        seen["lock"] = ns.lock
        return ns

    monkeypatch.setattr(bench.argparse.ArgumentParser, "parse_args", capture)
    bench.main()
    assert seen["lock"].split(",") == [str(tmp_path / "perf-gpu.lock")]


def test_py_spy_is_installed_from_the_host_since_the_image_has_no_pip(tmp_path, monkeypatch):
    bench = load()
    seen = []
    monkeypatch.setattr(bench, "sh", lambda cmd, check=True, **kw: seen.append(cmd))
    assert bench.ensure_pyspy(tmp_path) == "/sb/tools/bin/py-spy"
    assert seen == [["uv", "pip", "install", "-q", "--target", str(tmp_path / "tools"), "py-spy"]]
    (tmp_path / "tools" / "bin").mkdir(parents=True)
    (tmp_path / "tools" / "bin" / "py-spy").write_text("")
    bench.ensure_pyspy(tmp_path)
    assert len(seen) == 1  # already there: nothing installed
