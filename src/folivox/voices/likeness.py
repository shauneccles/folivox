"""Likeness: does a render made with the clip sound like the reader?

The check renders a few fixed public-domain sentences (likeness_texts.json) with the clip, then compares speaker
embeddings: each render against the clip, and against any other recording the reader gave (the longer upload the clip
was cut from). A clip that does not carry the voice well makes renders that drift away from it.

The embedding model is CAM++, the speaker model CosyVoice 3 itself ships (``campplus.onnx`` in its model folder):
80-bin Kaldi filter banks at 16 kHz, mean-normalised, as CosyVoice's own frontend computes them, on the CPU through
onnxruntime. CosyVoice conditions on this embedding, so its round trip is an optimistic measure for it; Fish S2 does
not use it. Edges were calibrated on the bundled catalog (docs/perf/2026-12-01/clip-quality-calibration.md).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path

import numpy as np

from folivox.voices import PACKAGE_DIR
from folivox.voices.quality import Light, worst

# cosine (amber edge, red edge): at or above the first is green, below the second red. Calibrated 2026-12-01 (docs/perf/
# 2026-12-01/clip-quality-calibration.md): 95 % of the catalog's test lines score 0.767 or more against their own clip;
# 95 % of test lines against another reader of the same language score 0.492 or less.
LIKENESS = (0.75, 0.50)
EMBED_SR = 16000


@cache
def _texts() -> dict:
    return json.loads((PACKAGE_DIR / "likeness_texts.json").read_text(encoding="utf-8"))


def texts(lang: str) -> list[str]:
    """Three public-domain sentences in ``lang`` (English for a language without its own)."""
    entry = _texts().get(lang) or _texts()["en"]
    return list(entry["texts"])


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    a, b = np.asarray(a, np.float64).ravel(), np.asarray(b, np.float64).ravel()
    n = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(a @ b / n) if n else 0.0


@dataclass
class Likeness:
    to_clip: float | None = None  # mean cosine of the renders to the clip
    to_source: float | None = None  # mean cosine of the renders to the reader's longer recording
    light: Light = "unknown"
    reason: str | None = None  # why it was not measured
    pending: bool = False  # the test lines are still being made

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> Likeness:
        return cls(**{k: d.get(k) for k in ("to_clip", "to_source", "light", "reason")}, pending=bool(d.get("pending")))


def _light(x: float | None) -> Light:
    if x is None:
        return "unknown"
    amber, red = LIKENESS
    return "green" if x >= amber else "amber" if x >= red else "red"


def judge(to_clip: float | None, to_source: float | None, reason: str | None = None) -> Likeness:
    def r(x):
        return None if x is None else round(float(x), 4)

    return Likeness(r(to_clip), r(to_source), worst([_light(to_clip), _light(to_source)]), reason)


class Embedder:
    """CAM++ speaker embeddings (L2-normalised) through onnxruntime on the CPU."""

    def __init__(self, model: Path):
        import onnxruntime
        import torchaudio.compliance.kaldi  # noqa: F401  # embed()'s features: no torch, no embedder (pymupdf brings onnxruntime)

        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(str(model), sess_options=opts,
                                                     providers=["CPUExecutionProvider"])

    def embed(self, audio: np.ndarray, sr: int) -> np.ndarray:
        import torch
        import torchaudio.compliance.kaldi as kaldi

        from folivox.qa.asr import _resample

        x = torch.from_numpy(_resample(np.asarray(audio, np.float32), sr, EMBED_SR)).unsqueeze(0)
        feat = kaldi.fbank(x, num_mel_bins=80, dither=0, sample_frequency=EMBED_SR)
        feat = feat - feat.mean(dim=0, keepdim=True)
        name = self._session.get_inputs()[0].name
        e = np.asarray(self._session.run(None, {name: feat.unsqueeze(0).numpy()})[0], np.float64).ravel()
        n = float(np.linalg.norm(e))
        return e / n if n else e


def model_path() -> Path:
    from folivox.tts import weights

    return weights.default_model_dir() / "campplus.onnx"


def default_embedder() -> Embedder | None:
    """CAM++ from the CosyVoice 3 model folder; None when it or its libraries are not on this computer."""
    path = model_path()
    if not path.is_file():
        return None
    try:
        return Embedder(path)
    except ImportError:
        return None
