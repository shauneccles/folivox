"""Speech recognition backends for QA (see :data:`ASR`).

Local: mlx-whisper on Apple Silicon, faster-whisper elsewhere. Optional: any OpenAI-compatible
``/audio/transcriptions`` endpoint with the user's own key (audio leaves the machine).
"""

from __future__ import annotations

import io
import json
import os
import platform
import sys
import urllib.request
import uuid
import weakref

import numpy as np

from folivox.providers import Registry

MLX_MODEL = "mlx-community/whisper-large-v3-turbo"
FW_MODEL = "large-v3-turbo"
# faster-whisper's weights on a CUDA card: int8 weights with float16 compute by default, plain float16 on request.
# On the 2026-12-01/02 take set both gave the same verdict and the same score on every take, at the same speed, and
# int8_float16 holds about 1 GB less of the card (folivox.qa.phonemes.WHISPER_PEAK_MIB), which Drama 3 uses.
WHISPER_COMPUTE_ENV = "FOLIVOX_WHISPER_COMPUTE"
WHISPER_CUDA_COMPUTE = ("int8_float16", "float16")
# Threads of the CPU quality checks that run while a native engine synthesises the next fragment on the same CPU: a
# Whisper on the CPU (a Drama 3 render whose card has no room for it, folivox.tts.native_setup.drama3_whisper_on_card)
# and the phoneme check of a kept take (folivox.qa.phonemes). The two run one after the other on the render thread,
# never together, so one count serves both. FOLIVOX_WHISPER_CPU_THREADS overrides it.
WHISPER_CPU_THREADS_ENV = "FOLIVOX_WHISPER_CPU_THREADS"
WHISPER_CPU_THREADS = 4  # at most: CTranslate2 gained under 15 % from 4 to 12 threads (2026-12-04, a 43 s take)
NATIVE_DEFAULT_THREADS = 4  # audio.cpp's own count when FOLIVOX_NATIVE_THREADS is unset


class ASRUnavailable(RuntimeError):
    pass


_ON_CARD: weakref.WeakSet = weakref.WeakSet()  # FasterWhisper models of this process loaded on a CUDA card


def card_held_mib() -> float:
    """What this process's Whisper models took of the card when they loaded, MiB (the drop in the card's free memory
    across each load): a Drama 3 server sized from the card's free memory after that must not count them twice."""
    return sum(getattr(m, "card_mib", 0.0) for m in list(_ON_CARD))


def _bad_setting(message: str) -> None:
    """A QA setting that cannot be read: said in the log, and the default is used. Refusing it stopped the render's
    quality check for the whole book, or with preflight every QA render (re-check n1, 2026-12-04)."""
    import logging

    logging.getLogger("folivox").warning(message)


def whisper_cuda_compute() -> str:
    """faster-whisper's compute type on a CUDA card: ``FOLIVOX_WHISPER_COMPUTE`` (int8_float16 or float16), unset or
    unreadable int8_float16 (an unreadable one is logged). The CPU always uses int8."""
    raw = os.environ.get(WHISPER_COMPUTE_ENV, "").strip().lower() or WHISPER_CUDA_COMPUTE[0]
    if raw not in WHISPER_CUDA_COMPUTE:
        _bad_setting(f"{WHISPER_COMPUTE_ENV} must be one of {', '.join(WHISPER_CUDA_COMPUTE)} (got {raw!r}); "
                     f"using {WHISPER_CUDA_COMPUTE[0]}")
        return WHISPER_CUDA_COMPUTE[0]
    return raw


CGROUP_CPU_MAX = "/sys/fs/cgroup/cpu.max"  # cgroup v2: "<quota> <period>" in microseconds, or "max <period>"


