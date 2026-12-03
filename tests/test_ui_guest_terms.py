"""Fish S2 Pro for guests (owner decision 2026-12-02): who may use each reader, the licence a guest accepts once before
their first S2 book, and the attribution the studio shows."""
from __future__ import annotations

import re
from dataclasses import replace

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from test_ui_v2_jobs import EN_VOICE, OWNER, studio  # noqa: E402, F401 — the jobs studio

from folivox.tts import builds, licences  # noqa: E402
from folivox.ui import preflight  # noqa: E402

TEXT = ("# FISH AUDIO RESEARCH LICENSE AGREEMENT\n\n"
        "This Agreement is intended to allow research and non-commercial uses.\n")
SHA = builds.load().licences["fish-research"].text_sha256
NOTICE = "This model is licensed under the Fish Audio Research License, Copyright © 39 AI, INC. All Rights Reserved."


@pytest.fixture
def text(monkeypatch):
    """The licence text as the studio serves it (the real one is fetched from the pinned file and checked)."""
    monkeypatch.setattr(licences, "fetch_text", lambda lic, opener=None: TEXT)


# (method, suffix) of every route under /api/v2/terms/{licence_id}: a licence nobody has is 404 (test_ui_v2_routes)
TERMS_ROUTES = [("GET", ""), ("POST", "")]


def test_unknown_terms_are_404(studio):  # noqa: F811
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    for method, suffix in TERMS_ROUTES:
        r = ann.request(method, "/api/v2/terms/x" + suffix, json={"sha256": SHA})
        assert r.status_code == 404, (method, r.text)


def reader(c, engine, headers=None):
    return next(e for e in c.get("/api/v2/me", headers=headers or {}).json()["engines"] if e["name"] == engine)


def codes(r):
    return [(p["code"], p["fix"]) for p in r.json()["problems"]]


@pytest.fixture
def owner_only(monkeypatch):
    """A future owner-only model, played by Drama 3: no engine the studio ships is owner-only today."""
    cat = builds.load()
    monkeypatch.setattr(builds, "load", lambda: replace(cat, guests={**cat.guests, "fish-drama3": builds.OWNER_ONLY}))


# -- the guard: an owner-only reader is never given to a guest -------------------------------------------------------

def test_the_owner_cannot_give_an_owner_only_reader_to_a_guest(studio, owner_only):  # noqa: F811
    _, ann = studio.guest()
    r = studio.owner.patch(f"/api/v2/people/{ann.id}", json={"engines": ["cosyvoice3", "fish-drama3"]}, headers=OWNER)
    assert r.status_code == 400
    assert r.json()["error"] == "Fish Drama 3 can't be given to guests: its licence keeps it for the studio's owner."
    assert studio.ui.people.get(ann.id).engines == ["cosyvoice3"]
    r = studio.owner.put("/api/v2/people/template", json={"engines": ["fish-drama3"], "default_engine": "fish-drama3"},
                         headers=OWNER)
    assert r.status_code == 400 and "Fish Drama 3" in r.json()["error"]
    assert studio.ui.people.template()["engines"] == ["cosyvoice3"]


def test_an_owner_only_reader_in_the_template_is_refused_and_never_copied(studio, owner_only):  # noqa: F811
    """Review finding 3: the template is no route to a grant. One saved before the guard is refused when saved again,
    and an invite leaves it out (the start reader moves to the first left)."""
    studio.ui.people.set_template(engines=["cosyvoice3", "fish-drama3"], default_engine="fish-drama3")
    r = studio.owner.put("/api/v2/people/template", json={"engines": ["cosyvoice3", "fish-drama3"]}, headers=OWNER)
    assert r.status_code == 400 and "Fish Drama 3" in r.json()["error"]
    made = studio.owner.post("/api/v2/people", json={"name": "Cal"}, headers=OWNER).json()["person"]
    assert (made["engines"], made["default_engine"]) == (["cosyvoice3"], "cosyvoice3")
    assert studio.ui.people.get(made["id"]).engines == ["cosyvoice3"]


