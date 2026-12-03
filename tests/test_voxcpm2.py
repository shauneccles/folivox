"""VoxCPM2: the catalogue entry, the engine's capabilities, and what its text is made of (owner decision 2026-12-03,
the deeper trial in folivox-notes docs/perf/2026-12-02-model-trials)."""
from types import SimpleNamespace

import pytest

from folivox.book import Block, BlockKind, Chapter
from folivox.text.chunk import plan_chapter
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


def test_the_pinned_model_file_is_found_only_at_its_size_and_preflight_says_so(tmp_path, monkeypatch):
    """The owner's pre-render check fails for VoxCPM2 until its server and its model file are there (review L2)."""
    from folivox.tts import native_setup, voxcpm2
    from folivox.ui import preflight

    server = tmp_path / "audiocpp_server"
    server.write_bytes(b"")
    monkeypatch.setenv("FOLIVOX_NATIVE_DIR", str(tmp_path / "native"))
    monkeypatch.setenv("FOLIVOX_NATIVE_SERVER", str(server))
    monkeypatch.setenv("FOLIVOX_NATIVE_BACKEND", "cuda")
    env = preflight.studio_env(SimpleNamespace(owners=None, ledger=SimpleNamespace(left=lambda p: None)))
    assert not env.installed("voxcpm2") and "not downloaded" in voxcpm2.problem()
    model = native_setup.weights_dir() / "VoxCPM2-GGUF/voxcpm2-q8_0.gguf"
    model.parent.mkdir(parents=True)
    with model.open("wb") as f:  # a partial download: not the pinned size
        f.truncate(1000)
    assert not env.installed("voxcpm2")
    with model.open("wb") as f:  # sparse, at the pinned size
        f.truncate(2955007488)
    assert env.installed("voxcpm2") and voxcpm2.problem() == ""
    assert native_setup.plan("q8_0", model="voxcpm2").weights is None  # nothing left to download


def test_a_render_sends_voxcpm2_its_reference_at_441_khz_and_keeps_its_48_khz(tmp_path, monkeypatch):
    """The render path (NativeReader.prepare_voice and finish), as the clip lane's test below checks the clip's."""
    import numpy as np

    from folivox.tts import native, voxcpm2

    rates = []
    monkeypatch.setattr(native, "reference_wav", lambda voice, rate=24000: rates.append(rate) or voice.wav)
    monkeypatch.setattr(voxcpm2, "spec", lambda *a, **k: native.Spec(tmp_path / "s", tmp_path / "m", "cuda", "native",
                                                                     None, family="voxcpm2"))
    server = SimpleNamespace(speech=lambda *a: (np.zeros(48000, dtype=np.float32), 48000))
    monkeypatch.setattr(native, "acquire", lambda spec: server)
    monkeypatch.setattr(native, "release", lambda s, idle=None: None)
    engine = voxcpm2.VoxCPM2Engine()
    voice = SimpleNamespace(id="v", wav=tmp_path / "v.wav", transcript="t")
    audio, _ = engine.synthesize_audio("Hello.", voice, 1, 1.0)
    engine.close()
    assert rates == [44100] and engine.sample_rate == 48000 and len(audio) == 48000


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


KVOTHE = "Kvothe* = /K W OW1 TH/\nAhriman = /AA1 R IH0 M AH0 N/\n"  # phonemes only, a wildcard and a word
FRIEND = "Kvothe's friend Ahriman came."


@pytest.mark.parametrize("reader, cloud, read", [
    ("voxcpm2", False, "Kwohth's friend Ah-rih-muhn came."),  # respelled from the phonemes
    # every other engine: xall's text, byte for byte (review M1)
    ("cosyvoice3", False, "[K][W][OW1][TH]'s friend [AA1][R][IH0][M][AH0][N] came."),
    ("fish-s2", False, "Kvothe's friend <|phoneme_start|>AA1 R IH0 M AH0 N<|phoneme_end|> came."),
    ("fish-drama3", False, FRIEND),
    ("openai", True, FRIEND),
])
def test_only_voxcpm2_respells_a_word_given_only_as_phonemes(tmp_path, reader, cloud, read):
    from folivox.pipeline import chunk_options

    engine = SimpleNamespace(local=False, fragment_chars=300, max_chars=4000) if cloud else None
    copts = chunk_options(options(reader), engine, "en")
    copts.lexicon = lexicon(tmp_path, KVOTHE)
    (c,) = plan_chapter(Chapter("c", [Block(BlockKind.PARAGRAPH, FRIEND)]), copts)
    assert c.text == read
    assert c.source == FRIEND  # quality control: the word as written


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
    # no comma after a sentence's or a clause's end, and a dash that opens a sentence is kept (review L1)
    ("(He left.) Then she came.", "He left. Then she came."),
    ("Он кивнул. — Иди.", "Он кивнул. — Иди."),
    ("— Ну, — сказал он. — Иди.", "— Ну, — сказал он. — Иди."),
    ("Он сказал: — Иди.", "Он сказал: Иди."),
    ("“Stop—” he cried.", "“Stop,” he cried."),
    ('"Who is it?" he cried—"tell me!"', '"Who is it?" he cried, "tell me!"'),
    ("See (a), (b) and (c).", "See a, b and c."),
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


