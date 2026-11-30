"""What the clip lane knows about audio.cpp's server, measured by scripts/spikes/clip_queue_spike.py.

Release measured: v0.9.4 (RTX 3080 Ti, 12 GB). The spike has NOT been run yet (the owner decided to build first and
test later), so these are the safe fallbacks: SHARE is "never" (a clip never touches a render's server) and no family
has a measured timing. Run the spike after an audio.cpp upgrade, or now, and replace SHARE and TIMINGS from its RESULT
line.
"""
from dataclasses import dataclass
from typing import Literal

RELEASE = "v0.9.4"

# "queue": send the clip, the server queues it. "retry": the server refuses while busy, so resend every RETRY_EVERY.
# "never": never touch a render's server; clips wait for the render.
SHARE: Literal["queue", "retry", "never"] = "never"


@dataclass(frozen=True)
class Timing:
    load_s: float  # a cold load
    clip_s: float  # one warm word, the median of 3
    fragment_s: float  # one warm 300-character fragment


TIMINGS: dict[str, Timing] = {}  # keyed by audio.cpp family: "fish_audio", "fish_drama3", "cosyvoice3"
DEFAULT = Timing(60.0, 3.0, 30.0)  # a family not measured
