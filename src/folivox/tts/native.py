"""CosyVoice 3 on the native runtime: a long-lived ``audiocpp_server`` (audio.cpp) on the loopback interface.

One server per (engine build, model, backend, weight type) is shared by all renders and previews of this process and
stopped after a few idle minutes (loading takes seconds to tens of seconds, so a process per fragment would waste
most of the time). A crashed server is restarted once and the fragment is repeated; a stuck one is killed.

A process may also borrow a server another process started (:func:`borrow`): the studio starts a render's server and
keeps it warm between jobs (folivox.ui.warm), and the render process sends its requests there. A borrowed server is
never stopped by the borrower. A server nobody uses is drained before it stops (:meth:`Server.drain`): no new work,
and the request in flight, from this process or any other, ends first.
The server listens on 127.0.0.1 only; any program on this computer can reach that port while it runs.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import http.client
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from folivox.tts import native_setup
from folivox.tts.base import SynthTimeout, TTSEngine, synth_timeout
from folivox.tts.native_setup import NativeError
from folivox.tts.voice import Voice

IDLE_SECONDS = float(os.environ.get("FOLIVOX_NATIVE_IDLE", "300"))
LOAD_TIMEOUT = 900.0  # first start: compiles GPU kernels and reads the weights
DRAIN_SECONDS = 30.0  # how long a stop waits for the request in flight before it leaves the stop to a background thread
HUNG_SECONDS = 600.0  # how long that thread waits more; a server still busy then is taken for hung and killed
WEIGHT_TYPES = {"native": "native", "f32": "F32", "f16": "F16", "bf16": "BF16", "q8_0": "Q8_0"}


class ServerGone(NativeError):
    """The server process is not reachable (crashed or killed)."""


class Refused(NativeError):
    """The server answered with an HTTP error (``status``)."""

    def __init__(self, status: int, detail: str):
        super().__init__(f"The native engine refused the request ({status}): {detail}")
        self.status = status


@dataclass(frozen=True)
class Spec:
    server: Path
    model: Path
    backend: str
    weight_type: str = "native"
    threads: int | None = None
    family: str = "cosyvoice3"  # audio.cpp model family: cosyvoice3 | fish_audio | fish_drama3 | voxcpm2
    device: int | None = None  # GPU number inside the backend (see native_setup.choose_device); None = engine default
    options: tuple[tuple[str, object], ...] = ()  # extra session options, e.g. fish_drama3.cpu_expert_layers


def spec_key(spec: Spec) -> str:
    """A name for what a server runs, the same in every process (a studio and its render children)."""
    parts = [str(spec.server), str(spec.model), spec.backend, spec.weight_type, spec.threads, spec.family,
             spec.device, [list(o) for o in spec.options]]
    return hashlib.sha256(json.dumps(parts, default=str).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Registered:
    key: str
    port: int
    pid: int  # the server process


def registry_dir() -> Path:
    return native_setup.root() / "servers"


def lookup(key: str, probe: float = 2.0) -> Registered | None:
    """The running server registered under ``key``, or None; an entry whose process is gone, that does not answer or
    that cannot be read is deleted."""
    path = registry_dir() / f"{key}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        entry = Registered(str(raw["key"]), int(raw["port"]), int(raw["pid"]))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        path.unlink(missing_ok=True)
        return None
    if _alive(entry.pid) and _answers(entry.port, probe):
        return entry
    path.unlink(missing_ok=True)
    return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _answers(port: int, probe: float) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=probe) as r:  # noqa: S310
            return r.status == 200
    except (OSError, ValueError, http.client.HTTPException):  # a listener that does not speak HTTP is not our server
        return False


THREADS_ENV = "FOLIVOX_NATIVE_THREADS"  # a local patch of the homelab repository (0004), not upstream Folivox


def env_threads() -> int | None:
    """``FOLIVOX_NATIVE_THREADS``: CPU threads for every server, for engines that set none (the Fish builds never do);
    unset, audio.cpp's own default (4). Drama 3's CPU-expert layers run much faster with more."""
    raw = os.environ.get(THREADS_ENV, "").strip()
    if not raw:
        return None
    if not raw.isdigit() or int(raw) < 1:
        raise NativeError(f"{THREADS_ENV} must be a whole number of CPU threads, 1 or more (got {raw!r})")
    return int(raw)


def server_command(server: Path) -> list[str]:
    """How to start the server executable (tests replace this with a fake)."""
    return [str(server)]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, spec: Spec):
        self.spec = spec
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self._tmp: Path | None = None
        self.users = 0
        self._registered_pid: int | None = None
        self.timer: threading.Timer | None = None
        self.lock = threading.Lock()  # one request at a time: the server serialises them anyway
        self.borrowed: Registered | None = None  # another process's server (see borrow): requests only
        self.idle_until: float | None = None  # time.monotonic() at which its idle timer stops it, while one runs

    def adopt(self, entry: Registered) -> None:
        """Send this object's requests to a server another process started and stops (see :func:`borrow`)."""
        self.borrowed, self.port = entry, entry.port

    def session_options(self) -> dict:
        """CosyVoice converts its weights to ``weight_type`` while loading; the Fish models run as published."""
        base = {"cosyvoice3.weight_type": self.spec.weight_type} if self.spec.family == "cosyvoice3" else {}
        return {**base, **dict(self.spec.options)}

    # -- life cycle
    def start(self) -> None:
        self.borrowed = None  # a borrowed server that went away is replaced by one of this process's own
        sp = self.spec
        threads = sp.threads or env_threads()  # an engine's own count (CosyVoice's --threads) wins
        self.port = free_port()
        self._tmp = Path(tempfile.mkdtemp(prefix="folivox-native-"))
        cfg = {"host": "127.0.0.1", "port": self.port, "backend": sp.backend, "lazy_load": False,
               "max_loaded_models": 1,
               "models": [{"id": sp.family, "family": sp.family, "path": str(sp.model), "task": "clon",
                           "mode": "offline", "session_options": self.session_options()}]}
        cfg_path = self._tmp / "server.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        log = native_setup.log_file()
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 2_000_000:
            log.write_bytes(log.read_bytes()[-200_000:])
        cmd = [*server_command(sp.server), "--config", str(cfg_path), "--no-ui", "--log", "--log-file", str(log)]
        if threads:
            cmd += ["--threads", str(threads)]
        if sp.device is not None:
            cmd += ["--device", str(sp.device)]
        out = log.open("ab")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(cmd, stdout=out, stderr=out, stdin=subprocess.DEVNULL,  # noqa: S603
                                         cwd=str(sp.server.parent), creationflags=flags,
                                         env=native_setup.server_env(sp.server))
        except OSError as e:
            self.stop()  # removes the temporary config folder
            raise NativeError(f"Could not start the native engine {sp.server}: {e}") from e
        finally:
            out.close()
        try:
            self._wait_ready()
        except BaseException as e:
            self.stop()  # reap a crashed or half-loaded server and remove its temporary folder
            if isinstance(e, NativeError) and sp.backend == "cuda":  # a CUDA start that failed: test CUDA again
                from folivox import gpu

                gpu.selftest_failed()
            raise
        self._register()

    def _entry_path(self) -> Path:
        return registry_dir() / f"{spec_key(self.spec)}.json"

    def _register(self) -> None:
        """Tell other processes (a clip played while a render child holds the engine) where this server listens.
        A failure is logged: renders work without the registry."""
        try:
            path = self._entry_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            part.write_text(json.dumps({"key": spec_key(self.spec), "port": self.port, "pid": self.proc.pid}),
                            encoding="utf-8")
            os.replace(part, path)
            self._registered_pid = self.proc.pid
        except OSError as e:
            from folivox import diag

            diag.event("native server not registered", level=30, error=str(e))

    def _unregister(self) -> None:
        """Remove the entry this server wrote, unless a newer server of the same spec has replaced it."""
        pid, self._registered_pid = self._registered_pid, None
        if pid is None:
            return
        try:
            path = self._entry_path()
            if json.loads(path.read_text(encoding="utf-8")).get("pid") == pid:
                path.unlink(missing_ok=True)
        except (OSError, ValueError, AttributeError):
            pass

    def _wait_ready(self) -> None:
        deadline = time.time() + LOAD_TIMEOUT
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise NativeError(f"The native engine stopped while loading (exit code {self.proc.returncode}). "
                                  f"{self.log_tail()}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/models", timeout=5) as r:  # noqa: S310
                    data = json.loads(r.read()).get("data") or []
                if data and all(m.get("loaded", True) for m in data):
                    return
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        self.stop()
        raise NativeError("The native engine did not finish loading in time. " + self.log_tail())

    def alive(self) -> bool:
        if self.borrowed is not None:  # its owner reaps it: a crashed one can linger as a zombie, so it must answer
            return _alive(self.borrowed.pid) and _answers(self.port, 2.0)
        return self.proc is not None and self.proc.poll() is None

    def _up(self) -> bool:
        """alive() without asking a borrowed server over HTTP: checked before every request."""
        if self.borrowed is not None:
            return _alive(self.borrowed.pid)
        return self.alive()

    def _exited_soon(self, grace: float = 2.0) -> bool:
        """A dying server resets the connection a moment before the OS reports its exit (seen on Windows)."""
        try:
            return self.proc is not None and self.proc.wait(timeout=grace) is not None
        except subprocess.TimeoutExpired:
            return False

    def drain(self, timeout: float = DRAIN_SECONDS) -> bool:
        """Make a server that nobody in this process uses idle before it is stopped: it stops being advertised, a
        request of this process in flight ends, then audio.cpp unloads the model, which waits in the server for any
        inference on it, a render process's included. True when the server is idle (or gone) and may be stopped;
        False when a request was still running after ``timeout`` seconds. A borrowed server is never drained: it is
        not ours."""
        self._unregister()
        end = time.monotonic() + timeout
        if not self.lock.acquire(timeout=max(0.0, timeout)):
            return False
        try:
            if self.borrowed is not None or not self.alive():
                return True
            left = end - time.monotonic()
            if left <= 0:
                return False
            try:
                unload_request(self.port, self.spec.family, left)
            except urllib.error.HTTPError as e:  # it answered, so it is serving: an engine without this endpoint
                from folivox import diag

                diag.event("native server did not unload before its stop", level=30, status=e.code)
                return True
            except TimeoutError:
                return False
            except urllib.error.URLError as e:
                return not isinstance(e.reason, TimeoutError)
            except (ConnectionError, OSError, http.client.HTTPException):
                return True  # it went away under the request: nothing left to wait for
            return True
        finally:
            self.lock.release()

    def stop(self) -> None:
        if self.borrowed is not None:  # not ours to stop: forget it
            self.borrowed, self.port = None, 0
            return
        p, self.proc = self.proc, None
        self._unregister()
        if p is not None and p.poll() is None:
            # A hard stop, never SIGTERM: on SIGTERM audio.cpp leaves its accept loop and frees the loaded model while
            # a request thread it detached may still be generating with it; that thread then finds its GPU buffers
            # gone and aborts in ggml (three core dumps on the AM5, one a request stopped for taking too long). The
            # server keeps nothing worth saving, and on Windows terminate() is this same hard stop.
            p.kill()
            p.wait(10)
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    def restart(self) -> None:
        self.stop()
        self.start()

    def _stop_stuck(self) -> None:
        """A request that never ended: the server is killed, as a stuck one always was, a borrowed one included (its
        owner finds it dead and starts a fresh one for the next job)."""
        if self.borrowed is not None:
            with contextlib.suppress(OSError):
                os.kill(self.borrowed.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.stop()

    @staticmethod
    def _log_size() -> int:
        try:
            return native_setup.log_file().stat().st_size
        except OSError:
            return 0

    @staticmethod
    def _log_since(mark: int) -> bytes:
        """What the server wrote to its log after ``mark`` (a size from _log_size); empty if the log was cut."""
        try:
            with native_setup.log_file().open("rb") as f:
                f.seek(mark)
                return f.read(4_000_000)
        except OSError:
            return b""

    @staticmethod
    def log_tail(n: int = 600) -> str:
        try:
            return "Last log lines: " + native_setup.log_file().read_text(encoding="utf-8", errors="replace")[-n:]
        except OSError:
            return ""

    # -- requests
    def speech(self, text: str, ref_wav: Path, ref_text: str, seed: int, timeout: float) -> tuple[np.ndarray, int]:
        audio, sr, _cut = self.speech_take(text, ref_wav, ref_text, seed, timeout)
        return audio, sr

    def speech_take(self, text: str, ref_wav: Path, ref_text: str, seed: int,
                    timeout: float) -> tuple[np.ndarray, int, bool]:
        """:meth:`speech`, and whether this request's generation stopped at its budget (the server's log said so,
        read inside the lock: a flag kept on the server would be the next request's by the time a look-ahead render
        checks this take)."""
        with self.lock:
            if not self._up():
                raise ServerGone("the native engine is not running")
            mark = self._log_size()
            try:
                audio, sr = speech_request(self.port, self.spec.family, text, ref_wav, ref_text, seed, timeout,
                                           is_windowed(self.spec))
                return audio, sr, BUDGET_REACHED in self._log_since(mark)
            except TimeoutError:
                self._stop_stuck()  # a stuck generation: the next call starts a fresh server
                raise SynthTimeout(f"The native engine did not answer in {timeout:.0f} s and was stopped. Progress "
                                   "is saved: run the same command again to continue.") from None
            except (urllib.error.URLError, ConnectionError, OSError) as e:
                if not self.alive() or self._exited_soon():
                    raise ServerGone(f"the native engine stopped ({e}). {self.log_tail()}") from None
                raise NativeError(f"The native engine did not answer: {e}") from None


FISH_TEXT_CHUNK = 600  # code points the server may give one Fish generation; Fish fragments are never longer
FISH_FAMILIES = ("fish_audio", "fish_drama3")
# The server's chunk of a Fish request, per family, cut only between tags (tag_aware). Drama 3 keeps the server's
# own 200: as one generation of up to 600 characters it stopped at its 1,024-frame budget (the last words of a 486-
# and a 586-character fragment lost) and its codec, which decodes a whole generation at once (about 5.8 MiB a
# frame), filled the 12 GB card (2026-12-02, docs/perf/2026-12-01/phase1-bench.md, q8).
FISH_SERVER_CHUNK = {"fish_audio": FISH_TEXT_CHUNK, "fish_drama3": 200}
FISH_BUDGET_FRAMES = 1024  # the server's default max_tokens for a Fish generation, S2 and Drama 3 alike
# With the windowed codec (a server that declares fish_drama3.codec_window_frames), the codec no longer fills the card,
# so Drama 3 goes back to one generation per fragment, as S2 does, with room for its slower speech: a 580-character
# fragment took 1,089 frames (docs/perf/2026-12-02-fish-backports/wave3-windowed-codec.md, point 5). The server may
# lower this to fit its context; a take it stops early is caught by its log line (BUDGET_REACHED).
DRAMA3_ONE_GENERATION = True
DRAMA3_MAX_TOKENS = 1400
# What Drama 3's server writes to its log when a generation stops at its budget, not at the end of the text.
BUDGET_REACHED = b"generation budget reached"
FISH_FRAME_SAMPLES = 2048  # samples of 44.1 kHz audio a Fish codec frame decodes to


def at_budget(samples: int, sr: int) -> bool:
    """Whether a Fish take of ``samples`` at ``sr`` Hz is exactly FISH_BUDGET_FRAMES long: its generation stopped at the
    budget, not at the end of its text, and its last words may be missing (the server only logs "generation budget
    reached; audio may be incomplete")."""
    return sr > 0 and abs(samples * 44100 / sr - FISH_BUDGET_FRAMES * FISH_FRAME_SAMPLES) <= 44100 / sr


def fish_options(family: str, windowed: bool = False) -> dict[str, str]:
    """The request options of a Fish speech request: tags kept whole, in chunks of FISH_SERVER_CHUNK; one generation
    of up to DRAMA3_MAX_TOKENS frames for Drama 3 on a server with the windowed codec (``windowed``)."""
    if family == "fish_drama3" and windowed and DRAMA3_ONE_GENERATION:
        return {"text_chunk_mode": "tag_aware", "text_chunk_size": str(FISH_TEXT_CHUNK),
                "max_tokens": str(DRAMA3_MAX_TOKENS)}
    return {"text_chunk_mode": "tag_aware", "text_chunk_size": str(FISH_SERVER_CHUNK[family])}


def is_windowed(spec: Spec) -> bool:
    """Whether the server runs its Fish codec in windows (set by folivox.tts.fish.session_options)."""
    return any(k == f"{spec.family}.codec_window_frames" for k, _ in spec.options)


def speech_request(port: int, family: str, text: str, ref_wav: Path, ref_text: str, seed: int,
                   timeout: float, windowed: bool = False) -> tuple[np.ndarray, int]:
    """One speech request to the server on ``port``, the same body for a render and for a clip. A refusal raises
    :class:`Refused`; a timeout or a failed connection raises what urllib does.

    A Fish request keeps tags whole (``tag_aware``: by default S2 cut "[whisper in small voice]" at its 200-character
    chunk and read "small voice" aloud), in chunks of FISH_SERVER_CHUNK: one generation for S2, so a tag in front covers
    the whole fragment; 200 characters for Drama 3, or one generation on a server with the windowed codec
    (:func:`fish_options`)."""
    body = {"model": family, "input": text, "voice_ref": str(ref_wav), "reference_text": ref_text,
            "seed": int(seed), "response_format": "wav"}
    if family == "cosyvoice3":
        body["options"] = {"template_name": "zero_shot"}
    elif family in FISH_FAMILIES:
        body["options"] = fish_options(family, windowed)
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/audio/speech",
                                 json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout or None) as r:  # noqa: S310 (loopback)
            data, ctype = r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise Refused(e.code, e.read()[:400].decode("utf-8", "replace")) from None
    if "audio" not in ctype and not data.startswith(b"RIFF"):
        raise NativeError(f"The native engine returned no audio: {data[:300].decode('utf-8', 'replace')}")
    return decode_wav(data)