def test_s2_drama3_and_cosyvoice_can_be_given(studio):  # noqa: F811
    _, ann = studio.guest()
    r = studio.owner.patch(f"/api/v2/people/{ann.id}",
                           json={"engines": ["cosyvoice3", "fish-s2", "fish-drama3", "openai"]}, headers=OWNER)
    assert r.status_code == 200, r.text
    assert studio.ui.people.get(ann.id).engines == ["cosyvoice3", "fish-s2", "fish-drama3", "openai"]
    r = studio.owner.put("/api/v2/people/template", json={"engines": ["cosyvoice3", "fish-drama3"]}, headers=OWNER)
    assert r.status_code == 200, r.text


def test_an_existing_grant_of_an_owner_only_reader_stays_but_its_render_is_refused(studio, owner_only):  # noqa: F811
    ann, p = studio.guest(engines=["cosyvoice3", "fish-drama3"])  # given before the guard: the studio's data stays
    r = studio.owner.patch(f"/api/v2/people/{p.id}", json={"name": "Annie", "engines": ["cosyvoice3", "fish-drama3"]},
                           headers=OWNER)
    assert r.status_code == 200, r.text  # saving the editor as it was keeps the grant
    assert studio.ui.people.get(p.id).engines == ["cosyvoice3", "fish-drama3"]
    row = reader(ann, "fish-drama3")
    assert (row["ready"], row["why"]) == (False, preflight.OWNER_ONLY_READER)
    r = studio.submit(ann, engine="fish-drama3")
    assert r.status_code == 422
    owner_only = next(x for x in r.json()["problems"] if x["code"] == "owner_only")
    assert owner_only == {"code": "owner_only", "message": "This reader is kept for the studio's owner. Pick another "
                          "reader.", "blocking": True, "fix": "pick_engine", "lang": None,
                          "speaker": None}
    # once taken away, it can't be given back
    taken = studio.owner.patch(f"/api/v2/people/{p.id}", json={"engines": ["cosyvoice3"]}, headers=OWNER)
    assert taken.status_code == 200
    assert studio.owner.patch(f"/api/v2/people/{p.id}", json={"engines": ["cosyvoice3", "fish-drama3"]},
                              headers=OWNER).status_code == 400


def test_the_owner_still_renders_an_owner_only_reader(studio, owner_only):  # noqa: F811
    owner = studio.owner
    r = owner.post("/api/v2/preflight", headers=OWNER, json={
        "book_id": studio.book(owner, OWNER), "chapters": [1], "engine": "fish-drama3", "voice": EN_VOICE})
    assert "owner_only" not in [c for c, _ in codes(r)]


# -- what /me says about each reader ---------------------------------------------------------------------------------

def test_me_says_who_may_use_each_reader_and_shows_the_attribution(studio):  # noqa: F811
    owner = studio.owner
    rows = {e["name"]: e for e in owner.get("/api/v2/me", headers=OWNER).json()["engines"]}
    assert (rows["cosyvoice3"]["guests"], rows["cosyvoice3"]["attribution"]) == ("guest-usable", None)
    assert (rows["fish-s2"]["guests"], rows["fish-s2"]["attribution"]) == ("guest-with-terms", "Built with Fish Audio")
    assert (rows["fish-drama3"]["guests"], rows["fish-drama3"]["attribution"]) == ("guest-with-terms",
                                                                                  "Built with Fish Audio")
    assert rows["fish"]["attribution"] is None  # Fish Audio's online service: its own terms, not these licences
    assert rows["fish-s2"]["terms"] is None  # the owner accepts in the classic studio
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2", "fish-drama3"])
    assert reader(ann, "fish-s2")["terms"] == {"id": "fish-research", "accepted": False}
    assert reader(ann, "fish-drama3")["terms"] == {"id": "fish-community", "accepted": False}  # its own licence
    assert reader(ann, "cosyvoice3")["terms"] is None


# -- the licence copy: shown by the studio, accepted once ------------------------------------------------------------

