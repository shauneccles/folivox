"""VoxCPM2 (OpenBMB, Apache-2.0) in the audio.cpp server, Folivox's fourth local reader.

Chosen by the 2026-12-03 deeper trial (A Scandal in Bohemia, 355 fragments, two LibriVox voices): 98.0 % of
fragments pass QA after two retakes (as S2), pooled WER 1.1 %, the closest likeness to the voice of the readers
measured, no drift, RTF 0.21 and 3.7 GB on an RTX 3080 Ti. How it differs from CosyVoice 3, and what Folivox does
about it:

- it renders at 48 kHz and expects its reference clip at 44.1 kHz (the trial's), so the clip is resampled to that;
- it has no phoneme input: it babbles CosyVoice 3's [ARPA] tokens and Fish's phoneme tag, and follows a plain
  respelling as well as CosyVoice 3 follows phonemes, so it takes custom pronunciations as respellings;
- it leaves out words in parentheses and after a sentence's last dash on every seed, so retakes cannot fix them; it
  is given those as commas (folivox.text.chunk.asides_as_commas).

The weights are the native catalog's ``voxcpm2`` entry (pinned revision, size and sha256), installed with
``folivox runtime install --model voxcpm2``. One model is on the card at a time, as for the other native readers
(native.drop_idle before a job or a clip).
"""

from __future__ import annotations

from folivox.tts import native_setup
from folivox.tts.native import NativeError, NativeReader, Spec

FAMILY = "voxcpm2"  # audio.cpp's model family, and the native catalog's weights entry
WEIGHTS = "q8_0"
SAMPLE_RATE = 48000
REFERENCE_RATE = 44100
CHUNK_CHARS = 300  # the trial's fragments: no budget cut, the longest 299 characters (the pipeline's local default)
SYNTH_VERSION = 1  # bump when what VoxCPM2 is given changes, so cached takes are made again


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
                device=native_setup.choose_device(server, be, device))


def settings_tag() -> str:
    """Part of a take's identity: another model file, or another text for it, sounds different."""
    w = native_setup.load().models[FAMILY][WEIGHTS]
    return f"voxcpm2|v{SYNTH_VERSION}|{WEIGHTS}@{w.sha256[:12]}"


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

