"""The owner's routes on /api/v2: people, their template, the queue; and /me for everyone."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

pytest.importorskip("starlette")
from starlette.testclient import TestClient  # noqa: E402

from folivox import config  # noqa: E402
from folivox.tts import ENGINES, builds, cost, weights  # noqa: E402
from folivox.tts.cloud import generator_class  # noqa: E402
from folivox.ui import preflight  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402
from folivox.voicegen.cloud import cloud_providers  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
OWNER = {"X-Folivox-Token": TOKEN}


@pytest.fixture
def studio(tmp_path):
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                     render=lambda b, o, e: o.output)
    yield app
    app.state.ui.queue.stop()


@pytest.fixture
def owner(studio):
    return TestClient(studio, base_url=BASE, follow_redirects=False, headers=OWNER)


def join(studio, link: str) -> TestClient:
    c = TestClient(studio, base_url=BASE, follow_redirects=False)
    assert c.post(link.removeprefix(BASE)).status_code == 303
    return c


def invite(studio, owner, name="Ann", **fields):
    made = owner.post("/api/v2/people", json={"name": name}).json()
    pid = made["person"]["id"]
    if fields:
        assert owner.patch(f"/api/v2/people/{pid}", json=fields).status_code == 200, fields
    return pid, join(studio, made["link"])


def test_invite_link_works_once(studio, owner):
    r = owner.post("/api/v2/people", json={"name": "Ann"})
    assert r.status_code == 200
    made = r.json()
    assert made["person"]["name"] == "Ann" and made["person"]["role"] == "guest"
    assert made["link"].startswith(BASE + "/join/")
    guest = join(studio, made["link"])
    assert guest.get("/api/v2/me").json()["name"] == "Ann"
    assert TestClient(studio, base_url=BASE).post(made["link"].removeprefix(BASE)).status_code == 410


def test_link_is_https_behind_a_proxy(studio, owner):
    r = owner.post("/api/v2/people", json={"name": "Ann"}, headers={"X-Forwarded-Proto": "https"})
    assert r.json()["link"].startswith("https://192.168.1.20:8765/join/")


def test_reissue_replaces_the_old_link(studio, owner):
    made = owner.post("/api/v2/people", json={"name": "Ann"}).json()
    again = owner.post(f"/api/v2/people/{made['person']['id']}/link")
    assert again.status_code == 200 and again.json()["link"] != made["link"]
    assert TestClient(studio, base_url=BASE).post(made["link"].removeprefix(BASE)).status_code == 410
    join(studio, again.json()["link"])
    assert owner.post("/api/v2/people/nobody/link").status_code == 404


def test_name_is_required(owner):
    assert owner.post("/api/v2/people", json={"name": "  "}).status_code == 400
    assert owner.post("/api/v2/people", json={}).status_code == 400
    assert owner.post("/api/v2/people", json=["Ann"]).status_code == 400


def test_guest_cannot_manage_people(studio, owner):
    pid, guest = invite(studio, owner)
    for method, url, body in [("get", "/api/v2/people", None), ("post", "/api/v2/people", {"name": "Bob"}),
                              ("post", f"/api/v2/people/{pid}/link", None),
                              ("patch", f"/api/v2/people/{pid}", {"name": "X"}),
                              ("delete", f"/api/v2/people/{pid}", None), ("get", "/api/v2/people/template", None),
                              ("put", "/api/v2/people/template", {"may_design": True}),
                              ("get", "/api/v2/queue", None)]:
        r = guest.request(method, url, json=body)
        assert r.status_code == 403, (method, url, r.text)
    assert len(owner.get("/api/v2/people").json()) == 2  # nothing changed


def test_people_lists_spending(studio, owner):
    pid, _ = invite(studio, owner, allowance_usd=5.0)
    ui = studio.state.ui
    rid = ui.ledger.reserve(ui.people.get(pid), 1.25, "x")
    ui.ledger.settle(rid, 1.25)
    rows = {p["id"]: p for p in owner.get("/api/v2/people").json()}
    assert rows["owner"]["role"] == "owner" and rows["owner"]["left"] is None
    assert rows[pid]["spent"] == 1.25 and rows[pid]["left"] == 3.75 and rows[pid]["allowance_usd"] == 5.0


def test_people_lists_what_finding_who_speaks_cost(studio, owner):
    """Ruling 16: the owner reads each guest's Characters spend (cast runs, settled, this allowance period)."""
    from folivox.ui.v2.cast import CAST_SPEND

    pid, _ = invite(studio, owner, allowance_usd=5.0)
    ui = studio.state.ui
    person = ui.people.get(pid)
    for what, usd in ((f"{CAST_SPEND}book1", 0.40), (f"{CAST_SPEND}book2", 0.25), ("Clip: word", 0.10)):
        ui.ledger.settle(ui.ledger.reserve(person, usd, what), usd)
    ui.ledger.reserve(person, 1.0, f"{CAST_SPEND}book3")  # a run still going: held, not spent
    rows = {p["id"]: p for p in owner.get("/api/v2/people").json()}
    assert rows[pid]["cast_spent"] == pytest.approx(0.65) and rows["owner"]["cast_spent"] == 0


