"""Pronunciation in context: the acceptance run of "Which sounds right?" (2026-12-02), on the built modules
(folivox.text.candidates and readings). A scripted listener hears each offered reading said by the engine in a carrier
sentence, given as a pick by ear is saved (phonemes, the respelling shown), and picks the one closest to the target by
the phoneme scorer of qa-word-check (folivox.qa.phonemes: goodness of pronunciation of the target phones, 0 = exactly
the target). A round is "as written" and three readings: the first round's, then more like the pick. A name is reached
when the pick scores at least --pass. Names: pron_tune_targets.json (public domain); targets in ARPAbet:
tests/fixtures/pron_targets.json. Acceptance: at least 13 of 15 within three rounds on CosyVoice 3.

    python /w/tools/perf/pron/pron_tune_sim.py accept --engine cosyvoice3 --out /sb/runs/accept-cosyvoice3.json
    python /w/tools/perf/pron/pron_tune_sim.py report --out /sb/runs/accept-cosyvoice3.json --pass -0.75
    python /w/tools/perf/pron/pron_tune_sim.py tag --engine fish-s2 --out /sb/runs/tag-fish-s2.json

The tag mode (2026-12-02) checks that a reader follows Fish's phoneme tag as the studio sends it: each name said as
written, as its respelling, and as a pick by ear is saved (`/phonemes/ | respelling`, which the built code gives Fish S2
as <|phoneme_start|>…<|phoneme_end|>), each scored against the target. --force-tag sends the tag to an engine the studio
doesn't send it to yet (Fish Drama 3), to measure whether it may.

The spike's other modes (probe, A/Aph/B, text) used its throwaway module and stay on branch pron-context-spike.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TARGETS = HERE.parents[2] / "tests" / "fixtures" / "pron_targets.json"
SERVER = "/data/share/folivox/native/bin/v0.9.4-ubuntu-x64-cuda12.8/audiocpp_server"
MODELS = {"cosyvoice3": "/data/share/folivox/native/models/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf",
          "fish-s2": "/data/share/folivox/engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF/"
                     "fish-audio-s2-pro-q8_0.gguf",
          "fish-drama3": "/data/share/folivox/engines/drama3-native-q3/weights/"
                         "drama-3-backbone-8bit-experts-Q3_K_S.gguf"}
FAMILY = {"cosyvoice3": "cosyvoice3", "fish-s2": "fish_audio", "fish-drama3": "fish_drama3"}
RATE = {"cosyvoice3": 24000, "fish-s2": 44100, "fish-drama3": 44100}
VOICE = {"cosyvoice3": "en-wayne-cooke", "fish-s2": "en-peter-yearsley", "fish-drama3": "en-peter-yearsley"}
SEED = 7
ROUNDS = 3


def phone_distance(a: list[str], b: list[str]) -> int:
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[-1]


class Speaker:
    """One engine's server, the carrier sentence said with a reading of the word, each text made once."""

    def __init__(self, engine: str, work: Path, voice: str | None = None):
        import subprocess

        from folivox import voices as catalog
        from folivox.pipeline import RenderOptions
        from folivox.tts import native, native_setup

        native_setup.log_file = lambda: work / "native-logs" / "audiocpp_server.log"  # narrate-data is read-only
        self.engine, self.native = engine, native
        v = catalog.find(voice or VOICE[engine])
        ref = work / "refs" / f"{v.id}-{RATE[engine]}.wav"
        ref.parent.mkdir(parents=True, exist_ok=True)
        if not ref.exists():
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(v.path), "-ac", "1", "-ar",
                            str(RATE[engine]), "-c:a", "pcm_s16le", str(ref)], check=True)
        self.ref, self.ref_text = ref, v.transcript
        self.opts = RenderOptions(output=work / "x.m4b", voice_wav=v.path, voice_text=v.transcript,
                                  work_dir=work / "w", tts=engine, runtime="native", lang="en", qa=False)
        if engine == "cosyvoice3":
            spec = native.Spec(Path(SERVER), Path(MODELS[engine]), "cuda", "F16", native.env_threads(),
                               family="cosyvoice3")
        elif engine == "fish-drama3":
            spec = native.Spec(Path(SERVER), Path(MODELS[engine]), "cuda", family="fish_drama3",
                               options=native_setup.drama3_options(Path(MODELS[engine]), "cuda", 0))
        else:
            spec = native.Spec(Path(SERVER), Path(MODELS[engine]), "cuda", family="fish_audio")
        self.srv = native.Server(spec)
        t = time.time()
        self.srv.start()
        self.load_s = round(time.time() - t, 1)
        native.speech_request(self.srv.port, FAMILY[engine], "Warm up.", ref, v.transcript, 1, 0)
        self.made: dict[str, tuple[np.ndarray, int]] = {}
        self.renders = 0
        self.render_s = 0.0

    def text(self, carrier: str, word: str, how: str | None, phonemes: str | None = None) -> str:
        """The studio's own text for the carrier said with the word as `how` (None: as written), `phonemes` saved
        with it as a pick by ear is: CosyVoice 3 gets [K][W]..., Fish S2 its phoneme tag."""
        from folivox.pipeline import context_clip_text

        say = f"/{phonemes}/ | {how}" if phonemes else how
        return context_clip_text(carrier.format(word), word, say, self.opts, None, "en").text

    def say(self, text: str):
        if text not in self.made:
            t = time.time()
            self.made[text] = self.native.speech_request(self.srv.port, FAMILY[self.engine], text, self.ref,
                                                         self.ref_text, SEED, 0)
            self.renders += 1
            self.render_s += time.time() - t
        return self.made[text]

    def stop(self):
        self.srv.stop()