def test_a_guest_with_s2_reads_the_terms_the_studio_serves(studio, text):  # noqa: F811
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    r = ann.get("/api/v2/terms/fish-research")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["text"] == TEXT and got["sha256"] == SHA and got["notice"] == NOTICE
    assert got["name"] == "Fish Audio Research License" and got["version"] == "2026-03-07"
    assert got["attribution"] == "Built with Fish Audio"
    assert "readers" not in got and "S2" not in r.text  # a guest reads a model's name only under Details (review M6)
    assert got["accepted"] is False and got["accepted_at"] is None
    bob, _ = studio.guest("Bob")  # no S2: nothing to accept
    assert bob.get("/api/v2/terms/fish-research").status_code == 403
    assert ann.get("/api/v2/terms/fish-community").status_code == 403  # Drama 3's: not hers to accept
    assert ann.get("/api/v2/terms/nope").status_code == 404
    assert studio.owner.get("/api/v2/terms/fish-research", headers=OWNER).status_code == 200  # what guests see


def test_terms_that_cannot_be_fetched_say_so_plainly(studio, monkeypatch):  # noqa: F811
    def offline(lic, opener=None):
        raise licences.LicenceError("Could not download the licence text (timed out)")

    monkeypatch.setattr(licences, "fetch_text", offline)
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    r = ann.get("/api/v2/terms/fish-research")
    assert r.status_code == 503 and r.json()["error"] == "The terms can't be shown right now. Try again in a while."


def test_a_licence_text_that_no_longer_matches_warns_the_owner(studio, monkeypatch):  # noqa: F811
    """Review finding 4: not a network blip. The guest is told to ask the owner, and the owner's log has a warning."""
    from folivox import diag

    events = []
    monkeypatch.setattr(diag, "event", lambda msg, level=20, **fields: events.append((msg, level, fields)))

    def changed(lic, opener=None):
        raise licences.LicenceMismatch("The licence text does not match the version Folivox knows")

    monkeypatch.setattr(licences, "fetch_text", changed)
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    r = ann.get("/api/v2/terms/fish-research")
    assert r.status_code == 503 and r.json()["error"] == "The terms can't be shown right now. Ask the studio's owner."
    warned = [(m, f) for m, level, f in events if level == 30]
    assert len(warned) == 1 and "does not match" in warned[0][0] and warned[0][1]["licence"] == "fish-research"


def test_the_clip_lane_refuses_a_reader_the_guest_may_not_use(studio):  # noqa: F811
    """The lane's own gate, under every clip (a word, a voice check's test line): the same check as the preflight."""
    _, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    with pytest.raises(preflight.LicenceRefused) as refused:
        studio.ui.lane.gate(p.id, "fish-s2")
    assert refused.value.problem.code == "terms_needed"
    with pytest.raises(preflight.LicenceRefused):  # the voice check's own line of the lane: still this person's
        studio.ui.lane.gate(f"check:{p.id}", "fish-s2")
    studio.ui.lane.gate(p.id, "cosyvoice3")
    studio.ui.lane.gate("owner", "fish-s2")
    studio.ui.lane.gate("check:owner", "fish-s2")
    studio.ui.people.accept_terms(p.id, builds.load().licences["fish-research"])
    studio.ui.lane.gate(p.id, "fish-s2")


def test_accepting_records_the_date_and_hash_on_the_person(studio, text):  # noqa: F811
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    assert ann.post("/api/v2/terms/fish-research", json={"sha256": "0" * 64}).status_code == 409  # not what was shown
    assert studio.ui.people.get(p.id).terms == {}
    r = ann.post("/api/v2/terms/fish-research", json={"sha256": SHA})
    assert r.status_code == 200, r.text
    record = studio.ui.people.get(p.id).terms["fish-research"]
    assert record["sha256"] == SHA and record["version"] == "2026-03-07"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", record["accepted_at"])
    assert r.json() == {"id": "fish-research", "accepted": True, "accepted_at": record["accepted_at"]}
    assert reader(ann, "fish-s2")["terms"] == {"id": "fish-research", "accepted": True}
    assert ann.get("/api/v2/terms/fish-research").json()["accepted_at"] == record["accepted_at"]
    # the owner can see it on the person, and cannot change it
    rows = {x["id"]: x for x in studio.owner.get("/api/v2/people", headers=OWNER).json()}
    assert rows[p.id]["terms"]["fish-research"]["accepted_at"] == record["accepted_at"]
    assert studio.owner.patch(f"/api/v2/people/{p.id}", json={"terms": {}}, headers=OWNER).status_code == 400
    assert studio.owner.post("/api/v2/terms/fish-research", json={"sha256": SHA}, headers=OWNER).status_code == 400