def test_patch_changes_a_guest(studio, owner):
    pid, _ = invite(studio, owner)
    r = owner.patch(f"/api/v2/people/{pid}", json={"engines": ["cosyvoice3", "gemini"], "default_engine": "gemini",
                                                  "may_design": True, "allowance_usd": 7.5,
                                                  "allowance_period": "once", "deliver_abs": True,
                                                  "default_voice": "v", "name": "Annie"})
    assert r.status_code == 200
    p = studio.state.ui.people.get(pid)
    # the start reader is not the owner's to pick (review I3): the first of hers in the reader order
    assert (p.engines, p.default_engine, p.may_design, p.allowance_usd, p.allowance_period, p.deliver_abs,
            p.default_voice, p.name) == (["cosyvoice3", "gemini"], "cosyvoice3", True, 7.5, "once", True, "v", "Annie")
    assert r.json()["name"] == "Annie"


def test_patch_rejects_unknown_engine(studio, owner):
    pid, _ = invite(studio, owner)
    before = studio.state.ui.people.get(pid).engines
    assert owner.patch(f"/api/v2/people/{pid}", json={"engines": ["cosyvoice3", "nope"]}).status_code == 400
    assert owner.patch(f"/api/v2/people/{pid}", json={"engines": "gemini"}).status_code == 400
    assert studio.state.ui.people.get(pid).engines == before


def test_the_start_reader_is_the_first_of_theirs_in_the_reader_order(studio, owner):
    """Review I3: the owner set Gwen to start on Fish S2, and the studio's pick gave her VoxCPM2 on her first book. The
    start reader now follows the owner's reader order, and a start reader sent by an older page is ignored."""
    pid, guest = invite(studio, owner, "Gwen", engines=["cosyvoice3", "fish-s2"])
    assert guest.get("/api/v2/me").json()["default_engine"] == "cosyvoice3"  # before Fish S2 in the default order
    assert owner.put("/api/v2/readers/order", json={"order": ["fish-s2", "cosyvoice3"]}).status_code == 200
    assert guest.get("/api/v2/me").json()["default_engine"] == "fish-s2"
    r = owner.patch(f"/api/v2/people/{pid}", json={"default_engine": "cosyvoice3"})
    assert r.status_code == 200 and r.json()["default_engine"] == "fish-s2"
    assert owner.patch(f"/api/v2/people/{pid}", json={"engines": ["gemini"]}).json()["default_engine"] == "gemini"
    template = owner.put("/api/v2/people/template", json={"engines": ["cosyvoice3", "fish-s2"],
                                                          "default_engine": "cosyvoice3"})
    assert template.status_code == 200 and template.json()["default_engine"] == "fish-s2"
    made = owner.post("/api/v2/people", json={"name": "Hal"}).json()["person"]
    assert made["default_engine"] == "fish-s2"


