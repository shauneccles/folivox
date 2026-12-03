"""Phoneme check of Words to check entries: does the take say a listed word the way its entry says? A warning only.

Whisper writes a misreading of a known name as the name ("Persy-phone" heard in "for Persephone" comes out as
Persephone), so no check of its text can tell a right reading from a wrong one (docs/perf/2026-12-01/qa-word-check.md).
A phoneme recogniser has no language model to correct it. For each listed word in a kept take:

1. Whisper's word timestamps give the word's place; the window runs from the word before it to the word after it.
2. espeak-ng gives the expected phones of those three words: the respelling for the listed word, or the entry's own
   phonemes (``/K W OW1 TH/``). espeak-ng is GPL-3.0: it runs as a separate program, never imported or linked.
3. wav2vec2-xlsr-53-espeak-cv-ft (:data:`MODEL`, Apache-2.0) gives per-frame phone log-probabilities over the window;
   a Viterbi CTC alignment of the expected phones gives the listed word's frames.
4. The score is the goodness of pronunciation: the mean over those frames of log P(expected phone) - log P(best phone),
   0 when the model hears exactly the expected phones. Frames between the listed word and its neighbours where the
   model hears a phone (not a blank) count too, expecting silence: an extra syllable at the end of a name
   ("Ganny-meedy", "Or-mazzed") would otherwise fall outside the word.

A word scoring under :data:`THRESHOLD` is flagged for a person to listen to; the take is kept either way. The model
loads the first time a fragment contains a listed word.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass

import numpy as np

MODEL = "facebook/wav2vec2-xlsr-53-espeak-cv-ft"
REVISION = "2c733782da5604684829819a5eb744c193fe9398"  # model card: licence apache-2.0 (read 2026-12-01)
THRESHOLD = -1.25  # docs/perf/2026-12-01/qa-word-check.md: the curve and why
# Where the model runs by default (device_for): the GPU (fp16, 0.04-0.07 s a word; the CPU took 0.2-0.4 s) when the
# render's engine leaves room on the card for its measured peak, else the CPU (docs/perf/2026-12-01/qa-word-check.md).
PEAK_MIB = 838  # torch peak of the model in fp16 while scoring (622 MiB once loaded)
# faster-whisper large-v3-turbo on the card next to the engine, by compute type (folivox.qa.asr.whisper_cuda_compute):
# float16 2,348 MiB (qa-asr-bench.md); int8_float16 1,451 MiB, card memory while transcribing less before loading,
# the same in two runs on the 12 GB RTX 3080 Ti (2026-12-01 and -02, docs/perf/2026-12-01/phase1-bench.md, section q8)
WHISPER_PEAK_MIB = {"float16": 2348, "int8_float16": 1451}
# Measured peaks of a render's engine on the card, MiB: audio.cpp v0.9.4 on a 12 GB RTX 3080 Ti, the studio's
# warm-server fit table (CosyVoice 3, Fish S2; folivox.ui.clip_facts' spike). Fish Drama 3 peaks at 12,201 of
# 12,288 MiB, and an engine not measured is not trusted with the room: both keep the model on the CPU. An online
# engine uses no card.
ENGINE_PEAK_MIB = {"cosyvoice3": 4813, "fish-s2": 10547}
LANGS = {"en"}  # French and Russian names did not separate right from wrong readings (qa-asr-bench.md)
PAD = 0.15  # seconds of audio kept before the word before and after the word after
LONE = 0.6  # seconds taken on each side when the listed word has no neighbour Whisper placed
LOG_HALF = float(np.log(0.5))
_VOWEL_LETTERS = set("aeiouyæɑɐɒɔəɘɚɛɜɝɞɤɨɪɯɵɶʉʊʌʏøœ")
_ESPEAK_VOICE = {"en": "en-us", "fr": "fr-fr", "pt": "pt-br", "zh": "cmn"}
_STRESS = re.compile(r"[ˈˌ]")
_LANG_SWITCH = re.compile(r"\([a-z-]+\)")
# ARPAbet (the lexicon's phoneme entries) in the espeak IPA the model's vocabulary uses
_ARPABET = {"AA": "ɑː", "AE": "æ", "AH": "ʌ", "AH0": "ə", "AO": "ɔː", "AW": "aʊ", "AY": "aɪ", "EH": "ɛ", "ER": "ɜː",
            "ER0": "ɚ", "EY": "eɪ", "IH": "ɪ", "IY": "iː", "OW": "oʊ", "OY": "ɔɪ", "UH": "ʊ", "UW": "uː", "B": "b",
            "CH": "tʃ", "D": "d", "DH": "ð", "F": "f", "G": "ɡ", "HH": "h", "JH": "dʒ", "K": "k", "L": "l", "M": "m",
            "N": "n", "NG": "ŋ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ", "T": "t", "TH": "θ", "V": "v", "W": "w",
            "Y": "j", "Z": "z", "ZH": "ʒ"}


class Unavailable(RuntimeError):
    """espeak-ng, the model or torch is missing: the check is skipped."""


def espeak_phones(text: str, lang: str = "en") -> list[str]:
    """The phones espeak-ng reads ``text`` with, stress marks dropped. Runs the espeak-ng program."""
    if not text.strip():
        return []
    exe = shutil.which("espeak-ng")
    if exe is None:
        raise Unavailable("espeak-ng is not installed")
    voice = _ESPEAK_VOICE.get(lang, lang)
    try:
        r = subprocess.run([exe, "-q", "-v", voice, "--ipa", "--sep= "], input=text, capture_output=True,  # noqa: S603
                           text=True, encoding="utf-8", timeout=20)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unavailable(f"espeak-ng failed: {e}") from e
    if r.returncode != 0:
        raise Unavailable(f"espeak-ng failed: {r.stderr.strip()[:200]}")
    return _STRESS.sub("", _LANG_SWITCH.sub(" ", r.stdout)).split()


def arpabet_phones(spec: str) -> list[str]:
    """``[K][W][OW1][TH]`` or ``K W OW1 TH`` as the model's phones (an unstressed AH is a schwa, ER a schwar)."""
    out = []
    for sym in spec.replace("[", " ").replace("]", " ").split():
        base = sym.rstrip("012")
        key = base + "0" if sym.endswith("0") and base + "0" in _ARPABET else base
        if key in _ARPABET:
            out.append(_ARPABET[key])
    return out


