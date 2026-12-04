"""Reader-choice walkthrough only (2026-12-03): no online request leaves the sandbox. Loaded by zz_dry_cloud.pth in
the sandbox container, it replaces the cloud generators' HTTP transport (folivox.voicegen.cloud.urllib_transport) with
answers made here: a model list, and a 2-second 220 Hz tone for /audio/speech. Every call is logged to stderr, so the
studio log shows what an online reader asked for. Never mounted in a real studio."""
import io
import json
import math
import struct
import sys
import wave


def _tone(seconds=2.0, rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(1200 * math.sin(2 * math.pi * 220 * i / rate)))
                               for i in range(int(seconds * rate))))
    return buf.getvalue()


def dry(method, url, headers, body, timeout):
    from folivox.voicegen.cloud import Response

    print(f"dry-cloud: {method} {url} ({len(body or b'')} bytes), answered here", file=sys.stderr, flush=True)
    if url.endswith("/models"):
        return Response(200, json.dumps({"data": [{"id": "gpt-4o-mini-tts"}]}).encode(), {"content-type": "application/json"})
    if url.endswith("/audio/speech"):
        return Response(200, _tone(), {"content-type": "audio/wav"})
    return Response(404, b'{"error": {"message": "dry sandbox: not answered"}}', {"content-type": "application/json"})


try:
    import folivox.voicegen.cloud as _cloud

    _cloud.urllib_transport = dry
except Exception as e:  # noqa: BLE001 - a Python without folivox: nothing to patch
    print(f"dry-cloud: not patched ({e})", file=sys.stderr)