def test_a_start_reader_that_moves_keeps_only_a_voice_it_can_read(studio, owner):
    """Batch 1 re-check: the order moved Gwen's start reader to Fish S2 and her start voice, a bundled one Fish S2
    can't read, stayed. A moved start reader keeps the voice only when it can read it."""
    pid, guest = invite(studio, owner, "Gwen", engines=["cosyvoice3", "fish-s2"], default_voice="russlib")
    me = guest.get("/api/v2/me").json()
    assert (me["default_engine"], me["default_voice"]) == ("cosyvoice3", "russlib")
    assert owner.put("/api/v2/readers/order", json={"order": ["cosyvoice3", "fish-s2"]}).status_code == 200
    assert guest.get("/api/v2/me").json()["default_voice"] == "russlib"  # the same start reader: nothing to re-check
    assert owner.put("/api/v2/readers/order", json={"order": ["fish-s2", "cosyvoice3"]}).status_code == 200
    me = guest.get("/api/v2/me").json()
    assert (me["default_engine"], me["default_voice"]) == ("fish-s2", "")
    # new readers move it too; a voice the owner sends with them is the one they chose
    owner.patch(f"/api/v2/people/{pid}", json={"engines": ["cosyvoice3"], "default_voice": "russlib"})
    r = owner.patch(f"/api/v2/people/{pid}", json={"engines": ["fish-s2"]})
    assert r.status_code == 200 and (r.json()["default_engine"], r.json()["default_voice"]) == ("fish-s2", "")
    t = owner.put("/api/v2/people/template", json={"engines": ["cosyvoice3"], "default_voice": "russlib"}).json()
    assert t["default_voice"] == "russlib"
    t = owner.put("/api/v2/people/template", json={"engines": ["fish-s2"]}).json()
    assert (t["default_engine"], t["default_voice"]) == ("fish-s2", "")


@pytest.mark.parametrize("body", [{"role": "owner"}, {"id": "x"}, {"revoked": True}, {"created": 1}, {"bogus": 1},
                                  {"allowance_usd": -1}, {"allowance_usd": True}, {"allowance_usd": "5"},
                                  {"allowance_period": "week"}, {"may_design": "yes"}, {"name": ""},
                                  {"deliver_abs": 1}, {"default_voice": 3}])
def test_patch_rejects_bad_fields(studio, owner, body):
    pid, _ = invite(studio, owner)
    before = json.dumps(owner.get("/api/v2/people").json())
    assert owner.patch(f"/api/v2/people/{pid}", json=body).status_code == 400
    assert json.dumps(owner.get("/api/v2/people").json()) == before


def test_patch_and_delete_refuse_the_owner_and_strangers(owner):
    assert owner.patch("/api/v2/people/owner", json={"name": "X"}).status_code == 400
    assert owner.delete("/api/v2/people/owner").status_code == 400
    assert owner.patch("/api/v2/people/g-nobody", json={"name": "X"}).status_code == 404
    assert owner.delete("/api/v2/people/g-nobody").status_code == 404


PEOPLE_ROUTES = [("POST", "/link", None), ("PATCH", "", {"name": "X"}), ("DELETE", "", None)]


@pytest.mark.parametrize("method,suffix,body", PEOPLE_ROUTES)
def test_route_matrix_unknown_people(studio, owner, method, suffix, body):
    for pid in ("g-nobody", "nope"):
        r = owner.request(method, f"/api/v2/people/{pid}{suffix}", json=body)
        assert r.status_code == 404 and r.json() == {"error": "Not found"}, (pid, r.text)
    pid, _ = invite(studio, owner)
    assert owner.request(method, f"/api/v2/people/{pid}{suffix}", json=body).status_code == 200


