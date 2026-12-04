"""What the clip lane knows about audio.cpp's server, measured by tools/perf/audiocpp/clip_queue_spike.py.

Measured 2026-12-01 on audio.cpp v0.9.4, an RTX 3080 Ti with 12 GB of which about 2.9 GB was in use by the desktop
during the run. Fish S2 and CosyVoice 3 queue a clip behind a running fragment, in order, and the server stays up;
Drama 3's memory peak (12,044 MiB) was too close to the card's 12 GB and its clips waited 80 to 235 s, so its
clips never touch a render's server. Run the spike again after an audio.cpp upgrade (it prints SHARE_BY and RESULT
lines) and replace SHARE_BY and TIMINGS from them. The run's output is in
docs/superpowers/sdd/2026-11-30-words-to-check/.
"""
from dataclasses import dataclass
from typing import Literal

RELEASE = "v0.9.4"

# "queue": send the clip, the server queues it. "retry": the server refuses while busy, so resend every RETRY_EVERY.
# "never": never touch a render's server; clips wait for the render.
Share = Literal["queue", "retry", "never"]
SHARE: Share = "never"  # a family that has not been measured
SHARE_BY: dict[str, Share] = {"fish_audio": "queue", "cosyvoice3": "queue", "fish_drama3": "never"}


def share_for(family: str | None) -> str:
    """How a clip may use the busy server of a render of this audio.cpp family."""
    return SHARE_BY.get(family, SHARE) if family else SHARE


@dataclass(frozen=True)
class Timing:
    load_s: float  # a cold load
    clip_s: float  # one warm word, the median of 3
    fragment_s: float  # one warm 300-character fragment


TIMINGS: dict[str, Timing] = {  # keyed by audio.cpp family
    "fish_audio": Timing(load_s=14.0, clip_s=0.6, fragment_s=15.3),
    "cosyvoice3": Timing(load_s=6.0, clip_s=0.7, fragment_s=2.7),
    "fish_drama3": Timing(load_s=21.0, clip_s=7.6, fragment_s=89.0),
}
DEFAULT = Timing(60.0, 3.0, 30.0)  # a family not measured
