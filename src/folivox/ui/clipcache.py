"""Clips already made: a FLAC per (settings, voice, speed, text), kept while they are used and not for ever."""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import numpy as np

CACHE_BYTES = 500 * 2**20
CACHE_DAYS = 30


class ClipCache:
    def __init__(self, root: Path):
        self.root = Path(root)

    @staticmethod
    def key(settings: str, voice_id: str, voice_stamp: str, speed: float, text: str) -> str:
        """What a clip sounds like depends on exactly these five."""
        joined = "\n".join((settings, voice_id, voice_stamp, str(speed), text))
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.flac"

    def get(self, key: str) -> Path | None:
        """The clip, or None. Reading it counts as use: the least recently used clip goes first."""
        path = self._path(key)
        try:
            os.utime(path)
        except OSError:
            return None
        return path

    def put(self, key: str, audio: np.ndarray, sr: int) -> Path:
        import soundfile as sf

        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        part = path.with_name(path.name + ".part")  # a half-written file must never be taken for a clip
        try:
            sf.write(str(part), audio, sr, format="FLAC")
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
        self.prune()
        return path

    def prune(self, now: float | None = None) -> None:
        """Clips unused for ``CACHE_DAYS`` go, then the least recently used until the folder fits ``CACHE_BYTES``."""
        now = time.time() if now is None else now
        files = []
        for p in self.root.glob("*.flac"):
            try:
                st = p.stat()
            except OSError:
                continue
            files.append((st.st_mtime, p.name, st.st_size, p))
        files.sort()
        total = sum(f[2] for f in files)
        for mtime, _, size, p in files:
            if now - mtime > CACHE_DAYS * 86400 or total > CACHE_BYTES:
                p.unlink(missing_ok=True)
                total -= size
