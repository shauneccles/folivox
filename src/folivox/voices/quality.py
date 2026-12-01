"""How a reference clip sounds: noise, clipping, a room's echo, an uneven level and long silences.

A reader's voice is a short clip that CosyVoice 3 and Fish S2 imitate in every fragment, faults included
(docs/superpowers/specs/2026-12-01-reference-clip-quality-design.md). Each measure is cheap signal analysis on the
clip itself, with the speech and pause split of the window search (voices/search.py); none needs a model.

- ``snr_db``: the median level of speech over the noise, the quietest 5 % of each 3 s stretch, taking the 90th
  percentile of those: noise in a part of the clip counts, as a median of all pauses would hide it.
- ``clipped``: the share of samples at the clip's own peak. A stored clip is renormalised to a 0.9 peak, so full
  scale is wherever the peak is; a clipped wave piles up there, speech does not.
- ``c50_db``: clarity, from how fast the phrase ends die away (the fastest tenth of their decays gives T60, and an
  exponential decay of that T60 gives C50). A dry recording ends a phrase in tens of milliseconds; a room's echo draws
  every end out, while speech itself fades slowly at some ends and not others.
- ``level_spread_db``: how much the level moves from phrase to phrase (a reader leaning away from the microphone).
- ``lead_s``, ``trail_s``: silence before the first and after the last phrase.

A measure that cannot be made (no phrase found: silence, a tone, noise alone) is None, and its light is "unknown".
Thresholds were calibrated on the bundled catalog and degraded copies of it (docs/perf/2026-12-01/
clip-quality-calibration.md).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Literal

import numpy as np

Light = Literal["green", "amber", "red", "unknown"]
_RANK = {"unknown": -1, "green": 0, "amber": 1, "red": 2}

# metric -> (amber edge, red edge, higher is better)
# Calibrated 2026-12-01 on the 64 bundled voices and degraded copies (docs/perf/2026-12-01/clip-quality-calibration.md):
# each green edge keeps at least 95 % of the catalog green; each red edge is set to catch the worst degradation step.
THRESHOLDS: dict[str, tuple[float, float, bool]] = {
    "snr_db": (17.0, 13.5, True),
    "clipped": (0.001, 0.01, False),
    "c50_db": (2.0, 0.0, True),
    "level_spread_db": (4.0, 8.0, False),
    "lead_s": (1.0, 2.0, False),
    "trail_s": (0.8, 2.0, False),
}
NOISE_BLOCK_S = 3.0  # noise: the quietest 5 % of each 3 s stretch, then the noisiest tenth of those stretches
NOISE_QUIET = 5
NOISE_WORST = 90
DECAY_FAST = 10  # C50 from the fastest phrase ends: speech fades of itself, a room only lengthens every fade
C50_CAP = 30.0  # dB: a decay faster than this measures is as dry as it gets
STEP = 0.01  # seconds per frame of the decay analysis


def worst(lights: Iterable[Light]) -> Light:
    """The worst known light; "unknown" only when nothing is known."""
    known = [x for x in lights if x != "unknown"]
    return max(known, key=_RANK.__getitem__) if known else "unknown"


def light_of(metric: str, value: float | None) -> Light:
    if value is None:
        return "unknown"
    amber, red, higher = THRESHOLDS[metric]
    if higher:
        return "green" if value >= amber else "amber" if value >= red else "red"
    return "green" if value <= amber else "amber" if value <= red else "red"


@dataclass
class Sound:
    snr_db: float | None = None
    clipped: float | None = None
    c50_db: float | None = None
    level_spread_db: float | None = None
    lead_s: float | None = None
    trail_s: float | None = None
    seconds: float = 0.0
    worst_snr_db: float | None = None  # speech over its noisiest 2 s: no light; it ranks stretches of one recording

    def lights(self) -> dict[str, Light]:
        return {m: light_of(m, getattr(self, m)) for m in THRESHOLDS}

    def light(self) -> Light:
        return worst(self.lights().values())

    def score(self) -> float:
        """0..1: green 1, amber 0.5, red 0, unknown left out (1.0 when nothing is known)."""
        vals = [{"green": 1.0, "amber": 0.5, "red": 0.0}[x] for x in self.lights().values() if x != "unknown"]
        return sum(vals) / len(vals) if vals else 1.0

    def to_json(self) -> dict:
        return {**{f.name: getattr(self, f.name) for f in fields(self)}, "lights": self.lights(), "light": self.light()}

    @classmethod
    def from_json(cls, d: dict) -> Sound:
        return cls(**{f.name: d.get(f.name) for f in fields(cls) if f.name in d})


def _to_16k(audio: np.ndarray, sr: int) -> np.ndarray:
    from folivox.voices.search import ANALYSIS_SR

    x = np.asarray(audio, np.float32)
    if sr == ANALYSIS_SR:
        return x
    from math import gcd

    from scipy.signal import resample_poly

    g = gcd(sr, ANALYSIS_SR)
    return resample_poly(x, ANALYSIS_SR // g, sr // g).astype(np.float32)


def _fine_db(x16: np.ndarray) -> np.ndarray:
    """Level in dB per 10 ms (20 ms windows)."""
    hop, win = int(16000 * STEP), int(16000 * STEP * 2)
    n = max(0, (len(x16) - win) // hop + 1)
    if n == 0:
        return np.zeros(0, np.float32)
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    return (10 * np.log10((x16[idx] ** 2).mean(axis=1) + 1e-12)).astype(np.float32)


def _t60s(db: np.ndarray, ends: list[float], floor: float) -> list[float]:
    """T60 of each phrase end (seconds) from the slope of its decay, 5 to 25 dB below its last loud 50 ms."""
    out = []
    for end in ends:
        e = int(round(end / STEP))
        a = max(0, e - 30)
        if e - a < 5 or e >= len(db):
            continue
        k0 = a + int(np.argmax(db[a:e]))
        top = float(db[k0])
        stop = max(top - 25.0, floor + 5.0)
        if stop > top - 10.0:
            continue  # too close to the noise to see a decay
        seg, low = [], top
        for k in range(k0 + 1, min(len(db), k0 + 80)):
            v = float(db[k])
            if v > low + 3.0:
                break  # the next sound starts
            low = min(low, v)
            if v <= top - 5.0:
                seg.append((k, v))
            if v <= stop:
                break
        if len(seg) < 4:
            continue
        ks, vs = np.array([s[0] for s in seg], float), np.array([s[1] for s in seg], float)
        slope = float(np.polyfit(ks * STEP, vs, 1)[0])  # dB per second
        if slope < 0:
            out.append(-60.0 / slope)
    return out


GAP_S = 0.25  # pauses shorter than this are inside a phrase
MIN_PHRASE_S = 0.2


def local_floor(db: np.ndarray, around_s: float = 3.0, step_s: float = 1.5) -> np.ndarray:
    """Each frame's floor: the 10th percentile of the frames within ``around_s`` of it (a long recording's quiet and
    noisy stretches each have their own)."""
    from folivox.voices.search import FRAME_S

    n, half, step = len(db), int(around_s / FRAME_S), max(1, int(step_s / FRAME_S))
    out = np.empty(n, np.float32)
    for a in range(0, n, step):
        out[a:a + step] = np.percentile(db[max(0, a - half):min(n, a + step + half)], 10)
    return out


def _phrases(db: np.ndarray, floor) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Frames louder than the floor by 10 dB, short gaps closed, as (first, one past last) frame runs. Unlike the window
    search's phrases, no pitch or band test: a clip is one reader's speech already, and a low voice keeps most of its
    energy under the search's speech band."""
    from folivox.voices.search import FRAME_S, _runs

    loud = db > np.asarray(floor) + 10
    joined = loud.copy()
    runs = _runs(loud)
    for (_, e0), (s1, _) in zip(runs, runs[1:], strict=False):
        if (s1 - e0) * FRAME_S <= GAP_S:
            joined[e0:s1] = True
    return joined, [(a, b) for a, b in _runs(joined) if (b - a) * FRAME_S >= MIN_PHRASE_S]


