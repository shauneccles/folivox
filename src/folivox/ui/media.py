"""What the classic page and /api/v2 share about files: the upload limits, a pasted text's title, a finished
render as a download, and where an online provider's key comes from (review I8, I9: once, here, not reached for
inside the classic app)."""
from __future__ import annotations

import re
import urllib.parse
import zipfile
from pathlib import Path

from starlette.responses import FileResponse, StreamingResponse

from folivox import config
from folivox.ui import outputs

MAX_UPLOAD = 200 * 1024 * 1024
PREVIEW_CHARS = 600


def upload_refusal(size: int, what: str) -> str | None:
    """Why an upload of ``size`` bytes is refused (``what``: "File" or "Text"); None: it is not."""
    return f"{what} is too large" if size > MAX_UPLOAD else None


def pasted_title(text: str, title: str = "") -> str:
    """The title of pasted text: the one given, else its first line cut to 60, cleaned for a file name. The file name
    carries the title; " - " would be read as "author - title", and path characters are unsafe. The new page shows
    the same rule as its placeholder (web/src/studio/BookStep.tsx pastedTitle, tested on the same cases)."""
    title = " ".join(title.split())
    if not title:
        title = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:60].rstrip()
    return re.sub(r'[\\/:*?"<>|]', " ", title).replace(" - ", " – ").strip(" .") or "Pasted text"


class _ZipSink:
    """A write-only stream zipfile can write to (it adds data descriptors when it cannot seek); what is written is
    handed out in pieces."""

    def __init__(self):
        self.parts: list[bytes] = []
        self.pos = 0

    def write(self, b) -> int:
        self.parts.append(bytes(b))
        self.pos += len(b)
        return len(b)

    def tell(self) -> int:
        return self.pos

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out, self.parts = b"".join(self.parts), []
        return out


def _zip_stream(files: list[Path], chunk: int = 1 << 20):
    """A zip of ``files`` (stored: mp3 does not compress), produced as it is sent. Every file is opened before the
    first byte goes, so a re-make that swaps the folder meanwhile leaves this zip all the old version (re-review R5):
    an open file is read to its end after its name is gone."""
    sink = _ZipSink()
    opened = []
    try:
        for f in files:
            src = open(f, "rb")  # noqa: SIM115 — closed below, once sent
            opened.append((src, zipfile.ZipInfo.from_file(f, f.name)))
        with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED) as zf:
            for src, info in opened:
                with zf.open(info, "w", force_zip64=True) as dst:
                    while data := src.read(chunk):
                        dst.write(data)
                        yield sink.take()
        yield sink.take()
    finally:
        for src, _ in opened:
            src.close()


def audio_download(rec: dict, found: Path):
    """A finished render as a download: the m4b, or the mp3 folder as a zip (stored, not recompressed), under the name
    it was written with, whatever a mover renamed it to. ``rec``: its :func:`outputs.record`; ``found``: where it is."""
    name = outputs.summary(rec, found)["name"]
    if not found.is_dir():
        media = "audio/mp4" if found.suffix.lower() in (".m4b", ".m4a") else "application/octet-stream"
        return FileResponse(found, media_type=media, filename=name, content_disposition_type="attachment")
    quoted = urllib.parse.quote(name)
    return StreamingResponse(_zip_stream(sorted(p for p in found.glob("*.mp3") if p.is_file())),
                             media_type="application/zip",
                             headers={"Content-Disposition": f"attachment; filename*=utf-8''{quoted}"})


def mask(value: str) -> str:
    return "•" * 8 + value[-4:] if len(value) > 8 else "•" * 8


def key_state(cls) -> dict:
    """Where a cloud engine's key would come from and whether it is there; never the key itself."""
    env = config.section(f"voicegen.{cls.name}").get("api_key_env", cls.key_env)
    stored = config.keychain_get(env)
    return {"key_env": env, "key_in_env": config.env_key_set(env), "key_saved": bool(stored),
            "key_masked": mask(stored) if stored else ""}
