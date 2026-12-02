"""VoxCPM2: the catalogue entry, the engine's capabilities, and what its text is made of (owner decision 2026-12-03,
the deeper trial in folivox-notes docs/perf/2026-12-02-model-trials)."""
from types import SimpleNamespace

import pytest

from folivox.book import Block, BlockKind, Chapter
from folivox.text.chunk import ChunkOptions, plan_chapter
from folivox.text.pronounce import Lexicon

# The deeper trial's fragments VoxCPM2 read short on every seed: the words in parentheses (f012) and after the
# sentence's last dash (f112, f133) were left out.
F012 = ("One night—it was on the twentieth of March, eighteen eighty-eight—I was returning from a journey to a patient "
        "(for I had now returned to civil practice), when my way led me through Baker Street.")
F112 = "I was mad—insane."
F133 = "Rather than I should marry another woman, there are no lengths to which she would not go—none."


def lexicon(tmp_path, text):
    f = tmp_path / "book.pronounce.txt"
    f.write_text(text, encoding="utf-8")
    return Lexicon.load([f])


def options(tts, pronounce=()):
    from folivox.pipeline import RenderOptions

    return RenderOptions(output=None, tts=tts, pronounce=list(pronounce))


# ------------------------------------------------------------------ catalogue


def test_the_catalog_pins_voxcpm2s_weights():
    from folivox.tts import native_setup

    w = native_setup.load().models["voxcpm2"]["q8_0"]
    assert (w.repo, w.revision, w.path) == ("audio-cpp/audio.cpp-gguf", "6ce7ba8b319aa35d385a9481d69fc03de14ac72f",
                                           "VoxCPM2-GGUF/voxcpm2-q8_0.gguf")
    assert (w.size, w.sha256) == (2955007488, "8df1faf274e1bdeedef1fd9ddd6aba6632536f66f2e080991d2352af35ceef72")
    assert native_setup.load().weights["q8_0"].model == "cosyvoice3"  # CosyVoice 3's own entry is unchanged


def test_an_install_plans_voxcpm2s_model_by_name(tmp_path, monkeypatch):
    from folivox.tts import native_setup

    monkeypatch.setenv("FOLIVOX_NATIVE_HOME", str(tmp_path))
    monkeypatch.setattr(native_setup, "root", lambda: tmp_path)
    p = native_setup.plan("q8_0", model="voxcpm2")
    assert (p.weights.model, p.weights.key) == ("voxcpm2", "q8_0")
    assert any(line.startswith("VoxCPM2 model (q8_0): 3.0 GB from huggingface.co/audio-cpp/audio.cpp-gguf")
               for line in p.lines)
    with pytest.raises(native_setup.NativeError):
        native_setup.plan("f32", model="voxcpm2")  # only q8_0 is pinned


def test_guests_may_use_voxcpm2_without_accepting_a_licence():
    from folivox.tts import builds

    assert builds.guest_class("voxcpm2") == "guest-usable"
    assert builds.guest_terms("voxcpm2") is None
    assert not builds.is_fish_engine("voxcpm2")


def test_the_engine_says_its_rates_and_the_picker_its_line():
    from folivox.tts import ENGINES
    from folivox.tts.voxcpm2 import VoxCPM2Engine
    from folivox.ui.capabilities import engine_caps

    assert "voxcpm2" in ENGINES.names()
    assert (VoxCPM2Engine.sample_rate, VoxCPM2Engine.reference_rate) == (48000, 44100)
    caps = engine_caps("voxcpm2")
    assert caps.label == "VoxCPM2 — free, on the studio's computer" and caps.about
    assert caps.local and not caps.paid and caps.quality_check and caps.speed and not caps.device
    assert caps.attribution is None
    assert "public" not in caps.voice_kinds  # a public figure's voice reads only with CosyVoice 3


def test_a_clip_sends_voxcpm2_its_reference_at_441_khz(tmp_path, monkeypatch):
    import numpy as np

    from folivox.tts import native
    from folivox.ui import cliplane

    rates = []
    monkeypatch.setattr(native, "reference_wav", lambda voice, rate=24000: rates.append(rate) or voice.wav)
    server = SimpleNamespace(speech=lambda *a: (np.zeros(4800, dtype=np.float32), 48000))
    voice = SimpleNamespace(id="v", wav=tmp_path / "v.wav", transcript="t")
    _, sr = cliplane.synthesize_native(server, "voxcpm2", "Hello.", voice, 1, 1.0, tmp_path)
    cliplane.synthesize_native(server, "cosyvoice3", "Hello.", voice, 1, 1.0, tmp_path)
    assert rates == [44100, 24000] and sr == 48000


