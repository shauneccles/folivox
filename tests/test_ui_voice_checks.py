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
from folivox.ui import voice_checks  # noqa: E402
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


# ---- the routes: a saved voice --------------------------------------------------------------------------------

def report_of(c, vid, headers=None):
    r = c.get(f"/api/v2/voices/{vid}/check", headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def checked(s, c, vid, headers=None):
    until(lambda: report_of(c, vid, headers)["state"] in ("done", "failed"), 20)
    return report_of(c, vid, headers)


def record(c, name="Ann reads", headers=None, seconds=None):
    x, sr = sf.read(str(PACKAGE_DIR / "en-ben-tucker.flac"), dtype="float32")
    if seconds:
        x = np.concatenate([x] * int(np.ceil(seconds * sr / len(x))))[: int(seconds * sr)]
    import io

    buf = io.BytesIO()
    sf.write(buf, x, sr, format="WAV")
    data = {"name": name, "gender": "m", "lang": "en", "consent": "true", "transcript": SPEECH.transcript,
            "engine": "cosyvoice3"}
    r = c.post("/api/v2/voices", data=data, files={"file": ("me.wav", buf.getvalue(), "audio/wav")},
               headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def test_adding_a_voice_queues_its_check_and_lists_it(checks):
    ann, _ = checks.guest()
    v = record(ann)
    assert v["check"]["state"] in ("waiting", "running", "done")
    got = checked(checks, ann, v["id"])
    assert got["state"] == "done" and got["report"]["complete"] and got["report"]["lights"]["transcript"] == "green"
    listed = {x["id"]: x for x in ann.get("/api/v2/voices?engine=cosyvoice3").json()["voices"]}
    assert listed[v["id"]]["check"] == {"state": "done", "lights": got["report"]["lights"], "open": 0}


def test_a_longer_upload_is_kept_beside_the_voice(checks):
    ann, _ = checks.guest()
    v = record(ann, seconds=22)
    assert (catalog.user_voices_dir() / v["id"] / "source.flac").is_file()


def test_the_report_fills_in_words_and_sound_first(checks):
    ann, _ = checks.guest()
    checks.synth.hold()
    v = record(ann)
    until(lambda: (report_of(ann, v["id"])["report"] or {}).get("lights", {}).get("sound") not in (None, "unknown"))
    got = report_of(ann, v["id"])
    assert got["state"] == "running" and not got["report"]["complete"] and got["report"]["likeness"]["pending"]
    assert got["progress"]["stage"] == "likeness"
    checks.synth.gate.set()
    assert checked(checks, ann, v["id"])["report"]["complete"]


def test_a_reader_accepts_what_was_heard(checks):
    ann, _ = checks.guest()
    checks.hear = "Everything was made fast, and the hatches were screwed down tight."
    v = record(ann)
    report = checked(checks, ann, v["id"])["report"]
    [p] = [p for p in report["proposals"] if p["kind"] == "transcript"]
    assert report["lights"]["transcript"] == "red" and report["transcript"]["diffs"]
    a = ann.get(f"/api/v2/voices/{v['id']}/check/audio/{p['render'][:-5]}")
    assert a.status_code == 200 and a.headers["content-type"] == "audio/flac"
    r = ann.post(f"/api/v2/voices/{v['id']}/proposals/{p['id']}/accept")
    assert r.status_code == 200, r.text
    assert catalog.find(v["id"]).transcript == checks.hear
    assert r.json()["rerender"]["books"] == []
    until(lambda: report_of(ann, v["id"])["state"] in ("waiting", "running", "done"))


def test_keep_mine_dismisses_every_proposal(checks):
    ann, _ = checks.guest()
    checks.hear = "Something else entirely, said slowly and clearly by somebody."
    v = record(ann)
    checked(checks, ann, v["id"])
    r = ann.post(f"/api/v2/voices/{v['id']}/proposals/all/dismiss")
    assert r.status_code == 200, r.text
    assert all(p["state"] == "dismissed" for p in r.json()["report"]["proposals"])
    assert catalog.find(v["id"]).transcript == SPEECH.transcript
    listed = {x["id"]: x for x in ann.get("/api/v2/voices?engine=cosyvoice3").json()["voices"]}
    assert listed[v["id"]]["check"]["open"] == 0


def test_a_stale_accept_is_409(checks):
    ann, _ = checks.guest()
    checks.hear = "Something else entirely, said slowly and clearly by somebody."
    v = record(ann)
    p = checked(checks, ann, v["id"])["report"]["proposals"][0]
    catalog.set_transcript(v["id"], "Another transcript typed meanwhile, quite different.")
    r = ann.post(f"/api/v2/voices/{v['id']}/proposals/{p['id']}/accept")
    assert r.status_code == 409 and r.json()["error"] == voice_checks.STALE


def test_the_rerender_offer_lists_the_readers_books_with_time(checks):
    ann, _ = checks.guest()
    v = record(ann)
    checked(checks, ann, v["id"])
    checks.renders.go.set()
    book = checks.book(ann)
    e = checks.queued(ann, book=book, voice=v["id"])
    until(lambda: checks.state_of(ann, e["id"]) == "done")
    offer = ann.get(f"/api/v2/voices/{v['id']}/rerender").json()
    [b] = offer["books"]
    assert b["book_id"] == book and b["entry_id"] == e["id"] and b["audio_seconds"] > 0 and b["gpu_seconds"] > 0
    assert offer["gpu_seconds"] == b["gpu_seconds"] and offer["usd"] == 0
    checks.renders.go.clear()
    running = checks.queued(checks.owner, OWNER)
    until(lambda: checks.state_of(checks.owner, running["id"], OWNER) == "running")
    r = ann.post(f"/api/v2/voices/{v['id']}/rerender", json={"book_ids": [book], "confirm_cost": False})
    assert r.status_code == 202, r.text
    [job] = r.json()["jobs"]
    assert job["state"] == "waiting"  # behind the owner's running render, with no step of the owner's
    entry = checks.ui.queue.get(job["id"])
    assert entry.payload["remake_of"] == e["id"] and entry.payload["remake"] == {"voice": v["id"]}
    assert checks.state_of(checks.owner, running["id"], OWNER) == "running"
    checks.renders.go.set()


# a voice's check routes, for the 404 matrix of test_ui_v2_routes (and the test below)
CHECK_ROUTES = [("GET", "/check"), ("POST", "/check"), ("GET", "/check/audio/now-0"),
                ("POST", "/proposals/x/accept"), ("POST", "/proposals/x/dismiss"), ("GET", "/rerender"),
                ("POST", "/rerender")]


def test_route_matrix_hides_other_peoples_checks(checks):
    ann, _ = checks.guest()
    bob, _ = checks.guest("Bob")
    checks.hear = "Something else entirely, said slowly and clearly by somebody."
    v = record(ann)
    p = checked(checks, ann, v["id"])["report"]["proposals"][0]
    vid = v["id"]
    for method, suffix in CHECK_ROUTES:
        path = f"/api/v2/voices/{vid}" + suffix.replace("/x/", f"/{p['id']}/")
        r = bob.request(method, path, **({"json": {}} if method == "POST" else {}))
        assert r.status_code == 404, (method, path, r.status_code)
    for method in ("get", "post"):
        assert getattr(ann, method)("/api/v2/voices/audit").status_code == 403
    # the owner reads a guest's report but decides nothing for them (wave 2, Q8)
    assert checks.owner.get(f"/api/v2/voices/{vid}/check", headers=OWNER).status_code == 200
    r = checks.owner.post(f"/api/v2/voices/{vid}/proposals/{p['id']}/accept", headers=OWNER)
    assert r.status_code == 403


def test_the_audit_runs_once_and_again_on_request(checks):
    a = own_voice(checks, vid="first")
    b = own_voice(checks, vid="second")
    own_voice(checks, vid="made")
    checks.ui.owners.set("voice", "made", "owner", origin="designed")
    r = checks.owner.post("/api/v2/voices/audit", json={}, headers=OWNER)
    assert r.status_code == 200 and r.json() == {"queued": 2}
    for v in (a, b):
        assert done(checks, v.id) == "done"
    assert checks.owner.post("/api/v2/voices/audit", json={}, headers=OWNER).json() == {"queued": 0}
    rows = checks.owner.get("/api/v2/voices/audit", headers=OWNER).json()
    assert {x["id"] for x in rows["voices"]} == {"first", "second"} and rows["checked_at"] > 0
    assert all(x["state"] == "done" and x["open"] == 0 and x["remaking"] == 0 for x in rows["voices"])
    assert checks.owner.post("/api/v2/voices/audit", json={"again": True}, headers=OWNER).json() == {"queued": 2}


def test_audio_names_outside_the_pattern_are_404(checks):
    ann, _ = checks.guest()
    v = record(ann)
    checked(checks, ann, v["id"])
    for name in ("..%2Fvoice", "source", "now-0.flac", "check"):
        assert ann.get(f"/api/v2/voices/{v['id']}/check/audio/{name}").status_code == 404
    assert ann.get(f"/api/v2/voices/{v['id']}/check/audio/now-0").status_code == 200
