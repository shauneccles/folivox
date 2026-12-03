"""VoxCPM2 (OpenBMB, Apache-2.0) in the audio.cpp server, Folivox's fourth local reader.

Chosen by the 2026-12-03 deeper trial (A Scandal in Bohemia, 355 fragments, two LibriVox voices): 98.0 % of
fragments pass QA after two retakes (as S2), pooled WER 1.1 %, the closest likeness to the voice of the readers
measured, no drift, RTF 0.21 and 3.7 GB on an RTX 3080 Ti. How it differs from CosyVoice 3, and what Folivox does
about it:

- it renders at 48 kHz and expects its reference clip at 44.1 kHz (the trial's), so the clip is resampled to that;
- it has no phoneme input: it babbles CosyVoice 3's [ARPA] tokens and Fish's phoneme tag, and follows a plain
  respelling as well as CosyVoice 3 follows phonemes, so it takes custom pronunciations as respellings;
- it leaves out words in parentheses and after a sentence's last dash on every seed, so retakes cannot fix them; it
  is given those as commas (folivox.text.chunk.asides_as_commas);
- its AudioVAE encodes the reference at 16 kHz into a buffer reserved at load, which audio.cpp sizes for 15 s; a
  longer sample was refused with a 500 (2026-12-04), so the server is started with room for the longest sample Folivox
  takes, and a sample longer than the server's room is said before the click (ui.capabilities.voice_reason) and
  refused before the request (VoxCPM2Engine.prepare_voice).

The weights are the native catalog's ``voxcpm2`` entry (pinned revision, size and sha256), installed with
``folivox runtime install --model voxcpm2``. One model is on the card at a time, as for the other native readers
(native.drop_idle before a job or a clip).
"""

from __future__ import annotations

import math
from pathlib import Path

from folivox.tts import native_setup
from folivox.tts.native import NativeError, NativeReader, Spec

FAMILY = "voxcpm2"  # audio.cpp's model family, and the native catalog's weights entry
WEIGHTS = "q8_0"
SAMPLE_RATE = 48000
REFERENCE_RATE = 44100
CHUNK_CHARS = 300  # the trial's fragments: no budget cut, the longest 299 characters (the pipeline's local default)
SYNTH_VERSION = 1  # bump when what VoxCPM2 is given changes, so cached takes are made again

# The reference's room in the AudioVAE encoder (audio.cpp src/models/voxcpm2/audiovae.cpp encode_audio): the sample,
# resampled to the VAE's 16 kHz (the GGUF's audio_vae_config) and padded to whole patches of 4 x the encoder's stride
# (2*5*8*8 = 640), must fit voxcpm2.audiovae_encoder_sample_capacity, a multiple of the stride.
VAE_RATE = 16000
VAE_PATCH = 4 * 640
CAPACITY_OPTION = "voxcpm2.audiovae_encoder_sample_capacity"
DEFAULT_CAPACITY = 240_000  # audio.cpp's default: a sample of at most 14.88 s
CAPACITY = 481_280  # 188 patches, 30.08 s: the longest sample Folivox takes is 30 s (tts.voice.MAX_SECONDS)
TOO_LONG = ("This voice's sample is too long for this reader ({secs:.0f} s; it takes at most {limit} s). "
            "Use a shorter sample, or another reader.")


def session_options(declared: frozenset[str]) -> tuple[tuple[str, object], ...]:
    """The reference's room, on a server that declares the option (an older one keeps audio.cpp's default)."""
    return ((CAPACITY_OPTION, CAPACITY),) if CAPACITY_OPTION in declared else ()


def capacity(options: tuple[tuple[str, object], ...] | None = None) -> int:
    """The encoder's room, in 16 kHz samples, of a server started with ``options`` (None: the one this studio's
    server would get)."""
    if options is None:
        server = native_setup.server_path()
        options = session_options(native_setup.declared_session_options(server, FAMILY)) if server else ()
    return int(dict(options).get(CAPACITY_OPTION, DEFAULT_CAPACITY))


