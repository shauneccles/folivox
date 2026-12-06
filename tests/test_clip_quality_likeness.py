"""Likeness: a render made with the clip, compared with the clip by CAM++ embeddings (folivox.voices.likeness)."""
import json
import sys
import types

import numpy as np
import pytest

from folivox import voices as catalog
from folivox.voices import PACKAGE_DIR, likeness
from folivox.voices.likeness import cosine, default_embedder, judge, texts

CJK = ("zh", "ja", "ko")


def test_every_catalog_language_has_three_public_domain_sentences():
    data = json.loads((PACKAGE_DIR / "likeness_texts.json").read_text(encoding="utf-8"))
    for lang in {v.lang for v in catalog.bundled()}:
        got = texts(lang)
        lo, hi = (20, 120) if lang in CJK else (40, 200)
        assert len(got) == 3 and all(lo <= len(t) <= hi for t in got), (lang, [len(t) for t in got])
        assert data[lang]["source"].strip()


def test_a_language_without_sentences_reads_english():
    assert texts("xx") == texts("en")


def test_judge_edges():
    assert judge(0.9, None).light == "green"
    assert judge(0.6, None).light == "amber"
    assert judge(0.3, None).light == "red"
    assert judge(None, None).light == "unknown"
    assert judge(0.9, 0.3).light == "red"  # a render unlike the reader's other recording


def test_cosine():
    a = np.array([1.0, 0.0])
    assert cosine(a, a) == pytest.approx(1.0) and cosine(a, np.array([0.0, 1.0])) == pytest.approx(0.0)


def test_cam_plus_plus_tells_two_readers_apart():
    sf = pytest.importorskip("soundfile")
    emb = default_embedder()
    if emb is None:
        pytest.skip("no campplus.onnx, or no torch or onnxruntime, here")

    def read(name):
        x, sr = sf.read(str(PACKAGE_DIR / name), dtype="float32", always_2d=True)
        return x.mean(axis=1), sr

    a, sr = read("en-ben-tucker.flac")
    b, sr2 = read("en-anna-simon.flac")
    half = len(a) // 2
    same = cosine(emb.embed(a[:half], sr), emb.embed(a[half:], sr))
    other = cosine(emb.embed(a[:half], sr), emb.embed(b, sr2))
    assert same > other + 0.2, (same, other)


def test_no_embedder_where_onnxruntime_has_no_torchaudio(tmp_path, monkeypatch):
    # pymupdf brings onnxruntime into the core install, without torch: no embedder then, not one whose embed() fails.
    # A stub model and a stub onnxruntime, so this runs without campplus.onnx (CI).
    model = tmp_path / "campplus.onnx"
    model.write_bytes(b"stub")
    monkeypatch.setattr(likeness, "model_path", lambda: model)
    ort = types.SimpleNamespace(SessionOptions=types.SimpleNamespace, InferenceSession=lambda *a, **k: object())
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    for name in ("torchaudio", "torchaudio.compliance", "torchaudio.compliance.kaldi"):
        monkeypatch.setitem(sys.modules, name, None)
    assert default_embedder() is None
