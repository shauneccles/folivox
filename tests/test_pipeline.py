import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from folivox.audio import fade, trim_silence
from folivox.journal import Journal, Take, chunk_key
from folivox.pipeline import parse_selection
from folivox.qa import canonical, cer, levenshtein, score
from folivox.text.chunk import Chunk


def test_parse_selection():
    assert parse_selection(None, 3) == [0, 1, 2]
    assert parse_selection("1-2,5", 6) == [0, 1, 4]
    assert parse_selection("3-", 4) == [2, 3]
    assert parse_selection("-2", 4) == [0, 1]
    with pytest.raises(ValueError):
        parse_selection("9", 3)
    with pytest.raises(ValueError):
        parse_selection("x", 3)


def test_qa_metrics():
    assert levenshtein("кот", "кит") == 1
    assert canonical("Ёлка, 7:30!") == "елка семь тридцать"
    assert cer("В семь тридцать он вышел.", "В 7.30 он вышел") == 0
    assert cer("Цены выросли на пятнадцать процентов", "Цены выросли на 15%") == 0
    assert cer("один два три", "один три") > 0.1
    text = "Это обычное предложение средней длины для проверки темпа."
    assert score(text, text, 4.0) == 0
    assert score(text, text, 30.0) > 0.5  # far too slow: babbling or silence
    assert score(text, text, 0.5) > 0.5  # far too fast: swallowed words


def _chunks(texts):
    return [Chunk(i, t, t, 0.3, "p") for i, t in enumerate(texts)]


def test_journal_resume_and_replan(tmp_path):
    j = Journal(tmp_path)
    j.set_plan([("Глава 1", _chunks(["а", "б"])), ("Глава 2", _chunks(["в"]))], "voice", "s1")
    assert [t for _, t in j.chapters()] == ["Глава 1", "Глава 2"]
    pending = j.pending()
    assert len(pending) == 3
    first = pending[0]
    j.audio_path(first.key).write_bytes(b"x")
    j.record(Take(first.key, 1.0, 0.0, "а", 1, 2.0))
    assert len(j.pending()) == 2
    assert j.stats()["done_chars"] == 1
    j.close()

    # reopen: progress survives; a changed plan keeps audio for unchanged text
    j = Journal(tmp_path)
    assert len(j.pending()) == 2
    j.set_plan([("Глава 1", _chunks(["а", "г"]))], "voice", "s1")
    assert [c.text for c in j.pending()] == ["г"]
    # other voice → everything pending again
    j.set_plan([("Глава 1", _chunks(["а"]))], "other", "s1")
    assert len(j.pending()) == 1
    j.close()


def test_chunk_key_depends_on_all_inputs():
    k = chunk_key("текст", "v", "s")
    assert k != chunk_key("текст.", "v", "s")
    assert k != chunk_key("текст", "w", "s")
    assert k != chunk_key("текст", "v", "t")


def test_trim_and_fade():
    sr = 24000
    tone = (0.5 * np.sin(np.linspace(0, 440 * 2 * np.pi, sr))).astype(np.float32)
    audio = np.concatenate([np.zeros(sr, np.float32), tone, np.zeros(sr, np.float32)])
    out = trim_silence(audio, sr)
    assert sr * 0.95 < len(out) < sr * 1.2
    f = fade(out, sr)
    assert abs(f[0]) < 1e-6 and abs(f[-1]) < 1e-6
    assert trim_silence(np.zeros(sr, np.float32), sr).size == 0


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_assemble_m4b(tmp_path):
    import soundfile as sf

    from folivox.audio.assemble import BookMeta, ChapterAudio, build_chapter, write_m4b

    sr = 24000
    parts = []
    for i in range(2):
        p = tmp_path / f"c{i}.flac"
        sf.write(str(p), (0.3 * np.sin(np.linspace(0, 300 * 2 * np.pi, sr))).astype(np.float32), sr)
        parts.append((p, 0.5))
    chapters = []
    for i, title in enumerate(["Глава первая", "Глава вторая; «с кавычками»"]):
        out = tmp_path / f"ch{i}.flac"
        dur = build_chapter(parts, out, sr)
        assert 2.9 < dur < 3.5
        chapters.append(ChapterAudio(title, out, dur))
    book = tmp_path / "книга.m4b"
    write_m4b(chapters, book, BookMeta("Тестовая книга", "Иван Тестов", "2024"), cover=None)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-show_format", "-of", "json", str(book)],
                           capture_output=True, text=True, check=True).stdout
    import json

    info = json.loads(probe)
    assert [c["tags"]["title"] for c in info["chapters"]] == ["Глава первая", "Глава вторая; «с кавычками»"]
    assert info["format"]["tags"]["title"] == "Тестовая книга"
    assert 5.5 < float(info["format"]["duration"]) < 7.5