def ctc_viterbi(logp: np.ndarray, target: list[int], blank: int) -> list[list[int]]:
    """The frames of each target token in the best CTC path that spells ``target``."""
    T = logp.shape[0]
    ext = [blank]
    for t in target:
        ext += [t, blank]
    S = len(ext)
    neg = -1e30
    idx = np.arange(S)
    can_skip = np.array([s >= 2 and ext[s] != blank and ext[s] != ext[s - 2] for s in range(S)])
    em = logp[:, ext]
    dp = np.full(S, neg)
    bp = np.zeros((T, S), dtype=np.int32)
    dp[0] = em[0, 0]
    if S > 1:
        dp[1] = em[0, 1]
    for t in range(1, T):
        step = np.concatenate([[neg], dp[:-1]])
        skip = np.where(can_skip, np.concatenate([[neg, neg], dp[:-2]]), neg)
        best = np.maximum(np.maximum(dp, step), skip)
        bp[t] = np.where(best == dp, idx, np.where(best == step, idx - 1, idx - 2))
        dp = best + em[t]
    s = S - 1 if S == 1 or dp[S - 1] >= dp[S - 2] else S - 2
    frames: list[list[int]] = [[] for _ in target]
    for t in range(T - 1, -1, -1):
        if ext[s] != blank:
            frames[(s - 1) // 2].append(t)
        s = bp[t, s]
    return [sorted(f) for f in frames]


def word_gop(logp: np.ndarray, target: list[int], start: int, end: int, blank: int,
             vowels: set[int] | None = None) -> float | None:
    """Goodness of pronunciation of target[start:end] in ``logp`` (frames x tokens, log-probabilities). The frames
    between it and its neighbours where the best token is not the blank count as well, expecting the blank; one of
    them heard as one of ``vowels`` (token ids) with a probability over a half is an extra syllable and the score is
    at most that frame's own."""
    if not target or start >= end or logp.shape[0] < len(target):
        return None
    frames = ctc_viterbi(logp, target, blank)
    exp: dict[int, int] = {}
    for i in range(start, end):
        for f in frames[i]:
            exp[f] = target[i]
    if not exp:
        return None
    first, last = min(exp), max(exp)
    before = max((f for i in range(start) for f in frames[i]), default=-1)
    after = min((f for i in range(end, len(target)) for f in frames[i]), default=logp.shape[0])
    best = logp.argmax(-1)
    gap = [f for f in [*range(before + 1, first), *range(last + 1, after)] if best[f] != blank]
    for f in gap:
        exp[f] = blank
    score = float(np.mean([logp[f, exp[f]] - logp[f].max() for f in sorted(exp)]))
    if vowels is not None:  # an extra syllable: a vowel heard for sure where none is expected counts on its own
        extra = [float(logp[f, blank] - logp[f, best[f]]) for f in gap
                 if best[f] in vowels and logp[f, best[f]] > LOG_HALF]
        score = min([score, *extra])
    return score


@dataclass(frozen=True)
class Listed:
    """A Words to check entry the fragment uses."""
    word: str  # the entry's word
    say: str  # the text the check text holds for it: the respelling, or the word as written
    phonemes: str | None = None  # the entry's phonemes (``[K][W][OW1][TH]``), when it gives them


def listed_words(source: str, lexicon) -> list[Listed]:
    """The Words to check entries in a fragment's check text (made with ``Lexicon.apply(quality_control=True)``)."""
    from folivox.qa.words import _strip

    out: dict[str, Listed] = {}
    for e in getattr(lexicon, "entries", None) or ():
        plain = _strip(e.plain) if e.plain else ""
        tail = r"\w*" if e.wildcard else r"(?!\w)"  # a wildcard entry's respelling keeps the word's ending
        hit = re.search(rf"(?<!\w){re.escape(plain)}{tail}", source, re.IGNORECASE) if plain else None
        if hit:
            say = hit.group(0)
        else:
            m = e.pattern.search(source)
            if m is None:
                continue
            say = m.group(0)
        out.setdefault(say.lower(), Listed(e.word.rstrip("*"), say, e.rich if e.phonemes else None))
    return list(out.values())


def whisper_peak_mib() -> int:
    """What the render's Whisper holds on a CUDA card at the compute type it will load with, MiB."""
    from folivox.qa.asr import whisper_cuda_compute

    return WHISPER_PEAK_MIB[whisper_cuda_compute()]


def device_for(engine: str, card_mib: float | None, whisper_on_card: bool, choice: str = "auto") -> str:
    """Where the model runs during a render on §§engine§§ (a folivox.tts.ENGINES name), on a card of §§card_mib§§
    (None: no CUDA card). §§choice§§ "cpu" or "cuda" is the person's own; "auto" takes the card only when the engine's
    measured peak, Whisper's when it shares the card, and this model's fit in it (as the studio's warm servers are
    fitted), so the check never runs a render out of memory."""
    if card_mib is None:
        return "cpu"
    if choice in ("cpu", "cuda"):
        return choice
    from folivox.tts import ENGINES

    try:
        local = ENGINES.get(engine).local
    except Exception:  # noqa: BLE001 — an engine this build does not know: no room is assumed
        return "cpu"
    if local and engine not in ENGINE_PEAK_MIB:
        return "cpu"  # Fish Drama 3 fills the card; an engine not measured is not trusted with it
    need = (ENGINE_PEAK_MIB[engine] if local else 0) + (whisper_peak_mib() if whisper_on_card else 0) + PEAK_MIB
    return "cuda" if need <= card_mib else "cpu"


def card_mib() -> float | None:
    """Memory of the first CUDA card, MiB; None without one."""
    try:
        import torch

        if torch.cuda.is_available():
            return torch.cuda.get_device_properties(0).total_memory / 2**20
    except Exception:  # noqa: BLE001 — no torch, no driver: the CPU
        pass
    return None


@dataclass(frozen=True)
class Flag:
    """A listed word the take may say otherwise than its entry: one to listen to."""
    word: str  # the entry's word
    say: str  # what was expected: the respelling (or the word)
    score: float  # goodness of pronunciation, 0 = as expected
    start: float  # seconds into the take
    end: float


@contextlib.contextmanager
def torch_threads(torch, threads: int | None):
    """torch's intra-op threads set to ``threads`` for the block, then put back (None: left as they are). The setting
    is the process's; a render runs one phoneme check at a time, on its render thread."""
    if not threads:
        yield
        return
    before = torch.get_num_threads()
    torch.set_num_threads(threads)
    try:
        yield
    finally:
        torch.set_num_threads(before)


class PhonemeChecker:
    """The phoneme model, loaded on first use. ``device``: "cpu" or "cuda" (float16). ``threads``: torch's threads
    on the CPU while scoring; None keeps torch's default (every core), which beside a native engine synthesising the
    next fragment oversubscribes the CPU (folivox.qa.asr.whisper_cpu_threads; review M2, 2026-12-04)."""

    def __init__(self, device: str = "cpu", model: str | None = None, threads: int | None = None):
        self.device, self.path = device, model
        self.threads = threads if device == "cpu" else None
        self._model = None
        self._vocab: dict[str, int] = {}
        self._blank = 0
        self._vowels: set[int] = set()
        self._lock = threading.Lock()

    def _load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            try:
                import torch
                from transformers import Wav2Vec2ForCTC
            except ImportError as e:
                raise Unavailable("torch and transformers are needed for the phoneme check") from e
            path = self.path
            if path is None:
                from huggingface_hub import snapshot_download

                from folivox.tts.weights import watch_repo, with_retries

                with watch_repo("Phoneme model", MODEL):
                    path = with_retries(lambda: snapshot_download(MODEL, revision=REVISION),
                                        f"the phoneme model {MODEL}")
            import json
            from pathlib import Path

            self._vocab = json.loads((Path(path) / "vocab.json").read_text(encoding="utf-8"))
            dtype = torch.float16 if self.device == "cuda" else torch.float32
            model = Wav2Vec2ForCTC.from_pretrained(path, torch_dtype=dtype).to(self.device).eval()
            self._blank = model.config.pad_token_id
            self._vowels = {i for p, i in self._vocab.items()
                            if not p.startswith("<") and any(ch in _VOWEL_LETTERS for ch in p)}
            self._model = model

    def logprobs(self, audio16k: np.ndarray) -> np.ndarray:
        import torch

        self._load()
        x = (audio16k - audio16k.mean()) / np.sqrt(audio16k.var() + 1e-7)  # the feature extractor's normalisation
        t = torch.from_numpy(x.astype(np.float32))[None].to(self.device, self._model.dtype)
        with torch_threads(torch, self.threads), torch.inference_mode():
            logits = self._model(t).logits[0].float()
        return torch.log_softmax(logits, -1).cpu().numpy()

    def ids(self, phones: list[str]) -> list[int]:
        self._load()
        return [self._vocab[p] for p in phones if p in self._vocab]

    def score(self, audio16k: np.ndarray, before: list[str], word: list[str], after: list[str]) -> float | None:
        """GOP of ``word`` (phones) in a window that also holds ``before`` and ``after``."""
        b, w, a = self.ids(before), self.ids(word), self.ids(after)
        if not w:
            return None
        return word_gop(self.logprobs(audio16k), b + w + a, len(b), len(b) + len(w), self._blank, self._vowels)


def listen(checker: PhonemeChecker, audio: np.ndarray, sr: int, source: str, lang: str, listed: list[Listed],
           words=None, threshold: float = THRESHOLD) -> list[Flag]:
    """The listed words the take may say otherwise than their entries. ``words``: the recogniser's words of the take
    as (text, start, end) in seconds; None scores each word over the whole take (slower on the CPU)."""
    from folivox.qa import canonical
    from folivox.qa import words as W
    from folivox.qa.asr import _resample

    if not listed:
        return []
    a16 = _resample(audio, sr)
    ref = canonical(source, lang).split()
    if words:
        hw = [(tok, k) for k, (w, _s, _e) in enumerate(words) for tok in canonical(w, lang).split()]
        runs = W.align(ref, [t for t, _ in hw], lang)
    out = []
    for item in listed:
        toks = tuple(canonical(item.say, lang).split())
        expected = arpabet_phones(item.phonemes) if item.phonemes else espeak_phones(item.say, lang)
        for i in range(len(ref) - len(toks) + 1):
            if not toks or tuple(ref[i:i + len(toks)]) != toks:
                continue
            j = i + len(toks)
            if not words:
                gop = checker.score(a16, espeak_phones(" ".join(ref[:i]), lang), expected,
                                    espeak_phones(" ".join(ref[j:]), lang))
                w0, w1 = 0.0, len(a16) / 16000
            else:
                span = W.hyp_span(runs, i, j)
                if not span:
                    continue  # nothing heard there: the text check has failed the take already
                prev = W.hyp_span(runs, i - 1, i) if i > 0 else []
                nxt = W.hyp_span(runs, j, j + 1) if j < len(ref) else []
                ks = [hw[k][1] for k in span]
                w0, w1 = words[min(ks)][1], words[max(ks)][2]
                lo = words[hw[prev[0]][1]][1] if prev else w0 - LONE
                hi = words[hw[nxt[-1]][1]][2] if nxt else w1 + LONE
                clip = a16[max(0, int((lo - PAD) * 16000)):max(0, int((hi + PAD) * 16000))]
                before = espeak_phones(ref[i - 1], lang) if prev else []
                after = espeak_phones(ref[j], lang) if nxt else []
                gop = checker.score(clip, before, expected, after) if len(clip) > 1600 else None
            if gop is not None and gop < threshold:
                out.append(Flag(item.word, item.say, round(gop, 3), round(w0, 2), round(w1, 2)))
    return out
