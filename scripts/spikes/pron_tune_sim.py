"""Pronunciation in context spike (2026-12-01): how many tries a non-expert needs to reach a target pronunciation,
simulated. A scripted listener hears each offered reading said by the engine in a carrier sentence and picks the one
closest to the target by the phoneme scorer of qa-word-check (folivox.qa.phonemes: the goodness of pronunciation of the
target phones in the take, 0 = exactly the target). Names and targets: pron_tune_targets.json (public domain).

    python /w/scripts/spikes/pron_tune_sim.py probe --engine cosyvoice3 --out /sb/runs/probe-cosyvoice3.json
    python /w/scripts/spikes/pron_tune_sim.py sim --engine cosyvoice3 --out /sb/runs/sim-cosyvoice3.json --budget 480
    python /w/scripts/spikes/pron_tune_sim.py report --out /sb/runs/sim-cosyvoice3.json

probe: for each name, the word as written, espeak-ng's respelling, the target as a respelling and the target as phonemes
(CosyVoice 3: the lexicon's /ARPAbet/ form; Fish: <|phoneme_start|>...<|phoneme_end|>), each scored; tells whether the
engine follows phonemes at all.
sim: approaches per name, resumable (a name in --out is not run again; --budget seconds per call):
  A  "Which sounds right?" with respellings: 4 readings (choices), pick the closest, then 4 near the pick (around)...
  Aph the same readings, given to the engine as phonemes (the person still sees only respellings);
  B  syllable chips from espeak-ng's reading; the listener knows which chip to change (an oracle: the target's
     syllables aligned to the chips), one tap and one listen per change, stress first.
A name is reached when a heard take scores at least --pass (default -1.25, the phoneme check's threshold).
Nothing is played; the carrier sentence is the spike's own.
"""
from __future__ import annotations

import argparse
import itertools
import json
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SERVER = "/data/share/folivox/native/bin/v0.9.4-ubuntu-x64-cuda12.8/audiocpp_server"
MODELS = {"cosyvoice3": "/data/share/folivox/native/models/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf",
          "fish-s2": "/data/share/folivox/engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF/"
                     "fish-audio-s2-pro-q8_0.gguf"}
FAMILY = {"cosyvoice3": "cosyvoice3", "fish-s2": "fish_audio"}
RATE = {"cosyvoice3": 24000, "fish-s2": 44100}
VOICE = {"cosyvoice3": "en-wayne-cooke", "fish-s2": "en-peter-yearsley"}
SEED = 7
MAX_ROUNDS = 5


def arpabet(r) -> str:
    """A reading as ARPAbet, the stressed vowel 1 and the others 0 (schwa AH0, ER0)."""
    from folivox.qa.phonemes import _ARPABET

    back = {v: k for k, v in _ARPABET.items() if not k.endswith("0")}
    back.update({"ə": "AH", "ɚ": "ER"})
    out = []
    for k, s in enumerate(r.syls):
        for p in s.onset:
            out.append(back[p])
        out.append(back[s.nucleus] + ("1" if k == r.stress else "0"))
        for p in s.coda:
            out.append(back[p])
    return " ".join(out)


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
        spec = (native.Spec(Path(SERVER), Path(MODELS[engine]), "cuda", "F16", native.env_threads(),
                            family="cosyvoice3") if engine == "cosyvoice3"
                else native.Spec(Path(SERVER), Path(MODELS[engine]), "cuda", family="fish_audio"))
        self.srv = native.Server(spec)
        t = time.time()
        self.srv.start()
        self.load_s = round(time.time() - t, 1)
        native.speech_request(self.srv.port, FAMILY[engine], "Warm up.", ref, v.transcript, 1, 0)
        self.made: dict[str, tuple[np.ndarray, int]] = {}
        self.renders = 0
        self.render_s = 0.0

    def text(self, carrier: str, word: str, how: str | None, phonemes: str | None = None) -> str:
        from folivox.pipeline import context_clip_text

        if phonemes and self.engine != "cosyvoice3":
            return carrier.format(f"<|phoneme_start|>{phonemes}<|phoneme_end|>")
        say = f"/{phonemes}/" if phonemes else how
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