def _ebur128(path) -> tuple[float, float]:
    """Integrated loudness (LUFS) and true peak (dBTP) of a file, as ffmpeg's ebur128 meter reads them."""
    import re

    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                          "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    tail = err[err.rfind("Summary:"):]
    return (float(re.search(r"I:\s+(-?[\d.]+) LUFS", tail).group(1)),
            float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail).group(1)))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_chapter_loudness_is_loudnorms_without_its_second_pass(tmp_path):
    """2026-12-01: one gain to -18 LUFS and a peak limiter replaced ffmpeg's loudnorm (a dynamic gain, its own measuring
    pass). On real speech (the bundled English voices, LibriVox readers) the chapter is as loud as loudnorm made it,
    within 0.1 LU, and its true peak stays under loudnorm's -1.5 dBTP."""
    import soundfile as sf

    from folivox import voices
    from folivox.audio import load
    from folivox.audio.assemble import build_chapter

    sr = 24000
    takes = sorted(Path(voices.__file__).parent.glob("en-*.flac"))
    assert len(takes) >= 5 and all(load(p)[1] == sr for p in takes)
    parts = [(p, 0.6) for p in takes]
    new = tmp_path / "new.flac"
    build_chapter(parts, new, sr)
    joined = [np.zeros(int(sr * 0.3), np.float32)]
    for p, pause in parts:
        joined += [load(p)[0], np.zeros(int(sr * pause), np.float32)]
    raw, old = tmp_path / "raw.wav", tmp_path / "old.flac"
    sf.write(str(raw), np.concatenate(joined), sr, subtype="PCM_16")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-af",
                    "loudnorm=I=-18:TP=-1.5:LRA=11", "-ar", str(sr), "-ac", "1", "-c:a", "flac", str(old)], check=True)
    (new_i, new_tp), (old_i, _) = _ebur128(new), _ebur128(old)
    assert round(abs(new_i - old_i), 1) <= 0.1, (new_i, old_i)  # the meter reads to 0.1 LU
    assert new_tp <= -1.5


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_chapter_true_peak_never_passes_the_limit(tmp_path):
    """Takes whose peaks a gain to -18 LUFS lifts far over full scale (here 21 dB of crest: a buzzy voice at varied
    levels). The limiter holds the samples at -2 dBFS, and the peaks between them still reached 0 dBTP until the whole
    chapter came down by the difference; ffmpeg's loudnorm left -1.2 dBTP on the same takes."""
    import soundfile as sf

    from folivox.audio.assemble import build_chapter

    sr, rng = 24000, np.random.default_rng(7)
    t = np.arange(8 * sr) / sr
    parts = []
    for i, level in enumerate([0.05, 0.02, 0.08, 0.03, 0.06, 0.04]):
        phase = 2 * np.pi * np.cumsum(110 + 25 * np.sin(2 * np.pi * 0.7 * t + i)) / sr
        buzz = sum(np.sin(k * phase) / k ** 1.2 for k in range(1, 30)) * 0.12 + rng.standard_normal(len(t)) * 0.05
        x = buzz * np.clip(np.sin(2 * np.pi * 4.0 * t + i), 0, None) ** 1.5
        p = tmp_path / f"t{i}.wav"
        sf.write(str(p), (x / np.sqrt(np.mean(x ** 2)) * level).astype(np.float32), sr)
        parts.append((p, 0.6))
    out = tmp_path / "c.flac"
    build_chapter(parts, out, sr)
    assert _ebur128(out)[1] <= -1.5


def test_whisper_hallucinations_ignored():
    from folivox.qa import strip_hallucinations

    ref = "А уже понимание. Догадывалась Ульяна, каким будет ответ."
    hyp = "А уже понимание. Догадывалась Ульяна, каким будет ответ. Продолжение следует..."
    assert strip_hallucinations(hyp, ref) == "А уже понимание. Догадывалась Ульяна, каким будет ответ."
    assert score(ref, hyp, 4.0) == 0
    # kept when the book really says it
    assert strip_hallucinations("Продолжение следует.", "Продолжение следует.") == "Продолжение следует."
    assert strip_hallucinations("Текст. Субтитры сделал DimaTorzok", "Текст.") == "Текст."