class Scorer:
    def __init__(self, carrier: str, model: str, device: str):
        from folivox.qa import phonemes as Ph

        self.Ph = Ph
        self.checker = Ph.PhonemeChecker(device, model)
        pre, post = carrier.split("{}")
        self.before, self.after = Ph.espeak_phones(pre.strip(), "en"), Ph.espeak_phones(post.strip(" ."), "en")

    def __call__(self, audio, sr, target) -> float:
        from folivox.qa.asr import _resample

        g = self.checker.score(_resample(audio, sr), self.before, target, self.after)
        return -9.0 if g is None else round(g, 3)


def accept(word: str, target: str, speak, score, passing: float) -> dict:
    """Up to ROUNDS rounds of "as written" + 3 offers; the pick is the best heard so far."""
    from folivox.qa.phonemes import arpabet_phones
    from folivox.text import candidates as C
    from folivox.text import readings as R

    phones = arpabet_phones(target)
    goal = R.from_arpabet(target)
    written = score(speak(None), phones)
    pick, pick_score = None, written  # None: as written
    heard: set = set()
    trail, listens = [], 1
    offered = C.first_round(word, "en")
    for rnd in range(1, ROUNDS + 1):
        scored = []
        for r in offered:
            heard.add(r.key())
            scored.append((score(speak(R.respell(r), R.to_arpabet(r)), phones), r))
            listens += 1
        for s, r in scored:
            if s > pick_score:
                pick, pick_score = r, s
        trail.append({"round": rnd, "offered": [[R.respell(r), R.to_arpabet(r), s] for s, r in scored],
                      "pick": R.to_arpabet(pick) if pick else "as written", "pick_score": pick_score,
                      "distance": phone_distance(pick.phones, goal.phones) if pick else None})
        if pick_score >= passing:
            break
        offered = C.more_like(pick or R.espeak_reading(word, "en"), heard, word=word)
        if not offered:
            break
    return {"written": written, "score": pick_score, "say": R.respell(pick) if pick else None,
            "phonemes": R.to_arpabet(pick) if pick else None, "listens": listens, "trail": trail}