def measure(audio: np.ndarray, sr: int) -> Sound:
    from folivox.voices.search import FRAME_S, frame_features

    audio = np.asarray(audio, np.float32)
    seconds = round(len(audio) / sr, 3) if sr else 0.0
    x16 = _to_16k(audio, sr)
    fr = frame_features(x16)
    if len(fr.db) == 0:
        return Sound(seconds=seconds)
    floor = float(np.percentile(fr.db, 10))
    joined, phrases = _phrases(fr.db, floor)
    if not phrases:
        return Sound(seconds=seconds)
    speech = fr.db > floor + 10
    level = float(np.median(fr.db[speech]))
    n = max(1, int(NOISE_BLOCK_S / FRAME_S))
    floors = [float(np.percentile(fr.db[i:i + n], NOISE_QUIET))
              for i in range(0, max(1, len(fr.db) - n + 1), max(1, n // 2))]
    noise = float(np.percentile(floors, NOISE_WORST))
    worst = level - float(np.max(floors))
    peak = float(np.abs(audio).max())
    clipped = float(np.mean(np.abs(audio) >= 0.98 * peak)) if peak > 0 else None
    t60 = _t60s(_fine_db(x16), [b * FRAME_S for _, b in phrases], floor)
    c50 = None
    if t60:
        t = float(np.percentile(t60, DECAY_FAST))
        c50 = min(C50_CAP, 10 * np.log10(max(np.expm1(0.691 / t), 1e-6)))
    meds = [float(np.median(fr.db[a:b][speech[a:b]])) for a, b in phrases if speech[a:b].any()]
    spread = float(np.std(meds)) if len(meds) >= 2 else None

    def r(v, n=2):
        return None if v is None else round(float(v), n)

    return Sound(snr_db=r(level - noise), clipped=r(clipped, 5), c50_db=r(c50), level_spread_db=r(spread),
                 lead_s=r(phrases[0][0] * FRAME_S), trail_s=r(max(0.0, seconds - phrases[-1][1] * FRAME_S)),
                 seconds=seconds, worst_snr_db=r(worst))
