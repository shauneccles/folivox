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


def test_unreadable_file_starts_fresh(tmp_path):
    f = tmp_path / "people.json"
    f.write_text("{not json", encoding="utf-8")
    assert People(f).list()[0].role == "owner"
