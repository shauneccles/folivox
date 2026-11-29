import threading
import time

import pytest

from folivox.ui.allowance import Ledger, OverAllowance
from folivox.ui.people import People


def _guest(tmp_path, usd=1.0, period="month"):
    people = People(tmp_path / "people.json")
    people.set_template(allowance_usd=usd, allowance_period=period)
    guest, _ = people.invite("Ann")
    return people.owner(), guest


def _at(y, m, d, h=12):
    return time.mktime((y, m, d, h, 0, 0, 0, 0, -1))


def test_owner_unlimited(tmp_path):
    owner, _ = _guest(tmp_path)
    led = Ledger(tmp_path / "spend.json")
    assert led.left(owner) is None
    led.reserve(owner, 1000.0, "big")


def test_reserve_then_settle_lower(tmp_path):
    _, g = _guest(tmp_path)
    led = Ledger(tmp_path / "spend.json")
    rid = led.reserve(g, 0.8, "job")
    assert led.left(g) == pytest.approx(0.2)
    assert led.spent(g) == 0
    led.settle(rid, 0.3)
    assert led.left(g) == pytest.approx(0.7)
    assert led.spent(g) == pytest.approx(0.3)


def test_reserve_over_refused(tmp_path):
    _, g = _guest(tmp_path)
    led = Ledger(tmp_path / "spend.json")
    with pytest.raises(OverAllowance) as e:
        led.reserve(g, 1.5, "job")
    assert e.value.left == pytest.approx(1.0)
    assert led.left(g) == pytest.approx(1.0)


def test_two_reservations_cannot_pass_allowance(tmp_path):
    _, g = _guest(tmp_path)
    led = Ledger(tmp_path / "spend.json")
    barrier = threading.Barrier(2)
    results = []

    def go():
        barrier.wait()
        try:
            led.reserve(g, 0.6, "job")
            results.append("ok")
        except OverAllowance:
            results.append("over")

    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["ok", "over"]


def test_month_resets(tmp_path):
    _, g = _guest(tmp_path)
    now = [_at(2026, 11, 30, 23)]
    led = Ledger(tmp_path / "spend.json", clock=lambda: now[0])
    led.settle(led.reserve(g, 0.9, "job"), 0.9)
    assert led.left(g) == pytest.approx(0.1)
    now[0] = _at(2026, 12, 1, 0)
    assert led.left(g) == pytest.approx(1.0)
    assert led.spent(g) == 0


def test_once_never_resets(tmp_path):
    _, g = _guest(tmp_path, period="once")
    now = [_at(2026, 11, 30)]
    led = Ledger(tmp_path / "spend.json", clock=lambda: now[0])
    led.settle(led.reserve(g, 0.9, "job"), 0.9)
    now[0] = _at(2027, 6, 1)
    assert led.left(g) == pytest.approx(0.1)
    assert led.spent(g) == pytest.approx(0.9)


def test_release_returns_money(tmp_path):
    _, g = _guest(tmp_path)
    led = Ledger(tmp_path / "spend.json")
    rid = led.reserve(g, 0.9, "job")
    led.release(rid)
    assert led.left(g) == pytest.approx(1.0)
    assert led.spent(g) == 0


def test_persists_and_corrupt_file_set_aside(tmp_path):
    _, g = _guest(tmp_path)
    p = tmp_path / "spend.json"
    led = Ledger(p)
    led.settle(led.reserve(g, 0.4, "job"), 0.4)
    assert Ledger(p).spent(g) == pytest.approx(0.4)
    p.write_text("{nope")
    assert Ledger(p).spent(g) == 0
    assert (tmp_path / "spend.json.bad").read_text() == "{nope"
