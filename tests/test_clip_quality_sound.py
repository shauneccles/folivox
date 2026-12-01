"""The sound of a reference clip: SNR, clipping, reverberation, level and silences (folivox.voices.quality).

Real speech: a bundled LibriVox clip (public domain), and copies of it made worse the way a reader's recording can be.
"""
from __future__ import annotations

import numpy as np
import pytest

sf = pytest.importorskip("soundfile")

from folivox.voices import PACKAGE_DIR  # noqa: E402
from folivox.voices.degrade import add_noise, add_reverb, clip  # noqa: E402
from folivox.voices.quality import Sound, measure, worst  # noqa: E402

FIELDS = ("snr_db", "clipped", "c50_db", "level_spread_db", "lead_s", "trail_s")


@pytest.fixture(scope="module")
def speech():
    x, sr = sf.read(str(PACKAGE_DIR / "en-ben-tucker.flac"), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


@pytest.fixture(scope="module")
def clean(speech):
    return measure(*speech)


def test_a_catalog_clip_is_clean(clean):
    assert all(getattr(clean, f) is not None for f in FIELDS), clean
    assert clean.light() == "green", clean.lights()


def test_noise_lowers_the_snr(speech, clean):
    x, sr = speech
    noisy = measure(add_noise(x, sr, 10), sr)
    assert noisy.snr_db < clean.snr_db - 8
    assert noisy.lights()["snr_db"] != "green"


def test_reverb_lowers_c50(speech, clean):
    x, sr = speech
    wet = measure(add_reverb(x, sr, 0.8), sr)
    assert wet.c50_db is not None and wet.c50_db < clean.c50_db - 5
    assert wet.lights()["c50_db"] != "green"


def test_clipping_is_seen_after_renormalising(speech, clean):
    x, sr = speech
    hard = measure(clip(x, 8.0), sr)
    assert hard.clipped > 10 * clean.clipped
    assert hard.lights()["clipped"] == "red"


def test_silence_before_and_after(speech):
    x, sr = speech
    pad = np.zeros(3 * sr, np.float32)  # past the calibrated red edge (2 s)
    s = measure(np.concatenate([pad, x, pad]), sr)
    assert abs(s.lead_s - 3.0) < 0.2 and abs(s.trail_s - 3.0) < 0.2
    assert s.lights()["lead_s"] == "red"


@pytest.mark.parametrize("kind", ["zeros", "tone", "noise"])
def test_no_speech_is_unknown_not_an_error(kind):
    sr = 24000
    t = np.arange(8 * sr) / sr
    x = {"zeros": np.zeros_like(t), "tone": 0.3 * np.sin(2 * np.pi * 440 * t),
         "noise": np.random.default_rng(0).normal(0, 0.1, len(t))}[kind].astype(np.float32)
    s = measure(x, sr)
    assert s.light() == "unknown", s
    assert s.score() == 1.0


def test_worst_light():
    assert worst(["green", "amber", "unknown"]) == "amber"
    assert worst(["green", "red", "amber"]) == "red"
    assert worst(["unknown", "unknown"]) == "unknown"
    assert worst(["unknown", "green"]) == "green"


def test_a_sound_round_trips_to_json(clean):
    d = clean.to_json()
    assert set(FIELDS) <= set(d) and d["light"] == "green" and set(d["lights"]) == set(FIELDS)
    assert Sound.from_json(d) == clean
