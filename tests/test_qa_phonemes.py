"""The phoneme check of Words to check entries (folivox.qa.phonemes): a warning, never a retake.

Fixtures are real outputs: espeak-ng 1.52's IPA for a respelling, faster-whisper large-v3-turbo's word times for a
word-set take (qa_word_evalset.json, CosyVoice 3, a stock LibriVox voice), and wav2vec2-xlsr-53-espeak-cv-ft's
log-probabilities over word windows of four takes (tests/data/phoneme_windows.json, written by
scripts/perf/qa_phoneme_eval.py --dump, reduced to the tokens the score reads).
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from folivox.qa import phonemes as P

WINDOWS = json.loads((Path(__file__).parent / "data" / "phoneme_windows.json").read_text(encoding="utf-8"))
# espeak-ng 1.52.0 (Debian trixie), "-q -v en-us --ipa --sep= " on "Per-seff-oh-nee watched the shepherds"
ESPEAK_OUT = "p ɜː s ˈɛ f ˈoʊ n ˈiː  w ˈɑː tʃ t  ð ə  ʃ ˈɛ p ɚ d z\n"
# mname-n09-A: the engine read "Ganny-meedy"; Whisper wrote the name, with these times
GANYMEDE = ("Zeus sent his eagle down to the green hills of Troy, and it carried the young shepherd Ganymede up to "
            "the mountain, where he poured wine for the gods at their table.")
GANYMEDE_WORDS = [("Zeus", 0.0, 0.3), ("sent", 0.3, 0.82), ("his", 0.82, 1.06), ("eagle", 1.06, 1.36),
                  ("down", 1.36, 1.62), ("to", 1.62, 1.8), ("the", 1.8, 1.9), ("green", 1.9, 2.14),
                  ("hills", 2.14, 2.42), ("of", 2.42, 2.58), ("Troy,", 2.58, 2.88), ("and", 3.06, 3.38),
                  ("it", 3.38, 3.48), ("carried", 3.48, 3.8), ("the", 3.8, 3.98), ("young", 3.98, 4.14),
                  ("shepherd", 4.14, 4.5), ("Ganymede", 4.5, 5.22), ("up", 5.22, 5.46), ("to", 5.46, 5.62),
                  ("the", 5.62, 5.72), ("mountain,", 5.72, 6.04), ("where", 6.36, 6.72), ("he", 6.72, 6.84),
                  ("poured", 6.84, 7.22), ("wine", 7.22, 7.62), ("for", 7.62, 7.84), ("the", 7.84, 7.92),
                  ("gods", 7.92, 8.26), ("at", 8.26, 8.48), ("their", 8.48, 8.62), ("table.", 8.62, 8.96)]


def test_espeak_runs_as_a_program_and_its_stress_marks_are_dropped(monkeypatch):
    seen = {}

    def run(args, **kw):
        seen["args"], seen["input"] = args, kw.get("input")
        return subprocess.CompletedProcess(args, 0, ESPEAK_OUT, "")

    monkeypatch.setattr(P.shutil, "which", lambda name: "/usr/bin/espeak-ng" if name == "espeak-ng" else None)
    monkeypatch.setattr(P.subprocess, "run", run)
    got = P.espeak_phones("Per-seff-oh-nee watched the shepherds", "en")
    assert got == "p ɜː s ɛ f oʊ n iː w ɑː tʃ t ð ə ʃ ɛ p ɚ d z".split()
    assert seen["args"] == ["/usr/bin/espeak-ng", "-q", "-v", "en-us", "--ipa", "--sep= "]
    assert seen["input"] == "Per-seff-oh-nee watched the shepherds"  # text on stdin, never on the command line
    assert not any(m.startswith(("phonemizer", "espeakng")) for m in sys.modules)  # GPL-3.0: never imported


def test_no_espeak_turns_the_check_off(monkeypatch):
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    with pytest.raises(P.Unavailable):
        P.espeak_phones("Ganymede", "en")


def test_an_entry_in_phonemes_is_checked_against_its_own_phones():
    assert P.arpabet_phones("[HH][EH0][F][IY1][S][T][AH0][S]") == ["h", "ɛ", "f", "iː", "s", "t", "ə", "s"]
    assert P.arpabet_phones("K W OW1 TH") == ["k", "w", "oʊ", "θ"]


def test_the_listed_words_of_a_fragment_are_found_in_its_check_text():
    from folivox.text.pronounce import Lexicon

    lex = Lexicon()
    for word, say in (("Tiresias", "Tie-ree-see-us"), ("Hephaestus", "/HH EH0 F IY1 S T AH0 S/"),
                      ("Ormazd", "/AO1 R M AE0 Z D/ | Or-mazd"), ("Ganymede", "Gan-ee-meed"),
                      ("Mephisto*", "Mef-is-toe")):
        lex = lex.with_entry(word, say)
    text = lex.apply("Tiresias met Hephaestus, then Ormazd and Mephistopheles.", quality_control=True)
    got = {x.word: x for x in P.listed_words(text, lex)}
    assert set(got) == {"Tiresias", "Hephaestus", "Ormazd", "Mephisto"}  # Ganymede is not in the fragment
    assert (got["Tiresias"].say, got["Tiresias"].phonemes) == ("Tie-ree-see-us", None)
    assert got["Hephaestus"].say == "Hephaestus" and got["Hephaestus"].phonemes.startswith("[HH]")
    assert got["Ormazd"].say == "Or-mazd" and got["Ormazd"].phonemes.startswith("[AO1]")
    assert got["Mephisto"].say == "Mef-is-toepheles"  # a wildcard entry: the respelling and the word's ending


def _window(cid):
    w = WINDOWS[cid]
    return np.array(w["logp"], dtype=np.float32), w["target"], w["start"], w["end"], w["blank"], set(w["vowels"])


@pytest.mark.parametrize("cid,bad", [("mname-n02-A", True), ("n02-A", False), ("mname-n09-A", True),
                                     ("n09-A", False)])
def test_a_misread_name_scores_under_the_threshold_and_a_good_one_over(cid, bad):
    """mname-n02-A: "Lucky-fer" for Lucifer; mname-n09-A: "Ganny-meedy" for Ganymede, Whisper wrote both as the
    name. n02-A and n09-A: the same sentences read right."""
    assert (P.word_gop(*_window(cid)) < P.THRESHOLD) is bad


def test_an_extra_syllable_after_the_name_counts():
    """Ganny-meedy: the phones of Ganymede are all there, then one more vowel; over the word's own frames alone
    the score is that of a good take."""
    logp, target, start, end, blank, vowels = _window("mname-n09-A")
    assert P.word_gop(logp, target, start, end, blank) > P.THRESHOLD
    assert P.word_gop(logp, target, start, end, blank, vowels) < P.THRESHOLD


class _Ear:
    """A stand-in for the model: records what it is asked and answers a fixed score."""

    def __init__(self, gop):
        self.gop, self.asked = gop, []

    def score(self, clip, before, word, after):
        self.asked.append((len(clip) / 16000, before, word, after))
        return self.gop


def test_the_window_runs_from_the_word_before_to_the_word_after(monkeypatch):
    from folivox.text.pronounce import Lexicon

    monkeypatch.setattr(P, "espeak_phones", lambda text, lang="en": [text.lower()])
    items = P.listed_words(GANYMEDE, Lexicon().with_entry("Ganymede", "Ganymede"))
    audio = np.zeros(int(9.2 * 16000), np.float32)
    ear = _Ear(-1.6)
    flags = P.listen(ear, audio, 16000, GANYMEDE, "en", items, GANYMEDE_WORDS)
    (seconds, before, word, after), = ear.asked
    assert (before, word, after) == (["shepherd"], ["ganymede"], ["up"])
    assert seconds == pytest.approx((5.46 + P.PAD) - (4.14 - P.PAD), abs=1e-3)  # "shepherd" to "up"
    assert flags == [P.Flag("Ganymede", "Ganymede", -1.6, 4.5, 5.22)]
    assert P.listen(_Ear(-0.5), audio, 16000, GANYMEDE, "en", items, GANYMEDE_WORDS) == []  # over the threshold
    whole = _Ear(-0.5)
    P.listen(whole, audio, 16000, GANYMEDE, "en", items, None)  # no word times: the whole take
    assert whole.asked[0][0] == pytest.approx(9.2, abs=1e-3)
    assert whole.asked[0][1][-1].endswith("the young shepherd")


def test_the_journal_keeps_the_flags_of_the_kept_take_only(tmp_path):
    from folivox.journal import Journal, Take
    from folivox.text.chunk import Chunk

    j = Journal(tmp_path)
    j.set_plan([("One", [Chunk(0, "a", GANYMEDE, 0.3, "p"), Chunk(1, "b", "Then home.", 0.3, "p")])], "v", "s")
    k0, k1 = (c.key for c in j.chunks())
    for k in (k0, k1):
        j.audio_path(k).write_bytes(b"x")
        j.record(Take(k, 1.0, 0.0, "", 1, 1.0))
    j.flag_words(k1, [P.Flag("Home", "Hoam", -2.0, 0.3, 0.6)])
    j.flag_words(k0, [P.Flag("Ganymede", "Ganymede", -1.6, 4.5, 5.22)])
    assert [(f["word"], f["chapter"], f["idx"]) for f in j.word_flags()] == [("Ganymede", 0, 0), ("Home", 0, 1)]
    j.flag_words(k1, [])  # read again, heard right
    assert [f["word"] for f in j.word_flags()] == ["Ganymede"]
    j.audio_path(k0).unlink()  # a take that is gone flags nothing
    assert j.word_flags() == []


def test_a_render_warns_and_keeps_the_take(tmp_path, monkeypatch):
    from folivox.journal import PlannedChunk
    from folivox.pipeline import Events, RenderOptions, _checkers, _listen

    lex = tmp_path / "book.txt"
    lex.write_text("Ganymede = Ganymede\n", encoding="utf-8")
    opts = RenderOptions(output=tmp_path / "x.m4b", lang="en", pronounce=(lex,))
    chunk = PlannedChunk(2, 6, "k", GANYMEDE, GANYMEDE, 0.3, "p")
    said = []

    class Ev(Events):
        def warning(self, message):
            said.append(message)

    flag = P.Flag("Ganymede", "Ganymede", -1.6, 4.5, 5.22)
    monkeypatch.setattr(P, "listen", lambda *a, **k: [flag])
    monkeypatch.setattr(P, "card_mib", lambda: None)
    _checkers.pop("cpu", None)
    assert _listen(object(), opts, chunk, np.zeros(16000, np.float32), 16000, GANYMEDE_WORDS, Ev()) == [flag]
    assert said == ["Chapter 3, fragment 7: «Ganymede» may not sound like «Ganymede»; listen to it (Words to check)"]
    assert _listen(None, opts, chunk, np.zeros(16000, np.float32), 16000, None, Ev()) == []  # no QA, no check

    def broken(*a, **k):
        raise P.Unavailable("espeak-ng is not installed")

    monkeypatch.setattr(P, "listen", broken)
    said.clear()
    assert _listen(object(), opts, chunk, np.zeros(16000, np.float32), 16000, None, Ev()) == []
    assert said == ["The pronunciation check of listed words is off: espeak-ng is not installed"]
    assert opts.qa_phonemes == "off"


CARD = 12288  # MiB, the RTX 3080 Ti the peaks were measured on


@pytest.mark.parametrize("engine,whisper_on_card,want", [
    ("fish-drama3", False, "cpu"),  # peaks at 12,201 of 12,288 MiB: never next to it
    ("fish-drama3", True, "cpu"),
    ("fish-s2", True, "cpu"),  # 10,547 + 2,348 + 838 MiB does not fit
    ("cosyvoice3", True, "cuda"),  # 4,813 + 2,348 + 838 MiB does
    ("openai", True, "cuda"),  # an online reader leaves the card to Whisper and the check
    ("some-new-engine", False, "cpu"),  # not measured: not trusted with the room
])
def test_the_model_takes_the_card_only_when_the_engine_leaves_room(engine, whisper_on_card, want):
    assert P.device_for(engine, CARD, whisper_on_card) == want


def test_the_persons_choice_wins_and_no_card_is_the_cpu():
    assert P.device_for("fish-drama3", CARD, True, "cuda") == "cuda"
    assert P.device_for("cosyvoice3", CARD, False, "cpu") == "cpu"
    assert P.device_for("cosyvoice3", None, False, "cuda") == "cpu"


def test_a_drama3_render_keeps_the_model_on_the_cpu(tmp_path, monkeypatch):
    """The render's own choice (pipeline._listen), on the card the peaks were measured on."""
    from folivox.journal import PlannedChunk
    from folivox.pipeline import Events, RenderOptions, _listen

    lex = tmp_path / "book.txt"
    lex.write_text("Ganymede = Ganymede\n", encoding="utf-8")
    made = []

    class Checker:
        def __init__(self, device, model=None):
            made.append(device)

    monkeypatch.setattr(P, "card_mib", lambda: float(CARD))
    monkeypatch.setattr(P, "PhonemeChecker", Checker)
    monkeypatch.setattr(P, "listen", lambda *a, **k: [])
    monkeypatch.setattr("folivox.pipeline._checkers", {})
    chunk = PlannedChunk(0, 0, "k", GANYMEDE, GANYMEDE, 0.3, "p")

    class Whisper:
        device = "cuda"

    for engine in ("fish-drama3", "fish-s2", "cosyvoice3"):
        opts = RenderOptions(output=tmp_path / "x.m4b", lang="en", pronounce=(lex,), tts=engine)
        _listen(Whisper(), opts, chunk, np.zeros(16000, np.float32), 16000, GANYMEDE_WORDS, Events())
    assert made == ["cpu", "cuda"]  # one checker per device: Drama 3 and S2 share the CPU one


