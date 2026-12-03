import json
import re

import pytest

from folivox.ui.people import INVITE_TTL, People


@pytest.fixture
def clock():
    t = [1000.0]

    def now():
        return t[0]

    now.t = t
    return now


@pytest.fixture
def people(tmp_path, clock):
    return People(tmp_path / "people.json", clock)


def test_owner_always_exists(people):
    o = people.owner()
    assert o.role == "owner" and o.deliver_abs is True
    assert {"cosyvoice3", "fish-s2", "gemini", "elevenlabs"} <= set(o.engines)
    assert people.list() == [o] and people.get(o.id) == o


def test_invite_uses_template_and_gives_g_id(people):
    people.set_template(allowance_usd=2.5, may_design=True)
    p, code = people.invite("Ann")
    assert re.fullmatch(r"g-[0-9a-f]{8}", p.id)
    assert (p.name, p.role, p.allowance_usd, p.may_design) == ("Ann", "guest", 2.5, True)
    assert p.engines == ["cosyvoice3"] and p.created == 1000.0 and not p.revoked
    assert code and people.get(p.id) == p


def test_an_older_people_file_loads_as_it_is(tmp_path, clock):
    """A file from before licence terms: its guests keep their readers (an owner-only one too), nothing is rewritten.
    The start reader the owner once picked gives way to the reader order (review I3)."""
    path = tmp_path / "people.json"
    path.write_text(json.dumps({"template": {}, "codes": {}, "guests": [{
        "id": "g-00000001", "name": "Ann", "role": "guest", "engines": ["cosyvoice3", "fish-drama3"],
        "default_engine": "fish-drama3", "default_voice": "", "may_design": False, "allowance_usd": 0.0,
        "allowance_period": "month", "deliver_abs": False, "created": 1.0}]}), encoding="utf-8")
    before = path.read_bytes()
    ann = People(path, clock).get("g-00000001")
    assert ann.engines == ["cosyvoice3", "fish-drama3"] and ann.default_engine == "cosyvoice3" and ann.terms == {}
    assert path.read_bytes() == before


def test_accepted_terms_are_kept_with_the_date_and_hash(people, tmp_path, clock):
    from folivox.tts import builds

    lic = builds.load().licences["fish-research"]
    p, _ = people.invite("Ann")
    record = people.accept_terms(p.id, lic)
    assert record == {"version": "2026-03-07", "sha256": lic.text_sha256, "accepted_at": "1970-01-01T00:16:40Z"}
    assert People(tmp_path / "people.json", clock).get(p.id).terms == {"fish-research": record}
    with pytest.raises(ValueError):
        people.accept_terms("owner", lic)
    with pytest.raises(ValueError):
        people.accept_terms("g-nobody", lic)


def test_code_is_stored_hashed(people, tmp_path):
    _, code = people.invite("Ann")
    assert code not in (tmp_path / "people.json").read_text(encoding="utf-8")


def test_redeem_once(people):
    p, code = people.invite("Ann")
    assert people.redeem(code) == p
    assert people.redeem(code) is None
    assert people.redeem("nonsense") is None


def test_redeem_expired(people, clock):
    _, code = people.invite("Ann")
    clock.t[0] += INVITE_TTL + 1
    assert people.redeem(code) is None


def test_reissue_invalidates_old_code(people):
    p, old = people.invite("Ann")
    new = people.reissue(p.id)
    assert people.redeem(old) is None
    assert people.redeem(new) == p


def test_revoked_cannot_redeem(people):
    p, code = people.invite("Ann")
    assert people.revoke(p.id).revoked is True
    assert people.redeem(code) is None


def test_update_rejects_unknown_and_role(people):
    p, _ = people.invite("Ann")
    with pytest.raises(ValueError):
        people.update(p.id, bogus=1)
    with pytest.raises(ValueError):
        people.update(p.id, role="owner")
    with pytest.raises(ValueError):
        people.update(p.id, id="g-00000000")
    assert people.update(p.id, name="Anna", allowance_usd=1.0).name == "Anna"
    assert people.get(p.id).allowance_usd == 1.0


def test_owner_cannot_be_revoked(people):
    with pytest.raises(ValueError):
        people.revoke(people.owner().id)


def test_template_round_trip(people):
    assert people.template()["engines"] == ["cosyvoice3"]
    out = people.set_template(engines=["gemini"], default_engine="gemini", allowance_period="once")
    assert out == people.template() and out["allowance_period"] == "once"
    with pytest.raises(ValueError):
        people.set_template(role="owner")


def test_atomic_write_survives_reload(people, tmp_path, clock):
    p, code = people.invite("Ann")
    people.set_template(default_voice="v1")
    again = People(tmp_path / "people.json", clock)
    assert again.get(p.id) == p and again.template()["default_voice"] == "v1"
    assert [x.id for x in again.list()] == [again.owner().id, p.id]
    assert again.redeem(code) == p
    assert not (tmp_path / "people.json.part").exists()
    assert json.loads((tmp_path / "people.json").read_text(encoding="utf-8"))


def test_unreadable_file_is_moved_aside(tmp_path, clock):
    f = tmp_path / "people.json"
    f.write_text("{not json", encoding="utf-8")
    assert People(f, clock).list()[0].role == "owner"
    assert (tmp_path / "people.json.bad").read_text(encoding="utf-8") == "{not json"
    assert not f.exists()
    f.write_text("{again", encoding="utf-8")
    People(f, clock)
    assert (tmp_path / "people.json.bad").read_text(encoding="utf-8") == "{not json"
    assert (tmp_path / "people.json.bad.1000").read_text(encoding="utf-8") == "{again"


def test_undecodable_file_is_moved_aside(tmp_path, clock):
    f = tmp_path / "people.json"
    f.write_bytes(b"\xff\xfe")
    assert People(f, clock).owner().role == "owner"
    assert (tmp_path / "people.json.bad").read_bytes() == b"\xff\xfe"


def test_one_bad_guest_record_keeps_the_rest(people, tmp_path, clock):
    p, code = people.invite("Ann")
    f = tmp_path / "people.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    good = {**d["guests"][0], "extra": 1}  # unknown keys are ignored
    d["guests"] = [{"id": "g-bad00000"}, good]
    f.write_text(json.dumps(d), encoding="utf-8")
    again = People(f, clock)
    assert [g.id for g in again.list()] == ["owner", p.id]
    assert again.redeem(code) == again.get(p.id)


def test_valid_reads_a_code_without_spending_it(people, clock):
    p, code = people.invite("Ann")
    assert people.valid(code) and people.valid(code)
    assert people.redeem(code) == p and not people.valid(code)
    _, late = people.invite("Bob")
    clock.t[0] += INVITE_TTL + 1
    assert not people.valid(late) and not people.valid("nonsense")
    c, gone = people.invite("Cy")
    people.revoke(c.id)
    assert not people.valid(gone)


def test_owner_cannot_be_updated(people):
    with pytest.raises(ValueError):
        people.update("owner", revoked=True)
    assert people.owner().revoked is False
