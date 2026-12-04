#!/usr/bin/env python3
"""Make the VoxCPM2 sandbox's data folders (copied from ship-2026-12-02/prep.py) (sandbox.sh): Folivox's engines marked installed at the catalog's revisions (the
weights are mounted read-only from copies), the Whisper cache's refs/main, the Fish licences accepted as the studio has
them, bundled LibriVox voices allowed on Fish (the trial's stock voices), and an owner token. Nothing is copied from the
live studio's volumes.

    prep.py SBX_DIR
"""
import json, secrets, sys, time
from pathlib import Path

sbx = Path(sys.argv[1])
share = sbx / "data/share/folivox"
for d in ("work", "audiobooks", "secrets", "data/config/folivox", "data/cache/huggingface/hub"):
    (sbx / d).mkdir(parents=True, exist_ok=True)
builds = {"drama3-native-q3": "060acc8e5d9e5d16baf647c775dfe1a1438f5f35",
          "s2pro-native-q8": "f861648c0c1f4da9f18e9a0ce5e217b0679bb2f5"}
for bid, rev in builds.items():
    d = share / "engines" / bid
    (d / "weights").mkdir(parents=True, exist_ok=True)
    (d / "ready.json").write_text(json.dumps({"revision": rev, "installed": time.time()}))
(share / "engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF").mkdir(parents=True, exist_ok=True)
(share / "native/models/CosyVoice3-GGUF").mkdir(parents=True, exist_ok=True)
(share / "native/models/VoxCPM2-GGUF").mkdir(parents=True, exist_ok=True)
hub = sbx / "data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"
(hub / "refs").mkdir(parents=True, exist_ok=True)
(hub / "snapshots").mkdir(parents=True, exist_ok=True)
(hub / "refs/main").write_text("0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf")
# the phoneme check's model (folivox.qa.phonemes, pinned by revision), mounted read-only from a copy
(sbx / "data/cache/huggingface/hub/models--facebook--wav2vec2-xlsr-53-espeak-cv-ft/snapshots").mkdir(parents=True, exist_ok=True)
cfg = sbx / "data/config/folivox/config.toml"
if not cfg.exists():
    cfg.write_text("""[consent.fish-community]
version = "1.0 (2026-10-13)"
sha256 = "733a32442087acbda12ecafe8e71eb8ee5890c89b50ce7ac4ea3777faa3c823e"
accepted_at = "2026-12-02T00:00:00Z"

[consent.fish-research]
version = "2026-03-07"
sha256 = "aa7d9206e9d710590987a3636934f643529c00cd490323594e6206aaa0c32d80"
accepted_at = "2026-12-02T00:00:00Z"

[runtime]
inference = "native"

[fish]
allow_bundled_voices = true
""")
tok = sbx / "secrets/ui-token"
if not tok.exists():
    tok.write_text(secrets.token_urlsafe(24))
    tok.chmod(0o644)
print("ready", sbx)