def which_sounds_right(word, target, speak, score, as_phonemes: bool, passing: float) -> dict:
    from folivox.text import pron_spike as P

    heard: set = set()
    pick, pick_score = None, -99.0
    trail = []
    listens = 0
    offered = P.choices(word, n=4)
    for rnd in range(1, MAX_ROUNDS + 1):
        if not offered:
            break
        scored = []
        for r in offered:
            heard.add(r.key())
            text = speak(r.respell(), arpabet(r) if as_phonemes else None)
            listens += 1
            scored.append((score(text, target.phones), r))
        best_s, best = max(scored, key=lambda x: x[0])
        if best_s > pick_score:
            pick, pick_score = best, best_s
        trail.append({"round": rnd, "offered": [[r.respell(), s] for s, r in scored], "pick": pick.respell(),
                      "pick_score": pick_score, "distance": phone_distance(pick.phones, target.phones)})
        if pick_score >= passing:
            return {"reached": True, "rounds": rnd, "listens": listens, "say": pick.respell(), "score": pick_score,
                    "trail": trail}
        offered = P.around(pick, n=4, heard=heard)
    return {"reached": False, "rounds": len(trail), "listens": listens, "say": pick.respell() if pick else None,
            "score": pick_score, "trail": trail}


def chip_edits(start, target) -> tuple[list[dict], list[str]]:
    """The chip taps that turn start into target, stress first, then left to right: [{"stress": k} | {"vowel": (k, ipa)}
    | {"consonant": ((k, "onset0"), ipa)} | {"drop": k}], and what chips cannot do (unreachable)."""
    from folivox.text import pron_spike as P

    sounds = {ipa for _, ipa, _ in P.SOUNDS}
    n, m = len(start.syls), len(target.syls)
    best = None
    for drop in itertools.combinations(range(n), max(0, n - m)):
        kept = [k for k in range(n) if k not in drop]
        cost = sum(phone_distance(start.syls[k].phones, target.syls[j].phones) for j, k in enumerate(kept[:m]))
        if best is None or cost < best[0]:
            best = (cost, list(drop), kept)
    _, drop, kept = best
    edits: list[dict] = []
    missing: list[str] = []
    if m > n:
        missing.append(f"{m - n} syllable(s) more than the chips have")
    pairs = list(zip(kept, range(m), strict=False))
    tgt_k = next((k for k, j in pairs if j == target.stress), None)
    if tgt_k is not None and tgt_k != start.stress:
        edits.append({"stress": tgt_k})
    for k in drop:
        edits.append({"drop": k})
    for k, j in pairs:
        s, t = start.syls[k], target.syls[j]
        if s.nucleus != t.nucleus:
            if t.nucleus in sounds:
                edits.append({"vowel": [k, t.nucleus]})
            else:
                missing.append(f"vowel {t.nucleus}")
        for where in ("onset", "coda"):
            a, b = getattr(s, where), getattr(t, where)
            if a == b:
                continue
            if len(a) != len(b):
                missing.append(f"{where} {''.join(a)}->{''.join(b)}")
                continue
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                if x != y:
                    if y in {c[1] for c in P.CONSONANT_SOUNDS.get(x, [])}:
                        edits.append({"consonant": [k, f"{where}{i}", y]})
                    else:
                        missing.append(f"{x}->{y}")
    return edits, missing


def apply_edits(start, edits):
    from folivox.text import pron_spike as P

    stress, vowels, cons, drop = None, {}, {}, []
    for e in edits:
        if "stress" in e:
            stress = e["stress"]
        elif "vowel" in e:
            vowels[e["vowel"][0]] = e["vowel"][1]
        elif "consonant" in e:
            cons[(e["consonant"][0], e["consonant"][1])] = e["consonant"][2]
        elif "drop" in e:
            drop.append(e["drop"])
    return P.build(start, stress, vowels, cons, drop)