def max_reference_seconds(room: int | None = None) -> float:
    """The longest sample that fits ``room`` (whole patches only)."""
    room = capacity() if room is None else room
    return (room // VAE_PATCH) * VAE_PATCH / VAE_RATE


def reference_fits(seconds: float, room: int | None = None) -> bool:
    """Whether a sample of ``seconds`` fits the encoder (with 256 samples of margin: the resampler's output_padding in
    encode_audio)."""
    room = capacity() if room is None else room
    samples = math.ceil(seconds * VAE_RATE) + 256
    return -(-samples // VAE_PATCH) * VAE_PATCH <= room


def too_long(seconds: float, room: int | None = None) -> str | None:
    """The plain line for a sample that does not fit; None when it does."""
    room = capacity() if room is None else room
    if reference_fits(seconds, room):
        return None
    return TOO_LONG.format(secs=seconds, limit=math.floor(max_reference_seconds(room)))


def clip_seconds(path: Path) -> float | None:
    """A sample's length from its header; None when it cannot be read."""
    import soundfile as sf

    try:
        return float(sf.info(str(path)).duration)
    except Exception:  # noqa: BLE001 — an unreadable file is the render's to report, not this check's
        return None


def model_path():
    return native_setup.model_path(WEIGHTS, FAMILY)


def problem() -> str:
    """Why VoxCPM2 cannot read here; "" when it can."""
    if native_setup.server_path() is None:
        return native_setup.status().problem or "the native engine is not installed"
    if model_path() is None:
        return "the VoxCPM2 model is not downloaded (folivox runtime install --model voxcpm2)"
    return ""


def spec(backend: str = "auto", threads: int | None = None, device: str | int = "auto", **_unused) -> Spec:
    """What the VoxCPM2 engine starts; raises :class:`NativeError` when it is not ready. A render and a clip build
    the same spec from the same settings, so a render borrows the server the studio keeps warm."""
    why = problem()
    if why:
        raise NativeError(f"VoxCPM2 is not ready: {why}")
    server = native_setup.server_path(backend)
    be = native_setup.server_backend(backend)
    native_setup.require_gpu(server, be)
    return Spec(server, model_path(), be, "native", threads, family=FAMILY,
                device=native_setup.choose_device(server, be, device),
                options=session_options(native_setup.declared_session_options(server, FAMILY)))


def settings_tag() -> str:
    """Part of a take's identity: another model file, or another text for it, sounds different; so does another
    encoder room, as the reference is encoded with the room's zero padding (the same sample and seed read differently
    at 240,000 and 481,280 on 2026-12-04)."""
    w = native_setup.load().models[FAMILY][WEIGHTS]
    return f"voxcpm2|v{SYNTH_VERSION}|{WEIGHTS}@{w.sha256[:12]}|room={capacity()}"


class VoxCPM2Engine(NativeReader):
    name = "voxcpm2"
    # audio.cpp's model_specs/voxcpm2.json lists 30 languages; these are the ones Folivox has text rules for
    languages = ("en", "ru", "zh", "ja", "ko", "de", "es", "fr", "it")
    sample_rate = SAMPLE_RATE
    reference_rate = REFERENCE_RATE
    pronunciation = "respelling"
    asides_as_commas = True
    auto_respell = True
    native_family = FAMILY  # what the studio's clip lane and warm server start for it (ui.cliplane)
    problem = staticmethod(problem)  # why it cannot read here, "" when it can (ui.preflight)

    def __init__(self, backend: str = "auto", threads: int | None = None, device: str | int = "auto", **_unused):
        self._start(spec(backend, threads, device))

    def prepare_voice(self, voice) -> Path:
        """The reference, refused here in plain words when the server has no room for it (never the server's 500)."""
        ref = super().prepare_voice(voice)
        secs = clip_seconds(ref)
        why = None if secs is None else too_long(secs, capacity(self.spec.options))
        if why:
            raise NativeError(why)
        return ref

    @staticmethod
    def take_settings(speed: float) -> str:
        """What a take's cache key depends on besides the text (folivox.pipeline.take_settings)."""
        return f"{settings_tag()}|speed={speed}"

    @staticmethod
    def native_spec(threads: int | None = None) -> Spec:
        """The spec for the studio's settings (``[runtime.native]``), as a render of it starts."""
        from folivox import config

        o = config.native_options()
        return spec(o["backend"], threads, o["device"])

