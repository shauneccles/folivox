"""Listing voices must not run nvidia-smi once per voice: the answer is kept for a minute, thread-safe."""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest

from folivox import config
from folivox.tts import native_setup as ns
from folivox.ui.capabilities import voice_reason
from folivox.ui.ownership import Owners
from folivox.voices import VoiceEntry


def clear():
    for fn in (ns.nvidia_info, ns.nvidia_memory_gb):
        fn.cache_clear() if hasattr(fn, "cache_clear") else None


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_HOME", str(tmp_path))
    config.load.cache_clear()
    clear()
    yield
    clear()
    config.load.cache_clear()


def fake_smi(monkeypatch, out="570.1,8.9\n", delay=0.0):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        time.sleep(delay)
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(ns.subprocess, "run", run)
    return calls


def test_listing_voices_runs_nvidia_smi_at_most_once(monkeypatch, tmp_path):
    calls = fake_smi(monkeypatch)
    monkeypatch.setattr(ns, "platform_tag", lambda: "linux-x64")
    monkeypatch.setattr(config, "runtime", lambda requested=None: "auto")
    owners = Owners(tmp_path / "owners.json")
    voices = [VoiceEntry(id=f"v{i}", name=f"V{i}", gender="f", lang="en", transcript="x", bundled=True,
                         path=Path(f"/data/{i}.wav")) for i in range(64)]
    for v in voices:
        voice_reason(v, "cosyvoice3", owners)
    smi = [c for c in calls if c and c[0] == "nvidia-smi"]
    assert len(smi) <= 1


def test_answer_is_kept_then_expires(monkeypatch):
    calls = fake_smi(monkeypatch)
    now = [1000.0]
    monkeypatch.setattr(ns.time, "monotonic", lambda: now[0])
    assert ns.nvidia_info() == (570, 8.9)
    assert ns.nvidia_info() == (570, 8.9)
    assert len(calls) == 1
    now[0] += ns.NVIDIA_TTL + 1
    ns.nvidia_info()
    assert len(calls) == 2


def test_one_call_answers_every_device_and_every_spelling_of_the_index(monkeypatch):
    calls = fake_smi(monkeypatch, out="8192\n16384\n")
    # a Drama 3 render asked as nvidia_memory_gb() and as nvidia_memory_gb(None): two nvidia-smi calls on 2026-12-01
    assert ns.nvidia_memory_gb() == 8.0
    assert ns.nvidia_memory_gb(None) == 8.0
    assert ns.nvidia_memory_gb(0) == 8.0
    assert ns.nvidia_memory_gb(1) == 16.0
    assert ns.nvidia_memory_gb(2) is None
    assert len(calls) == 1


def test_concurrent_callers_share_one_call(monkeypatch):
    calls = fake_smi(monkeypatch, delay=0.2)
    results = []
    threads = [threading.Thread(target=lambda: results.append(ns.nvidia_info())) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert results == [(570, 8.9)] * 16