def test_threshold_relaxed_for_short_lines():
    from folivox.qa import threshold_for

    assert threshold_for("Не-а.", 0.08) == 0.35
    assert threshold_for("Ладно. Зайди. Разуйся только.", 0.08) == 0.15
    assert threshold_for("Это обычное длинное предложение, в нём больше сорока букв точно.", 0.08) == 0.08


class _FakeSynth:
    def __init__(self, audio, sample_rate):
        self.audio, self.sample_rate, self.seconds = audio, sample_rate, 0.0


class _FakeEngine:
    sample_rate = 1000


class _DropsLastSentence:
    """Stub engine: «speaks» each char as 60 ms of tone; drops the last sentence of long inputs."""

    engine = _FakeEngine()

    def __init__(self):
        self.calls = []

    def synthesize(self, key, text, seed, speed=1.0):
        from folivox.text.chunk import sentences

        self.calls.append(text)
        spoken = text
        parts = sentences(text)
        if len(text) > 60 and len(parts) > 1:
            spoken = " ".join(parts[:-1])
        n = int(len(spoken) * 0.06 * 1000)
        audio = (0.5 * np.sin(np.arange(n) / 3)).astype(np.float32)
        audio = np.concatenate([audio, np.zeros(50, np.float32)])
        self.last = spoken
        return _FakeSynth(audio, 1000)


class _EchoASR:
    def __init__(self, synth):
        self.synth = synth

    def transcribe(self, audio, sr):
        return self.synth.last


def test_failed_fragment_is_split_at_sentence_boundary():
    from folivox.pipeline import RenderOptions, _best_take

    synth = _DropsLastSentence()
    opts = RenderOptions(output=Path("x.m4b"), voice_wav=Path("v.wav"), max_takes=2)
    text = "Первое предложение довольно длинное. Второе тоже не короткое. А третье потеряется."
    sc, audio, hyp, attempts = _best_take(synth, _EchoASR(synth), opts, "k", text, text)
    assert hyp.endswith("А третье потеряется.")
    assert sc <= 0.08
    assert len(attempts) > 2  # two failed full takes, then the halves
    assert any(len(c) < len(text) for c in synth.calls)


def test_any_image_becomes_a_small_jpeg_cover(tmp_path):
    """A user-supplied PNG is embedded as a JPEG attached picture, scaled down to at most 1600 px."""
    import json
    import subprocess

    import numpy as np
    import soundfile as sf

    from folivox.audio.assemble import BookMeta, ChapterAudio, ffmpeg, write_m4b

    png = tmp_path / "cover.png"
    sf_wav = tmp_path / "c.flac"
    sf.write(str(sf_wav), (0.1 * np.sin(np.arange(24000) / 20)).astype("float32"), 24000)
    # a 2400x1800 PNG made by ffmpeg itself (no imaging library needed)
    subprocess.run([ffmpeg(), "-y", "-f", "lavfi", "-i", "color=c=red:s=2400x1800", "-frames:v", "1", str(png)],
                   check=True, capture_output=True)
    out = tmp_path / "book.m4b"
    write_m4b([ChapterAudio("One", sf_wav, 1.0)], out, BookMeta("T", "A"), cover=png.read_bytes())
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json",
                            str(out)], capture_output=True, text=True, check=True)
    video = [s for s in json.loads(probe.stdout)["streams"] if s["codec_type"] == "video"]
    assert len(video) == 1 and video[0]["codec_name"] == "mjpeg" and video[0]["disposition"]["attached_pic"] == 1
    assert video[0]["width"] == 1600 and video[0]["height"] == 1600