def unload_request(port: int, family: str, timeout: float) -> None:
    """Ask the server on ``port`` to unload its model; audio.cpp answers once any inference on it has ended."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/tasks/unload_models",
                                 json.dumps({"model_ids": [family]}).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (loopback)
        r.read()


class Remote:
    """A server another part of this machine started (see :func:`lookup`): requests only, it never starts or stops."""

    def __init__(self, entry: Registered, family: str):
        self.entry, self.family = entry, family

    def speech(self, text: str, ref_wav: Path, ref_text: str, seed: int, timeout: float) -> tuple[np.ndarray, int]:
        try:
            return speech_request(self.entry.port, self.family, text, ref_wav, ref_text, seed, timeout)
        except (urllib.error.URLError, ConnectionError) as e:
            raise ServerGone(f"the native engine is not reachable ({e})") from None


def decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    """float32 mono samples and the sample rate of a PCM WAV."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            sr, ch, width, frames = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.readframes(w.getnframes())
    except (wave.Error, EOFError) as e:
        raise NativeError(f"The native engine returned a WAV that cannot be read: {e}") from e
    if width == 2:
        x = np.frombuffer(frames, "<i2").astype(np.float32) / 32768.0
    elif width == 4:
        x = np.frombuffer(frames, "<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        x = (np.frombuffer(frames, np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise NativeError(f"Unsupported WAV sample width: {width} bytes")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return np.ascontiguousarray(x, dtype=np.float32), sr


# ---- shared servers -------------------------------------------------------------------------------------------

_lock = threading.RLock()
_servers: dict[Spec, Server] = {}
_borrow: set[str] = set()  # spec keys of servers another process lends this one (see borrow)


def borrow(keys) -> None:
    """Use the servers registered under these spec keys, when they run, instead of starting this process's own: a
    render process borrows the server its studio started for it. A borrowed server that goes away is replaced by one of
    this process's own, under the usual restart-once rule."""
    with _lock:
        _borrow.update(keys)


def _lendable(spec: Spec) -> Registered | None:
    key = spec_key(spec)
    if key not in _borrow:
        return None
    entry = lookup(key)
    return entry if entry is not None and entry.pid != os.getpid() else None


def acquire(spec: Spec) -> Server:
    with _lock:
        s = _servers.get(spec)
        if s is None:
            s = _servers[spec] = Server(spec)
        if s.timer:
            s.timer.cancel()
            s.timer = None
            s.idle_until = None
        s.users += 1
    try:
        with s.lock:
            if not s.alive():
                entry = _lendable(spec)
                if entry is not None:
                    s.adopt(entry)
                else:
                    s.start()
    except BaseException:
        release(s, idle=0)
        raise
    return s


def release(s: Server, idle: float | None = None) -> None:
    with _lock:
        s.users = max(0, s.users - 1)
        if s.users:
            return
        delay = IDLE_SECONDS if idle is None else idle
        if delay > 0:
            s.idle_until = time.monotonic() + delay
            s.timer = threading.Timer(delay, _idle_stop, args=(s,))
            s.timer.daemon = True
            s.timer.start()
            return
        _forget(s)
    _retire(s)


def _forget(s: Server) -> None:
    """Take ``s`` out of the shared servers, unless a newer server of its spec has replaced it (call with _lock)."""
    if s.timer:
        s.timer.cancel()
        s.timer = None
    if _servers.get(s.spec) is s:
        del _servers[s.spec]


def _idle_stop(s: Server) -> None:
    with _lock:
        if s.users:
            return
        _forget(s)
    _retire(s)


def _retire(s: Server) -> None:
    """Stop a server nobody uses any more, outside the module lock: drain it, then stop it. A server still busy after
    DRAIN_SECONDS (a request a render process left behind) is stopped by a background thread once it is idle, never in
    the middle of its request."""
    if s.drain(DRAIN_SECONDS):
        s.stop()
        return
    from folivox import diag

    diag.event("native server busy at its stop; it stops when its request ends", level=30, family=s.spec.family)
    threading.Thread(target=_retire_late, args=(s,), daemon=True, name="folivox-native-drain").start()


def _retire_late(s: Server) -> None:
    if not s.drain(HUNG_SECONDS):
        from folivox import diag

        diag.event("native server hung: stopped", level=40, family=s.spec.family, seconds=HUNG_SECONDS)
    s.stop()


def retire(s: Server) -> None:
    """Stop ``s`` now, though a job may still hold it (its GPU work is over: see folivox.ui.warm). It is drained first;
    a holder that sends it another request finds it gone and starts a server of its own."""
    with _lock:
        _forget(s)
    _retire(s)


def shutdown_all() -> None:
    """Stop every server of this process (at exit): each is drained for DRAIN_SECONDS at most, then stopped."""
    with _lock:
        every = list(_servers.values())
        for s in every:
            _forget(s)
    for s in every:
        s.drain(DRAIN_SECONDS)
        s.stop()


def drop_idle(keep: Spec | None = None) -> int:
    """Stop every server of this process that nobody uses (their idle timers would stop them later), to free the GPU
    for a render or a clip, except the one for ``keep`` (what the starting job or clip will use); returns how many.
    Each is drained before it stops."""
    with _lock:
        idle = [s for s in _servers.values() if s.users == 0 and s.spec != keep]
        for s in idle:
            _forget(s)
    for s in idle:  # stopping waits for the process: outside the lock, which every acquire and release takes
        _retire(s)
    return len(idle)


def servers() -> list[Server]:
    """The live servers this process started itself (borrowed ones are not counted)."""
    with _lock:
        every = list(_servers.values())
    return [s for s in every if s.borrowed is None and s.alive()]


def running(spec: Spec) -> bool:
    """True when this process has a live server for ``spec`` (a request needs no load)."""
    with _lock:
        s = _servers.get(spec)
    return s is not None and s.alive()


atexit.register(shutdown_all)


# ---- the engine -----------------------------------------------------------------------------------------------

def reference_wav(voice: Voice, rate: int = 24000) -> Path:
    """Mono WAV of the reference voice at ``rate`` (audio.cpp reads WAV only; CosyVoice 3 takes 24 kHz, VoxCPM2
    44.1 kHz); cached per voice and rate."""
    dst = native_setup.root() / "refs" / (f"{voice.id}.wav" if rate == 24000 else f"{voice.id}-{rate}.wav")
    if dst.is_file() and dst.stat().st_size > 0:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part.wav")  # a half-written file must never be taken for a finished one
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice.wav), "-ac", "1", "-ar", str(int(rate)),
                        "-c:a", "pcm_s16le", str(part)], capture_output=True, text=True)  # noqa: S603, S607
    if r.returncode != 0:
        part.unlink(missing_ok=True)
        raise NativeError(f"Could not prepare the reference voice {voice.wav.name}: {r.stderr.strip()[-300:]}")
    part.replace(dst)
    return dst


