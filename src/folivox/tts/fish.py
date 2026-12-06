"""Fish Audio engines (S2 Pro, Drama 3): a worker process in the engine's own Python environment.

Folivox never imports or bundles Fish code (its licence forbids it): ``fish_worker.py`` runs under the
interpreter of the private environment made by :mod:`folivox.tts.fish_setup` and talks JSON lines over pipes.
Because the model lives in another process, a native crash or an out-of-memory kill takes down only the worker,
and closing it gives all the memory back.
"""

from __future__ import annotations

import collections
import json
import queue
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from folivox import memory
from folivox.tts import builds, fish_setup, licences
from folivox.tts.base import SynthTimeout, TTSEngine, synth_timeout
from folivox.tts.voice import Voice
from folivox.voicegen.cloud_apis import FishAudio

if TYPE_CHECKING:
    from folivox.tts import native

WORKER = Path(__file__).with_name("fish_worker.py")
LOAD_TIMEOUT = 900.0  # reading 20+ GB of weights and the kernel warm-up
# Prepared references the S2 server keeps (audio.cpp's default is 1). A book read by several speakers otherwise
# re-encodes a reference at every change of voice (about 0.2-0.3 s on an RTX 3080 Ti). The server keys an entry on the
# sample's content, so a voice never gets another's codes; an entry is a few kB.
REFERENCE_SLOTS = 8


class FishError(RuntimeError):
    pass


def native_spec(build) -> native.Spec:
    """What the audio.cpp server for a native Fish build runs; raises :class:`FishError` when it cannot."""
    from folivox import config
    from folivox.tts import native, native_setup

    family = "fish_drama3" if build.kind == "drama3" else "fish_audio"
    server = native_setup.own_server_for(family) or native_setup.server_path()
    if server is None:
        raise FishError("The native engine is not installed: run  folivox runtime install  "
                        f"(or folivox engines install {build.id})")
    gguf = builds.weights_dir(build) / build.files[0]["path"]
    try:
        backend = native_setup.server_backend()
        device = native_setup.choose_device(server, backend, config.native_options().get("device"))
        opts = native_setup.drama3_options(gguf, backend, device, config.native_options().get(
            "drama3_cpu_expert_layers")) if family == "fish_drama3" else (
            ("fish_audio.reference_cache_slots", REFERENCE_SLOTS),)
    except native_setup.NativeError as e:
        raise FishError(str(e)) from e
    opts += session_options(family, native_setup.declared_session_options(server, family))
    return native.Spec(server, gguf, backend, family=family, device=device, options=opts)


# The windowed codec decode (fish_audio / fish_drama3.codec_window_frames): 32 frames keep its graph at about 0.4 GB
# on the card where a whole generation took about 5.8 MiB a frame, at the same speed as 64
# (docs/perf/2026-12-02-fish-backports/wave3-windowed-codec.md). Upstream audio.cpp (#1509) defaults the window to 0 and the
# overlap with generation to off, so the studio sets both: the codec decodes each window while the AR model generates.
CODEC_WINDOW_FRAMES = 32


def session_options(family: str, declared: frozenset[str]) -> tuple[tuple[str, object], ...]:
    """The newer session options of a Fish server, each only when the server declares it
    (native_setup.declared_session_options): the windowed codec; for Drama 3, reuse of the last prefill on a retake
    (the same codes, about 1.8 s saved a retake) and its CPU expert layers read in place from the GGUF's read-only mapping
    instead of a copy (cpu_expert_mmap: the same codes and audio, about 10 GB less RAM, a load 7.5-9.5 s shorter; the
    2026-12-03 measure); for S2, encoded reference voices kept on disk across restarts."""
    wanted: list[tuple[str, object]] = [(f"{family}.codec_window_frames", CODEC_WINDOW_FRAMES),
                                        (f"{family}.codec_overlap", True)]
    if family == "fish_drama3":
        wanted.append(("fish_drama3.reuse_prefill", True))
        wanted.append(("fish_drama3.cpu_expert_mmap", True))
    else:
        from folivox.tts import native_setup

        wanted.append(("fish_audio.reference_cache_dir", str(native_setup.reference_cache_dir())))
    return tuple((k, v) for k, v in wanted if k in declared)


