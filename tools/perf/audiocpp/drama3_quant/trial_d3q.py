"""Drama 3 expert requant trial (2026-12-03): the model-trials harness with Drama 3 at four expert quants.

    python trial_d3q.py --model d3-iq4nl --voice en-peter-yearsley --start 0 --end 100000 --speed 3 --budget 1e9 \
        --out /out/d3-iq4nl/en-peter-yearsley

Models (family fish_drama3, the same request and session for each; only the GGUF differs), in D3_DIR (default
/mw/fish-drama3):
  d3-q3k    drama-3-backbone-8bit-experts-Q3_K_S.gguf   the studio's file (Jmica/Drama-3-GGUF)
  d3-q4k    drama-3-backbone-8bit-experts-Q4_K_S.gguf   same profile, Q4_K experts (Jmica/Drama-3-GGUF)
  d3-q2k    drama-3-backbone-8bit-experts-Q2_K.gguf     same profile, Q2_K experts (Jmica/Drama-3-GGUF)
  d3-iq4nl  drama-3-backbone-8bit-experts-IQ4_NL.gguf   same profile, IQ4_NL experts (convert_iq4nl.sh)

The studio's Drama 3 as shipped (Folivox homelab aae31030): FOLIVOX_SRC (put first on sys.path) is that Folivox's src/,
whose fish.session_options give the server's codec window (32) and reuse_prefill, and whose speech_request sends one
generation per fragment (chunk 600, max_tokens 1400) to a windowed server. D3_CPU_LAYERS sets
fish_drama3.cpu_expert_layers (the box: 0, all on the card); D3_REPACK=1 adds fish_drama3.repack_cpu_experts. The rest
is trial.py (TRIALS_DIR on sys.path): Whisper QA, rows and turns files.
"""
from __future__ import annotations

import os
import sys

if os.environ.get("FOLIVOX_SRC"):
    sys.path.insert(0, os.environ["FOLIVOX_SRC"])
sys.path.insert(0, os.environ.get("TRIALS_DIR", "/trials"))
import trial  # noqa: E402
from folivox.tts import fish, native, native_setup  # noqa: E402

D3_DIR = os.environ.get("D3_DIR", f"{trial.MW}/fish-drama3")
FILES = {"d3-q3k": "Q3_K_S", "d3-q4k": "Q4_K_S", "d3-q2k": "Q2_K", "d3-iq4nl": "IQ4_NL"}
session = dict(fish.session_options("fish_drama3", native_setup.declared_session_options(trial.SERVER, "fish_drama3")))
if os.environ.get("D3_CPU_LAYERS", "") != "":
    session["fish_drama3.cpu_expert_layers"] = int(os.environ["D3_CPU_LAYERS"])
if os.environ.get("D3_REPACK") == "1":
    session["fish_drama3.repack_cpu_experts"] = True
WINDOWED = "fish_drama3.codec_window_frames" in session
for key, name in FILES.items():
    trial.MODELS[key] = dict(family="fish_drama3", ref_sr=44100, session=session,
                             path=f"{D3_DIR}/drama-3-backbone-8bit-experts-{name}.gguf")

_speech_request = native.speech_request


def speech_request(port, family, text, ref_wav, ref_text, seed, timeout, windowed=False):
    """The studio's request: one generation per fragment when the server's codec is windowed (fish_options)."""
    return _speech_request(port, family, text, ref_wav, ref_text, seed, timeout, windowed=WINDOWED or windowed)


native.speech_request = speech_request

if __name__ == "__main__":
    print(f"TURN d3q session={session} windowed={WINDOWED} options={native.fish_options('fish_drama3', WINDOWED)}",
          flush=True)
    trial.main()
