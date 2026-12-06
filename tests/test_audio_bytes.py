"""The audio paths' exact output, pinned: a numpy or scipy upgrade must not change one sample of what the studio writes.

Recorded on numpy 1.26.4 / scipy 1.17.1 (CPython 3.11, x86_64 Linux) before the move to numpy 2 and Python 3.14, and
unchanged since. The input is built with integer arithmetic only, so it is the same on any numpy. Compiled float code
differs between CPU architectures (an arm64 build fuses multiply-adds), so the digests hold on x86_64 Linux, the
studio's platform, and the test is skipped elsewhere."""

from __future__ import annotations

import hashlib
import io
import platform
import sys
import wave

import numpy as np
import pytest

from folivox.audio import assemble, load, postprocess, save
from folivox.qa import asr
from folivox.tts import native
from folivox.voices import _clip_of, _resampled

pytestmark = pytest.mark.skipif(not (sys.platform.startswith("linux") and platform.machine() == "x86_64"),
                                reason="digests recorded on x86_64 Linux; other CPUs round float code differently")


def _digest(a: np.ndarray) -> str:
    return f"{a.dtype.str}{a.shape}:" + hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()[:16]


def _speechlike(n: int = 36000, seed: int = 12345) -> np.ndarray:
    """int16 samples: an LCG's noise under a slow integer envelope, with silence at both ends."""
    i = np.arange(n, dtype=np.int64)
    noise = (i * 1103515245 + seed) % 2147483648 // 65536 - 16384  # -16384..16383
    env = np.minimum(np.minimum(i, n - 1 - i), n // 4) * 4 // n  # 1 in the middle half, 0 outside
    tone = ((i * 440 * 4 // 24000) % 4 - 2) * 6000  # a coarse 440 Hz square-ish wave
    x = (noise // 3 + tone) * env
    x[: n // 10] = 0
    x[-n // 10:] = 0
    return x.astype(np.int16)


def _wav(samples: np.ndarray, sr: int, width: int, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(sr)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


PCM = _speechlike()


def test_the_input_itself_is_fixed():
    assert _digest(PCM) == GOLDEN["input"]


def test_server_wav_decode():
    x16, sr = native.decode_wav(_wav(PCM, 24000, 2))
    x32, _ = native.decode_wav(_wav(PCM.astype("<i4") * 65536, 24000, 4))
    x8, _ = native.decode_wav(_wav((PCM.astype(np.int32) // 256 + 128).astype(np.uint8), 24000, 1))
    st, _ = native.decode_wav(_wav(np.stack([PCM, PCM[::-1]], axis=1).reshape(-1), 24000, 2, channels=2))
    assert sr == 24000
    assert [_digest(x) for x in (x16, x32, x8, st)] == GOLDEN["decode"]


def test_take_postprocess_and_save(tmp_path):
    x, sr = native.decode_wav(_wav(PCM, 24000, 2))
    loud = postprocess(x * np.float32(1.7), sr)  # over full scale: the 0.99 peak path
    quiet = postprocess(x * np.float32(0.3), sr)
    save(tmp_path / "a.flac", loud, sr)
    import soundfile as sf

    stored, _ = sf.read(str(tmp_path / "a.flac"), dtype="int16")
    back, _ = load(tmp_path / "a.flac")
    assert [_digest(loud), _digest(quiet), _digest(stored), _digest(back)] == GOLDEN["take"]


def test_qa_resample_to_16k():
    x, sr = native.decode_wav(_wav(PCM, 24000, 2))
    assert [_digest(asr._resample(x, sr)), _digest(asr._resample(x, 44100))] == GOLDEN["qa_resample"]


def test_voice_clip_resample_and_trim():
    x = PCM.astype(np.float32) / 32768.0
    clip = _clip_of(_resampled(x, 44100, np))
    assert [_digest(_resampled(x, 44100, np)), _digest(_resampled(x, 16000, np)), _digest(clip)] == GOLDEN["voice"]


def test_chapter_loudness():
    x = PCM.astype(np.float32) / 32768.0
    long = np.concatenate([np.zeros(7200, np.float32), x, x[::-1] * np.float32(0.5), np.zeros(4800, np.float32)])
    values = [repr(assemble.integrated_lufs(long, sr)) for sr in (24000, 44100)]
    assert [_digest(assemble._k_weighting(24000)), _digest(assemble._k_weighting(44100)), *values] == GOLDEN["loudness"]


GOLDEN = {
    "input": "<i2(36000,):57637b2c966ab346",
    "decode": [
        "<f4(36000,):c0490426b1108c85",
        "<f4(36000,):c0490426b1108c85",
        "<f4(36000,):9115a2da6ef4e572",
        "<f4(36000,):3b4d440c933eed0c",
    ],
    "take": [
        "<f4(20160,):a0cd570c15cfed92",
        "<f4(20160,):45d85354e4346990",
        "<i2(20160,):82c0ddb52e3e2ce9",
        "<f4(20160,):08fb5cb78e430c2c",
    ],
    "qa_resample": [
        "<f4(24000,):3bdf07b0dcfed937",
        "<f4(13062,):bfc0c3979638e173",
    ],
    "voice": [
        "<f4(19592,):3d05c959d59463e4",
        "<f4(54000,):b7870389c9899b6f",
        "<f4(14880,):7a848aa31557613a",
    ],
    "loudness": [
        "<f8(2, 6):7c4a9e7aeeba33a1",
        "<f8(2, 6):ef9d2d8befe26dd2",
        "-15.908076180758354",
        "-16.299335330221247",
    ],
}