def change_speed(audio: np.ndarray, sr: int, speed: float) -> np.ndarray:
    """Tempo change without changing the pitch (ffmpeg atempo); the native model has no speed option."""
    if abs(speed - 1.0) < 1e-3 or audio.size == 0:
        return audio
    filters, s = [], speed
    while s > 2.0:
        filters.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        filters.append("atempo=0.5")
        s /= 0.5
    filters.append(f"atempo={s:.4f}")
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                        "-filter:a", ",".join(filters), "-f", "f32le", "-"],  # noqa: S603, S607
                       input=audio.astype("<f4").tobytes(), capture_output=True)
    if r.returncode != 0:
        raise NativeError(f"Could not change the reading speed: {r.stderr.decode('utf-8', 'replace')[-300:]}")
    return np.frombuffer(r.stdout, "<f4").astype(np.float32)


def cosyvoice_spec(backend: str = "auto", weights: str = "q8_0", weight_type: str = "f16",
                   threads: int | None = None, device: str | int = "auto", **_unused) -> Spec:
    """What the CosyVoice 3 engine starts; raises :class:`NativeError` when the runtime is not ready."""
    wt = WEIGHT_TYPES.get(str(weight_type).lower())
    if wt is None:
        raise NativeError(f"weight_type must be one of {', '.join(WEIGHT_TYPES)} (got {weight_type!r})")
    server = native_setup.server_path(backend)
    model = native_setup.model_path(weights)
    if server is None or model is None:
        raise NativeError(f"The native runtime is not ready: {native_setup.status(weights).problem}. "
                          "Install it with `folivox runtime install` (or use `--runtime pytorch`).")
    be = native_setup.server_backend(backend)
    native_setup.require_gpu(server, be)
    return Spec(server, model, be, wt, threads, device=native_setup.choose_device(server, be, device))