def test_a_guest_must_accept_before_the_first_s2_book(studio, text):  # noqa: F811
    ann, _ = studio.guest(engines=["cosyvoice3", "fish-s2"])
    body = {"book_id": studio.book(ann), "chapters": [1], "engine": "fish-s2", "voice": EN_VOICE, "kind": "render"}
    for kind in ("render", "preview"):
        r = ann.post("/api/v2/preflight", json={**body, "kind": kind})
        assert ("terms_needed", "read_terms") in codes(r), kind
    terms = next(x for x in ann.post("/api/v2/preflight", json=body).json()["problems"] if x["code"] == "terms_needed")
    assert terms["message"] == "Before your first book with this reader, read its terms and accept them."
    assert terms["blocking"] is True
    ann.post("/api/v2/terms/fish-research", json={"sha256": SHA})
    assert "terms_needed" not in [c for c, _ in codes(ann.post("/api/v2/preflight", json=body))]


def test_a_new_licence_text_asks_again(studio, text, monkeypatch):  # noqa: F811
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    assert ann.post("/api/v2/terms/fish-research", json={"sha256": SHA}).status_code == 200
    cat = builds.load()
    newer = replace(cat.licences["fish-research"], text_sha256="1" * 64, version="2027-01-01")
    monkeypatch.setattr(builds, "load", lambda: replace(cat, licences={**cat.licences, "fish-research": newer}))
    assert reader(ann, "fish-s2")["terms"] == {"id": "fish-research", "accepted": False}
    body = {"book_id": studio.book(ann), "chapters": [1], "engine": "fish-s2", "voice": EN_VOICE, "kind": "render"}
    assert ("terms_needed", "read_terms") in codes(ann.post("/api/v2/preflight", json=body))
    assert studio.ui.people.get(p.id).terms["fish-research"]["sha256"] == SHA  # the old acceptance is kept as it was


def test_drama3_asks_for_its_own_licence(studio, monkeypatch):  # noqa: F811
    texts = {"fish-research": TEXT, "fish-community": "# FISH AUDIO COMMUNITY LICENSE AGREEMENT\n"}
    monkeypatch.setattr(licences, "fetch_text", lambda lic, opener=None: texts[lic.id])
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2", "fish-drama3"])
    got = ann.get("/api/v2/terms/fish-community").json()
    assert got["text"] == texts["fish-community"] and "readers" not in got
    assert got["notice"] == ("These Fish Audio Materials are licensed under the Fish Audio Community License, Version "
                             "1.0. Copyright © 39 AI, INC. All Rights Reserved.")
    body = {"book_id": studio.book(ann), "chapters": [1], "engine": "fish-drama3", "voice": EN_VOICE, "kind": "render"}
    assert ("terms_needed", "read_terms") in codes(ann.post("/api/v2/preflight", json=body))
    assert ann.post("/api/v2/terms/fish-research", json={"sha256": SHA}).status_code == 200  # S2's: not Drama 3's
    assert ("terms_needed", "read_terms") in codes(ann.post("/api/v2/preflight", json=body))
    community = builds.load().licences["fish-community"].text_sha256
    assert ann.post("/api/v2/terms/fish-community", json={"sha256": community}).status_code == 200
    assert "terms_needed" not in [c for c, _ in codes(ann.post("/api/v2/preflight", json=body))]
    assert set(studio.ui.people.get(p.id).terms) == {"fish-research", "fish-community"}
