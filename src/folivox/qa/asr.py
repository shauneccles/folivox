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
import threading
import urllib.request
import uuid
import weakref
from collections.abc import Callable

import numpy as np

from folivox.providers import Registry

MLX_MODEL = "mlx-community/whisper-large-v3-turbo"
FW_MODEL = "large-v3-turbo"
# faster-whisper's weights on a CUDA card: int8 weights with float16 compute by default, plain float16 on request. On
# 78 takes (Drama 3, Fish S2, CosyVoice 3) in two runs both gave the same verdict and the same score on every take, at
# the same speed, and int8_float16 held 1,451 MiB of the card against 2,411 (folivox.qa.phonemes.WHISPER_PEAK_MIB),
# room Drama 3 uses.
WHISPER_COMPUTE_ENV = "FOLIVOX_WHISPER_COMPUTE"
WHISPER_CUDA_COMPUTE = ("int8_float16", "float16")


class ASRUnavailable(RuntimeError):
    pass


_ON_CARD: weakref.WeakSet = weakref.WeakSet()  # FasterWhisper models of this process loaded on a CUDA card


class Loading:
    """A recogniser loading on its own thread, beside the reader's server and first fragment (pipeline._PendingASR).
    ``create`` is the usual loader (ASR_PROVIDERS.create with the render's arguments): there is no second load path.
    The load is timed as the ``asr_load`` stage; :meth:`result` waits for it and raises what the load raised."""

    def __init__(self, create: Callable[[], ASR]):
        self._value: ASR | None = None
        self._error: BaseException | None = None
        self._ended, self._then = False, None  # under _LOADS_LOCK: see abandon
        with _LOADS_LOCK:
            _LOADS.add(self)
        self._thread = threading.Thread(target=self._run, args=(create,), name="folivox-asr-load", daemon=True)
        self._thread.start()

    def _run(self, create: Callable[[], ASR]) -> None:
        from folivox import timing
        from folivox.tts import weights

        try:
            with timing.stage("asr_load"), weights.unreported():  # as before, when it loaded ahead of the reader
                self._value = create()
        except BaseException as e:  # noqa: BLE001 — handed to whoever asks for the result
            self._error = e
        finally:
            with _LOADS_LOCK:
                _LOADS.discard(self)
                self._ended, then = True, self._then
            if then is not None and self._value is not None:
                then(self._value)

    def abandon(self, then: Callable[[ASR], None]) -> None:
        """Nobody waits for this load any more (the render ended before it did): ``then`` gets the model the load
        makes, on the load's thread when it ends, or here at once when it already has; a failed load gives nothing."""
        with _LOADS_LOCK:
            if not self._ended:
                self._then = then
                return
        if self._value is not None:
            then(self._value)

    def done(self) -> bool:
        return not self._thread.is_alive()

    def wait(self) -> None:
        self._thread.join()

    def result(self) -> ASR:
        self.wait()
        if self._error is not None:
            raise self._error
        assert self._value is not None
        return self._value


_LOADS: set[Loading] = set()  # loads in flight in this process
_LOADS_LOCK = threading.Lock()


def loading() -> bool:
    """A recogniser is loading in this process now (:class:`Loading`)."""
    with _LOADS_LOCK:
        return bool(_LOADS)


def settle() -> None:
    """Wait for every recogniser load in flight in this process; their errors stay with their owners."""
    with _LOADS_LOCK:
        loads = list(_LOADS)
    for load in loads:
        load.wait()


def card_held_mib() -> float:
    """What this process's Whisper models took of the card when they loaded, MiB (the drop in the card's free memory
    across each load, at most Whisper's transcribing peak: a server may start beside the load): a Drama 3 server sized
    from the card's free memory after that must not count them twice."""
    return sum(getattr(m, "card_mib", 0.0) for m in list(_ON_CARD))


def card_peak_mib() -> float:
    """The transcribing peak of this process's Whisper models on the card, MiB (qa.phonemes.WHISPER_PEAK_MIB at each
    one's compute type); 0 when none is on a card."""
    from folivox.qa.phonemes import WHISPER_PEAK_MIB

    return sum(float(WHISPER_PEAK_MIB.get(m.compute_type, m.card_mib)) for m in list(_ON_CARD))


def whisper_cuda_compute() -> str:
    """faster-whisper's compute type on a CUDA card: ``FOLIVOX_WHISPER_COMPUTE`` (int8_float16 or float16), unset
    int8_float16. The CPU always uses int8."""
    raw = os.environ.get(WHISPER_COMPUTE_ENV, "").strip().lower() or WHISPER_CUDA_COMPUTE[0]
    if raw not in WHISPER_CUDA_COMPUTE:
        raise ValueError(f"{WHISPER_COMPUTE_ENV} must be one of {', '.join(WHISPER_CUDA_COMPUTE)} (got {raw!r})")
    return raw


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
                 compute_type: str | None = None):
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
                return with_retries(lambda: WhisperModel(self.model, device=dev,
                                                         compute_type=self.compute_type if dev == "cuda" else "int8"),
                                    f"the speech-recognition model {self.model}")
        try:
            if device == "cuda":
                from folivox.tts.native_setup import nvidia_free_gb

                before = nvidia_free_gb()
                self._fw = load(device)
                after = nvidia_free_gb()
                drop = max(0.0, (before - after) * 1024) if before is not None and after is not None else 0.0
                # beside a server starting (pipeline._whisper_beside) the drop is the server's too: never more than
                # Whisper's own transcribing peak (review L1, 2026-12-06)
                from folivox.qa.phonemes import WHISPER_PEAK_MIB

                self.card_mib = min(drop, float(WHISPER_PEAK_MIB.get(self.compute_type, drop)))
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
        # transcript that changes run to run. On a set of 89 takes (good ones and deliberately broken ones) every
        # verdict stayed the same and a pass over the set took about 25 % less time.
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


def auto(language: str = "ru", device: str | None = None, **kwargs) -> ASR:
    """mlx-whisper on Apple Silicon, faster-whisper elsewhere (``device="cpu"`` keeps it off the GPU)."""
    if sys.platform == "darwin" and platform.machine() == "arm64" and not os.environ.get("FOLIVOX_NO_MLX"):
        return MLXWhisper(language, **kwargs)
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