class NativeReader(TTSEngine):
    """A reader whose model runs in an audio.cpp server Folivox starts (or borrows): ``spec``, set by the subclass,
    names it; the reference clip is resampled to ``reference_rate``; a speed other than 1 is a tempo change."""

    parallel = 1  # one request at a time: the server serialises them anyway
    in_process = False  # the model is in the audio.cpp server
    # The request is stage 1 (prepare), so the pipeline's Prefetcher sends fragment N+1 while the render thread checks
    # fragment N with Whisper. One fragment ahead keeps the server busy; a retake, or a clip sharing this server,
    # then waits behind one fragment at most.
    lookahead = 1

    reference_rate = 24000  # the reference clip's sample rate the model expects

    def _start(self, spec: Spec) -> None:
        self.spec = spec
        self.device = f"native:{self.spec.backend}"
        t0 = time.time()
        self._server = acquire(self.spec)
        self.load_seconds = time.time() - t0
        self._refs: dict[str, Path] = {}
        self._closed = False

    def prepare_voice(self, voice: Voice) -> Path:
        if voice.id not in self._refs:
            self._refs[voice.id] = reference_wav(voice, self.reference_rate)
        return self._refs[voice.id]

    def prepare(self, text: str, voice: Voice, seed: int = 0, lang: str = "") -> tuple[tuple[np.ndarray, int], float]:
        """The server request (on the Prefetcher's thread during a render): ``((audio, sample rate), seconds)``."""
        ref = self.prepare_voice(voice)
        timeout = synth_timeout(len(text))
        t0 = time.time()
        for attempt in (0, 1):
            try:
                made = self._server.speech(text, ref, voice.transcript, seed, timeout)
                break
            except ServerGone:
                if attempt:
                    raise
                with self._server.lock:  # one restart per fragment, then the error reaches the caller
                    if not self._server.alive():
                        self._server.start()
        return made, time.time() - t0

    def finish(self, prepared: tuple[np.ndarray, int], voice: Voice, speed: float = 1.0) -> tuple[np.ndarray, float]:
        audio, sr = prepared
        self.sample_rate = sr
        t0 = time.time()
        return change_speed(audio, sr, speed), time.time() - t0

    def synthesize_audio(self, text: str, voice: Voice, seed: int, speed: float):
        prepared, t1 = self.prepare(text, voice, seed)
        audio, t2 = self.finish(prepared, voice, speed)
        return audio, t1 + t2

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            release(self._server)


class NativeCosyVoiceEngine(NativeReader):
    name = "cosyvoice3"
    languages = ("ru", "en", "zh", "ja", "ko", "de", "es", "fr", "it")
    pronunciation = "phonemes"  # [ARPA] tokens and stress marks (folivox.text.pronounce)

    def __init__(self, backend: str = "auto", weights: str = "q8_0", weight_type: str = "f16",
                 threads: int | None = None, device: str | int = "auto", **_unused):
        self._start(cosyvoice_spec(backend, weights, weight_type, threads, device))


def settings_tag(weights: str, weight_type: str) -> str:
    """Part of a take's identity: other weights or precision sound slightly different."""
    return f"{weights}:{weight_type.lower()}"
