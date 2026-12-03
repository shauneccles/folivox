"""A stand-in for ``audiocpp_server`` (audio.cpp): run as ``python native_fakes.py --config server.json``.

Serves ``/health``, ``/v1/models``, ``/v1/audio/speech`` (a sine tone, 0.05 s per character) and
``/v1/tasks/unload_models`` (answers once no speech request is in progress, as audio.cpp does; each call is a line in
FAKE_UNLOADS when that is set). Behaviour through
environment variables: FAKE_LOG (file that gets one JSON line per request), FAKE_MODE = ok | crash_once | hang | error,
FAKE_MARK (a file that remembers that the crash already happened), FAKE_TERM_MARK (a file written when the server
gets SIGTERM, which audio.cpp handles as a graceful stop), FAKE_CONFIG_LOG (file that gets the server's config, one
JSON line per start), FAKE_SECONDS (seconds slept per request before
answering; FAKE_MODE = budget also writes Drama 3's "generation budget reached" line to stderr, the server's log),
FAKE_ONLY_FOR (error and budget apply only to a request whose text contains it) and FAKE_SERVE = serial (default: one
request at a time, the next waits in the socket) | busy (answers 503 {"error":"busy"} while another request is in
progress).
"""

import io
import json
import math
import os
import signal
import struct
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

IN_PROGRESS = threading.Lock()


def tone(seconds: float, sr: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        n = int(seconds * sr)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(n)))
    return buf.getvalue()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, b'{"status":"ok"}')
        else:
            self._send(200, json.dumps({"data": [{"id": "cosyvoice3", "loaded": True}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/tasks/unload_models":
            with IN_PROGRESS:  # serial: nothing else runs anyway; busy: wait for the request in progress
                if os.environ.get("FAKE_UNLOADS"):
                    with open(os.environ["FAKE_UNLOADS"], "a", encoding="utf-8") as f:
                        f.write(json.dumps({"pid": os.getpid(), "t": time.time(), **body}) + "\n")
                return self._send(200, json.dumps({"unloaded": body["model_ids"], "not_found": []}).encode())
        if os.environ.get("FAKE_LOG"):
            with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as f:
                f.write(json.dumps({"pid": os.getpid(), **body}) + "\n")
        mode, mark = os.environ.get("FAKE_MODE", "ok"), os.environ.get("FAKE_MARK", "")
        if os.environ.get("FAKE_SERVE") == "busy":
            if not IN_PROGRESS.acquire(blocking=False):
                return self._send(503, b'{"error":"busy"}')
            try:
                return self._answer(body, mode, mark)
            finally:
                IN_PROGRESS.release()
        self._answer(body, mode, mark)

    def _answer(self, body, mode, mark):
        if mode == "crash_once" and mark and not os.path.exists(mark):
            open(mark, "w").close()
            os._exit(3)
        if mode == "hang":
            time.sleep(60)
        time.sleep(float(os.environ.get("FAKE_SECONDS", "0")))
        only = os.environ.get("FAKE_ONLY_FOR")  # the mode applies to requests whose text contains this, the rest are ok
        if only and only not in body["input"]:
            mode = "ok"
        if mode == "error":
            return self._send(400, b'{"error":"bad reference"}')
        if mode == "budget":
            sys.stderr.write("[fish_drama3] generation budget reached; audio may be incomplete\n")
            sys.stderr.flush()
        self._send(200, tone(len(body["input"]) * 0.05), "audio/wav")


if __name__ == "__main__":
    if os.environ.get("FAKE_TERM_MARK"):
        def on_term(*_):
            open(os.environ["FAKE_TERM_MARK"], "w").close()
            os._exit(0)
        signal.signal(signal.SIGTERM, on_term)
    cfg = json.load(open(sys.argv[sys.argv.index("--config") + 1], encoding="utf-8"))
    if os.environ.get("FAKE_CONFIG_LOG"):  # what the server was started with
        with open(os.environ["FAKE_CONFIG_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps(cfg) + "\n")
    serve = ThreadingHTTPServer if os.environ.get("FAKE_SERVE") == "busy" else HTTPServer
    serve((cfg["host"], cfg["port"]), H).serve_forever()
