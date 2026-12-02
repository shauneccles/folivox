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


def native_render(book, opts, events):
    """A render on the native CosyVoice 3 engine against tests/native_fakes.py: two fragments of 10 characters, then,
    when RENDER_GATE names a file, the CPU part (chapters, the m4b) waits until that file exists. Engines other than
    cosyvoice3 do no native work (the warm-server tests give them specs of their own)."""
    import time
    from pathlib import Path

    from folivox import config
    from folivox.tts import native
    from folivox.tts.voice import Voice

    native.server_command = lambda server: [sys.executable, str(Path(__file__).with_name("native_fakes.py"))]
    native.Server.log_tail = staticmethod(lambda n=600: "")
    native.reference_wav = lambda voice, rate=24000: voice.wav
    events.plan(20, 0, 2, 2)
    if opts.tts == "cosyvoice3":
        engine = native.NativeCosyVoiceEngine(threads=opts.threads, **config.native_options())
        voice = Voice(opts.voice_wav, opts.voice_text or "x", 6.0)
        try:
            for i in (1, 2):
                engine.synthesize("Ten chars.", voice, seed=i)
                events.job.emit("progress", done_chars=10 * i, total_chars=20)
        finally:
            engine.close()
    else:
        events.job.emit("progress", done_chars=20, total_chars=20)
    gate = os.environ.get("RENDER_GATE")
    end = time.time() + 30
    while gate and not os.path.exists(gate) and time.time() < end:
        time.sleep(0.05)
    return opts.output


def overlap_render(book, opts, events):
    """A render as pipeline.render runs one on the native CosyVoice 3 engine (tests/native_fakes.py): two fragments of
    10 characters, then pipeline.release_gpu, then the CPU part (chapters, the m4b). That part waits for the file
    <GATES>/<book title> when GATES names a folder (and stops there when the job is cancelled), and the process dies in
    it (os._exit) when TAIL_CRASH is the book's title. Engines other than cosyvoice3 do no native work."""
    import time
    from pathlib import Path

    from folivox import config, pipeline
    from folivox.tts import native
    from folivox.tts.voice import Voice

    native.server_command = lambda server: [sys.executable, str(Path(__file__).with_name("native_fakes.py"))]
    native.Server.log_tail = staticmethod(lambda n=600: "")
    native.reference_wav = lambda voice, rate=24000: voice.wav
    events.plan(20, 0, 2, 2)
    engine = None
    try:
        if opts.tts == "cosyvoice3":
            engine = native.NativeCosyVoiceEngine(threads=opts.threads, **config.native_options())
            voice = Voice(opts.voice_wav, opts.voice_text or "x", 6.0)
            for i in (1, 2):
                events.job.emit("fragment", chapter=1, idx=i)
                engine.synthesize("Ten chars.", voice, seed=i)
                events.job.emit("progress", done_chars=10 * i, total_chars=20)
        else:
            events.job.emit("fragment", chapter=1, idx=1)
            events.job.emit("progress", done_chars=20, total_chars=20)
        pipeline.release_gpu(engine, None, events)
        gates = os.environ.get("GATES")
        end = time.time() + 120
        while gates and not os.path.exists(os.path.join(gates, book.title)) and time.time() < end:
            if events.cancelled():
                raise pipeline.Cancelled()
            time.sleep(0.05)
        if os.environ.get("TAIL_CRASH") == book.title:
            os._exit(3)
    finally:
        if engine is not None:
            engine.close()
    return opts.output


def crash_after_gpu_free(book, opts, events):
    """A render that gave the GPU back, then dies in its CPU part (chapters, the m4b)."""
    events.plan(10, 0, 1, 1)
    events.gpu_free()
    print("ffmpeg: Segmentation fault", file=sys.stderr, flush=True)
    os._exit(3)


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
