"""A clean recording made worse the way a reader's recording can be: background noise, a room's echo, clipping.

Used by the clip check's tests and its calibration (tools/perf/voices/clip_quality_calibrate.py) on the bundled catalog
voices; never on a reader's voice. Each result is renormalised to a 0.9 peak, as a stored voice is (voices.add).
"""
from __future__ import annotations

import numpy as np


def _peak(y: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.abs(y).max()) if y.size else 0.0
    return (y * (peak / m) if m > 0 else y).astype(np.float32)


def add_noise(x: np.ndarray, sr: int, snr_db: float, seed: int = 0) -> np.ndarray:
    """White noise at ``snr_db`` below the recording's mean power."""
    x = np.asarray(x, np.float64)
    power = float(np.mean(x**2)) or 1e-12
    noise = np.random.default_rng(seed).normal(0.0, np.sqrt(power / 10 ** (snr_db / 10)), len(x))
    return _peak(x + noise)


def add_reverb(x: np.ndarray, sr: int, rt60_s: float, seed: int = 0) -> np.ndarray:
    """A room: the direct sound plus an exponentially decaying noise tail (60 dB in ``rt60_s``) of equal energy."""
    from scipy.signal import fftconvolve

    n = int(1.2 * rt60_s * sr)
    t = np.arange(n) / sr
    tail = np.random.default_rng(seed).normal(0.0, 1.0, n) * np.exp(-6.91 * t / rt60_s)
    tail[: int(0.005 * sr)] = 0.0  # the first reflections arrive after the direct sound
    tail /= np.sqrt(np.sum(tail**2)) or 1.0
    rir = tail
    rir[0] = 1.0
    return _peak(fftconvolve(np.asarray(x, np.float64), rir)[: len(x)])


def clip(x: np.ndarray, gain: float) -> np.ndarray:
    """Recorded ``gain`` times too loud: everything past full scale is cut flat, then brought back to a 0.9 peak."""
    x = np.asarray(x, np.float64)
    m = float(np.abs(x).max()) or 1.0
    return _peak(np.clip(x / m * gain, -1.0, 1.0))