def test_edited_details_become_tags(tmp_path):
    import json
    import subprocess

    import numpy as np
    import soundfile as sf

    from folivox.audio.assemble import BookMeta, ChapterAudio, write_m4b

    wav = tmp_path / "c.flac"
    sf.write(str(wav), (0.1 * np.sin(np.arange(24000) / 20)).astype("float32"), 24000)
    out = tmp_path / "b.m4b"
    meta = BookMeta("Title", "Author", "2024", "About it.", "Anna", series="Saga", series_part="2", genre="Fantasy")
    write_m4b([ChapterAudio("One", wav, 1.0)], out, meta)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-of", "json",
                            str(out)], capture_output=True, text=True, check=True)
    tags = {k.lower(): v for k, v in json.loads(probe.stdout)["format"]["tags"].items()}
    assert tags["title"] == "Title" and tags["artist"] == "Author" and tags["composer"] == "Anna"
    assert tags["genre"] == "Fantasy" and tags["comment"] == "About it." and tags["date"] == "2024"
    assert tags["grouping"] == "Saga #2"


def test_flagged_uses_recorded_qa_level_and_short_line_slack(tmp_path):
    long = "Это достаточно длинное предложение, чтобы порог был базовым для проверки."
    j = Journal(tmp_path)
    j.set_plan([("Глава 1", _chunks([long, "Не-а."]))], "voice", "s1")
    a, b = j.chunks()
    j.record(Take(a.key, 3.0, 0.2, "что-то другое", 3, 1.0))
    j.record(Take(b.key, 1.0, 0.2, "не", 3, 1.0))  # a short line gets 0.35 of slack: not flagged
    assert list(j.flagged()) == []  # no QA level recorded (render with --no-qa)
    j.set_meta(qa_threshold=0.10, lang="ru")
    assert [c.key for c, _ in j.flagged()] == [a.key]
    j.set_meta(qa_threshold=0.25)
    assert list(j.flagged()) == []


def _lexicon_opts(tmp_path, text, **kw):
    from folivox.pipeline import RenderOptions

    lex = tmp_path / "book.pronounce.txt"
    lex.write_text(text, encoding="utf-8")
    return RenderOptions(output=tmp_path / "b.m4b", pronounce=(lex,), **kw)


def test_fish_reads_phonemes_in_its_own_tag_not_cosyvoice_markup(tmp_path):
    from folivox.pipeline import chunk_options
    from folivox.text.chunk import finalize

    text = "Kvothe = /K W OW1 TH/ | Quothe\nMirandel = Mir+andel\n"
    fish = _lexicon_opts(tmp_path, text, tts="fish-s2")
    cosy = _lexicon_opts(tmp_path, text, tts="cosyvoice3")
    assert finalize("Kvothe met Mirandel.", chunk_options(fish, None, "en"))[0] == (
        "<|phoneme_start|>K W OW1 TH<|phoneme_end|> met Mirandel.")
    assert finalize("Kvothe met Mirandel.", chunk_options(cosy, None, "en"))[0] == "[K][W][OW1][TH] met Mira'ndel."
    # Fish Drama 3 isn't known to follow the tag: it gets the respelling
    drama = _lexicon_opts(tmp_path, text, tts="fish-drama3")
    assert finalize("Kvothe met Mirandel.", chunk_options(drama, None, "en"))[0] == "Quothe met Mirandel."


def test_a_russian_respelling_on_fish_carries_no_stress_mark(tmp_path):
    from folivox.pipeline import chunk_options
    from folivox.text.chunk import finalize

    fish = _lexicon_opts(tmp_path, "Фолиокс = Фол+иокс\n", tts="fish-s2", stress="none")
    cosy = _lexicon_opts(tmp_path, "Фолиокс = Фол+иокс\n", tts="cosyvoice3", stress="none")
    tts, _ = finalize("Фолиокс читает.", chunk_options(fish, None, "ru"))
    assert "\u0301" not in tts and tts == "Фолиокс читает."
    assert "Фоли\u0301окс" in finalize("Фолиокс читает.", chunk_options(cosy, None, "ru"))[0]


def test_a_phoneme_only_entry_on_fish_is_reported(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from folivox.tts import builds

    # no Fish build is installed here
    monkeypatch.setattr(builds, "build_for", lambda *a, **k: SimpleNamespace(id="b", revision="r" * 12))
    from folivox.book import Block, BlockKind, Book, Section
    from folivox.pipeline import Events, plan

    class Rec(Events):
        def __init__(self):
            self.warnings = []

        def warning(self, message):
            self.warnings.append(message)

    # one word per tag: a phrase given as phonemes only can't be read
    opts = _lexicon_opts(tmp_path, "Kvothe Arliden = /K W OW1 TH AA1 R L IH0 D AH0 N/\n", tts="fish-s2")
    book = Book(title="T", lang="en",
                sections=[Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, "Kvothe Arliden.")])])
    ev, j = Rec(), Journal(tmp_path / "j")
    plan(book, opts, j, "v", ev)
    j.close()
    assert "Pronunciations: «Kvothe Arliden» is given as phonemes only; Fish engines read it as written" in ev.warnings