def reached_in(row: dict, passing: float) -> int | None:
    """The round the pick first scored at least ``passing`` (0: as written already did), None: not within ROUNDS."""
    if row["written"] >= passing:
        return 0
    return next((t["round"] for t in row["trail"] if t["pick_score"] >= passing), None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("accept", "report", "tag"))
    ap.add_argument("--engine", default="cosyvoice3", choices=sorted(MODELS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="/m")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--pass", dest="passing", type=float, default=-0.75)
    ap.add_argument("--budget", type=float, default=480)
    ap.add_argument("--names", default="")
    ap.add_argument("--force-tag", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    if a.mode == "report":
        return report(json.loads(out.read_text("utf-8")))
    if a.mode == "tag":
        return tag_check(a, out)
    carrier = json.loads((HERE / "pron_tune_targets.json").read_text("utf-8"))["carrier"]
    targets = json.loads(TARGETS.read_text("utf-8"))["names"]
    done = json.loads(out.read_text("utf-8")) if out.exists() else {"engine": a.engine, "pass": a.passing, "names": {}}
    todo = [w for w in targets if w not in done["names"] and (not a.names or w in a.names.split(","))]
    print(json.dumps({"mode": a.mode, "engine": a.engine, "todo": len(todo)}), flush=True)
    if not todo:
        return
    began = time.time()
    sp = Speaker(a.engine, out.parent / f"accept-{a.engine}")
    sc = Scorer(carrier, a.model, a.device)
    done["load_s"] = sp.load_s
    try:
        for word in todo:
            if time.time() - began > a.budget:
                print(json.dumps({"stopped": "budget"}), flush=True)
                break

            def speak(how, phonemes=None, word=word):
                return sp.text(carrier, word, how, phonemes)

            def score(text, phones):
                audio, sr = sp.say(text)
                return sc(audio, sr, phones)

            row = {"target": targets[word], **accept(word, targets[word], speak, score, a.passing)}
            done["names"][word] = row
            print(json.dumps({word: {k: v for k, v in row.items() if k != "trail"}}, ensure_ascii=False), flush=True)
            out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    finally:
        done["renders"] = done.get("renders", 0) + sp.renders
        done["render_s"] = round(done.get("render_s", 0) + sp.render_s, 1)
        out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
        sp.stop()


def tag_check(a, out: Path) -> None:
    """Each name as written, as its respelling, and as a saved pick by ear (the tag), scored against its target."""
    from folivox import pipeline
    from folivox.qa.phonemes import arpabet_phones
    from folivox.text import readings as R

    if a.force_tag:
        pipeline.PHONEME_TAG_ENGINES = frozenset({*pipeline.PHONEME_TAG_ENGINES, a.engine})
    carrier = json.loads((HERE / "pron_tune_targets.json").read_text("utf-8"))["carrier"]
    targets = json.loads(TARGETS.read_text("utf-8"))["names"]
    done = json.loads(out.read_text("utf-8")) if out.exists() else {"engine": a.engine, "pass": a.passing, "names": {}}
    todo = [w for w in targets if w not in done["names"] and (not a.names or w in a.names.split(","))]
    print(json.dumps({"mode": "tag", "engine": a.engine, "todo": len(todo), "force": a.force_tag}), flush=True)
    began = time.time()
    sp = Speaker(a.engine, out.parent / f"tag-{a.engine}")
    sc = Scorer(carrier, a.model, a.device)
    done["load_s"] = sp.load_s
    try:
        for word in todo:
            if time.time() - began > a.budget:
                print(json.dumps({"stopped": "budget"}), flush=True)
                break
            target = targets[word]
            resp = R.respell(R.from_arpabet(target))
            texts = {"written": sp.text(carrier, word, None), "respelling": sp.text(carrier, word, resp),
                     "tag": sp.text(carrier, word, resp, target)}
            if "<|phoneme_start|>" not in texts["tag"]:
                raise SystemExit(f"the studio's text for {word} has no phoneme tag: {texts['tag']!r}")
            phones = arpabet_phones(target)
            row = {"target": target, "respelling": resp, "text": texts["tag"],
                   **{k: sc(*sp.say(t), phones) for k, t in texts.items()}}
            done["names"][word] = row
            print(json.dumps({word: {k: row[k] for k in ("written", "respelling", "tag")}}), flush=True)
            out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    finally:
        done["renders"] = done.get("renders", 0) + sp.renders
        done["render_s"] = round(done.get("render_s", 0) + sp.render_s, 1)
        out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
        sp.stop()
    rows = done["names"].values()
    print(json.dumps({"names": len(rows), "tag_passes": sum(r["tag"] >= a.passing for r in rows),
                      "respelling_passes": sum(r["respelling"] >= a.passing for r in rows),
                      "written_passes": sum(r["written"] >= a.passing for r in rows),
                      "tag_beats_written": sum(r["tag"] > r["written"] for r in rows),
                      "tag_at_least_respelling": sum(r["tag"] >= r["respelling"] for r in rows),
                      "median": {k: float(np.median([r[k] for r in rows])) for k in ("written", "respelling", "tag")}}),
          flush=True)


def report(done: dict) -> None:
    rows = done["names"]
    print("| name | as written | pick | score | round reached (-0.75) | (-1.25) | listens |")
    print("|---|---|---|---|---|---|---|")
    for w, r in rows.items():
        print(f"| {w} | {r['written']} | {r['say'] or 'as written'} | {r['score']} | {reached_in(r, -0.75)} | "
              f"{reached_in(r, -1.25)} | {r['listens']} |")
    for passing in (-0.75, -1.25):
        got = [reached_in(r, passing) for r in rows.values()]
        ok = [g for g in got if g is not None]
        print(json.dumps({"pass": passing, "reached_within_3": f"{len(ok)}/{len(got)}",
                          "median_round": float(np.median(ok)) if ok else None,
                          "as_written_already": sum(g == 0 for g in ok)}))


if __name__ == "__main__":
    main()
