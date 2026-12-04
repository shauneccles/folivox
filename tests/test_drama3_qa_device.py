"""Where a Drama 3 render's QA recogniser runs (folivox.pipeline.qa_asr_options), 2026-12-04.

On the 12 GB RTX 3080 Ti, Whisper large-v3-turbo int8_float16 held 1.2-1.45 GB of the card beside Drama 3, about four
of its CPU expert layers (folivox-notes docs/perf/2026-12-04-drama3-vram). A Drama 3 render whose card cannot hold
Drama 3 whole now loads Whisper on the CPU with a few threads, and Drama 3's sizing no longer keeps room for it.
"""
from pathlib import Path

import pytest

from folivox import config
from folivox.pipeline import RenderOptions, qa_asr_options
from folivox.qa import asr
from folivox.tts import native_setup as ns


def _opts(**kw) -> RenderOptions:
    base = {"output": Path("b.m4b"), "tts": "fish-drama3", "tts_build": "drama3-native-q3"}
    return RenderOptions(**{**base, **kw})


@pytest.fixture
def card(monkeypatch):
    monkeypatch.delenv("FOLIVOX_DRAMA3_CPU_EXPERT_LAYERS", raising=False)
    monkeypatch.delenv("FOLIVOX_WHISPER_CPU_THREADS", raising=False)
    monkeypatch.delenv("FOLIVOX_WHISPER_COMPUTE", raising=False)
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr(config, "native_options", lambda: {})
    monkeypatch.setattr(ns, "server_backend", lambda backend="auto": "cuda")
    monkeypatch.setenv("FOLIVOX_NATIVE_THREADS", "16")  # the studio's server (homelab narrate_native_threads)
    monkeypatch.setattr("os.cpu_count", lambda: 24)  # the Ryzen 9 9900X: 12 cores, 24 logical CPUs
    monkeypatch.setattr("os.sched_getaffinity", lambda pid: set(range(24)), raising=False)
    monkeypatch.setattr(asr, "CGROUP_CPU_MAX", "/nonexistent/cpu.max")  # no container limit
    size = {"gb": 12.0}
    monkeypatch.setattr(ns, "nvidia_memory_gb", lambda index=None: size["gb"])
    return size


def test_a_drama3_render_on_a_12_gb_card_checks_its_takes_on_the_cpu(card):
    assert qa_asr_options(_opts()) == {"device": "cpu", "cpu_threads": asr.WHISPER_CPU_THREADS}


def test_the_thread_count_follows_the_setting(card, monkeypatch):
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "6")
    assert qa_asr_options(_opts()) == {"device": "cpu", "cpu_threads": 6}
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "0")  # unreadable: the default, and the log says so
    assert qa_asr_options(_opts()) == {"device": "cpu", "cpu_threads": 4}


def test_whisper_keeps_the_card_where_drama3_fits_whole_or_has_no_cpu_layers(card, monkeypatch):
    card["gb"] = 32.0
    assert qa_asr_options(_opts()) == {}
    card["gb"] = 12.0
    monkeypatch.setattr(config, "native_options", lambda: {"drama3_cpu_expert_layers": 0})
    assert qa_asr_options(_opts()) == {}
    card["gb"] = None  # no NVIDIA card: the recogniser's own choice
    monkeypatch.setattr(config, "native_options", lambda: {})
    assert qa_asr_options(_opts()) == {}


def test_other_readers_and_providers_are_unchanged(card):
    assert qa_asr_options(_opts(tts="fish-s2", tts_build="auto")) == {}
    assert qa_asr_options(_opts(tts="cosyvoice3", tts_build="auto")) == {}
    assert qa_asr_options(_opts(asr="openai")) == {}
    assert qa_asr_options(_opts(device="cpu")) == {"device": "cpu"}
    assert qa_asr_options(_opts(tts="cosyvoice3", device="cpu")) == {"device": "cpu"}


def test_the_threads_reach_the_cpu_model_only(monkeypatch):
    import sys
    import types

    from folivox import gpu

    loaded = []

    class FakeModel:
        def __init__(self, name, device, compute_type, **kw):
            loaded.append((device, compute_type, kw))

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(gpu, "pin_cudnn", lambda: None)
    monkeypatch.delenv("FOLIVOX_WHISPER_COMPUTE", raising=False)
    monkeypatch.setattr("sys.platform", "linux")
    asr.auto("en", device="cpu", cpu_threads=4)
    asr.FasterWhisper("en", device="cpu")
    asr.FasterWhisper("en", device="cuda", cpu_threads=4)
    assert loaded == [("cpu", "int8", {"cpu_threads": 4}), ("cpu", "int8", {}), ("cuda", "int8_float16", {})]