def test_a_split_fragment_checks_text_without_the_fish_tag():
    from folivox.pipeline import _PHONEMES

    assert _PHONEMES.sub("", "Then <|phoneme_start|>HH IH0 F IY1<|phoneme_end|> came") == "Then  came"
    assert _PHONEMES.sub("", "Then [HH][IH0] came") == "Then  came"


def test_a_sentence_of_the_book_is_said_with_the_word_as_asked(tmp_path):
    from folivox.pipeline import context_clip_text

    lex = "Hephaestus = Hef-eye-stus\nAthena = /AH0 TH IY1 N AH0/ | uh-thee-nuh\n"
    cosy = _lexicon_opts(tmp_path, lex, tts="cosyvoice3", stress="none")
    fish = _lexicon_opts(tmp_path, lex, tts="fish-s2", stress="none")
    passage = "Athena came to the forge. There Hephaestus's hammer rang."
    tuned = "/HH IH0 F IY1 S T AH0 S/ | hih-fee-stuhs"
    said = context_clip_text(passage, "Hephaestus", tuned, cosy, None, "en")
    assert said.text == ("[AH0][TH][IY1][N][AH0] came to the forge. There [HH][IH0][F][IY1][S][T][AH0][S]'s "
                         "hammer rang.")
    assert said.source == "Uh-thee-nuh came to the forge. There Hih-fee-stuhs's hammer rang."  # the book's capitals
    assert "<|phoneme_start|>HH IH0 F IY1 S T AH0 S<|phoneme_end|>'s" in context_clip_text(
        passage, "Hephaestus", tuned, fish, None, "en").text
    assert "There Hephaestus's" in context_clip_text(passage, "Hephaestus", None, cosy, None, "en").text


def test_a_clip_reads_the_word_as_the_render_does(tmp_path):
    from folivox.book import Block, BlockKind, Book, Section
    from folivox.pipeline import Events, clip_text, plan

    opts = _lexicon_opts(tmp_path, "Zarathustra = Zah-rah-thoos-trah\nGolgotha = Gol-go-tha\n", tts="cosyvoice3", stress="none")
    assert clip_text("Zarathustra", None, opts, None, "en").text == "Zarathustra."
    assert clip_text("Zarathustra", "Ar-i-man", opts, None, "en").text == "Ar-i-man."
    assert clip_text("Golgotha", None, opts, None, "en").text == "Golgotha."
    saved = clip_text("Zarathustra", "Zah-rah-thoos-trah", opts, None, "en")
    assert saved.text == "Zah-rah-thoos-trah."
    book = Book(title="T", lang="en", sections=[Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, "Zarathustra.")])])
    j = Journal(tmp_path / "j")
    plan(book, opts, j, "v", Events())
    assert [c.text for c in j.chunks()][-1] == saved.text
    j.close()


def test_a_pronunciation_file_with_only_a_malformed_line_still_warns(tmp_path):
    from folivox.book import Block, BlockKind, Book, Section
    from folivox.pipeline import Events, plan

    class Rec(Events):
        def __init__(self):
            self.warnings = []

        def warning(self, message):
            self.warnings.append(message)

    opts = _lexicon_opts(tmp_path, "just a line with no separator\n", tts="cosyvoice3", stress="none")
    book = Book(title="T", lang="en", sections=[Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, "Hello.")])])
    ev, j = Rec(), Journal(tmp_path / "j")
    plan(book, opts, j, "v", ev)
    j.close()
    assert any(m.startswith("Pronunciations: ") for m in ev.warnings)