# ------------------------------------------------------------------ pronunciation by capability


def test_pronunciation_goes_by_what_the_engine_takes_not_its_name(tmp_path):
    from folivox.pipeline import chunk_options

    for reader in ("voxcpm2", "a-plugin-reader"):  # neither says it takes phonemes: no CosyVoice 3 tokens
        copts = chunk_options(options(reader), None, "en")
        assert (copts.local_engine, copts.phoneme_tags) == (False, False), reader
    from folivox.pipeline import pronunciation_input

    assert pronunciation_input("cosyvoice3") == "phonemes"
    assert pronunciation_input("fish-s2") == "phoneme_tags"
    assert pronunciation_input("fish-drama3") == "respelling"
    assert pronunciation_input("voxcpm2") == "respelling"
    assert pronunciation_input("a-plugin-reader") == "respelling"  # one that does not say gets no markup
    copts = chunk_options(options("voxcpm2"), None, "en")
    assert not copts.local_engine and not copts.phoneme_tags
    assert chunk_options(options("cosyvoice3"), None, "en").local_engine


def test_voxcpm2_reads_respellings_never_phoneme_tokens(tmp_path):
    from folivox.pipeline import chunk_options

    lex = lexicon(tmp_path, "Kvothe = /K W OW1 TH/ | Quothe\nEbrokh = /EH B R AA1 K/\n")
    copts = chunk_options(options("voxcpm2"), None, "en")
    copts.lexicon = lex
    (c,) = plan_chapter(Chapter("c", [Block(BlockKind.PARAGRAPH, "Kvothe saw Ebrokh.")]), copts)
    assert c.text == "Quothe saw Eh-brahk."  # Ebrokh, given only as phonemes, is respelled from them
    assert c.source == "Quothe saw Ebrokh."  # quality control: the respelling given, else the word as written
    assert "[" not in c.text and "<|" not in c.text


# ------------------------------------------------------------------ punctuation


@pytest.mark.parametrize("text, read", [
    (F012, "One night—it was on the twentieth of March, eighteen eighty-eight—I was returning from a journey to a "
           "patient, for I had now returned to civil practice, when my way led me through Baker Street."),
    (F112, "I was mad, insane."),
    (F133, "Rather than I should marry another woman, there are no lengths to which she would not go, none."),
    ("It ended (as it began).", "It ended, as it began."),
    ("From 1914–1918 he served.", "From 1914–1918 he served."),  # a range keeps its en dash
    ("He said -- and then -- he left.", "He said -- and then -- he left."),  # a pair is an aside it reads
    ("MY DEAR MR. SHERLOCK HOLMES,—You did it well.", "MY DEAR MR. SHERLOCK HOLMES, You did it well."),
])
def test_asides_become_commas(text, read):
    from folivox.text.chunk import asides_as_commas

    assert asides_as_commas(text) == read


def test_only_voxcpm2_gets_the_commas_and_quality_control_keeps_the_books_text():
    from folivox.pipeline import chunk_options

    chapter = Chapter("c", [Block(BlockKind.PARAGRAPH, f"{F112} {F133}")])
    vox = chunk_options(options("voxcpm2"), None, "en")
    cosy = chunk_options(options("cosyvoice3"), None, "en")
    assert vox.asides_as_commas and not cosy.asides_as_commas
    (v,) = plan_chapter(chapter, vox)
    assert "mad, insane." in v.text and "go, none." in v.text
    assert "mad—insane." in v.source and "go—none." in v.source
    (c,) = plan_chapter(chapter, cosy)
    assert "mad—insane." in c.text


def test_a_voxcpm2_take_names_its_model_file():
    from folivox.pipeline import take_settings

    s = take_settings(options("voxcpm2"), None)
    assert s.startswith("voxcpm2|v1|q8_0@8df1faf274e1|") and s.endswith("speed=1.0")


def test_chunk_options_default_off():
    assert ChunkOptions().asides_as_commas is False
