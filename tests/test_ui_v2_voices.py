"""Voices on /api/v2: built-in voices for everyone, a person's own voices for them alone, and voices made from a
description, paid for from the allowance."""
from __future__ import annotations

import io
import json
import re
import time

import numpy as np
import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
import soundfile as sf  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from folivox import config  # noqa: E402
from folivox import voices as catalog  # noqa: E402
from folivox.qa.asr import ASRUnavailable  # noqa: E402
from folivox.tts.cloud import generator_class  # noqa: E402
from folivox.ui import preflight, v2_routes  # noqa: E402
from folivox.ui.app import NO_SPEECH, create_app  # noqa: E402
from folivox.ui.capabilities import BUNDLED_ON_FISH, GUEST_REASONS  # noqa: E402
from folivox.ui.plain import ASR_OFF, BUSY, DESCRIBE, FAILED, cause  # noqa: E402
from folivox.voicegen.cloud import CloudError, cloud_providers  # noqa: E402
from folivox.voicegen.cloud_apis import ElevenLabs, Gemini  # noqa: E402
from folivox.voices.design import safe_texts  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
OWNER = {"X-Folivox-Token": TOKEN}
TEXT = "In the morning a light mist rose above the river. The old bridge slowly appeared out of the haze."
WARM = "A warm, unhurried older woman with a low voice and a gentle Irish lilt"
CONSENT = "Please confirm this is your voice, or the voice of someone who agreed."
SPOKEN = len(safe_texts("en")[0])  # what a made voice says: the first built-in English text
GEMINI_USD = Gemini.estimate_for(SPOKEN, 3, "design", Gemini.models[0]["id"])["usd"]
# what providers and the CLI say, which a guest must never read
RAW = "Gemini rejected the API key (401). Check GEMINI_API_KEY, or requests_per_minute in config.toml, or --voice"
SETTING_WORDS = ("folivox", "config.toml", "_KEY", "FOLIVOX_", "--")
PLAIN = [("auth", preflight.NO_KEY), ("rate_limit", BUSY), ("quota", BUSY), ("server", FAILED)]


def plain(text: str) -> bool:
    return not any(w in text for w in SETTING_WORDS)


