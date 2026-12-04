"""Lure-TTS-0.6B against what audio.cpp's qwen3_tts loader expects, with no GPU (model trials 2026-12-02).

    python3 lure_check.py LURE_DIR QWEN_BASE_REF_DIR OUT_JSON

Checks, each PASS/FAIL:
  1. every file the qwen3_tts safetensors source names (model_specs/qwen3_tts.json in the live image) is present;
  2. config.json carries what the loader requires (assets.cpp: tts_model_type parsed as a variant, tokenizer_type
     qwen3_tts_tokenizer_12hz, speech tokenizer model_type qwen3_tts_tokenizer_12hz) and equals Qwen3-TTS-12Hz-0.6B-Base's;
  3. the other JSON sidecars equal the Base's;
  4. model.safetensors has the same tensor names, shapes and dtypes as the Base's (the Base's header read from the hub
     with an HTTP range request; nothing else downloaded);
  5. speech_tokenizer/model.safetensors is byte-identical to the Base's (hub LFS sha256).
Anything Lure adds (lure.json) is reported.
"""
import hashlib
import json
import struct
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base/resolve/5d83992436eae1d760afd27aff78a71d676296fc/"
BASE_TOK_SHA = "836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258"
NEEDED = ["config.json", "generation_config.json", "tokenizer_config.json", "vocab.json", "merges.txt",
          "speech_tokenizer/config.json", "model.safetensors", "speech_tokenizer/model.safetensors"]
results = []


def check(name, ok, detail=""):
    results.append({"check": name, "pass": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail else ""), flush=True)


def header_local(p: Path) -> dict:
    with p.open("rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return json.loads(f.read(n))


def header_remote(url: str) -> dict:
    def rng(a, b):
        req = urllib.request.Request(url, headers={"Range": f"bytes={a}-{b}"})
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            return r.read()
    n = struct.unpack("<Q", rng(0, 7))[0]
    return json.loads(rng(8, 8 + n - 1))


def layout(h: dict) -> dict:
    return {k: (v["dtype"], tuple(v["shape"])) for k, v in h.items() if k != "__metadata__"}


def main():
    lure, ref, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    missing = [f for f in NEEDED if not (lure / f).is_file()]
    check("files the qwen3_tts safetensors source names are present", not missing, f"missing {missing}" if missing else
          ", ".join(NEEDED))
    cfg = json.loads((lure / "config.json").read_text())
    st = json.loads((lure / "speech_tokenizer/config.json").read_text())
    check("config.json: tts_model_type / tokenizer_type / speech tokenizer model_type",
          cfg.get("tts_model_type") == "base" and cfg.get("tokenizer_type") == "qwen3_tts_tokenizer_12hz"
          and st.get("model_type") == "qwen3_tts_tokenizer_12hz",
          f"tts_model_type={cfg.get('tts_model_type')!r} tts_model_size={cfg.get('tts_model_size')!r} "
          f"tokenizer_type={cfg.get('tokenizer_type')!r} speech model_type={st.get('model_type')!r}")
    for f in ["config.json", "generation_config.json", "preprocessor_config.json", "tokenizer_config.json",
              "speech_tokenizer/config.json"]:
        a, b = json.loads((lure / f).read_text()), json.loads((ref / f).read_text())
        diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        check(f"{f} equals Qwen3-TTS-12Hz-0.6B-Base's", not diff, f"differs in {diff}" if diff else "identical")
    lh = layout(header_local(lure / "model.safetensors"))
    bh = layout(header_remote(BASE + "model.safetensors"))
    only_l, only_b = sorted(set(lh) - set(bh)), sorted(set(bh) - set(lh))
    shape = sorted(k for k in set(lh) & set(bh) if lh[k] != bh[k])
    check("model.safetensors: same tensor names, dtypes and shapes as the Base", not (only_l or only_b or shape),
          f"{len(lh)} tensors; only in Lure {only_l[:5]}, only in Base {only_b[:5]}, shape/dtype differs {shape[:5]}")
    meta = header_local(lure / "model.safetensors").get("__metadata__")
    tok = lure / "speech_tokenizer/model.safetensors"
    sha = hashlib.sha256(tok.read_bytes()).hexdigest() if tok.is_file() else None
    check("speech_tokenizer/model.safetensors is the Base's (sha256)", sha == BASE_TOK_SHA, str(sha))
    extra = sorted(str(p.relative_to(lure)) for p in lure.rglob("*") if p.is_file() and not p.name.endswith(".ok")
                   and not (ref / p.relative_to(lure)).exists() and str(p.relative_to(lure)) not in NEEDED)
    lj = (lure / "lure.json").read_text() if (lure / "lure.json").exists() else None
    res = {"results": results, "lure_metadata": meta, "extra_files": extra, "lure_json": lj,
           "dtypes": sorted({v[0] for v in lh.values()}), "tensors": len(lh)}
    out.write_text(json.dumps(res, indent=1) + "\n")
    print("EXTRA", extra, "lure.json:", lj)
    return 0 if all(r["pass"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
