import threading
import time

import pytest

from folivox.ui.allowance import Ledger, OverAllowance, money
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


def test_failed_save_leaves_no_phantom_reservation(tmp_path, monkeypatch):
    _, g = _guest(tmp_path)
    led = Ledger(tmp_path / "spend.json")
    real = led._save
    boom = [True]

    def flaky(entries):
        if boom[0]:
            boom[0] = False
            raise OSError("disk full")
        real(entries)

    monkeypatch.setattr(led, "_save", flaky)
    with pytest.raises(OSError):
        led.reserve(g, 0.5, "job")
    assert led.left(g) == pytest.approx(1.0)
    assert led.open_reservations() == []
    rid = led.reserve(g, 0.5, "job")
    boom[0] = True
    with pytest.raises(OSError):
        led.settle(rid, 0.1)
    assert led.left(g) == pytest.approx(0.5)
    assert len(led.open_reservations()) == 1
    boom[0] = True
    with pytest.raises(OSError):
        led.release(rid)
    assert led.left(g) == pytest.approx(0.5)


def test_reap_releases_only_unlisted_open(tmp_path):
    _, g = _guest(tmp_path, usd=10.0)
    p = tmp_path / "spend.json"
    led = Ledger(p)
    done = led.reserve(g, 1.0, "done")
    led.settle(done, 1.0)
    kept = led.reserve(g, 2.0, "kept")
    orphan = led.reserve(g, 3.0, "orphan")
    led = Ledger(p)  # restart: both open entries reload
    assert {o["rid"] for o in led.open_reservations()} == {kept, orphan}
    assert led.left(g) == pytest.approx(4.0)
    assert led.reap({kept}) == 1
    assert [o["rid"] for o in led.open_reservations()] == [kept]
    assert led.left(g) == pytest.approx(7.0)
    assert led.spent(g) == pytest.approx(1.0)
    assert Ledger(p).left(g) == pytest.approx(7.0)
    assert led.reap({kept}) == 0


def test_month_spend_counts_this_months_entries_with_the_prefix_and_what_is_held(tmp_path):
    _, g = _guest(tmp_path, usd=5.0, period="once")
    now = [_at(2026, 11, 15)]
    led = Ledger(tmp_path / "spend.json", clock=lambda: now[0])
    led.settle(led.reserve(g, 0.1, "Clip: Zarathustra"), 0.1)
    led.settle(led.reserve(g, 1.0, "A book"), 1.0)  # another prefix
    led.reserve(g, 0.05, "Clip: Lucifer")  # held: counted
    assert led.month_spend(g, "Clip: ") == pytest.approx(0.15)
    now[0] = _at(2026, 12, 2)
    assert led.month_spend(g, "Clip: ") == 0  # last month's are not
    led.settle(led.reserve(g, 0.2, "Clip: Golgotha"), 0.2)
    assert led.month_spend(g, "Clip: ") == pytest.approx(0.2)


@pytest.mark.parametrize(("usd", "up", "said"), [
    (0.03, True, "$0.03"),  # once "3¢" here and "$0.03" in the next sentence (review I7)
    (0.0004, True, "$0.01"),  # a price that costs is never "$0.00"
    (0.0, True, "$0.00"),
    (0.07, True, "$0.07"),  # no float dust rounding 7 cents up to 8
    (1.2, True, "$1.20"),
    (0.019, False, "$0.01"),  # what is left rounds down: never more than there is
])
def test_every_price_is_dollars_to_the_cent(usd, up, said):
    assert money(usd, up) == said


def test_over_allowance_says_what_is_left_in_the_same_format():
    assert str(OverAllowance(0.426)) == "only $0.42 left"
