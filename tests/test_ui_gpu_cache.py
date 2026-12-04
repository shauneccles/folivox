"""Listing voices must not ask the driver once per voice: the answer is kept for a minute, thread-safe."""
from __future__ import annotations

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


def asks(fake):
    return fake.calls.count("count") + fake.calls.count("driver")


def test_listing_voices_asks_the_driver_at_most_once(monkeypatch, tmp_path, fake_nvml):
    monkeypatch.setattr(ns, "platform_tag", lambda: "linux-x64")
    monkeypatch.setattr(config, "runtime", lambda requested=None: "auto")
    driver = fake_nvml.nvmlSystemGetDriverVersion
    monkeypatch.setattr(fake_nvml, "nvmlSystemGetDriverVersion",
                        lambda *a: (fake_nvml.calls.append("driver"), driver(*a))[1])
    owners = Owners(tmp_path / "owners.json")
    voices = [VoiceEntry(id=f"v{i}", name=f"V{i}", gender="f", lang="en", transcript="x", bundled=True,
                         path=Path(f"/data/{i}.wav")) for i in range(64)]
    for v in voices:
        voice_reason(v, "cosyvoice3", owners)
    assert fake_nvml.calls.count("driver") <= 1


def test_answer_is_kept_then_expires(monkeypatch, fake_nvml):
    seen = []
    driver = fake_nvml.nvmlSystemGetDriverVersion
    monkeypatch.setattr(fake_nvml, "nvmlSystemGetDriverVersion", lambda *a: (seen.append(1), driver(*a))[1])
    now = [1000.0]
    monkeypatch.setattr(ns.time, "monotonic", lambda: now[0])
    assert ns.nvidia_info() == (581, 8.6)
    assert ns.nvidia_info() == (581, 8.6)
    assert len(seen) == 1
    now[0] += ns.NVIDIA_TTL + 1
    ns.nvidia_info()
    assert len(seen) == 2


def test_one_reading_answers_every_device_and_every_spelling_of_the_index(fake_nvml):
    fake_nvml.cards = [("A", 8192, 0), ("B", 16384, 0)]
    # a Drama 3 render asked as nvidia_memory_gb() and as nvidia_memory_gb(None): two nvidia-smi calls on 2026-12-01
    assert ns.nvidia_memory_gb() == 8.0
    assert ns.nvidia_memory_gb(None) == 8.0
    assert ns.nvidia_memory_gb(0) == 8.0
    assert ns.nvidia_memory_gb(1) == 16.0
    assert ns.nvidia_memory_gb(2) is None
    assert fake_nvml.calls.count("count") == 1


def test_concurrent_callers_share_one_reading(monkeypatch, fake_nvml):
    seen = []
    driver = fake_nvml.nvmlSystemGetDriverVersion

    def slow(*a):
        seen.append(1)
        time.sleep(0.2)
        return driver(*a)

    monkeypatch.setattr(fake_nvml, "nvmlSystemGetDriverVersion", slow)
    results = []
    threads = [threading.Thread(target=lambda: results.append(ns.nvidia_info())) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(seen) == 1
    assert results == [(581, 8.6)] * 16