def test_a_local_engine_joins_paragraphs_only_when_asked(tmp_path):
    """Each request to a local engine has a fixed cost (CosyVoice 3 re-runs its flow over the whole voice sample),
    so --join-paragraphs packs short paragraphs into fewer fragments; by default every paragraph stays apart."""
    from folivox.book import Block, BlockKind, Chapter
    from folivox.pipeline import RenderOptions, chunk_options
    from folivox.text.chunk import plan_chapter

    chapter = Chapter("", [Block(BlockKind.PARAGRAPH, t) for t in (
        "The wind rose in the night.", "By morning the boats were gone.", "Nobody in the village slept again.")])
    for tts in ("cosyvoice3", "fish-s2"):
        apart = plan_chapter(chapter, chunk_options(RenderOptions(output=tmp_path / "b.m4b", tts=tts), None, "en"))
        joined = plan_chapter(chapter, chunk_options(RenderOptions(output=tmp_path / "b.m4b", tts=tts,
                                                                   join_paragraphs=True, max_chars=450), None, "en"))
        assert [c.text for c in apart] == ["The wind rose in the night.", "By morning the boats were gone.",
                                           "Nobody in the village slept again."]
        assert len(joined) == 1 and joined[0].text == "\n\n".join(c.text for c in apart)
        assert joined[0].pause_after == apart[-1].pause_after


class _SeedEngine:
    """Notes the seed of each part it is asked for; says nothing."""

    sample_rate = 1000
    local = True
    parallel = 1
    max_chars = 300

    def __init__(self):
        self.seeds = []

    def prepare(self, text, voice, seed=0, **kw):
        self.seeds.append(seed)
        return None, 0.0

    def finish(self, prepared, voice, speed=1.0):
        return np.ones(100, np.float32), 0.0


def test_a_part_made_again_starts_at_its_recorded_seed(tmp_path):
    """Make this part again (Wave 2) records retake_<key>: the new take skips the seeds the earlier takes used."""
    from folivox.pipeline import Events, RenderOptions, _seed, synthesize_pending

    j = Journal(tmp_path)
    j.set_plan([("Ch", _chunks(["Telemachus sat among the suitors.", "The swineherd answered him."]))], "v", "s")
    first, second = j.chunks()
    j.set_meta(**{f"retake_{second.key}": 3})
    opts = RenderOptions.__new__(RenderOptions)
    opts.__dict__.update(qa_threshold=0.2, max_takes=1, lang="en", speed=1.0)
    engine = _SeedEngine()
    synthesize_pending(j, engine, object(), None, opts, Events())
    assert sorted(engine.seeds) == sorted([_seed(first.key, 0), _seed(second.key, 3)])
    j.close()



def test_a_remake_never_assembles_a_book_missing_a_part(tmp_path):
    """Review C1: a re-make (``whole``) whose journal lacks a part fails before it writes anything or delivers a
    chapter, where a first render skips the chapter with a warning."""
    from folivox.book import Book
    from folivox.pipeline import Events, RenderOptions, assemble

    j = Journal(tmp_path / "work")
    j.set_plan([("One", [Chunk(0, "Alice sat on the bank.", "Alice sat on the bank.", 0.3)]),
                ("Two", [Chunk(0, "The Pigeon said nothing more.", "The Pigeon said nothing more.", 0.3)])], "v", "s")
    first = j.chunks()[0]
    j.record(Take(first.key, 1.0, 0.0, first.text, 1, 1.0))
    j.audio_path(first.key).write_bytes(b"x")

    class Outbox:
        published: list = []

        def publish(self, *a):
            self.published.append(a)

    out = tmp_path / "Alice.m4b"
    opts = RenderOptions(output=out, whole=True)
    with pytest.raises(RuntimeError, match="was not made"):
        assemble(j, Book(title="Alice"), opts, 24000, Events(), Outbox())
    assert not out.exists() and Outbox.published == []
    assert not (tmp_path / "work" / "chapters").exists()
    j.close()


def test_markup_binds_to_the_renders_own_chapters(tmp_path):
    """A render at another split than the markup's ignores the chapters whose text moved, instead of laying their
    spans on whatever chapter now has that number."""
    from test_markup import marked_at_two, parts_book

    from folivox.pipeline import Events, RenderOptions, load_markup

    class Rec(Events):
        def __init__(self):
            self.warnings = []

        def warning(self, msg):
            self.warnings.append(msg)

    book = parts_book()
    path = tmp_path / "markup.json"
    marked_at_two(book).save(path)
    events = Rec()
    clean = load_markup(book, RenderOptions(output=tmp_path / "o.m4b", depth=1, markup=path), events)
    assert clean.chapters == {}
    assert any("ignored" in w for w in events.warnings)
    same = load_markup(book, RenderOptions(output=tmp_path / "o.m4b", depth=2, markup=path), Rec())
    assert sorted(same.chapters) == [0, 2]  # the marked ones (a saved markup keeps no empty chapter)
