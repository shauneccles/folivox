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
    size = {"gb": 12.0}
    monkeypatch.setattr(ns, "nvidia_memory_gb", lambda index=None: size["gb"])
    return size


def test_a_drama3_render_on_a_12_gb_card_checks_its_takes_on_the_cpu(card):
    assert qa_asr_options(_opts()) == {"device": "cpu", "cpu_threads": asr.WHISPER_CPU_THREADS}


def test_the_thread_count_follows_the_setting(card, monkeypatch):
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "6")
    assert qa_asr_options(_opts()) == {"device": "cpu", "cpu_threads": 6}
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "0")
    with pytest.raises(ValueError, match="FOLIVOX_WHISPER_CPU_THREADS"):
        qa_asr_options(_opts())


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