def chips_sim(word, target, speak, score, passing: float) -> dict:
    from folivox.text import pron_spike as P

    start = P.espeak_reading(word)
    edits, missing = chip_edits(start, target)
    trail = []
    s0 = score(speak(start.respell(), None), target.phones)
    trail.append({"taps": 0, "say": start.respell(), "score": s0})
    if s0 >= passing:
        return {"reached": True, "taps": 0, "listens": 1, "say": start.respell(), "score": s0, "missing": missing,
                "trail": trail}
    for i in range(1, len(edits) + 1):
        r = apply_edits(start, edits[:i])
        s = score(speak(r.respell(), None), target.phones)
        trail.append({"taps": i, "say": r.respell(), "score": s, "distance": phone_distance(r.phones, target.phones)})
        if s >= passing:
            return {"reached": True, "taps": i, "listens": i + 1, "say": r.respell(), "score": s, "missing": missing,
                    "trail": trail}
    best = max(trail, key=lambda t: t["score"])
    return {"reached": False, "taps": len(edits), "listens": len(edits) + 1, "say": best["say"], "score": best["score"],
            "missing": missing, "trail": trail}


def text_sim(data: dict, out: Path) -> None:
    """The same listeners without an engine (CPU, seconds): a reading is "heard" as its own phones, and the distance
    is the phone edit distance plus 1 for the stress elsewhere. Says whether the readings offered can reach the
    target at all, apart from how an engine says them."""
    from folivox.text import pron_spike as P

    def dist(r, t):
        return phone_distance(r.phones, t.phones) + (r.stress != t.stress and len(r.syls) > 1)

    rows = {}
    for item in data["names"]:
        word, t = item["word"], P.parse_target(item["target"])
        heard, pick, rounds, listens = set(), None, 0, 0
        offered = P.choices(word, n=4)
        while offered and rounds < MAX_ROUNDS:
            rounds += 1
            listens += len(offered)
            heard |= {r.key() for r in offered}
            best = min(offered, key=lambda r: dist(r, t))
            pick = best if pick is None or dist(best, t) < dist(pick, t) else pick
            if dist(pick, t) == 0:
                break
            offered = P.around(pick, n=4, heard=heard)
        start = P.espeak_reading(word)
        edits, missing = chip_edits(start, t)
        rows[word] = {"A": {"reached": dist(pick, t) == 0, "rounds": rounds, "listens": listens, "say": pick.respell(),
                            "distance": dist(pick, t)},
                      "B": {"reached": not missing and dist(apply_edits(start, edits), t) == 0, "taps": len(edits),
                            "missing": missing}, "espeak_distance": dist(start, t)}
        print(json.dumps({word: rows[word]}, ensure_ascii=False))
    out.write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("probe", "sim", "report", "text"))
    ap.add_argument("--engine", default="cosyvoice3", choices=sorted(MODELS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="/m")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--pass", dest="passing", type=float, default=-1.25)
    ap.add_argument("--budget", type=float, default=480)
    ap.add_argument("--names", default="")
    ap.add_argument("--style", default="apostrophe", help="how A's respellings mark stress (pron_spike.respell)")
    a = ap.parse_args()
    out = Path(a.out)
    data = json.loads((HERE / "pron_tune_targets.json").read_text("utf-8"))
    if a.mode == "report":
        return report(json.loads(out.read_text("utf-8")), a.passing)
    if a.mode == "text":
        return text_sim(data, out)
    from folivox.text import pron_spike as P

    P.STYLE = a.style
    done = json.loads(out.read_text("utf-8")) if out.exists() else {"engine": a.engine, "names": {}}
    names = [n for n in data["names"] if not a.names or n["word"] in a.names.split(",")]
    todo = [n for n in names if n["word"] not in done["names"]]
    print(json.dumps({"mode": a.mode, "engine": a.engine, "todo": len(todo)}), flush=True)
    if not todo:
        return
    began = time.time()
    carrier = data["carrier"]
    sp = Speaker(a.engine, out.parent / f"sim-{a.engine}")
    sc = Scorer(carrier, a.model, a.device)
    done["load_s"] = sp.load_s
    try:
        for item in todo:
            if time.time() - began > a.budget:
                print(json.dumps({"stopped": "budget"}), flush=True)
                break
            word, target = item["word"], P.parse_target(item["target"])

            def speak(how, phonemes=None, word=word):
                return sp.text(carrier, word, how, phonemes)

            def score(text, phones):
                audio, sr = sp.say(text)
                return sc(audio, sr, phones)

            row = {"target": item["target"], "target_say": target.respell(), "target_arpabet": arpabet(target)}
            if a.mode == "probe":
                espeak = P.espeak_reading(word)
                for label, text in (("written", speak(None)), ("espeak_respelling", speak(espeak.respell())),
                                    ("target_respelling", speak(target.respell())),
                                    ("target_plain", speak(target.respell(style="plain"))),
                                    ("target_caps", speak(target.respell(style="caps"))),
                                    ("target_joined", speak(target.respell(style="joined"))),
                                    ("target_phonemes", speak(None, arpabet(target))),
                                    ("espeak_phonemes", speak(None, arpabet(espeak)))):
                    row[label] = {"score": score(text, target.phones), "text": text}
            else:
                row["written"] = score(speak(None), target.phones)
                row["A"] = which_sounds_right(word, target, speak, score, False, a.passing)
                row["Aph"] = which_sounds_right(word, target, speak, score, True, a.passing)
                row["B"] = chips_sim(word, target, speak, score, a.passing)
            done["names"][word] = row
            print(json.dumps({word: {k: (v if not isinstance(v, dict) else {x: y for x, y in v.items()
                                                                              if x != "trail"})
                                     for k, v in row.items()}}, ensure_ascii=False), flush=True)
            out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    finally:
        done["renders"] = done.get("renders", 0) + sp.renders
        done["render_s"] = round(done.get("render_s", 0) + sp.render_s, 1)
        out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
        sp.stop()


def report(done: dict, passing: float) -> None:
    rows = done["names"]
    if any("A" in r for r in rows.values()):
        print("| name | as written | A rounds (listens) | A with phonemes rounds (listens) | B taps (listens) |")
        print("|---|---|---|---|---|")
        for w, r in rows.items():
            def cell(x, steps):
                return f"{x[steps]} ({x['listens']}){'' if x['reached'] else ' not reached'}, {x['score']}"
            print(f"| {w} | {r['written']} | {cell(r['A'], 'rounds')} | {cell(r['Aph'], 'rounds')} | "
                  f"{cell(r['B'], 'taps')} |")
        for key, steps in (("A", "rounds"), ("Aph", "rounds"), ("B", "taps")):
            xs = [r[key] for r in rows.values()]
            ok = [x for x in xs if x["reached"]]
            print(json.dumps({key: {"reached": f"{len(ok)}/{len(xs)}",
                                    "median_steps_reached": float(np.median([x[steps] for x in ok])) if ok else None,
                                    "median_listens_reached": float(np.median([x["listens"] for x in ok])) if ok
                                    else None, "listens_all": sum(x["listens"] for x in xs)}}))
    else:
        keys = [k for k in ("written", "espeak_respelling", "target_respelling", "target_plain", "target_caps",
                            "target_joined", "target_phonemes", "espeak_phonemes") if k in next(iter(rows.values()))]
        print("| name | " + " | ".join(keys) + " |")
        print("|---|" + "---|" * len(keys))
        for w, r in rows.items():
            print(f"| {w} | " + " | ".join(str(r[k]["score"]) for k in keys) + " |")
        for k in keys:
            print(k, f"{sum(r[k]['score'] >= passing for r in rows.values())}/{len(rows)} pass")


if __name__ == "__main__":
    main()