def usable_cpus() -> int | None:
    """Logical CPUs this process may run on: its CPU affinity (os.sched_getaffinity, where the system has it), capped
    by the container's cgroup v2 quota (cpu.max, rounded up) when one is set; else os.cpu_count(). None when unknown.
    os.cpu_count() counts the host's CPUs in a container pinned or limited to fewer (re-check n3)."""
    getaff = getattr(os, "sched_getaffinity", None)
    try:
        n = len(getaff(0)) if getaff is not None else os.cpu_count()
    except OSError:
        n = os.cpu_count()
    try:
        quota, period = open(CGROUP_CPU_MAX, encoding="ascii").read().split()[:2]
        if quota != "max" and int(period) > 0:
            limit = max(1, -(-int(quota) // int(period)))
            n = min(n, limit) if n else limit
    except (OSError, ValueError):
        pass
    return n or None


def whisper_cpu_threads() -> int:
    """Threads for a CPU check (Whisper, the phoneme model) beside a synthesis that uses the CPU too:
    ``FOLIVOX_WHISPER_CPU_THREADS``; unset, :data:`WHISPER_CPU_THREADS` or the logical CPUs the engine's server
    leaves (``FOLIVOX_NATIVE_THREADS``, of :func:`usable_cpus`), whichever is fewer, and at least 1; an unreadable
    setting is logged and the default used.

    The studio's Ryzen 9 9900X has 12 cores and 24 logical CPUs and runs its server at 16 threads (review M3,
    2026-12-04): 16 + 4 = 20 runnable threads, no logical CPU asked twice, 4 left for the desktop and the server's own
    HTTP and codec threads. Drama 3's 16 already pass the 12 cores, so the check's 4 run on SMT siblings of its workers;
    the paired renders measured +8 % backbone step at 12 + 4 (20.9 -> 22.7 ms a frame) and the cost at 16 + 4 is still
    to be measured on the card. Where the server takes every logical CPU, the check gets 1 rather than oversubscribing
    them: audio.cpp's pool waits at a barrier for its slowest worker."""
    raw = os.environ.get(WHISPER_CPU_THREADS_ENV, "").strip()
    if raw and (not raw.isdigit() or int(raw) < 1):
        _bad_setting(f"{WHISPER_CPU_THREADS_ENV} must be a whole number of threads, 1 or more (got {raw!r}); "
                     "using the default")
        raw = ""
    if not raw:
        logical = usable_cpus()
        if not logical:
            return WHISPER_CPU_THREADS
        from folivox.tts import native

        try:
            synth = native.env_threads() or NATIVE_DEFAULT_THREADS
        except native.NativeError:  # the server refuses to start with it and says why
            synth = NATIVE_DEFAULT_THREADS
        return min(WHISPER_CPU_THREADS, max(1, logical - synth))
    return int(raw)


def installed() -> bool:
    """Whether a recogniser could load here: its package is present. Imports neither and downloads nothing."""
    from importlib.util import find_spec

    if find_spec("faster_whisper") is not None:
        return True
    return sys.platform == "darwin" and platform.machine() == "arm64" and find_spec("mlx_whisper") is not None


def _resample(audio: np.ndarray, sr: int, target: int = 16000) -> np.ndarray:
    if sr == target:
        return audio.astype(np.float32)
    from math import gcd

    from scipy.signal import resample_poly

    g = gcd(sr, target)
    return resample_poly(audio, target // g, sr // g).astype(np.float32)


_resample_16k = _resample


# Languages Whisper knows (ISO 639-1); any other book language is left to its own detection
WHISPER_LANGUAGES = frozenset(
    "af am ar as az ba be bg bn bo br bs ca cs cy da de el en es et eu fa fi fo fr gl gu ha he hi hr ht hu hy id is "
    "it ja jw ka kk km kn ko la lb ln lo lt lv mg mi mk ml mn mr ms mt my ne nl nn no oc pa pl ps pt ro ru sa sd si "
    "sk sl sn so sq sr su sv sw ta te tg th tk tl tr tt uk ur uz vi yi yo zh".split())


class ASR:
    """Transcribes float32 mono audio into text in ``language``."""

    name = ""

    def __init__(self, language: str = "ru"):
        language = {"nb": "no"}.get(language, language)
        self.language = language if language in WHISPER_LANGUAGES else None

    def transcribe(self, audio: np.ndarray, sample_rate: int, prompt: str | None = None,
                   language: str | None = None) -> str:
        """``language`` overrides the recogniser's own for one fragment (a stretch in another language)."""
        raise NotImplementedError

    def close(self) -> None:
        """Unload the model (the render's QA is over); the recogniser is not used after this."""

    def transcribe_words(self, audio: np.ndarray, sample_rate: int, language: str | None = None):
        """The text and its words as (word, start, end) in seconds; words None when the recogniser gives no times."""
        return self.transcribe(audio, sample_rate, language=language), None

    def transcribe_file(self, path) -> str:
        import soundfile as sf

        audio, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return self.transcribe(audio.mean(axis=1), sr)


class MLXWhisper(ASR):
    name = "mlx-whisper"

    def __init__(self, language: str = "ru", model: str | None = None):
        super().__init__(language)
        try:
            import mlx_whisper  # noqa: F401
        except ImportError as e:
            raise ASRUnavailable("mlx-whisper is not installed: pip install 'folivox[qa]'") from e
        self.model = model or MLX_MODEL
        from folivox.tts.weights import with_retries

        def fetch():
            from huggingface_hub import snapshot_download

            return snapshot_download(self.model)  # cached after the first time; later calls go offline-fast

        from folivox.tts.weights import watch_repo

        try:
            with watch_repo("Speech recognition model", self.model):
                self.model = with_retries(fetch, f"the speech-recognition model {self.model}")
        except ImportError:
            pass

    def transcribe(self, audio, sample_rate, prompt=None, language=None):
        import mlx_whisper

        r = mlx_whisper.transcribe(_resample(audio, sample_rate), path_or_hf_repo=self.model,
                                   language=language or self.language, condition_on_previous_text=False,
                                   initial_prompt=prompt, verbose=None)
        return r["text"].strip()


def _fw_repo(model: str) -> str | None:
    """The huggingface repo faster-whisper downloads for ``model`` (None for a local path or unknown name)."""
    if "/" in model:
        return None if os.path.isdir(model) else model
    try:
        from faster_whisper.utils import _MODELS

        return _MODELS.get(model)
    except ImportError:
        return None


class FasterWhisper(ASR):
    name = "faster-whisper"

    def __init__(self, language: str = "ru", model: str | None = None, device: str | None = None,
                 compute_type: str | None = None, cpu_threads: int | None = None):
        """``cpu_threads``: threads on the CPU (None: CTranslate2's own default); not used on a card."""
        super().__init__(language)
        from folivox import gpu

        self.compute_type = compute_type or whisper_cuda_compute()  # on CUDA; checked before anything loads

        # before ctranslate2 is imported, even for the CPU: on Windows it ships a bare cudnn64_9.dll of another
        # version, and once that is loaded torch's own cuDNN sub-libraries fail (cudnnGetLibConfig, error 127)
        gpu.pin_cudnn()
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise ASRUnavailable("faster-whisper is not installed: pip install 'folivox[qa]'") from e
        if device is None:
            try:
                from folivox import gpu

                device = gpu.whisper_device()
            except ImportError:
                device = "cpu"
        self.model = model or FW_MODEL
        self.device = device
        # the first call downloads the model (~1.6 GB) from huggingface: retry network failures, resume parts
        from folivox.tts.weights import watch_repo, with_retries

        def load(dev: str):
            with watch_repo("Speech recognition model", _fw_repo(self.model)):
                cpu = {"cpu_threads": cpu_threads} if dev == "cpu" and cpu_threads else {}
                return with_retries(lambda: WhisperModel(self.model, device=dev,
                                                         compute_type=self.compute_type if dev == "cuda" else "int8",
                                                         **cpu),
                                    f"the speech-recognition model {self.model}")
        try:
            if device == "cuda":
                from folivox.tts.native_setup import nvidia_free_gb

                before = nvidia_free_gb()
                self._fw = load(device)
                after = nvidia_free_gb()
                self.card_mib = max(0.0, (before - after) * 1024) if before is not None and after is not None else 0.0
                _ON_CARD.add(self)
            else:
                self._fw = load(device)
        except Exception:
            if device != "cuda":
                raise
            # CUDA failed although its self-test passed (perhaps a kept pass, folivox.gpu): test it again, and use the
            # CPU when the test now fails; when it passes, the failure is not CUDA's and is reported as before
            gpu.selftest_failed()
            if gpu.whisper_device() == "cuda":
                raise
            device = "cpu"
            self._fw = load(device)
        self.device = device

    def close(self) -> None:
        fw, self._fw = getattr(self, "_fw", None), None
        if fw is None:
            return
        try:  # frees the weights on the device now, not when the garbage collector gets to the model
            fw.model.unload_model()
        except Exception:  # noqa: BLE001 — dropping the last reference frees them too
            pass
        del fw

    def transcribe(self, audio, sample_rate, prompt=None, language=None):
        # temperature 0 only: faster-whisper's default falls back to sampling at 0.2 ... 1.0 when a decode looks like
        # garbage (compression ratio, log-probability), up to six decodes of a take that fails QA anyway, with a
        # transcript that changes run to run. On the 2026-12-01 take set (docs/perf/2026-12-01/perf-qa.md) every
        # verdict stayed the same and a pass over the set took 25 % less time.
        return self._run(audio, sample_rate, prompt, language)[0]

    def transcribe_words(self, audio, sample_rate, language=None):
        # word times are found after decoding (cross-attention alignment), so the text is the same
        return self._run(audio, sample_rate, None, language, words=True)

    def _run(self, audio, sample_rate, prompt, language, words=False):
        try:
            segments, _ = self._fw.transcribe(_resample(audio, sample_rate), language=language or self.language,
                                              beam_size=1, condition_on_previous_text=False, initial_prompt=prompt,
                                              vad_filter=False, temperature=0.0, word_timestamps=words)
            segments = list(segments)  # faster-whisper decodes lazily: a CUDA failure surfaces here
        except RuntimeError:
            if getattr(self, "device", None) == "cuda":  # a CUDA launch failure: the next render tests CUDA again
                from folivox import gpu

                gpu.selftest_failed()
            raise
        text = " ".join(s.text.strip() for s in segments).strip()
        if not words:
            return text, None
        return text, [(w.word.strip(), w.start, w.end) for s in segments for w in (s.words or ())]


class OpenAIASR(ASR):
    """OpenAI-compatible transcription API. Costs money per minute; uses the user's own key."""

    name = "openai"

    def __init__(self, language: str = "ru", model: str = "gpt-4o-transcribe",
                 base_url: str = "https://api.openai.com/v1", api_key_env: str = "OPENAI_API_KEY"):
        from folivox.config import api_key

        super().__init__(language)
        self.model, self.base_url = model, base_url.rstrip("/")
        self.key = api_key(api_key_env, "openai ASR")

    def transcribe(self, audio, sample_rate, prompt=None, language=None):
        import soundfile as sf

        buf = io.BytesIO()
        sf.write(buf, _resample(audio, sample_rate), 16000, format="WAV", subtype="PCM_16")
        fields = {"model": self.model, "response_format": "json"}
        if language or self.language:
            fields["language"] = language or self.language
        if prompt:
            fields["prompt"] = prompt
        body, ctype = _multipart(fields, ("file", "audio.wav", buf.getvalue()))
        req = urllib.request.Request(f"{self.base_url}/audio/transcriptions", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": ctype})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())["text"].strip()


def _multipart(fields: dict, file: tuple[str, str, bytes]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    name, filename, data = file
    out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
              f"Content-Type: application/octet-stream\r\n\r\n".encode())
    out.write(data + f"\r\n--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


_rosetta_logged = False


def _warn_rosetta() -> None:
    """Log once that an x86_64 Python under Rosetta cannot use mlx-whisper (falls back to faster-whisper)."""
    global _rosetta_logged
    if _rosetta_logged or sys.platform != "darwin":
        return
    _rosetta_logged = True
    from folivox.tts.native_setup import under_rosetta

    if under_rosetta():
        import logging

        logging.getLogger("folivox").warning(
            "Python runs under Rosetta (x86_64); reinstall with the arm64 installer to use Metal/MLX. "
            "Speech recognition falls back to faster-whisper on the CPU.")


def auto(language: str = "ru", device: str | None = None, cpu_threads: int | None = None, **kwargs) -> ASR:
    """mlx-whisper on Apple Silicon, faster-whisper elsewhere (``device="cpu"`` keeps it off the GPU, with
    ``cpu_threads`` threads when given)."""
    if sys.platform == "darwin" and platform.machine() == "arm64" and not os.environ.get("FOLIVOX_NO_MLX"):
        return MLXWhisper(language, **kwargs)
    if cpu_threads:
        kwargs["cpu_threads"] = cpu_threads
    _warn_rosetta()
    return FasterWhisper(language, device=device, **kwargs)


def Transcriber(backend: str = "auto", model: str | None = None, language: str = "ru") -> ASR:  # noqa: N802
    """Backward-compatible constructor."""
    return ASR_PROVIDERS.create(backend, language=language, model=model)


ASR_PROVIDERS: Registry = Registry("asr", default="auto")
ASR_PROVIDERS.register("auto", auto, "mlx-whisper on Apple Silicon, faster-whisper elsewhere")
ASR_PROVIDERS.register("mlx-whisper", MLXWhisper, f"Whisper ({MLX_MODEL}) on Apple Silicon", needs="folivox[qa]")
ASR_PROVIDERS.register("faster-whisper", FasterWhisper, f"Whisper {FW_MODEL} via CTranslate2", needs="folivox[qa]")
ASR_PROVIDERS.register("openai", OpenAIASR, "OpenAI-compatible transcription API (your key, paid)", local=False,
                       needs="OPENAI_API_KEY")
