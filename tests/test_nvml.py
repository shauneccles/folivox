"""Every GPU reading goes through one NVML session that stays open, and nothing starts nvidia-smi: on WSL each
short-lived NVML client (each nvidia-smi, each nvmlInit and nvmlShutdown pair) leaks 13 NVIDIA objects on the Windows
host (microsoft/WSL#42371), and the compose healthcheck's nvidia-smi every 30 s was the whole idle leak."""
from __future__ import annotations

import subprocess

import pytest
from starlette.testclient import TestClient

from folivox import bench, gpu
from folivox.tts import native_setup as ns


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    for fn in (ns.nvidia_info, ns.nvidia_memory_gb):
        fn.cache_clear()
    monkeypatch.setattr(gpu, "DRIVER_FILE", tmp_path / "no-proc-driver")
    yield
    for fn in (ns.nvidia_info, ns.nvidia_memory_gb):
        fn.cache_clear()


def every_gpu_reading():
    return (ns.nvidia_info(), ns.nvidia_memory_gb(), ns.nvidia_free_gb(), ns.visible_gpu(), gpu.driver_version(),
            bench.nvidia_used_mb(), bench.nvidia_cards())


def test_every_gpu_reading_uses_one_nvml_session_that_stays_open(fake_nvml):
    first = every_gpu_reading()
    for _ in range(3):
        ns.nvidia_info.cache_clear()
        ns.nvidia_memory_gb.cache_clear()
        assert every_gpu_reading() == first
    assert first == ((581, 8.6), 12.0, (12288 - 3000) / 1024, "NVIDIA GeForce RTX 3080 Ti (seen by the NVIDIA driver)",
                     "581.57", 3000, "NVIDIA GeForce RTX 3080 Ti 12.0 GB, driver 581.57")
    assert fake_nvml.calls.count("init") == 1 and "shutdown" not in fake_nvml.calls


def test_no_gpu_reading_starts_nvidia_smi(monkeypatch):
    started = []
    real = subprocess.run

    def run(cmd, *a, **kw):
        started.append(cmd)
        if cmd and str(cmd[0]).endswith("nvidia-smi"):
            return subprocess.CompletedProcess(cmd, 0, "581.57,8.6\n", "")
        return real(cmd, *a, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    every_gpu_reading()
    assert not [c for c in started if c and str(c[0]).endswith("nvidia-smi")]


def test_the_memory_of_the_card_asked_for(fake_nvml):
    fake_nvml.cards.append(("NVIDIA GeForce RTX 3060", 8192, 500))
    assert (ns.nvidia_memory_gb(), ns.nvidia_memory_gb(0), ns.nvidia_memory_gb(1), ns.nvidia_memory_gb(2)) == (
        12.0, 12.0, 8.0, None)
    assert bench.nvidia_used_mb() == 3500
    assert ns.visible_gpu() == "NVIDIA GeForce RTX 3080 Ti, NVIDIA GeForce RTX 3060 (seen by the NVIDIA driver)"


def test_a_failing_call_is_unknown_and_the_session_stays(fake_nvml):
    fake_nvml.nvmlDeviceGetCudaComputeCapability = lambda *a: 999
    assert ns.nvidia_info() is None
    assert ns.nvidia_memory_gb() == 12.0
    assert fake_nvml.calls.count("init") == 1 and "shutdown" not in fake_nvml.calls


def test_without_nvml_every_reading_is_unknown():
    assert every_gpu_reading()[:3] == (None, None, None)
    assert bench.nvidia_used_mb() is None and bench.nvidia_cards() is None


def health(tmp_path, monkeypatch, **env):
    from folivox.ui.app import create_app

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    r = TestClient(create_app(data_dir=tmp_path / "ui")).get("/healthz")
    return r.status_code, r.json()


def test_healthz_reports_the_gpu_from_the_studios_session(tmp_path, monkeypatch, fake_nvml):
    for _ in range(3):
        code, body = health(tmp_path, monkeypatch, FOLIVOX_HEALTH_GPU="1")
        assert code == 200 and body == {"ok": True, "gpu": {"checked": True, "ok": True,
                                                            "cards": ["NVIDIA GeForce RTX 3080 Ti"]}}
    assert fake_nvml.calls.count("init") == 1 and "shutdown" not in fake_nvml.calls


def test_healthz_says_gpu_lost_when_the_card_stops_answering(tmp_path, monkeypatch, fake_nvml):
    assert health(tmp_path, monkeypatch, FOLIVOX_HEALTH_GPU="1")[0] == 200
    fake_nvml.lost = True
    code, body = health(tmp_path, monkeypatch, FOLIVOX_HEALTH_GPU="1")
    assert code == 503 and body["ok"] is False and body["reason"].startswith("GPU_LOST: ")
    assert body["gpu"] == {"checked": True, "ok": False}


def test_healthz_says_gpu_lost_when_nvml_lists_no_card(tmp_path, monkeypatch, fake_nvml):
    fake_nvml.cards = []
    code, body = health(tmp_path, monkeypatch, FOLIVOX_HEALTH_GPU="1")
    assert code == 503 and body["reason"] == "GPU_LOST: NVML lists no GPU"


def test_healthz_on_a_cuda_studio_without_nvml_is_gpu_lost(tmp_path, monkeypatch):
    code, body = health(tmp_path, monkeypatch, FOLIVOX_NATIVE_SERVER="/opt/audiocpp/bin/audiocpp_server",
                        FOLIVOX_NATIVE_BACKEND="cuda")
    assert code == 503 and body["reason"].startswith("GPU_LOST: NVML could not be opened")


def test_healthz_skips_the_gpu_when_off_or_not_cuda(tmp_path, monkeypatch, fake_nvml):
    fake_nvml.lost = True
    assert health(tmp_path, monkeypatch, FOLIVOX_HEALTH_GPU="0") == (200, {"ok": True, "gpu": {"checked": False}})
    monkeypatch.delenv("FOLIVOX_HEALTH_GPU")
    code, body = health(tmp_path, monkeypatch, FOLIVOX_NATIVE_SERVER="/opt/audiocpp/bin/audiocpp_server",
                        FOLIVOX_NATIVE_BACKEND="cpu")
    assert (code, body) == (200, {"ok": True, "gpu": {"checked": False}})