def test_the_default_thread_count_leaves_the_servers_threads_alone(card, monkeypatch):
    """Review M3 (2026-12-04): the checks' threads come out of the logical CPUs the server does not use, at most 4."""
    assert asr.whisper_cpu_threads() == 4  # 16 + 4 of 24
    monkeypatch.setenv("FOLIVOX_NATIVE_THREADS", "22")
    assert asr.whisper_cpu_threads() == 2
    monkeypatch.setenv("FOLIVOX_NATIVE_THREADS", "24")
    assert asr.whisper_cpu_threads() == 1  # never 0, never oversubscribing by 4
    monkeypatch.delenv("FOLIVOX_NATIVE_THREADS")
    assert asr.whisper_cpu_threads() == 4  # audio.cpp's own 4 leave 20
    monkeypatch.setattr("os.sched_getaffinity", lambda pid: set(range(6)), raising=False)
    assert asr.whisper_cpu_threads() == 2
    monkeypatch.delattr("os.sched_getaffinity", raising=False)
    monkeypatch.setattr("os.cpu_count", lambda: None)
    assert asr.whisper_cpu_threads() == asr.WHISPER_CPU_THREADS
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "8")
    assert asr.whisper_cpu_threads() == 8  # the setting wins


def test_a_server_on_another_backend_keeps_the_recognisers_own_choice(card, monkeypatch):
    """Review m4: Drama 3 is sized from the NVIDIA card's memory only on CUDA; on Vulkan Whisper keeps the card."""
    monkeypatch.setattr(ns, "server_backend", lambda backend="auto": "vulkan")
    assert qa_asr_options(_opts()) == {}


def test_a_bad_qa_setting_is_logged_and_the_default_used(tmp_path, monkeypatch, caplog):
    """Re-check n1 (2026-12-04): refused in preflight, a bad FOLIVOX_WHISPER_CPU_THREADS or FOLIVOX_WHISPER_COMPUTE
    stopped every QA render, even one whose recogniser never reads them; refused while loading, it turned the check
    off for the whole book. Now the log says so and the default is used: the CPU count, the card's int8_float16."""
    from folivox.audio import assemble
    from folivox.pipeline import Events, preflight

    monkeypatch.setattr(assemble, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setenv("FOLIVOX_NATIVE_THREADS", "16")
    monkeypatch.setattr("os.sched_getaffinity", lambda pid: set(range(24)), raising=False)
    monkeypatch.setattr(asr, "CGROUP_CPU_MAX", "/nonexistent/cpu.max")
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "four")
    monkeypatch.setenv("FOLIVOX_WHISPER_COMPUTE", "int4")
    preflight(RenderOptions(output=tmp_path / "b.m4b", lang="en"), Events())
    with caplog.at_level("WARNING", logger="folivox"):
        assert asr.whisper_cpu_threads() == 4
        assert asr.whisper_cuda_compute() == "int8_float16"
    said = " ".join(r.getMessage() for r in caplog.records)
    assert "FOLIVOX_WHISPER_CPU_THREADS" in said and "FOLIVOX_WHISPER_COMPUTE" in said


def test_the_cpu_count_respects_the_containers_limits(tmp_path, monkeypatch):
    """Re-check n3: os.cpu_count() counts the host's CPUs in a container pinned (affinity) or limited (cgroup v2
    cpu.max) to fewer, and the checks would take threads the container does not have."""
    monkeypatch.delenv("FOLIVOX_WHISPER_CPU_THREADS", raising=False)
    monkeypatch.delenv("FOLIVOX_NATIVE_THREADS", raising=False)
    monkeypatch.setattr("os.cpu_count", lambda: 24)
    monkeypatch.setattr("os.sched_getaffinity", lambda pid: set(range(8)), raising=False)
    cpu_max = tmp_path / "cpu.max"
    monkeypatch.setattr(asr, "CGROUP_CPU_MAX", str(cpu_max))
    assert asr.usable_cpus() == 8  # pinned to 8, no quota file
    cpu_max.write_text("max 100000\n")
    assert asr.usable_cpus() == 8  # no quota
    cpu_max.write_text("250000 100000\n")
    assert asr.usable_cpus() == 3  # 2.5 CPUs of quota, rounded up
    assert asr.whisper_cpu_threads() == 1  # audio.cpp's default 4 leave nothing: 1, never 0
