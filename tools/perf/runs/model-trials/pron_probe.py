"""Deeper trial 2026-12-03: does a model follow the studio's pronunciation input? For each of the pronunciation spike's 15
names (pron_tune_targets.json, public domain; texts as the spike's probes made them), the carrier "Then {} came in." is
said four ways: the word as written, the target as a plain respelling (hyphens, what every engine gets), the target as
CosyVoice 3's phoneme tokens ([K][W][OW1][TH], the lexicon's /ARPAbet/ form) and as Fish's
<|phoneme_start|>ARPAbet<|phoneme_end|> tag. Each take is scored by Folivox's phoneme check (qa.phonemes: goodness of
pronunciation of the target phones, 0 = exactly the target, the render's flag threshold -1.25) and transcribed by Whisper
(to see markup read aloud). Same seed for every take, as the spike.

    python pron_probe.py --model voxcpm2 --cv3 probe-cosyvoice3.json --fish probe2-fish-s2.json --phoneme-model /hf/... --out OUT.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trial import MODELS, SERVER, gpu_mib, ref_wav, request, voices_dir  # noqa: E402

SEED = 7
VOICE = "en-peter-yearsley"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=sorted(MODELS))
    ap.add_argument("--cv3", required=True)
    ap.add_argument("--fish", required=True)
    ap.add_argument("--phoneme-model", required=True)
    ap.add_argument("--whisper", default="/mw/whisper-large-v3-turbo")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    work = out.parent / f"probe-{a.model}"
    work.mkdir(parents=True, exist_ok=True)
    import os
    os.environ["FOLIVOX_NATIVE_DIR"] = str(work / "native")
    from faster_whisper import WhisperModel

    from folivox.qa import phonemes as Ph
    from folivox.qa.asr import _resample
    from folivox.tts import native

    cv3 = json.loads(Path(a.cv3).read_text("utf-8"))["names"]
    fish = json.loads(Path(a.fish).read_text("utf-8"))["names"]
    m = MODELS[a.model]
    cat = {v["id"]: v for v in json.loads((voices_dir() / "catalog.json").read_text(encoding="utf-8"))}
    ref = ref_wav(VOICE, m["ref_sr"], work)
    res = {"model": a.model, "voice": VOICE, "seed": SEED, "gpu_start_mib": gpu_mib(), "names": {}}
    fw = WhisperModel(a.whisper, device="cuda", compute_type="int8_float16")
    checker = Ph.PhonemeChecker("cuda", a.phoneme_model)
    before, after = Ph.espeak_phones("Then", "en"), Ph.espeak_phones("came in", "en")
    opts = dict(m.get("session", {}))
    wt = native.WEIGHT_TYPES[m["weight_type"]] if m.get("weight_type") else "native"
    srv = native.Server(native.Spec(SERVER, Path(m["path"]), "cuda", wt, 12, family=m["family"],
                                    options=tuple(sorted(opts.items()))))
    t0 = time.time()
    srv.start()
    res["load_s"] = round(time.time() - t0, 2)
    try:
        request(srv.port, m, "Warm up.", ref, cat[VOICE]["transcript"], 1)
        for word, c in cv3.items():
            f = fish[word]
            target = Ph.arpabet_phones(c["target_arpabet"])
            row = {"target_arpabet": c["target_arpabet"]}
            for form, text in (("written", f["written"]["text"]), ("respelling", f["target_plain"]["text"]),
                               ("cv3_tokens", c["target_phonemes"]["text"]), ("fish_tag", f["target_phonemes"]["text"])):
                audio, sr = request(srv.port, m, text, ref, cat[VOICE]["transcript"], SEED)
                a16 = _resample(audio, sr)
                g = checker.score(a16, before, target, after)
                segs, _ = fw.transcribe(a16, language="en", temperature=0.0, beam_size=5)
                hyp = " ".join(s.text.strip() for s in segs)
                row[form] = {"text": text, "score": None if g is None else round(g, 3), "hyp": hyp,
                             "audio_s": round(len(audio) / sr, 2)}
            res["names"][word] = row
            print(json.dumps({word: {k: (v["score"], v["hyp"]) for k, v in row.items() if isinstance(v, dict)}},
                  ensure_ascii=False), flush=True)
    finally:
        srv.stop()
        res["gpu_end_mib"] = gpu_mib()
        out.write_text(json.dumps(res, indent=1, ensure_ascii=False), "utf-8")
    for form in ("written", "respelling", "cv3_tokens", "fish_tag"):
        ok = sum(1 for r in res["names"].values() if r[form]["score"] is not None and r[form]["score"] >= -1.25)
        print(form, f"{ok}/{len(res['names'])} at -1.25", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