def test_template_applies_to_new_guests(studio, owner):
    assert owner.get("/api/v2/people/template").json()["engines"] == ["cosyvoice3"]
    r = owner.put("/api/v2/people/template", json={"engines": ["cosyvoice3", "openai"], "allowance_usd": 2.0})
    assert r.status_code == 200 and r.json()["allowance_usd"] == 2.0
    assert owner.get("/api/v2/people/template").json()["engines"] == ["cosyvoice3", "openai"]
    made = owner.post("/api/v2/people", json={"name": "Bob"}).json()["person"]
    assert made["engines"] == ["cosyvoice3", "openai"] and made["allowance_usd"] == 2.0
    for bad in ({"engines": ["nope"]}, {"bogus": 1}, {"name": "x"}, {"allowance_usd": -2}):
        assert owner.put("/api/v2/people/template", json=bad).status_code == 400, bad
    assert owner.get("/api/v2/people/template").json()["allowance_usd"] == 2.0


def test_revoke_ends_sessions_and_drops_jobs(studio, owner):
    pid, guest = invite(studio, owner)
    ui = studio.state.ui
    waiting = ui.queue.submit(pid, "render", "Book", "b1", {})
    other_pid, other = invite(studio, owner, "Bob")
    kept = ui.queue.submit(other_pid, "render", "Book", "b2", {})
    assert guest.get("/api/v2/me").status_code == 200
    r = owner.delete(f"/api/v2/people/{pid}")
    assert r.status_code == 200
    assert guest.get("/api/v2/me").status_code == 401  # the session is gone, not just refused
    assert ui.sessions.end_all(pid) == 0
    assert ui.queue.get(waiting.id) is None  # cancelled, then forgotten as a revoked guest's ended entry
    assert ui.queue.get(kept.id).state == "waiting" and other.get("/api/v2/me").status_code == 200
    rows = {p["id"]: p for p in owner.get("/api/v2/people").json()}
    assert rows[pid]["revoked"] is True


def test_queue_lists_everyones_entries(studio, owner):
    pid, guest = invite(studio, owner, "Ann")
    studio.state.ui.queue.submit(pid, "render", "Her book", "b1", {"rid": "secret-rid"})
    studio.state.ui.queue.submit("owner", "render", "My book", "b2", {})
    rows = owner.get("/api/v2/queue").json()["jobs"]
    assert {r["label"] for r in rows} == {"Her book", "My book"}
    assert {r["person"]["name"] for r in rows} == {"Ann", "Owner"}
    assert "payload" not in rows[0] and "secret-rid" not in json.dumps(rows)
    assert len(guest.get("/api/v2/jobs").json()["jobs"]) == 1  # a guest's own list stays theirs


def test_me_for_the_owner(owner):
    me = owner.get("/api/v2/me").json()
    assert (me["id"], me["role"], me["may_design"], me["deliver_abs"]) == ("owner", "owner", True, True)
    assert [e["name"] for e in me["engines"]] == ENGINES.names()  # one engine list: the live registry
    assert me["default_engine"] == "cosyvoice3" and me["allowance"]["left"] is None
    cosy = next(e for e in me["engines"] if e["name"] == "cosyvoice3")
    assert cosy["local"] is True and cosy["paid"] is False and "bundled" in cosy["voice_kinds"] and cosy["label"]
    assert next(e for e in me["engines"] if e["name"] == "gemini")["paid"] is True


@pytest.mark.parametrize("configured,recommended,want", [(None, "fish-s2", "fish-s2"), ("gemini", "fish-s2", "gemini")])
def test_owners_default_engine_is_the_studios(tmp_path, monkeypatch, configured, recommended, want):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    if configured:
        monkeypatch.setenv("FOLIVOX_TTS", configured)
    else:
        monkeypatch.delenv("FOLIVOX_TTS", raising=False)
    monkeypatch.setattr(builds, "default_engine", lambda hw=None: recommended)  # the best installed build here
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True)
    owner = TestClient(app, base_url=BASE, follow_redirects=False, headers=OWNER)
    assert owner.get("/api/v2/me").json()["default_engine"] == want  # what the classic page reads with


