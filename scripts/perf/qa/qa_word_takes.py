"""Render the word-check take set (qa-word-check, 2026-12-01): names, swapped words and native non-English takes.

Runs inside the qa-word-check sandbox (homelab/folivox:fork, narrate-data read-only at /data, this branch at /w, a
writable dir at /sb). One engine per call, so a GPU turn stays short:

    python /w/scripts/perf/qa/qa_word_takes.py --out /sb/wordset --engine cosyvoice3 [--part good|bad|all]
    python /w/scripts/perf/qa/qa_word_takes.py --out /sb/wordset --engine fish_audio --part good

Voices are Folivox's stock LibriVox voices (public domain, src/folivox/voices). A fragment with a "lexicon" is read the
way a render reads it with that Words to check entry: the engine gets the respelling, and QA compares the take with the
respelled text (Lexicon.apply(quality_control=True)). A spoken variant replaces say[0] with say[1] in what the engine
is given, while the reference stays the fragment's: a mispronounced name is the engine being given a wrong respelling,
a swapped word the engine reading another word. Writes <out>/takes/<id>.wav (raw engine output) and merges rows into
<out>/manifest.json (same fields as qa_takes.py, plus "orig", "lexicon" and "voice").
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import subprocess
import time
from pathlib import Path

import soundfile as sf

HERE = Path(__file__).resolve().parent
EVALSET = HERE / "qa_word_evalset.json"
SERVER = "/data/share/folivox/native/bin/v0.9.4-ubuntu-x64-cuda12.8/audiocpp_server"
MODELS = {"cosyvoice3": "/data/share/folivox/native/models/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf",
          "fish_audio": "/data/share/folivox/engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF/"
                        "fish-audio-s2-pro-q8_0.gguf"}
RATE = {"cosyvoice3": 24000, "fish_audio": 44100}
VOICES = HERE.parent.parent / "src" / "folivox" / "voices"


def respelled(frag: dict) -> str:
    """The text the engine is given and QA compares with, as a render makes it with the fragment's lexicon."""
    text = frag["text"]
    if frag.get("lexicon"):
        from folivox.text.pronounce import Lexicon

        lex = Lexicon()
        for word, say in frag["lexicon"]:
            lex = lex.with_entry(word, say)
        text = lex.apply(text, quality_control=True)
    return text


def jobs_for(data: dict, engine: str, part: str) -> list[dict]:
    frags = {f["id"]: f for f in data["fragments"]}
    out = []
    if part in ("good", "all"):
        for f in data["fragments"]:
            keys = next(v for pat, v in data["renders"]["good"].items() if fnmatch.fnmatch(f["id"], pat))
            for k in keys:
                ref = respelled(f)
                out.append({"id": f"{f['id']}-{k}", "of": f["id"], "say": ref, "text": ref, "kind": "good",
                            "expect": "pass", "vk": k})
    if part in ("bad", "all"):
        for v in data["spoken_variants"]:
            f = frags[v["of"]]
            ref = respelled(f)
            old, new = v["say"]
            assert old in ref, (v["id"], old)
            for k in v.get("voices", data["renders"]["bad"]):
                out.append({"id": f"{v['id']}-{k}", "of": f["id"], "say": ref.replace(old, new, 1), "text": ref,
                            "kind": v["kind"], "expect": "fail", "vk": k})
    return [j for j in out if data["voices"][j["vk"]]["engine"] == engine]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--engine", required=True, choices=sorted(MODELS))
    ap.add_argument("--part", default="all", choices=("good", "bad", "all"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--budget", type=float, default=0, help="start no new take after this many seconds (0: no limit);"
                    " the next call goes on where this one stopped")
    a = ap.parse_args()
    out = Path(a.out)
    data = json.loads(EVALSET.read_text(encoding="utf-8"))
    catalog = {v["id"]: v for v in json.loads((VOICES / "catalog.json").read_text(encoding="utf-8"))}
    frags = {f["id"]: f for f in data["fragments"]}
    jobs = jobs_for(data, a.engine, a.part)
    man_path = out / "manifest.json"
    rows = {r["id"]: r for r in json.loads(man_path.read_text())["takes"]} if man_path.exists() else {}
    jobs = [j for j in jobs if j["id"] not in rows]  # resumable: a take on disk is not made again
    print(json.dumps({"engine": a.engine, "part": a.part, "todo": len(jobs)}), flush=True)
    if a.dry_run or not jobs:
        for j in jobs:
            print(json.dumps(j, ensure_ascii=False))
        return
    os.environ["FOLIVOX_NATIVE_DIR"] = str(out / "native")
    from folivox.tts import native

    spec = (native.Spec(Path(SERVER), Path(MODELS[a.engine]), "cuda", "F16", native.env_threads(), family="cosyvoice3")
            if a.engine == "cosyvoice3" else native.Spec(Path(SERVER), Path(MODELS[a.engine]), "cuda",
                                                         family="fish_audio"))
    refs = {}
    for vk in {j["vk"] for j in jobs}:
        vid = data["voices"][vk]["voice"]
        ref = out / "native" / "refs" / f"{vid}-{RATE[a.engine]}.wav"
        ref.parent.mkdir(parents=True, exist_ok=True)
        if not ref.exists():
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(VOICES / f"{vid}.flac"), "-ac", "1",
                            "-ar", str(RATE[a.engine]), "-c:a", "pcm_s16le", str(ref)], check=True)
        refs[vk] = (ref, catalog[vid]["transcript"])
    srv = native.Server(spec)
    t_load = time.time()
    srv.start()
    print(json.dumps({"loaded_s": round(time.time() - t_load, 1)}), flush=True)
    try:
        first = refs[jobs[0]["vk"]]
        native.speech_request(srv.port, spec.family, "Warm up.", first[0], first[1], 1, 0)
        for j in jobs:
            if a.budget and time.time() - t_load > a.budget:
                print(json.dumps({"stopped": "budget", "left": len([x for x in jobs if x["id"] not in rows])}))
                break
            ref, ref_text = refs[j["vk"]]
            t0 = time.time()
            audio, sr = native.speech_request(srv.port, spec.family, j["say"], ref, ref_text, data["seed"], 0)
            path = out / "takes" / f"{j['id']}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(path), audio, sr, subtype="PCM_16")
            f = frags[j["of"]]
            rows[j["id"]] = {"id": j["id"], "wav": f"takes/{j['id']}.wav", "text": j["text"], "spoken": j["say"],
                             "orig": f["text"], "lexicon": f.get("lexicon", []), "lang": f["lang"], "kind": j["kind"],
                             "expect": j["expect"], "engine": a.engine, "voice": data["voices"][j["vk"]]["voice"],
                             "of": j["of"], "seed": data["seed"]}
            man_path.write_text(json.dumps({"takes": list(rows.values())}, indent=1, ensure_ascii=False),
                                encoding="utf-8")
            print(json.dumps({"id": j["id"], "s": round(time.time() - t0, 2), "audio_s": round(len(audio) / sr, 2)}),
                  flush=True)
    finally:
        srv.stop()  # idle here: the last request has answered


if __name__ == "__main__":
    main()
