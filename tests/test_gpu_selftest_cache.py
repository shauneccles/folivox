"""The CUDA self-test's pass is kept on disk (folivox.gpu): a render reuses a pass of the same driver, GPU, CUDA, torch,
audio.cpp build, Folivox and image for a day, and runs the test again after any change, after a day, or after a CUDA
failure in a render. A failed test is never kept.

Each "render" below is a fresh process as far as the self-test is concerned (its in-process cache is cleared); the
probe (a child process that runs a convolution on the GPU) is replaced by a counter."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import types

import pytest

from folivox import gpu
from folivox.tts import weights


class Machine:
    def __init__(self):
        self.driver, self.uuid, self.passes, self.probes = "581.57", "GPU-1111", True, 0


@pytest.fixture
def machine(monkeypatch, tmp_path):
    m = Machine()
    monkeypatch.setattr(gpu, "vram_gb", lambda: 12.0)
    monkeypatch.setattr(gpu, "missing_arch", lambda: None)
    monkeypatch.setattr(gpu, "driver_version", lambda: m.driver)
    monkeypatch.setattr(gpu, "gpu_uuid", lambda: m.uuid)
    monkeypatch.setattr(gpu, "torch_versions", lambda: ("12.4", "2.5.1+cu124"), raising=False)
    real_run = subprocess.run

    def run(cmd, *a, **kw):
        if cmd[:2] == [sys.executable, "-c"] and "Conv2d" in cmd[2]:
            m.probes += 1
            return subprocess.CompletedProcess(cmd, 0 if m.passes else 1, "",
                                               "" if m.passes else "RuntimeError: CUDA error: unknown error")
        return real_run(cmd, *a, **kw)
    monkeypatch.setattr(gpu.subprocess, "run", run)
    gpu.cuda_skip_reason.cache_clear()
    yield m
    gpu.cuda_skip_reason.cache_clear()


def render(m):
    """One render's question, in a new process: may Whisper use CUDA?"""
    gpu.cuda_skip_reason.cache_clear()
    return gpu.whisper_device()


def kept():
    path = gpu.selftest_cache_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def test_a_fresh_pass_is_reused_by_the_next_render(machine):
    assert render(machine) == "cuda" and machine.probes == 1
    assert render(machine) == "cuda" and render(machine) == "cuda"
    assert machine.probes == 1  # one CUDA self-test process for three renders
    record = kept()
    assert record["key"]["driver"] == "581.57" and record["key"]["gpu"] == "GPU-1111"
    assert {"cuda", "torch", "audiocpp", "folivox", "image"} <= set(record["key"])
    assert [p.name for p in gpu.selftest_cache_path().parent.iterdir()] == ["gpu-selftest.json"]  # no part file left


def test_a_new_driver_runs_the_test_again(machine):
    render(machine)
    render(machine)
    machine.driver = "591.44"
    assert render(machine) == "cuda" and machine.probes == 2
    assert render(machine) == "cuda" and machine.probes == 2  # the new driver's pass is kept in its place
    assert kept()["key"]["driver"] == "591.44"


def test_another_gpu_runs_the_test_again(machine):
    render(machine)
    render(machine)
    machine.uuid = "GPU-2222"
    render(machine)
    assert machine.probes == 2 and kept()["key"]["gpu"] == "GPU-2222"


def test_a_pass_older_than_a_day_runs_the_test_again(machine, monkeypatch):
    render(machine)
    now = time.time()
    monkeypatch.setattr(gpu.time, "time", lambda: now + 23 * 3600)
    render(machine)
    assert machine.probes == 1  # 23 hours: still good
    monkeypatch.setattr(gpu.time, "time", lambda: now + 24 * 3600 + 1)
    render(machine)
    assert machine.probes == 2


def test_a_cuda_failure_in_a_render_drops_the_pass_and_the_cpu_takes_over(machine):
    render(machine)
    render(machine)
    machine.passes = False  # the GPU broke without the key changing
    gpu.selftest_failed()  # a render saw CUDA fail
    assert kept() is None
    assert gpu.whisper_device() == "cpu" and machine.probes == 2  # tested again, in this process too
    assert render(machine) == "cpu" and machine.probes == 3  # a failure is never kept
    assert kept() is None


