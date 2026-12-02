"""Raon-OpenTTS-1B behind a loopback HTTP endpoint, for the 2026-12-02 owner-only model trial (trial_owner.py calls it).

Runs in the raon-trial image (raon.Dockerfile): the official inference code, krafton-ai/Raon-OpenTTS @ 0dd2840, loaded
the way its f5_tts.infer.infer_cli does it (the 1B config, the EMA weights, fp32, the 16 kHz HiFi-GAN vocoder), and
each request synthesised with f5_tts.infer.utils_infer.infer_process at the repository's defaults (32 NFE steps,
CFG 2.0, sway -1, speed 1, VAD-based duration). Like infer_cli, the reference and target texts are lower-cased: the
model's vocab.txt has no capital letters. Two deviations, both about loading only: torch.load with weights_only=True
and mmap=True (the 16.7 GB pickle also holds training state), and the EMA weights are copied on the CPU before the
model moves to the GPU (infer_cli builds a second, EMA copy of the model on the GPU first).

    python /trial/raon_server.py --weights /w --port 8090

POST /synth {"text", "ref_b64", "ref_ext", "ref_text", "seed"} returns a 16 kHz PCM16 WAV; GET /readyz.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

T0 = time.time()

import hydra  # noqa: E402
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from omegaconf import OmegaConf  # noqa: E402

from f5_tts.infer import utils_infer as U  # noqa: E402
from f5_tts.model import CFM  # noqa: E402
from f5_tts.model.utils import get_tokenizer  # noqa: E402


def load(w: str, ckpt: str):
    dev = torch.device("cuda:0")
    cfg = OmegaConf.load(os.path.join(w, "config.yaml"))
    vocab_char_map, vocab_size = get_tokenizer(os.path.join(w, "vocab.txt"), "custom")  # as train.py builds it
    model_cls = hydra.utils.get_class(f"f5_tts.model.{cfg.model.backbone}")
    model = CFM(transformer=model_cls(**cfg.model.arch, text_num_embeds=vocab_size,
                                      mel_dim=cfg.model.mel_spec.n_mel_channels),
                mel_spec_kwargs=cfg.model.mel_spec, vocab_char_map=vocab_char_map)
    if ckpt.endswith(".safetensors"):  # as infer_cli: the file is the EMA state dict itself
        from safetensors.torch import load_file

        sd = load_file(os.path.join(w, ckpt))
    else:
        sd = torch.load(os.path.join(w, ckpt), map_location="cpu", weights_only=True, mmap=True)["ema_model_state_dict"]
    sd = {k[len("ema_model."):]: v for k, v in sd.items() if k.startswith("ema_model.")}
    res = model.load_state_dict(sd, strict=False)
    stray = [k for k in res.missing_keys + res.unexpected_keys if not k.startswith("mel_spec.")]
    if stray:
        raise SystemExit(f"checkpoint does not match the 1B config: {stray[:10]}")
    del sd
    model = model.to(dev).eval()
    vocoder = U.load_vocoder(vocoder_name=cfg.model.mel_spec.mel_spec_type, is_local=True,
                             local_path=os.path.join(w, "vocoder"), device=dev)
    return cfg, model, vocoder, dev, vocab_size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default="/w")
    ap.add_argument("--ckpt", default="model_520000.pt")
    ap.add_argument("--port", type=int, default=8090)
    a = ap.parse_args()
    cfg, model, vocoder, dev, vocab_size = load(a.weights, a.ckpt)
    info = {"load_s": round(time.time() - T0, 2), "vocab_size": vocab_size, "nfe_step": U.nfe_step,
            "cfg_strength": U.cfg_strength, "sway_sampling_coef": U.sway_sampling_coef, "speed": U.speed,
            "dtype": str(next(model.parameters()).dtype), "torch": torch.__version__,
            "params": sum(p.numel() for p in model.parameters())}
    print("READY " + json.dumps(info), flush=True)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body: bytes, ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/readyz":
                self._send(200, json.dumps(info).encode())
            else:
                self._send(404, b"{}")

        def do_POST(self):
            if self.path != "/synth":
                return self._send(404, b"{}")
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with tempfile.NamedTemporaryFile(suffix="." + req.get("ref_ext", "flac"), delete=False) as f:
                f.write(base64.b64decode(req["ref_b64"]))
                ref = f.name
            try:
                torch.manual_seed(int(req.get("seed", 0)))
                t0 = time.time()
                wave, sr, _ = U.infer_process(
                    ref, req["ref_text"].lower(), req["text"].lower(), model, vocoder,
                    mel_spec_type=cfg.model.mel_spec.mel_spec_type, show_info=lambda *x: None, progress=None,
                    target_rms=U.target_rms, cross_fade_duration=U.cross_fade_duration, nfe_step=U.nfe_step,
                    cfg_strength=U.cfg_strength, sway_sampling_coef=U.sway_sampling_coef, speed=U.speed,
                    fix_duration=U.fix_duration, device=dev)
                synth_s = time.time() - t0
            except Exception as e:  # noqa: BLE001
                return self._send(500, json.dumps({"error": repr(e)}).encode())
            finally:
                os.unlink(ref)
            buf = io.BytesIO()
            sf.write(buf, np.asarray(wave, dtype=np.float32), sr, format="WAV", subtype="PCM_16")
            self._send(200, buf.getvalue(), "audio/wav",
                       {"X-Synth-Seconds": f"{synth_s:.3f}",
                        "X-Torch-Peak-MiB": str(torch.cuda.max_memory_reserved() // 2**20)})

    HTTPServer(("0.0.0.0", a.port), H).serve_forever()


if __name__ == "__main__":
    main()