def test_me_filters_engines(studio, owner):
    _, guest = invite(studio, owner, "Ann", engines=["cosyvoice3", "gemini"], default_engine="gemini",
                      default_voice="warm", allowance_usd=5.0, allowance_period="once", may_design=True)
    me = guest.get("/api/v2/me").json()
    assert [e["name"] for e in me["engines"]] == ["cosyvoice3", "gemini"]
    # the short name alone: where it runs and what it costs are fields of their own (review M2)
    assert [e["label"] for e in me["engines"]] == ["CosyVoice 3", "Gemini online"]
    assert [(e["local"], e["paid"]) for e in me["engines"]] == [(True, False), (False, True)]
    assert (me["role"], me["default_engine"], me["default_voice"], me["may_design"], me["deliver_abs"]) == (
        "guest", "cosyvoice3", "warm", True, False)
    assert me["allowance"] == {"usd": 5.0, "period": "once", "left": 5.0}


def test_me_says_which_readers_can_run_and_why_not(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_RUNTIME", raising=False)
    monkeypatch.setattr("folivox.config.keychain_get", lambda n: None)
    monkeypatch.setattr(builds, "engines_root", lambda: tmp_path / "engines")  # no Fish build installed here
    monkeypatch.setattr(builds, "detect_hardware", lambda: builds.Hardware("darwin", "arm64", 64.0, 50.0))
    monkeypatch.setattr(weights, "needs_download", lambda *a, **k: False)
    for cls in cloud_providers().values():
        monkeypatch.delenv(cls.key_env, raising=False)
    for name in ("openai", "gemini"):
        monkeypatch.setenv(generator_class(name).key_env, "k")
    real = cost.estimate_with

    def unpriced_gemini(provider, *a, **k):
        out = real(provider, *a, **k)
        return {**out, "usd": None} if provider == "gemini" else out

    monkeypatch.setattr(cost, "estimate_with", unpriced_gemini)
    config.load.cache_clear()
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True)
    owner = TestClient(app, base_url=BASE, follow_redirects=False, headers=OWNER)
    readers = ["cosyvoice3", "fish-s2", "openai", "gemini", "elevenlabs"]
    _, guest = invite(app, owner, "Ann", engines=readers, allowance_usd=5.0)

    def ready(c):
        return {e["name"]: (e["ready"], e["why"])
                for e in c.get("/api/v2/me").json()["engines"] if e["name"] in readers}

    assert ready(owner) == {"cosyvoice3": (True, None), "fish-s2": (False, preflight.ENGINE_NOT_INSTALLED_OWNER),
                            "openai": (True, None), "gemini": (True, None),  # the owner pays whatever it costs
                            "elevenlabs": (False, preflight.NO_KEY_OWNER_ELSEWHERE)}
    assert ready(guest) == {"cosyvoice3": (True, None), "fish-s2": (False, preflight.ENGINE_NOT_INSTALLED),
                            "openai": (True, None), "gemini": (False, preflight.PRICE_UNKNOWN),
                            "elevenlabs": (False, preflight.NO_KEY)}
    app.state.ui.queue.stop()
    config.load.cache_clear()


def test_a_reader_that_cannot_be_checked_is_not_ready_and_me_still_answers(studio, owner, monkeypatch):
    real = preflight.studio_env

    def installed(engine):
        if engine == "fish-s2":
            raise OSError("the build catalogue can't be read")
        return True

    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(real(state), installed=installed))
    logged = []
    monkeypatch.setattr("folivox.diag.event", lambda msg, **kw: logged.append((msg, kw)))
    r = owner.get("/api/v2/me")
    assert r.status_code == 200, r.text
    readers = {e["name"]: (e["ready"], e["why"]) for e in r.json()["engines"]}
    assert readers["fish-s2"] == (False, "This reader can't be checked right now.")
    assert readers["cosyvoice3"][1] != "This reader can't be checked right now."  # the others are checked as ever
    assert [(m, kw.get("engine"), kw.get("exc_info")) for m, kw in logged] == [("reader check failed", "fish-s2", True)]


