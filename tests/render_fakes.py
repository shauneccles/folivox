"""Render stand-ins for the render-process tests: imported by name inside a spawned child."""

import os
import sys


def ok(book, opts, events):
    events.stage("load", "Loading")
    events.plan(10, 0, 1, 1)
    return opts.output


def clip_child(opts, conn):
    """A clip lane's PyTorch child, without a model: answers each request with a tone of 0.05 s per character."""
    import numpy as np

    while conn.poll(30):
        try:
            text, wav, transcript, seed, speed = conn.recv()
        except EOFError:
            return
        conn.send(("ok", np.full(int(len(text) * 0.05 * 24000), 0.1, dtype=np.float32), 24000))


def clip_child_leaves_once(opts, conn):
    """A clip child that, the first time ever, takes a request and exits unanswered, as an idle one that left."""
    mark = os.environ["FAKE_MARK"]
    if not os.path.exists(mark):
        open(mark, "w").close()  # noqa: SIM115
        conn.poll(30)
        conn.recv()
        return
    clip_child(opts, conn)


def timed(book, opts, events):
    """Reports its stage timings as a render does, stamped with when it started."""
    import time

    events.timings({"v": 1, "wall": 0.0, "stages": {"synth": 0.0}, "idle": 0.0, "started": time.time()})
    return opts.output


def fail(book, opts, events):
    raise RuntimeError("no voice")


def crash(book, opts, events):
    events.stage("load", "Loading")
    print("Could not load symbol cudnnGetLibConfig. Error code 127", file=sys.stderr, flush=True)
    os._exit(3)


def slow(book, opts, events):
    import time

    from folivox.pipeline import Cancelled

    events.stage("load", "Loading")
    for _ in range(600):
        if events.cancelled():
            raise Cancelled()
        time.sleep(0.1)


def deaf(book, opts, events):
    """A render that never looks at the cancel flag (a model call stuck in native code)."""
    import time

    events.stage("load", "Loading")
    time.sleep(600)