def until(cond, timeout=10.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


def wav(seconds=7.0) -> bytes:
    buf = io.BytesIO()
    t = np.arange(int(24000 * seconds)) / 24000
    sf.write(buf, (0.3 * np.sin(2 * np.pi * 180 * t)).astype("float32"), 24000, format="WAV")
    return buf.getvalue()


class FakeGen:
    """Stands in for a cloud generator (as in test_ui_gen): a 7 s tone per take."""

    def __init__(self, cls):
        self.name, self.label, self.modes, self.mode = cls.name, cls.label, cls.modes, cls.modes[0]
        self.model, self.local, self.seen, self.fail_after = cls.models[0]["id"], False, [], None
        self.fail = CloudError("The provider refused the request", "server")

    def generate(self, jobs, progress=None):
        for j in jobs:
            if self.fail_after is not None and len(self.seen) >= self.fail_after:
                raise self.fail
            self.seen.append(j)
            sf.write(str(j.out), (0.2 * np.sin(np.arange(24000 * 7) / 15)).astype("float32"), 24000)
            if progress:
                progress(j, 0.1)
        return [j.out for j in jobs]


class FakeASR:
    def transcribe(self, audio, sr):
        return safe_texts("en")[0]


class QuietReader:
    """The clip lane's reader for a voice check's test lines: a short tone, so recording a voice never starts the real
    CosyVoice 3 (a PyTorch child per voice: 17 of them at once took one run to 16 GB, review 2026-12-04 M2)."""

    def __call__(self, req, text):
        return (0.1 * np.sin(np.arange(24000) / 15)).astype("float32"), 24000, 0.0


class FlatEmbedder:
    """A voice check's likeness model, in place of the CAM++ ONNX model."""

    def embed(self, audio, sr):
        return np.ones(8) / np.sqrt(8)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    monkeypatch.setattr("folivox.config.keychain_get", lambda n: None)
    for cls in cloud_providers().values():
        monkeypatch.delenv(cls.key_env, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    config.load.cache_clear()
    s = Studio(tmp_path)
    yield s
    s.app.state.ui.queue.stop()
    s.app.state.ui.checks.close()  # what the app's shutdown does; the TestClient is never entered, so it doesn't run
    s.app.state.ui.lane.close()
    config.load.cache_clear()


class Studio:
    def __init__(self, tmp_path):
        self.gen, self.asr = FakeGen(Gemini), lambda lang: FakeASR()
        self.app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                              render=lambda b, o, e: o.output,
                              services={"generator": lambda n, model="": self.gen, "asr": lambda lang: self.asr(lang),
                                        "clips": QuietReader(), "embedder": FlatEmbedder()})
        self.app.state.ui.queue.start()
        self.owner = TestClient(self.app, base_url=BASE, follow_redirects=False, headers=OWNER)

    @property
    def ui(self):
        return self.app.state.ui

    def guest(self, name="Ann", **fields):
        p, code = self.ui.people.invite(name)
        if fields:
            self.ui.people.update(p.id, **fields)
        c = TestClient(self.app, base_url=BASE, follow_redirects=False)
        assert c.post(f"/join/{code}").status_code == 303
        return c, self.ui.people.get(p.id)

    def designer(self, name="Ann", **fields):
        return self.guest(name, **{"may_design": True, "allowance_usd": 5.0, **fields})


def record(c, name="Ann reads", **over):
    data = {"name": name, "gender": "f", "lang": "en", "consent": "true", "transcript": TEXT, **over}
    return c.post("/api/v2/voices", data=data, files={"file": ("me.wav", wav(), "audio/wav")})


def recorded(c, name="Ann reads", **over) -> dict:
    r = record(c, name, **over)
    assert r.status_code == 200, r.text
    return r.json()


def listed(c, engine="cosyvoice3") -> dict[str, dict]:
    r = c.get(f"/api/v2/voices?engine={engine}")
    assert r.status_code == 200, r.text
    return {v["id"]: v for v in r.json()["voices"]}


def design(c, **over):
    return c.post("/api/v2/voices/design", json={"description": WARM, "lang": "en", "confirm_cost": True, **over})


def made(studio, c, **over) -> dict:
    """A finished generation of the person's: its queue entry."""
    r = design(c, **over)
    assert r.status_code == 202, r.text
    eid = r.json()["id"]
    until(lambda: c.get(f"/api/v2/jobs/{eid}").json()["state"] == "done")
    return c.get(f"/api/v2/jobs/{eid}").json()


BUILT_IN = {v.id for v in catalog.bundled()}


def test_fish_list_marks_bundled_unusable_with_reason(studio):
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    fish = listed(ann, "fish-s2")
    some = next(iter(BUILT_IN))
    assert BUILT_IN <= set(fish)
    assert fish[some]["kind"] == "bundled" and fish[some]["mine"] is False
    assert fish[some]["usable"] is False and fish[some]["reason"] == GUEST_REASONS[BUNDLED_ON_FISH]  # a guest's words
    assert set(fish[some]) >= {"id", "name", "gender", "lang", "kind", "mine", "usable", "reason"}
    cosy = listed(ann, "cosyvoice3")
    assert all(cosy[v]["usable"] and cosy[v]["reason"] is None for v in BUILT_IN)


def test_a_guest_reads_no_model_name_in_a_voice_reason(studio):
    """Reader choice (review 2026-12-03): a guest reads no model's name in a voice's reason."""
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    reason = listed(ann, "fish-s2")[next(iter(BUILT_IN))]["reason"]
    assert reason == GUEST_REASONS[BUNDLED_ON_FISH]
    assert not re.search(r"CosyVoice|VoxCPM|Fish|Drama", reason)
    # the owner's keep the names
    assert listed(studio.owner, "fish-s2")[next(iter(BUILT_IN))]["reason"] == BUNDLED_ON_FISH


def test_list_refuses_an_engine_not_offered(studio):
    ann, _ = studio.guest()
    r = ann.get("/api/v2/voices?engine=fish-s2")
    assert r.status_code == 403 and r.json() == {"error": "This reader isn't available to you."}
    assert set(listed(ann, "")) >= BUILT_IN  # no engine: the person's default one


def test_cloud_engine_lists_the_providers_voices(studio):
    class Presets(FakeGen):
        names = {"Kore": "Kore"}

        def speakers(self, lang=None):
            return {"Kore": ("", "f"), "Puck": ("", "m")}

    studio.gen = Presets(Gemini)
    vs = listed(studio.owner, "gemini")
    assert set(vs) == {"Kore", "Puck"}
    assert vs["Kore"]["usable"] is True and vs["Kore"]["reason"] is None and vs["Kore"]["gender"] == "f"
    assert vs["Kore"]["kind"] == "preset" and vs["Kore"]["mine"] is False
    ann, _ = studio.guest(engines=["openai"])  # no key for it
    r = ann.get("/api/v2/voices?engine=openai")
    assert r.status_code == 412 and r.json() == {"error": preflight.NO_KEY}
    # the owner is told where the key goes, never a setting's name
    r = studio.owner.get("/api/v2/voices?engine=openai")
    # the am5 play writes no OpenAI key, so the owner isn't sent to run it
    assert r.status_code == 412 and r.json() == {"error": preflight.NO_KEY_OWNER_ELSEWHERE}


def test_a_reader_the_studio_no_longer_has_is_not_set_up(studio, monkeypatch):
    from folivox.providers import ProviderError
    from folivox.ui.v2 import voices as v2_voices

    real = v2_voices.engine_caps

    def caps(name):
        if name == "fish-s2":
            raise ProviderError("Unknown tts provider 'fish-s2'")
        return real(name)

    monkeypatch.setattr(v2_voices, "engine_caps", caps)
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    r = ann.get("/api/v2/voices?engine=fish-s2")
    assert r.status_code == 412 and r.json() == {"error": preflight.ENGINE_NOT_INSTALLED}
    r = studio.owner.get("/api/v2/voices?engine=fish-s2")
    assert r.status_code == 412 and r.json() == {"error": preflight.ENGINE_NOT_INSTALLED_OWNER}
    r = ann.get("/api/v2/voices?engine=fish-drama3")  # never on her list
    assert r.status_code == 403 and r.json() == {"error": preflight.ENGINE_NOT_ALLOWED}


def test_me_says_whether_describing_is_offered(studio, monkeypatch):
    def can(c):
        return c.get("/api/v2/me").json()["can_describe"]

    assert can(studio.guest("Ann")[0]) is False  # not turned on for her
    designer, _ = studio.designer("Bea")
    assert can(designer) is True  # turned on, an allowance, and Gemini has a key
    assert can(studio.guest("Cy", may_design=True, allowance_usd=0.0)[0]) is False  # nothing to pay with
    assert can(studio.owner) is True
    monkeypatch.delenv("GEMINI_API_KEY")
    assert can(designer) is False and can(studio.owner) is False  # no design provider has a key


def test_guest_sees_builtins_and_own_only(studio):
    ann, ann_p = studio.guest()
    bob, bob_p = studio.guest("Bob")
    a, b = recorded(ann), recorded(bob, "Bob reads")
    o = recorded(studio.owner, "Narrator")
    assert o["id"] == "narrator" and a["id"] == f"{ann_p.id}-ann-reads"  # the owner keeps upstream's ids
    assert set(listed(ann)) == BUILT_IN | {a["id"]} and listed(ann)[a["id"]]["mine"] is True
    assert set(listed(bob)) == BUILT_IN | {b["id"]}
    every = listed(studio.owner)
    assert set(every) == BUILT_IN | {a["id"], b["id"], o["id"]}
    assert every[a["id"]]["person"] == {"id": ann_p.id, "name": "Ann"} and every[a["id"]]["mine"] is False
    assert every[o["id"]]["person"] == {"id": "owner", "name": "Owner"} and every[o["id"]]["mine"] is True
    # the holder's id is there for the owner's pickers; a guest only ever meets their own
    assert every[a["id"]]["person_id"] == ann_p.id and every[o["id"]]["person_id"] == "owner"
    assert all(every[v]["person_id"] is None for v in BUILT_IN)
    assert listed(ann)[a["id"]]["person_id"] == ann_p.id and {listed(ann)[v]["person_id"] for v in BUILT_IN} == {None}
    assert ann.get(f"/api/v2/voices/{b['id']}/sample").status_code == 404
    assert ann.get(f"/api/v2/voices/{next(iter(BUILT_IN))}/sample").status_code == 200


def test_record_requires_consent(studio):
    ann, _ = studio.guest()
    for consent in ({}, {"consent": "false"}, {"consent": "yes"}):
        data = {"name": "Ann reads", "lang": "en", "transcript": TEXT, **consent}
        r = ann.post("/api/v2/voices", data=data, files={"file": ("me.wav", wav(), "audio/wav")})
        assert r.status_code == 400 and r.json() == {"error": CONSENT}, consent
    assert catalog.user() == [] and studio.ui.owners.ids_of("voice", "owner") == set()


def test_guest_cannot_add_public(studio):
    ann, _ = studio.guest()
    r = record(ann, "Famous Reader (public)")
    assert r.status_code == 400 and r.json() == {"error": "Only the studio's owner can add a public figure's voice."}
    assert catalog.user() == []
    mine = recorded(ann)
    r = ann.patch(f"/api/v2/voices/{mine['id']}", json={"name": "Famous Reader (public)"})
    assert r.status_code == 400 and listed(ann)[mine["id"]]["name"] == "Ann reads"
    public = recorded(studio.owner, "Famous Reader (public)")
    assert public["kind"] == "public"


def test_recorded_voice_usable_on_fish(studio):
    ann, ann_p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    v = recorded(ann)
    assert studio.ui.owners.owner_of("voice", v["id"]) == ann_p.id
    assert studio.ui.owners.meta("voice", v["id"]) == {"origin": "recorded"}
    fish = listed(ann, "fish-s2")[v["id"]]
    assert (fish["kind"], fish["mine"], fish["usable"], fish["reason"]) == ("recorded", True, True, None)
    assert fish["lang"] == "en" and fish["gender"] == "f"
    sample = ann.get(f"/api/v2/voices/{v['id']}/sample")
    assert sample.status_code == 200 and sample.content[:4] == b"fLaC"


def test_a_taken_name_is_refused(studio):
    ann, _ = studio.guest()
    first = recorded(ann)
    r = record(ann)
    assert r.status_code == 409 and r.json() == {"error": "That name is taken"}
    assert record(studio.owner, next(iter(BUILT_IN))).status_code == 409  # a built-in voice's id
    studio.ui.owners.set("voice", "narrator", "g-someone")  # another person's, even with its voice gone
    assert record(studio.owner, "Narrator").status_code == 409
    assert [v.id for v in catalog.user()] == [first["id"]]


def test_a_renamed_voice_is_judged_by_a_reader_that_reads_catalog_voices(studio):
    """Review M15: own voices were judged against a hard-coded CosyVoice 3 in one place and the start reader in
    another, so a guest who starts on an online reader saw their renamed voice called unusable."""
    ann, ann_p = studio.guest(engines=["gemini", "cosyvoice3"])
    studio.ui.people.get(ann_p.id).default_engine = "gemini"  # a start reader that reads no catalog voice
    v = recorded(ann)
    r = ann.patch(f"/api/v2/voices/{v['id']}", json={"name": "Morning voice"})
    assert r.status_code == 200 and r.json()["usable"] is True and r.json()["reason"] is None


def test_rename_delete_own_only(studio):
    ann, ann_p = studio.guest()
    bob, _ = studio.guest("Bob")
    v = recorded(ann)
    assert bob.patch(f"/api/v2/voices/{v['id']}", json={"name": "Mine now"}).status_code == 404
    assert bob.delete(f"/api/v2/voices/{v['id']}").status_code == 404
    assert ann.patch(f"/api/v2/voices/{next(iter(BUILT_IN))}", json={"name": "Mine"}).status_code == 404
    r = ann.patch(f"/api/v2/voices/{v['id']}", json={"name": "  Morning   voice "})
    assert r.status_code == 200 and r.json()["name"] == "Morning voice" and r.json()["id"] == v["id"]
    assert listed(ann)[v["id"]]["name"] == "Morning voice"
    assert ann.patch(f"/api/v2/voices/{v['id']}", json={"name": " "}).status_code == 400
    assert ann.delete(f"/api/v2/voices/{v['id']}").status_code == 200
    assert v["id"] not in listed(ann) and catalog.user() == []
    assert studio.ui.owners.ids_of("voice", ann_p.id) == set()


def test_a_voice_deleted_while_its_check_writes_its_report_is_deleted(studio, monkeypatch):
    """The flake of 2026-12-04 made certain: the voice's background check renamed check.json.part to check.json while
    the delete's rmtree was removing the folder, and the delete failed (FileNotFoundError, a 500). The check writes
    when it writes; the delete must not race it."""
    import os

    from folivox.voices import check as checking

    ann, _ = studio.guest()
    v = recorded(ann)
    folder = catalog.user_voices_dir() / v["id"]
    (folder / checking.CHECK_FILE).with_suffix(".json.part").write_text("{}", encoding="utf-8")
    real = os.unlink

    def unlink(path, *a, **kw):
        if str(path).endswith(".json.part"):
            try:  # the check's own replace lands first, on the path it holds
                (folder / "check.json.part").replace(folder / checking.CHECK_FILE)
            except FileNotFoundError:
                pass  # the check's write fails: the voice is gone, which is the check's to shrug off
        return real(path, *a, **kw)

    monkeypatch.setattr(os, "unlink", unlink)
    r = ann.delete(f"/api/v2/voices/{v['id']}")
    monkeypatch.setattr(os, "unlink", real)
    assert r.status_code == 200, r.text
    assert v["id"] not in listed(ann) and not folder.exists()
    assert [p.name for p in catalog.user_voices_dir().iterdir()] == []


def test_design_off_by_default_403(studio):
    ann, _ = studio.guest(allowance_usd=5.0)
    off = {"error": "Making voices from a description isn't turned on for you."}
    r = ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"})
    assert r.status_code == 403 and r.json() == off
    r = design(ann)
    assert r.status_code == 403 and r.json() == off
    assert studio.ui.queue.entries(None) == [] and studio.ui.ledger.open_reservations() == []


def test_design_estimate_picks_the_cheapest_provider_with_a_key(studio, monkeypatch):
    ann, _ = studio.designer()
    r = ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"})
    assert r.status_code == 200 and r.json() == {"usd": GEMINI_USD, "provider": "gemini"}
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")  # dearer, and now the only one with a key
    eleven = ElevenLabs.estimate_for(SPOKEN, 3, "design", ElevenLabs.models[0]["id"])["usd"]
    assert eleven > GEMINI_USD
    r = ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"})
    assert r.json() == {"usd": eleven, "provider": "elevenlabs"}
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"}).json()["provider"] \
        == "gemini"
    r = ann.post("/api/v2/voices/design/estimate", json={"description": "short", "lang": "en"})
    assert r.status_code == 400 and r.json() == {"error": DESCRIBE} and plain(r.text)
    r = studio.owner.post("/api/v2/voices/design/estimate", json={"description": "short", "lang": "en"})
    assert r.status_code == 400 and "Suggest" in r.json()["error"]  # the classic words, for the owner
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    r = ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"})
    assert r.status_code == 412 and r.json() == {"error": preflight.NO_KEY}


def test_design_needs_the_cost_confirmed(studio):
    ann, _ = studio.designer()
    r = design(ann, confirm_cost=False)
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["cost_unconfirmed"]
    assert studio.ui.queue.entries(None) == []


def test_design_over_allowance_refused(studio):
    ann, _ = studio.designer(allowance_usd=GEMINI_USD / 2)
    r = design(ann)
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["over_allowance"]
    assert studio.ui.queue.entries(None) == [] and studio.ui.ledger.open_reservations() == []


def test_design_keep_adds_designed_voice_and_settles(studio):
    ann, ann_p = studio.designer(engines=["cosyvoice3", "fish-s2"])
    r = design(ann)
    assert r.status_code == 202, r.text
    entry = r.json()
    assert entry["kind"] == "voice" and entry["pid"] == ann_p.id and entry["person"]["name"] == "Ann"
    assert [(x["pid"], x["usd"]) for x in studio.ui.ledger.open_reservations()] == [(ann_p.id, GEMINI_USD)]
    assert studio.ui.owners.owner_of("job", entry["id"]) == ann_p.id
    until(lambda: ann.get(f"/api/v2/jobs/{entry['id']}").json()["state"] == "done")
    assert studio.gen.mode == "design" and studio.gen.seen[0].description == WARM
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(GEMINI_USD)  # the provider bills the takes made
    take = ann.get(f"/api/v2/voices/design/{entry['id']}/takes/0")
    assert take.status_code == 200 and take.content[:4] == b"RIFF"
    assert ann.get(f"/api/v2/voices/design/{entry['id']}/takes/9").status_code == 404
    r = ann.post(f"/api/v2/voices/design/{entry['id']}/keep", json={"take": 0, "name": "Warm Lady"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["id"] == f"{ann_p.id}-warm-lady" and v["kind"] == "designed" and v["mine"] is True
    assert studio.ui.owners.meta("voice", v["id"]) == {"origin": "designed"}
    assert listed(ann, "fish-s2")[v["id"]]["usable"] is True
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(GEMINI_USD)
    r = ann.post(f"/api/v2/voices/design/{entry['id']}/keep", json={"take": 1, "name": "Another"})
    assert r.status_code == 409 and r.json() == {"error": "This voice is already kept."}
    assert [v for v in listed(ann, "fish-s2") if v.endswith("-another")] == []  # no duplicate voice


def test_design_job_item_says_which_voice_was_kept(studio):
    ann, ann_p = studio.designer()
    entry = design(ann).json()
    until(lambda: ann.get(f"/api/v2/jobs/{entry['id']}").json()["state"] == "done")
    assert ann.get(f"/api/v2/jobs/{entry['id']}").json()["kept"] is None
    vid = ann.post(f"/api/v2/voices/design/{entry['id']}/keep", json={"take": 0, "name": "Warm Lady"}).json()["id"]
    assert ann.get(f"/api/v2/jobs/{entry['id']}").json()["kept"] == vid
    assert [j["kept"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [vid]
    assert studio.owner.get(f"/api/v2/jobs/{entry['id']}").json()["kept"] == vid


def test_design_cancelled_before_it_starts_costs_nothing(studio):
    ann, ann_p = studio.designer()
    studio.ui.queue.stop()  # nothing starts
    e = design(ann).json()
    assert studio.ui.ledger.left(ann_p) == pytest.approx(5.0 - GEMINI_USD)
    assert ann.post(f"/api/v2/jobs/{e['id']}/cancel").json()["state"] == "cancelled"
    assert studio.ui.ledger.open_reservations() == [] and studio.ui.ledger.spent(ann_p) == 0


def test_design_that_fails_is_billed_for_the_takes_made(studio):
    ann, ann_p = studio.designer()
    studio.gen.fail_after = 1
    e = design(ann).json()
    until(lambda: ann.get(f"/api/v2/jobs/{e['id']}").json()["state"] == "error")
    assert ann.get(f"/api/v2/jobs/{e['id']}").json()["cause"] == "failed"  # the page words it
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(GEMINI_USD / 3)  # one take of three
    r = ann.post(f"/api/v2/voices/design/{e['id']}/keep", json={"take": 0, "name": "Half"})
    assert r.status_code == 409 and r.json() == {"error": "The voices aren't made yet"}


VOICE_ROUTES = [("GET", "/sample", None), ("PATCH", "", {"name": "Taken"}), ("DELETE", "", None)]


@pytest.mark.parametrize("method,suffix,body", VOICE_ROUTES)
def test_route_matrix_hides_other_peoples_voices(studio, method, suffix, body):
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    theirs, owners = recorded(bob, "Bob reads")["id"], recorded(studio.owner, "Narrator")["id"]
    send = {"json": body} if body else {}
    for vid in (theirs, owners, "nope"):
        r = ann.request(method, f"/api/v2/voices/{vid}{suffix}", **send)
        assert r.status_code == 404 and r.json() == {"error": "Not found"}, (vid, r.text)
    r = ann.request(method, f"/api/v2/voices/{recorded(ann)['id']}{suffix}", **send)
    assert r.status_code == 200, r.text
    r = studio.owner.request(method, f"/api/v2/voices/{theirs}{suffix}", **send)
    assert r.status_code == 200, r.text  # the owner looks after everyone's


DESIGN_ROUTES = [("GET", "/takes/0", None), ("POST", "/keep", {"take": 0, "name": "Kept"})]


@pytest.mark.parametrize("method,suffix,body", DESIGN_ROUTES)
def test_route_matrix_hides_other_peoples_designs(studio, method, suffix, body):
    ann, _ = studio.designer()
    bob, _ = studio.designer("Bob")
    theirs = made(studio, bob)["id"]
    own = made(studio, ann)["id"]
    send = {"json": body} if body else {}
    for eid in (theirs, "nope"):
        r = ann.request(method, f"/api/v2/voices/design/{eid}{suffix}", **send)
        assert r.status_code == 404 and r.json() == {"error": "Not found"}, (eid, r.text)
    r = ann.request(method, f"/api/v2/voices/design/{own}{suffix}", **send)
    assert r.status_code == 200, r.text


def test_a_voice_entry_has_no_chapters(studio):
    ann, _ = studio.designer()
    eid = made(studio, ann)["id"]
    for method, suffix in (("GET", "/chapters/1"), ("POST", "/again"), ("GET", "/download")):
        r = ann.request(method, f"/api/v2/jobs/{eid}{suffix}")
        assert r.status_code == 404 and r.json() == {"error": "Not found"}, suffix


def test_a_guests_voice_warnings_are_plain_and_the_owners_keep_the_detail(studio):
    ann, _ = studio.guest()
    said = recorded(ann, lang="ru")["warnings"]  # English words for a Russian recording
    assert said and all(plain(w) for w in said)
    assert not any("(ru)" in w or "transcri" in w.lower() for w in said), said
    raw = recorded(studio.owner, "Owner reads", lang="ru")["warnings"]
    assert any("(ru)" in w for w in raw)


def test_guest_sees_only_the_providers_ready_made_voices(studio):
    class Account(FakeGen):
        details = {"Mine": {"own": True}}  # a clone saved in the owner's account

        def speakers(self, lang=None):
            return {"Mine": ("", "f"), "Puck": ("", "m")}

    studio.gen = Account(Gemini)
    ann, _ = studio.guest(engines=["gemini"])
    assert set(listed(ann, "gemini")) == {"Puck"}
    every = listed(studio.owner, "gemini")
    assert set(every) == {"Mine", "Puck"} and every["Mine"]["mine"] is True and every["Puck"]["mine"] is False
    assert "own" not in every["Mine"]


@pytest.mark.parametrize("kind,said", PLAIN)
def test_guest_hears_plain_words_when_the_voice_list_fails(studio, kind, said):
    class Down(FakeGen):
        def speakers(self, lang=None):
            raise CloudError(RAW, kind)

    studio.gen = Down(Gemini)
    ann, _ = studio.guest(engines=["gemini"])
    r = ann.get("/api/v2/voices?engine=gemini")
    assert r.json() == {"error": said} and plain(r.text)
    assert studio.owner.get("/api/v2/voices?engine=gemini").json()["error"] == RAW  # the owner reads the provider


@pytest.mark.parametrize("kind,said", PLAIN)
def test_guest_hears_plain_words_when_a_design_fails(studio, kind, said):
    ann, _ = studio.designer()
    studio.gen.fail_after, studio.gen.fail = 0, CloudError(RAW, kind)
    e = design(ann).json()
    until(lambda: ann.get(f"/api/v2/jobs/{e['id']}").json()["state"] == "error")
    got = ann.get(f"/api/v2/jobs/{e['id']}").json()
    # the cause of what a guest would have read, and no words of the server's: the page words it (one source)
    assert got["error"] is None and got["job"]["error"] is None and plain(json.dumps(got))
    assert got["cause"] == got["job"]["cause"] == cause(said)
    events = ann.get(f"/api/v2/jobs/{e['id']}/events").text
    assert f'"cause": "{cause(said)}"' in events and RAW not in events and plain(events)


def test_owner_reads_the_providers_words_when_a_design_fails(studio):
    studio.gen.fail_after, studio.gen.fail = 0, CloudError(RAW, "auth")
    e = design(studio.owner).json()
    until(lambda: studio.owner.get(f"/api/v2/jobs/{e['id']}").json()["state"] == "error")
    assert studio.owner.get(f"/api/v2/jobs/{e['id']}").json()["error"] == RAW


def test_a_key_gone_while_a_design_waits_is_told_plainly(studio, monkeypatch):
    ann, _ = studio.designer()
    studio.ui.queue.stop()
    e = design(ann).json()
    monkeypatch.delenv("GEMINI_API_KEY")
    studio.ui.queue.start()
    until(lambda: ann.get(f"/api/v2/jobs/{e['id']}").json()["state"] == "error")
    got = ann.get(f"/api/v2/jobs/{e['id']}").json()
    assert got["cause"] == "no_key" and got["error"] is None and plain(json.dumps(got))
    assert studio.ui.ledger.open_reservations() == []


class Deaf:
    def transcribe(self, audio, sr, *a, **k):
        return "  "


def not_this_one(*a, **k):
    raise AssertionError("the studio's speech recognition service was not used")


def test_a_recording_with_no_speech_is_told_plainly(studio, monkeypatch):
    monkeypatch.setattr("folivox.qa.asr.Transcriber", not_this_one)
    studio.asr = lambda lang: Deaf()
    ann, ann_p = studio.guest()
    r = record(ann, transcript="")
    assert r.status_code == 400 and r.json() == {"error": NO_SPEECH} and plain(r.text)
    assert catalog.user() == [] and studio.ui.owners.ids_of("voice", ann_p.id) == set()


def test_a_recording_is_heard_by_the_studios_recogniser(studio, monkeypatch):
    monkeypatch.setattr("folivox.qa.asr.Transcriber", not_this_one)
    ann, _ = studio.guest()
    v = recorded(ann, transcript="")
    assert catalog.find(v["id"]).transcript == safe_texts("en")[0]


def test_no_speech_recognition_asks_for_the_words(studio, monkeypatch):
    def missing(lang):
        raise ASRUnavailable("faster-whisper is not installed: pip install 'folivox[qa]'")

    monkeypatch.setattr("folivox.qa.asr.Transcriber", not_this_one)
    studio.asr = missing
    ann, ann_p = studio.guest()
    r = record(ann, transcript="")
    assert r.status_code == 400 and r.json() == {
        "error": "Speech recognition isn't available here, so please type what you said."}
    assert catalog.user() == [] and studio.ui.owners.ids_of("voice", ann_p.id) == set()
    r = record(studio.owner, "Narrator", transcript="")
    assert r.status_code == 400 and "faster-whisper" in r.json()["error"]  # the owner reads what to install


def test_a_recogniser_that_fails_to_load_asks_for_the_words(studio, monkeypatch):
    def offline(lang):
        raise OSError("couldn't download the speech-recognition model large-v3-turbo")

    monkeypatch.setattr("folivox.qa.asr.Transcriber", not_this_one)
    studio.asr = offline
    ann, ann_p = studio.guest()
    r = record(ann, transcript="")
    assert r.status_code == 400 and r.json() == {"error": ASR_OFF}
    assert catalog.user() == [] and studio.ui.owners.ids_of("voice", ann_p.id) == set()
    r = record(studio.owner, "Narrator", transcript="")
    assert r.status_code == 400 and "speech-recognition model" in r.json()["error"]


def test_me_says_whether_the_studio_can_hear_a_recording(studio, monkeypatch, tmp_path):
    ann, _ = studio.guest()
    assert ann.get("/api/v2/me").json()["transcriber"] is True  # a recogniser is wired in
    monkeypatch.setattr("folivox.qa.asr.installed", lambda: False)
    bare = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "bare", network=True)
    me = TestClient(bare, base_url=BASE).get("/api/v2/me", headers=OWNER)
    assert me.json()["transcriber"] is False


def test_unreadable_audio_names_no_server_path(studio):
    ann, _ = studio.guest()
    r = ann.post("/api/v2/voices", data={"name": "Ann", "lang": "en", "consent": "true", "transcript": TEXT},
                 files={"file": ("me.wav", b"not audio at all", "audio/wav")})
    assert r.status_code == 400 and "me.wav" in r.json()["error"] and plain(r.text)
    assert str(studio.ui.data_dir) not in r.text


def test_a_transcript_is_text_never_a_file_on_the_server(studio, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("The server's own words, which nobody should read back.", encoding="utf-8")
    ann, _ = studio.guest()
    v = recorded(ann, transcript=str(secret))
    assert catalog.find(v["id"]).transcript == str(secret)


def test_design_skips_a_provider_that_refuses_the_description(studio, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    monkeypatch.setattr(Gemini, "max_chars", 5)  # the cheaper provider refuses the text a candidate says
    ann, _ = studio.designer()
    r = ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"})
    assert r.status_code == 200 and r.json()["provider"] == "elevenlabs"
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    r = ann.post("/api/v2/voices/design/estimate", json={"description": WARM, "lang": "en"})
    assert r.status_code == 400 and plain(r.text)  # nobody accepts it: why, in plain words


def test_guest_gets_no_sample_link_to_the_classic_page(studio, monkeypatch):
    class Presets(FakeGen):
        names = {"Kore": "Kore"}
        details = {"Kore": {"preview_url": "https://provider.example/kore.wav"}}

        def speakers(self, lang=None):
            return {"Kore": ("", "f")}

    studio.gen = Presets(Gemini)
    monkeypatch.setenv(generator_class("cartesia").key_env, "k")
    ann, _ = studio.guest(engines=["cartesia"], default_engine="cartesia")
    assert "preview_url" not in listed(ann, "cartesia")["Kore"]
    assert listed(studio.owner, "cartesia")["Kore"]["preview_url"] == "/api/tts/cartesia/sample/Kore"


def share(c, vid, value=True):
    return c.patch(f"/api/v2/voices/{vid}", json={"shared": value})


def test_a_shared_owner_voice_is_every_guests_studio_voice(studio):
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob", engines=["cosyvoice3", "fish-s2"])
    o = recorded(studio.owner, "Narrator")["id"]
    assert o not in listed(ann) and listed(studio.owner)[o]["shared"] is False
    r = share(studio.owner, o)
    assert r.status_code == 200 and r.json()["shared"] is True, r.text
    for c, engine in ((ann, "cosyvoice3"), (bob, "fish-s2")):
        v = listed(c, engine)[o]
        assert (v["mine"], v["shared"], v["person"], v["person_id"]) == (False, True, None, None)
        assert v["usable"] is True and v["reason"] is None
    assert listed(ann)[next(iter(BUILT_IN))]["shared"] is False
    assert ann.get(f"/api/v2/voices/{o}/sample").status_code == 200
    assert listed(studio.owner)[o]["person_id"] == "owner"
    assert share(studio.owner, o, False).status_code == 200
    assert o not in listed(ann) and ann.get(f"/api/v2/voices/{o}/sample").status_code == 404
    assert listed(studio.owner)[o]["shared"] is False


def test_a_guest_cannot_change_a_shared_voice(studio):
    ann, _ = studio.guest()
    o = recorded(studio.owner, "Narrator")["id"]
    share(studio.owner, o)
    for r in (ann.patch(f"/api/v2/voices/{o}", json={"name": "Mine"}), ann.delete(f"/api/v2/voices/{o}")):
        assert r.status_code == 404, r.text
    assert listed(studio.owner)[o]["name"] == "Narrator"


def test_only_the_owner_shares_and_only_their_own_voices(studio):
    ann, _ = studio.guest()
    a = recorded(ann)["id"]
    o = recorded(studio.owner, "Narrator")["id"]
    r = share(ann, a)
    assert r.status_code == 403 and r.json() == {"error": v2_routes.OWNERS_ONLY}
    assert share(ann, o).status_code == 403
    assert share(studio.owner, a).status_code == 400  # a guest's voice is theirs
    assert share(studio.owner, next(iter(BUILT_IN))).status_code == 400
    assert share(studio.owner, "nope").status_code == 404
    for bad in ("yes", 1, None, [True]):
        assert share(studio.owner, o, bad).status_code == 400, bad
    assert studio.owner.patch(f"/api/v2/voices/{o}", json=[True]).status_code == 400
    assert o not in listed(ann)


def test_a_public_voice_is_not_shared(studio):
    from folivox.tts import consent

    name = "Some Figure (public)"
    assert consent.is_public(name)
    o = recorded(studio.owner, name)["id"]
    assert share(studio.owner, o).status_code == 400


def test_the_owners_own_voices_can_be_listed_alone(studio):
    ann, _ = studio.guest()
    recorded(ann)
    o = recorded(studio.owner, "Narrator")["id"]
    r = studio.owner.get("/api/v2/voices?engine=cosyvoice3&own=1")
    assert [v["id"] for v in r.json()["voices"]] == [o]
    assert ann.get("/api/v2/voices?own=1").status_code == 403


def test_only_own_equal_to_one_lists_the_owners_voices(studio):
    recorded(studio.owner, "Narrator")
    r = studio.owner.get("/api/v2/voices?engine=cosyvoice3&own=0")
    assert {v["id"] for v in r.json()["voices"]} == set(listed(studio.owner))
    assert len(r.json()["voices"]) > 1


def test_the_flag_survives_a_reload(studio, tmp_path):
    o = recorded(studio.owner, "Narrator")["id"]
    share(studio.owner, o)
    from folivox.ui.ownership import Owners

    again = Owners(tmp_path / "ui" / "owners.json")
    assert again.meta("voice", o).get("shared") is True and again.owner_of("voice", o) == "owner"
    assert again.meta("voice", o).get("origin") == "recorded"


def test_russian_names_keep_the_voice_ids_they_always_had():
    assert v2_routes.voice_id("owner", "Анна") == "anna"
    assert v2_routes.voice_id("owner", "Щука Ёж") == "schuka-ezh"
    assert v2_routes.voice_id("g-1234", "Юлия Чайковская") == "g-1234-yuliya-chaykovskaya"