def test_a_failing_test_drops_a_kept_pass(machine):
    render(machine)
    machine.driver, machine.passes = "591.44", False
    assert render(machine) == "cpu"
    assert kept() is None
    machine.driver, machine.passes = "581.57", True
    render(machine)
    render(machine)
    assert machine.probes == 3  # the old driver's pass was dropped: tested once more, then kept again


def test_without_a_driver_version_the_test_runs_every_time(machine):
    machine.driver = None
    render(machine)
    render(machine)
    assert machine.probes == 2 and kept() is None


def test_whisper_that_fails_on_cuda_drops_the_pass_and_loads_on_the_cpu(machine, monkeypatch):
    from folivox.qa import asr

    loads = []

    class WhisperModel:
        def __init__(self, model, device, compute_type):
            loads.append(device)
            if device == "cuda":
                raise RuntimeError("CUDA failed with error unknown error")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    monkeypatch.setattr(weights, "with_retries", lambda fn, what: fn())  # no download to retry
    render(machine)  # a pass is kept
    machine.passes = False  # ... and the GPU broke since
    gpu.cuda_skip_reason.cache_clear()  # a new render process
    model = asr.FasterWhisper("en")
    assert loads == ["cuda", "cpu"] and model.device == "cpu"
    assert machine.probes == 2 and kept() is None


def test_whisper_that_fails_on_cuda_when_cuda_still_passes_reports_its_error(machine, monkeypatch):
    from folivox.qa import asr

    class WhisperModel:
        def __init__(self, model, device, compute_type):
            raise RuntimeError("out of memory")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    monkeypatch.setattr(weights, "with_retries", lambda fn, what: fn())
    render(machine)
    gpu.cuda_skip_reason.cache_clear()
    with pytest.raises(RuntimeError, match="out of memory"):
        asr.FasterWhisper("en")
    assert machine.probes == 2 and kept() is not None  # tested again: CUDA passes, so the pass is kept again


def test_a_render_process_that_dies_before_giving_the_gpu_back_drops_the_pass(machine, tmp_path):
    from folivox.book import Book
    from folivox.pipeline import RenderOptions
    from folivox.ui.jobs import JobManager

    render(machine)
    assert kept() is not None
    manager = JobManager(process_target="render_fakes:crash")
    job = manager.start("render", "b", Book(title="t"), RenderOptions(output=tmp_path / "x.m4b",
                                                                       work_dir=tmp_path / "w"))
    end = time.time() + 30
    while job.state == "running" and time.time() < end:
        time.sleep(0.05)
    assert job.state == "error" and kept() is None


def test_a_render_process_that_dies_after_giving_the_gpu_back_keeps_the_pass(machine, tmp_path):
    from folivox.book import Book
    from folivox.pipeline import RenderOptions
    from folivox.ui.jobs import JobManager

    render(machine)
    manager = JobManager(process_target="render_fakes:crash_after_gpu_free")
    job = manager.start("render", "b", Book(title="t"), RenderOptions(output=tmp_path / "x.m4b",
                                                                       work_dir=tmp_path / "w"))
    end = time.time() + 30
    while job.state == "running" and time.time() < end:
        time.sleep(0.05)
    assert job.state == "error" and job.gpu_released
    assert kept() is not None  # its CPU part died: nothing says CUDA is broken


def test_the_driver_is_read_from_the_kernel_module_without_a_process(monkeypatch, tmp_path):
    def no_process(*a, **kw):
        raise AssertionError("no process may be started to read the driver version")
    monkeypatch.setattr(gpu.subprocess, "run", no_process)
    f = tmp_path / "version"
    monkeypatch.setattr(gpu, "DRIVER_FILE", f, raising=False)
    f.write_text("NVRM version: NVIDIA UNIX x86_64 Kernel Module  550.54.14  Thu Feb 22 01:44:30 UTC 2024\n"
                 "GCC version:  gcc version 12.2.0 (Debian 12.2.0-14)\n")
    assert gpu.driver_version() == "550.54.14"
    f.write_text("NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  560.35.03  Release Build\n")
    assert gpu.driver_version() == "560.35.03"
