"""The studio's clip checks: a runner that checks one voice at a time, and the /api/v2 routes around it."""
from __future__ import annotations

import time

import numpy as np
import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
sf = pytest.importorskip("soundfile")
import test_ui_v2_jobs as jobs  # noqa: E402
from test_ui_clips import Synth  # noqa: E402
from test_ui_v2_jobs import OWNER, studio, until  # noqa: E402, F401

from folivox import voices as catalog  # noqa: E402
from folivox.voices import PACKAGE_DIR  # noqa: E402
from folivox.voices import check as checking  # noqa: E402

SPEECH = next(v for v in catalog.bundled() if v.id == "en-ben-tucker")


class ASR:
    def __init__(self, s):
        self.s = s

    def transcribe(self, audio, sr, prompt=None, language=None):
        self.s.heard.append(len(audio) / sr)
        return self.s.hear


class Embedder:
    def embed(self, audio, sr):
        spec = np.abs(np.fft.rfft(np.asarray(audio, np.float64)[: sr * 4], 4096)) + 1e-9
        v = np.log(np.array([b.mean() for b in np.array_split(spec, 32)]))
        return v / np.linalg.norm(v)


class Speaking(Synth):
    """The injected reader: says anything as 3 s of the catalog reader's speech."""

    def __call__(self, req, text):
        super().__call__(req, text)
        x, sr = sf.read(str(PACKAGE_DIR / "en-ben-tucker.flac"), dtype="float32")
        return x[: 3 * sr], sr, 0.0


@pytest.fixture
def checks(studio, monkeypatch, tmp_path):  # noqa: F811 — the jobs studio, made with the injected services
    studio.hear, studio.heard, studio.devices, studio.synth = SPEECH.transcript, [], [], Speaking()

    def check_asr(lang, device):
        studio.devices.append(device)
        return ASR(studio)

    real = jobs.create_app
    monkeypatch.setattr(jobs, "create_app", lambda **kw: real(**kw, services={
        "clips": studio.synth, "check_asr": check_asr, "embedder": Embedder()}))
    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    studio.app, studio.owner = studio.make()
    return studio


def own_voice(s, pid="owner", vid="narrator", seconds=None):
    x, sr = sf.read(str(PACKAGE_DIR / "en-ben-tucker.flac"), dtype="float32")
    if seconds:
        x = x[: int(seconds * sr)]
    path = s.tmp_path / f"{vid}.wav"
    sf.write(str(path), x, sr)
    v = catalog.add(vid, path, SPEECH.transcript, name=vid.title(), gender="m", lang="en")
    s.ui.owners.set("voice", v.id, pid, origin="recorded")
    return v


def done(s, vid):
    until(lambda: s.ui.checks.status(vid) in ("done", "failed"), 20)
    return s.ui.checks.status(vid)


# ---- the runner ------------------------------------------------------------------------------------------------

def test_a_queued_check_runs_once_and_is_saved(checks):
    v = own_voice(checks)
    checks.synth.hold()
    checks.ui.checks.queue(v.id, "owner")
    checks.ui.checks.queue(v.id, "owner")  # already waiting or running: not queued again
    checks.synth.gate.set()
    assert done(checks, v.id) == "done"
    assert checking.load(catalog.find(v.id)) is not None
    assert len(checks.heard) == 1  # Whisper heard the clip once: one check


def test_a_removed_voice_is_skipped(checks):
    v = own_voice(checks)
    blocker = own_voice(checks, vid="first")
    checks.synth.hold()
    checks.ui.checks.queue(blocker.id, "owner")
    until(lambda: checks.synth.started.is_set())
    checks.ui.checks.queue(v.id, "owner")
    catalog.remove(v.id)
    checks.synth.gate.set()
    assert done(checks, blocker.id) == "done"
    until(lambda: checks.ui.checks.status(v.id) == "none")
    time.sleep(0.2)
    assert not (catalog.user_voices_dir() / v.id).exists()


def test_whisper_runs_on_the_cpu_while_a_job_holds_the_gpu(checks):
    v = own_voice(checks)
    checks.ui.checks.queue(v.id, "owner")
    assert done(checks, v.id) == "done"
    checks.busy()
    other = own_voice(checks, vid="second")
    checks.ui.checks.queue(other.id, "owner")
    until(lambda: len(checks.devices) == 2)
    assert checks.devices == [None, "cpu"]
    time.sleep(0.3)
    assert checks.ui.checks.status(other.id) == "running"  # its test renders wait for the job, as word clips do
    checks.renders.go.set()
    assert done(checks, other.id) == "done"