def test_a_voxcpm2_take_names_its_servers_encoder_room(monkeypatch):
    """The same sample and seed read differently at another room: a take kept from one is not reused at the other."""
    from folivox.tts import voxcpm2

    tags = set()
    for room in (voxcpm2.DEFAULT_CAPACITY, voxcpm2.CAPACITY):
        monkeypatch.setattr(voxcpm2, "capacity", lambda options=None, room=room: room)
        tags.add(voxcpm2.settings_tag())
    assert tags == {f"voxcpm2|v1|q8_0@8df1faf274e1|room={n}" for n in (240000, 481280)}


# ------------------------------------------------------------------ the reference's room (2026-12-04)


def write_sample(path, seconds, rate=24000):
    import numpy as np
    import soundfile as sf

    sf.write(str(path), (0.3 * np.sin(np.arange(int(rate * seconds)) / 9)).astype("float32"), rate)
    return path


def declaring_server(tmp_path, *names):
    """An audio.cpp server whose model_specs/voxcpm2.json declares ``names`` as session options."""
    import json

    server = tmp_path / "bin" / "audiocpp_server"
    (server.parent / "model_specs").mkdir(parents=True)
    server.write_bytes(b"")
    (server.parent / "model_specs" / "voxcpm2.json").write_text(
        json.dumps({"options": {"session": [{"name": n} for n in names]}}), encoding="utf-8")
    return server


def test_the_server_gets_room_for_the_longest_sample_folivox_takes(tmp_path):
    """The owner's 16.0 s and 15.38 s samples were refused with a 500: audio.cpp reserves 240,000 samples at 16 kHz."""
    from folivox.tts import native_setup, voice, voxcpm2

    assert not voxcpm2.reference_fits(16.0, voxcpm2.DEFAULT_CAPACITY)
    assert not voxcpm2.reference_fits(15.38, voxcpm2.DEFAULT_CAPACITY)
    assert voxcpm2.reference_fits(14.85, voxcpm2.DEFAULT_CAPACITY)  # the longest catalog voice
    assert voxcpm2.CAPACITY % 640 == 0 and voxcpm2.reference_fits(voice.MAX_SECONDS, voxcpm2.CAPACITY)
    declared = native_setup.declared_session_options(
        declaring_server(tmp_path, "audiovae_encoder_sample_capacity"), "voxcpm2")
    assert voxcpm2.session_options(declared) == (("voxcpm2.audiovae_encoder_sample_capacity", voxcpm2.CAPACITY),)
    assert voxcpm2.session_options(frozenset()) == ()  # an older server keeps its default


def test_a_sample_the_server_has_no_room_for_is_refused_before_the_request(tmp_path, monkeypatch):
    import numpy as np

    from folivox.tts import native, voxcpm2

    sent = []
    long_ref = write_sample(tmp_path / "long.wav", 16.0)
    monkeypatch.setattr(native, "reference_wav", lambda voice, rate=24000: voice.wav)
    server = SimpleNamespace(speech=lambda *a: sent.append(a) or (np.zeros(4800, dtype=np.float32), 48000))
    voice = SimpleNamespace(id="v", wav=long_ref, transcript="x")
    for options, refused in (((), True), ((("voxcpm2.audiovae_encoder_sample_capacity", voxcpm2.CAPACITY),), False)):
        spec = native.Spec(tmp_path / "s", tmp_path / "m", "cuda", "native", None, family="voxcpm2", options=options)
        monkeypatch.setattr(voxcpm2, "spec", lambda *a, spec=spec, **k: spec)
        monkeypatch.setattr(native, "acquire", lambda s: server)
        monkeypatch.setattr(native, "release", lambda s: None)
        engine = voxcpm2.VoxCPM2Engine()
        if refused:
            with pytest.raises(native.NativeError, match="too long for this reader"):
                engine.synthesize_audio("Hello.", voice, 0, 1.0)
            assert sent == []  # never asked: no 500
        else:
            engine.synthesize_audio("Hello.", voice, 0, 1.0)
            assert len(sent) == 1