def test_me_has_no_secrets(studio, owner):
    made = owner.post("/api/v2/people", json={"name": "Ann"}).json()
    code = made["link"].rsplit("/", 1)[1]
    guest = join(studio, made["link"])
    sid = guest.cookies.get("folivox_session_8765")
    seen = [owner.get("/api/v2/me").text, guest.get("/api/v2/me").text, owner.get("/api/v2/people").text,
            owner.get("/api/v2/people/template").text, owner.get("/api/v2/queue").text]
    for text in seen:
        for secret in (TOKEN, code, sid):
            assert secret and secret not in text


# ---- the order the studio picks readers in (reader choice, 2026-12-03)
def test_the_reader_order_starts_as_the_default_and_is_kept(studio, owner, tmp_path):
    from folivox.ui.people import People
    from folivox.ui.reader_pick import DEFAULT_ORDER

    assert owner.get("/api/v2/readers/order").json() == {"order": list(DEFAULT_ORDER)}
    r = owner.put("/api/v2/readers/order", json={"order": ["cosyvoice3", "voxcpm2"]})
    assert r.status_code == 200 and r.json() == {"order": ["cosyvoice3", "voxcpm2"]}
    assert owner.get("/api/v2/readers/order").json()["order"] == ["cosyvoice3", "voxcpm2"]
    assert People(tmp_path / "ui" / "people.json").reader_order() == ["cosyvoice3", "voxcpm2"]


def test_the_reader_order_takes_known_local_readers_once(studio, owner):
    for bad in ({"order": ["nope"]}, {"order": ["voxcpm2", "voxcpm2"]}, {"order": ["openai"]}, {"order": "voxcpm2"},
                {"order": [3]}, {}):
        r = owner.put("/api/v2/readers/order", json=bad)
        assert r.status_code == 400, bad
        assert r.json()["error"] == "order must list this studio's local readers, each once", bad
    assert owner.get("/api/v2/readers/order").json()["order"][0] == "voxcpm2"


def test_a_guest_cannot_see_or_set_the_reader_order(studio, owner):
    _, guest = invite(studio, owner)
    assert guest.get("/api/v2/readers/order").status_code == 403
    assert guest.put("/api/v2/readers/order", json={"order": ["cosyvoice3"]}).status_code == 403


# ---- owner render controls: the owner's readers carry their fragment lengths and models --------------------------
def test_owner_readers_carry_models_and_lengths(owner):
    engines = {e["name"]: e for e in owner.get("/api/v2/me").json()["engines"]}
    fish = engines["fish"]
    assert fish["models"][0]["id"] == "drama-3" and fish["models"][0]["label"] == "Drama 3"
    assert all(set(m) == {"id", "label", "note", "per_hour"} for m in fish["models"])
    free = next(m for m in fish["models"] if m["id"] == "s2.1-pro-free")
    assert free["per_hour"] == 0
    assert all(m["per_hour"] is None or m["per_hour"] > 0 for m in fish["models"] if m["id"] != "s2.1-pro-free")
    assert fish["fragment_chars"] <= fish["max_chars"] == 3000
    assert engines["elevenlabs"]["model_max_chars"]["eleven_v3"] == 5000
    cosy = engines["cosyvoice3"]
    assert (cosy["fragment_chars"], cosy["max_chars"], cosy["model_max_chars"], cosy["models"]) == (300, 600, {}, [])


def test_guest_readers_carry_no_models(studio, owner):
    _, guest = invite(studio, owner, "Ann", engines=["cosyvoice3", "gemini"])
    for e in guest.get("/api/v2/me").json()["engines"]:
        assert not {"fragment_chars", "max_chars", "model_max_chars", "models"} & set(e), e["name"]


def test_the_owners_prices_an_hour_are_the_classic_pages(owner):
    """/me and the classic page price an online model an hour by one helper (review L3)."""
    classic = {e["name"]: e for e in owner.get("/api/tts/engines").json()["engines"] if e.get("cloud")}
    mine = {e["name"]: e for e in owner.get("/api/v2/me").json()["engines"]}
    for name in ("openai", "fish", "elevenlabs"):
        assert {m["id"]: m["per_hour"] for m in mine[name]["models"]} == classic[name]["prices"], name