def to_reference_wav(src: Path, dst: Path) -> Path:
    """Mono 44.1 kHz WAV of a reference voice: what the models expect, whatever format the user supplied."""
    if dst.is_file() and dst.stat().st_size > 0:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "44100",
                        str(dst)], capture_output=True, text=True)  # noqa: S603, S607
    if r.returncode != 0:
        dst.unlink(missing_ok=True)  # a partial file would be taken for a finished one next time
        raise FishError(f"Could not prepare the reference voice {src.name}: {r.stderr.strip()[-300:]}")
    return dst


class _Worker:
    """The child process and its two pipes; replies are read by a thread so a hang can time out."""

    def __init__(self, python: Path):
        self.proc = subprocess.Popen([str(python), str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,  # noqa: S603
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        self.replies: queue.Queue = queue.Queue()
        self.stderr_tail: collections.deque[str] = collections.deque(maxlen=40)
        threading.Thread(target=self._read_out, daemon=True, name="folivox-fish-out").start()
        threading.Thread(target=self._read_err, daemon=True, name="folivox-fish-err").start()

    def _read_out(self) -> None:
        for line in self.proc.stdout:  # type: ignore[union-attr]
            try:
                self.replies.put(json.loads(line))
            except ValueError:
                self.stderr_tail.append(line.rstrip())
        self.replies.put(None)  # EOF: the worker is gone

    def _read_err(self) -> None:
        for line in self.proc.stderr:  # type: ignore[union-attr]
            self.stderr_tail.append(line.rstrip())

    def call(self, req: dict, timeout: float) -> dict:
        if self.proc.poll() is not None:
            raise FishError(self._died())
        try:
            self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]
        except OSError as e:
            raise FishError(self._died()) from e
        try:
            rep = self.replies.get(timeout=timeout or None)
        except queue.Empty:
            self.kill()
            raise SynthTimeout(f"The Fish worker did not answer in {timeout:.0f} s and was stopped. Progress is "
                               "saved: run the same command again to continue. If memory is tight (the computer "
                               "swaps), close other heavy applications first.") from None
        if rep is None:
            raise FishError(self._died())
        if not rep.get("ok"):
            raise FishError(rep.get("error", "unknown error"))
        return rep

    def _died(self) -> str:
        try:
            code = self.proc.wait(timeout=2)  # the pipe closes a moment before Windows reports the exit code
        except subprocess.TimeoutExpired:
            code = self.proc.poll()
        tail = "\n".join(list(self.stderr_tail)[-8:])
        hint = " It was probably killed for lack of memory: close heavy applications and try again." \
            if code in (-9, 137) else ""
        return f"The Fish worker stopped (exit code {code}).{hint}\n{tail}".rstrip()

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(timeout=10)  # reap it: the memory is released only when the process is gone
            except subprocess.TimeoutExpired:
                pass

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write('{"cmd": "quit"}\n')  # type: ignore[union-attr]
                self.proc.stdin.flush()  # type: ignore[union-attr]
                self.proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                self.kill()
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001
                pass


class FishEngine(TTSEngine):
    """Base of the Fish engines; subclasses fix the provider name (the catalog says which builds belong to it)."""

    name = ""
    device = "mlx"
    # S2 Pro and Drama 3 read the same 80+ languages as the Fish Audio API; the nine with Folivox rules get
    # numbers and dates expanded, the others go to the model almost as they are
    languages = FishAudio.languages
    sample_rate = 44100
    in_process = False  # the model is in an audio.cpp server (native builds) or a worker process

    def __init__(self, build: str | None = None, device: str = "auto", runtime: str | None = None,
                 **_ignored: Any):
        from folivox.tts import runtime as tts_runtime

        self.build = builds.build_for(self.name, build, runtime=tts_runtime.resolve(self.name, runtime))
        self.native = self.build.backend == "native"
        if self.native:
            self.device = "native"
        licences.require(self.build)
        if not fish_setup.is_ready(self.build):
            raise FileNotFoundError(f"{self.build.title} is not installed. Install it first (it downloads "
                                    f"{self.build.size_gb:.1f} GB): folivox engines install {self.build.id}")
        self._worker: _Worker | None = None
        self._server = None  # native builds: the shared audio.cpp server
        self._refs: dict[str, Path] = {}
        self._tmp = tempfile.TemporaryDirectory(prefix="folivox-fish-")
        self.peak_gb = 0.0
        self.load_seconds = 0.0
        self._calls = 0
        self._finished: _Made | None = None  # the take stage 2 last handed out, with its own cut flag

    # -- life cycle
    def start(self, voice: Voice) -> None:
        """Load the model and warm it up with the book's own voice (the first call is slow: kernels compile)."""
        if self.native:
            return self._start_native(voice)
        if self._worker is not None:
            return
        python = fish_setup.venv_python(self.build.runtime)
        ref = self._reference(voice)
        self._worker = _Worker(python)
        t0 = time.time()
        try:
            rep = self._worker.call({"cmd": "load", "model_dir": str(builds.weights_dir(self.build)),
                                     "kind": self.build.kind, "warmup": {"wav": str(ref), "text": voice.transcript}},
                                    LOAD_TIMEOUT)
        except BaseException:
            # a failed load must not leave a model-less worker behind: the next start() would skip loading
            self._worker.close()
            self._worker = None
            raise
        self.sample_rate = int(rep["sample_rate"])
        self.load_seconds = time.time() - t0

    def _start_native(self, voice: Voice) -> None:
        """The audio.cpp server loads the GGUF and stays up for the whole render (and a few idle minutes after)."""
        if self._server is not None:
            return
        from folivox.tts import native, native_setup

        spec = native_spec(self.build)
        self.device = f"native:{spec.backend}"
        t0 = time.time()
        try:
            self._server = native.acquire(spec)
        except native_setup.NativeError as e:
            raise FishError(str(e)) from e
        self.load_seconds = time.time() - t0

    def close(self) -> None:
        if self._server is not None:
            from folivox.tts import native

            native.release(self._server)
            self._server = None
        if self._worker is not None:
            self._worker.close()
            self._worker = None
        self._tmp.cleanup()
        memory.release()

    def __del__(self):  # pragma: no cover — a safety net; render() closes explicitly
        try:
            if self._worker is not None:
                self._worker.close()
        except Exception:  # noqa: BLE001
            pass

    # -- synthesis
    def _reference(self, voice: Voice) -> Path:
        if voice.id not in self._refs:
            self._refs[voice.id] = to_reference_wav(voice.wav, Path(self._tmp.name) / f"ref-{voice.id}.wav")
        return self._refs[voice.id]

    # Native builds that send the request as stage 1 (prepare), so the pipeline's Prefetcher reads fragment N+1 while
    # the render thread checks fragment N with Whisper (see FishS2Engine). One fragment ahead: a retake, or a clip
    # sharing the server, waits behind one fragment at most.
    ahead = False
    lookahead = 1

    def prepare(self, text: str, voice: Voice, seed: int = 0, lang: str = "") -> tuple[Any, float]:
        if not (self.native and self.ahead):
            return super().prepare(text, voice, seed, lang)
        self.start(voice)  # first: the check reads the free memory of the server's card
        if not self._room_for_check():
            return super().prepare(text, voice, seed, lang)
        return self._synth_native(text, voice, seed)

    def _room_for_check(self) -> bool:
        """Whether the next fragment may go to the server while Whisper checks this one: not while Whisper is still
        loading, nor when this process's Whisper is on the card and the server's card has less free memory than
        Whisper's transcribing peak, or its free memory cannot be read. Drama 3 at the studio's 31 CPU expert layers
        left 0.4-0.7 GiB free through a render (Whisper int8_float16 peaks at 1451 MiB), and a fragment sent during the
        check stalled in prefill for up to 111 s, where at 35-37 layers it never did (2026-12-06); waiting costs the
        0.3-0.45 s of Whisper per fragment the look-ahead hides. A warm server does not wait for Whisper's load before
        its first fragment, so a load in flight, with nothing on the card yet to count, waits too (review, f2490d5)."""
        from folivox.qa import asr
        from folivox.tts import native_setup

        if asr.loading():
            return False
        peak = asr.card_peak_mib()
        if not peak:
            return True
        free = native_setup.nvidia_free_gb(self._server.spec.device if self._server is not None else None)
        return free is not None and free * 1024 >= peak

    def finish(self, prepared: Any, voice: Voice, speed: float = 1.0) -> tuple[np.ndarray, float]:
        if isinstance(prepared, _Made):
            self._finished = prepared
            return prepared.audio, 0.0
        return super().finish(prepared, voice, speed)

    def synthesize_audio(self, text: str, voice: Voice, seed: int, speed: float) -> tuple[np.ndarray, float]:
        # Reading speed is not a parameter of these models; the pipeline warns once.
        self.start(voice)
        if self.native:
            made, seconds = self._synth_native(text, voice, seed)
            self._finished = made
            return made.audio, seconds
        assert self._worker is not None
        self._calls += 1
        out = Path(self._tmp.name) / f"out-{self._calls}.npy"
        rep = self._worker.call({"cmd": "synth", "id": self._calls, "text": text, "seed": seed, "out": str(out),
                                 "refs": [{"wav": str(self._reference(voice)), "text": voice.transcript}]},
                                synth_timeout(len(text)))
        audio = np.load(out).astype(np.float32)
        out.unlink(missing_ok=True)
        self.peak_gb = max(self.peak_gb, float(rep.get("peak_gb", 0.0)))
        return audio, float(rep["seconds"])


    def cut_at_budget(self, audio: np.ndarray, sr: int) -> bool:
        """Whether a native take stopped at the server's generation budget (its end may be missing): the render
        fails such a take whatever the recogniser hears (folivox.pipeline._best_take). A take exactly FISH_BUDGET_FRAMES
        long, or one the server logged as stopped at its budget (Drama 3 says so; its budget may be lower than asked,
        to fit its context). The log's flag is the take's own, carried with its audio from the request (stage 2 hands
        both out together, on the render thread): with the look-ahead the server has meanwhile answered the next
        fragment's request (review H1, 2026-12-04)."""
        from folivox.tts import native

        if not self.native:
            return False
        made = self._finished
        return native.at_budget(len(audio), sr) or (made is not None and made.audio is audio and made.cut)

    def _synth_native(self, text: str, voice: Voice, seed: int) -> tuple[_Made, float]:
        from folivox.tts import native
        from folivox.tts.native_setup import NativeError

        assert self._server is not None
        ref = self._reference(voice)
        t0 = time.time()
        for attempt in (0, 1):
            try:
                audio, sr, cut = self._server.speech_take(text, ref, voice.transcript, seed,
                                                          synth_timeout(len(text)))
                break
            except native.ServerGone:
                if attempt:
                    raise FishError("The native engine stopped twice in a row; see its log in `folivox doctor`.") \
                        from None
                with self._server.lock:
                    if not self._server.alive():
                        self._server.start()
            except NativeError as e:
                raise FishError(str(e)) from e
        self.sample_rate = sr  # the model's fixed rate (44.1 kHz), the same for every request
        return _Made(audio, cut), time.time() - t0


@dataclass
class _Made:
    """A native Fish take from the server: its audio and whether its generation stopped at the budget."""

    audio: np.ndarray
    cut: bool = False


class FishS2Engine(FishEngine):
    name = "fish-s2"
    ahead = True  # 0.3-0.7 s of Whisper per 13 s fragment hidden (Drama 3 runs ahead too, see FishDrama3Engine)
    # S2 follows Fish's phoneme tag (the 2026-12-01 spike, the 2026-12-02 check); Drama 3 gets the respelling until a
    # check shows it follows the tag
    pronunciation = "phoneme_tags"


class FishDrama3Engine(FishEngine):
    name = "fish-drama3"
    # One fragment ahead, as S2 (2026-12-06, the look-ahead of drama3-vram's ee1690e): with one generation per
    # fragment and the windowed codec a Drama 3 fragment takes 10-40 s, no longer 80-235 s, and the 0.3-0.45 s of
    # Whisper per fragment (2.2 % of a chapter) ran with the server idle. Whisper stays on the card: Drama 3's sizing
    # keeps its peak while it transcribes free (native_setup.drama3_residents_gb, qa.phonemes.WHISPER_PEAK_MIB); where
    # the layers are set by hand and the card has less free than that peak, the fragment waits (_room_for_check). A Stop
    # pressed while fragment N is made sends nothing more (base.Prefetcher's cancelled); one pressed during N's check,
    # after N+1 has gone to the server, waits for N+1 too
    ahead = True