def test_torch_threads_are_set_for_the_check_and_put_back():
    """Review M2 (2026-12-04): beside a native engine the CPU check keeps to a few threads, then torch is as it was."""
    seen = []

    class Torch:
        n = 12

        def get_num_threads(self):
            return self.n

        def set_num_threads(self, n):
            self.n = n
            seen.append(n)

    t = Torch()
    with P.torch_threads(t, 4):
        assert t.n == 4
    assert t.n == 12 and seen == [4, 12]
    with P.torch_threads(t, None):
        pass
    assert seen == [4, 12]
    assert P.PhonemeChecker("cpu", threads=4).threads == 4 and P.PhonemeChecker("cuda", threads=4).threads is None


def test_the_check_beside_a_native_engine_keeps_to_the_qa_threads(tmp_path, monkeypatch):
    """With the look-ahead the next fragment is synthesising while the kept take is checked: the CPU phoneme model
    gets folivox.qa.asr.whisper_cpu_threads(), not torch's default of every core (review M2). In-process engines,
    which are idle then, keep the default."""
    from folivox.journal import PlannedChunk
    from folivox.pipeline import Events, RenderOptions, _listen

    lex = tmp_path / "book.txt"
    lex.write_text("Ganymede = Ganymede\n", encoding="utf-8")
    made = []

    class Checker:
        def __init__(self, device, model=None, threads=None):
            made.append((device, threads))

    monkeypatch.setattr(P, "card_mib", lambda: float(CARD))
    monkeypatch.setattr(P, "PhonemeChecker", Checker)
    monkeypatch.setattr(P, "listen", lambda *a, **k: [])
    monkeypatch.setattr("folivox.pipeline._checkers", {})
    monkeypatch.setenv("FOLIVOX_WHISPER_CPU_THREADS", "3")
    chunk = PlannedChunk(0, 0, "k", GANYMEDE, GANYMEDE, 0.3, "p")
    opts = RenderOptions(output=tmp_path / "x.m4b", lang="en", pronounce=(lex,), tts="fish-drama3")
    _listen(object(), opts, chunk, np.zeros(16000, np.float32), 16000, GANYMEDE_WORDS, Events(), beside=True)
    _listen(object(), opts, chunk, np.zeros(16000, np.float32), 16000, GANYMEDE_WORDS, Events())
    assert made == [("cpu", 3), ("cpu", None)]


def test_the_check_is_capped_only_beside_drama3_on_its_native_server():
    """Re-check n2 (2026-12-04): an MLX Fish worker on a Mac is idle while the take is checked, and S2 and CosyVoice are
    light enough; only Drama 3's native server keeps 16 threads busy on the next fragment meanwhile."""
    from types import SimpleNamespace as NS

    from folivox.pipeline import _drama3_native

    assert _drama3_native(NS(name="fish-drama3", native=True, in_process=False))
    assert not _drama3_native(NS(name="fish-drama3", native=False, in_process=False))  # MLX worker
    assert not _drama3_native(NS(name="fish-s2", native=True, in_process=False))
    assert not _drama3_native(NS(name="cosyvoice3", in_process=False))
