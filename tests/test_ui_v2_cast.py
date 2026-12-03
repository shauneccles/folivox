"""The cast in /api/v2 (Characters phase 2): who speaks in a book, their voices, Everyone else, and the run that finds
them, paid from a guest's allowance."""
from __future__ import annotations

import functools
import time

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
import test_ui_v2_jobs as v2jobs  # noqa: E402
from test_markup_llm import P1, P2, P3, P4, P5, FakeLLM  # noqa: E402
from test_ui_v2_jobs import EN_VOICE, OTHER_VOICE, OWNER, studio, until  # noqa: E402, F401

from folivox import markup as mk  # noqa: E402
from folivox import markup_llm as ml  # noqa: E402
from folivox import voices as catalog  # noqa: E402
from folivox.tts import saved  # noqa: E402
from folivox.ui import book_settings, capabilities  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402
from folivox.ui.v2 import cast as v2_cast  # noqa: E402

LINES = [("Anna", "\"Come here at once, all of you, before the rain starts,\" said Anna."),
         ("Anna", "\"Not yet, the bread is still warm in the oven,\" said Anna."),
         ("Anna", "\"Now, and bring the lantern from the shed,\" said Anna."),
         ("Bob", "\"Fine, but the lantern has no oil left in it,\" said Bob.")]
TALE = "Chapter 1\n\n" + "\n\n".join(text for _, text in LINES) + "\n"


def cast_tale(s, c, headers=None, anna=EN_VOICE, bob="", doubt=True):
    """A book whose markup gives Anna three lines and Bob one, with a character list as a run leaves it."""
    bid = s.book(c, headers, TALE)
    book = s.ui.book(bid)["book"]
    m = mk.Markup(depth=2)
    for sid, name, voice in ((1, "Anna", anna), (2, "Bob", bob)):
        m.ensure_speaker(sid, name)
        m.speaker(sid).voice = voice
    for b, (who, text) in enumerate(LINES):  # each quote, up to "said"
        m.assign(0, b, 0, text.index(" said"), 1 if who == "Anna" else 2)
    if doubt:  # a place to check: the text names Anna, the speech is marked as Bob's
        m.chapter(0).review = [{"b": 3, "code": "attribution", "named": "Anna", "marked": "Bob"}]
    mk.stamp(m, book.chapters(2))
    data = s.ui.data_dir
    (data / "markup").mkdir(parents=True, exist_ok=True)
    m.save(data / "markup" / f"{bid}.json")
    bible = ml.Bible(characters=[ml.Character("Anna", gender="f", id=1, lines=3, votes={"gender": {"f": 3}}),
                                 ml.Character("Bob", gender="m", id=2, lines=1)])
    (data / "characters").mkdir(parents=True, exist_ok=True)
    bible.save(data / "characters" / f"{bid}.json")
    return bid


def owners_voice(s, tmp_path, monkeypatch, name="Narrator"):
    import numpy as np
    import soundfile as sf

    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    wav = tmp_path / "v.wav"
    sf.write(str(wav), (0.3 * np.sin(np.arange(24000 * 5) / 9)).astype("float32"), 24000)
    v = catalog.add("narrator", wav, "Once there was a fox.", name=name, gender="f", lang="en")
    s.ui.owners.set("voice", v.id, "owner", origin="recorded")
    return v


CAST_ROUTES = [("GET", "/cast", None), ("PATCH", "/cast/1", {"voice": EN_VOICE}),
               ("PATCH", "/cast/everyone-else", {"voice": EN_VOICE}), ("GET", "/cast/doubts", None),
               ("POST", "/cast/doubts", {"chapter": 0, "b": 3, "action": "fine"})]


@pytest.mark.parametrize(("method", "suffix", "body"), CAST_ROUTES)
def test_route_matrix_cast(studio, method, suffix, body):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    bid = cast_tale(studio, ann)
    r = bob.request(method, f"/api/v2/books/{bid}{suffix}", json=body)
    assert r.status_code == 404 and r.json() == {"error": "Not found"}, r.text
    assert ann.request(method, f"/api/v2/books/{bid}{suffix}", json=body).status_code == 200


def test_the_owner_reads_a_guests_cast_but_does_not_change_it(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    assert studio.owner.get(f"/api/v2/books/{bid}/cast", headers=OWNER).status_code == 200
    for suffix in ("/cast/1", "/cast/everyone-else"):
        r = studio.owner.patch(f"/api/v2/books/{bid}{suffix}", json={"voice": EN_VOICE}, headers=OWNER)
        assert r.status_code == 403 and r.json()["error"] == v2_cast.ONLY_BOOK_OWNER, r.text


def test_the_cast_lists_each_character_with_lines_and_voice(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    got = ann.get(f"/api/v2/books/{bid}/cast").json()
    assert got["everyone_else"] == {"voice": "", "voice_name": "", "narrator": True}
    rows = [(c["id"], c["name"], c["lines"], c["minor"], c["voice"], c["gender"]) for c in got["characters"]]
    assert rows == [(1, "Anna", 3, False, EN_VOICE, "f"), (2, "Bob", 1, True, "", "m")]
    assert got["characters"][0]["voice_name"] == catalog.find(EN_VOICE).name
    assert (got["stale"], got["doubts"], got["first_run"]) == (0, 1, False)
    assert got["run"]["state"] == "idle"


def test_a_book_never_marked_has_an_empty_cast_and_its_first_run_ahead(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=TALE)
    got = ann.get(f"/api/v2/books/{bid}/cast").json()
    assert (got["characters"], got["first_run"]) == ([], True)


def test_a_correction_outvotes_the_windows_after_it(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.patch(f"/api/v2/books/{bid}/cast/1", json={"gender": "m", "age": "old", "name": "Anna Petrovna"})
    assert r.status_code == 200, r.text
    bible = ml.Bible.load(studio.ui.data_dir / "characters" / f"{bid}.json")
    anna = next(c for c in bible.characters if c.id == 1)
    for _ in range(5):  # the windows a later run reads still say "f"
        anna.vote("gender", "f")
    assert (anna.gender, anna.age, anna.name) == ("m", "old", "Anna Petrovna")
    m = mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json")
    assert m.speaker(1).name == "Anna Petrovna"
    assert ann.patch(f"/api/v2/books/{bid}/cast/1", json={"gender": "x"}).status_code == 400
    assert ann.patch(f"/api/v2/books/{bid}/cast/9", json={"gender": "f"}).status_code == 404


def test_a_voice_the_person_cant_use_is_refused_and_one_the_reader_cant_is_saved_with_its_warning(
        studio, tmp_path, monkeypatch):  # noqa: F811
    v = owners_voice(studio, tmp_path, monkeypatch)  # the owner's, not shared
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    for voice in (v.id, "no-such-voice", "fish-clone:mine", "fish-design:a warm old man"):
        r = ann.patch(f"/api/v2/books/{bid}/cast/2", json={"voice": voice})
        assert r.status_code == 400 and r.json()["error"] == v2_cast.VOICE_NOT_YOURS, (voice, r.text)
    built_in = next(x.id for x in catalog.bundled() if x.lang == "en")
    r = ann.patch(f"/api/v2/books/{bid}/cast/2?engine=fish-s2", json={"voice": built_in})
    assert r.status_code == 200, r.text
    assert r.json()["warning"].startswith("Bob: ")  # built-in voices aren't for Fish readers: Everyone else reads
    assert mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json").speaker(2).voice == built_in
    assert ann.patch(f"/api/v2/books/{bid}/cast/2?engine=cosyvoice3", json={"voice": ""}).json()["warning"] is None


def test_everyone_else_is_the_narrator_until_a_voice_is_chosen(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": OTHER_VOICE})
    assert r.status_code == 200, r.text
    assert book_settings.load(studio.ui.data_dir, bid).everyone_else == OTHER_VOICE
    got = ann.get(f"/api/v2/books/{bid}/cast").json()["everyone_else"]
    assert got == {"voice": OTHER_VOICE, "voice_name": catalog.find(OTHER_VOICE).name, "narrator": False}
    assert ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": "nope"}).status_code == 400
    assert ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": ""}).status_code == 200
    assert book_settings.load(studio.ui.data_dir, bid).everyone_else == ""


KEPT_ROUTES = [("PATCH", "")]


def test_only_the_owner_shares_a_kept_voice(studio):  # noqa: F811
    saved.add("fish", "fv-1", "Old sailor", "clone")
    ann, _ = studio.guest()
    for vid in ("fv-1", "nope"):
        r = ann.patch(f"/api/v2/kept-voices/fish/{vid}", json={"shared": True})
        assert r.status_code == 403, r.text
    assert not capabilities.saved_voice_shared("fish", "fv-1", studio.ui.owners)


def test_the_owner_shares_a_kept_voice_and_only_then_a_guest_sees_it(studio):  # noqa: F811
    saved.add("fish", "fv-1", "Old sailor", "clone")
    saved.add("fish", "fv-2", "Young clerk", "clone")
    ann, _ = studio.guest()
    assert ann.get("/api/v2/kept-voices?engine=fish").json()["voices"] == []
    r = ann.patch("/api/v2/kept-voices/fish/fv-1", json={"shared": True})
    assert r.status_code == 403, r.text
    r = studio.owner.patch("/api/v2/kept-voices/fish/fv-1", json={"shared": True}, headers=OWNER)
    assert r.status_code == 200, r.text
    assert capabilities.saved_voice_shared("fish", "fv-1", studio.ui.owners)
    listed = ann.get("/api/v2/kept-voices?engine=fish").json()["voices"]
    assert [(x["id"], x["name"]) for x in listed] == [("fv-1", "Old sailor")]
    owner = studio.owner.get("/api/v2/kept-voices?engine=fish", headers=OWNER).json()["voices"]
    assert {(x["id"], x["shared"]) for x in owner} == {("fv-1", True), ("fv-2", False)}
    assert studio.owner.patch("/api/v2/kept-voices/fish/nope", json={"shared": True},
                              headers=OWNER).status_code == 404
    bid = cast_tale(studio, ann)
    assert ann.patch(f"/api/v2/books/{bid}/cast/2", json={"voice": "fish:fv-1"}).status_code == 200
    assert ann.patch(f"/api/v2/books/{bid}/cast/2", json={"voice": "fish:fv-2"}).status_code == 400


# ---- the run that finds who speaks: estimate, cap, allowance (Task 8) ------------------------------------------------

RU_BOOK = "Глава 1\n\n" + "\n\n".join((P1, P2, P3, P4)) + "\n\nГлава 2\n\n" + P5 + "\n"


PART = 0.7  # a cap of this share of a whole run's cost stops it about half way (3 of its 6 calls)


class Counted(FakeLLM):
    """The fake markup model, counting the calls it answers (a reply from the book's cache is no call)."""


@pytest.fixture
def rstudio(tmp_path, monkeypatch, request):
    """The v2 studio with the fake markup model, priced as Claude Sonnet 5.5."""
    (tmp_path / "config.toml").write_text(
        '[providers]\nllm = "anthropic"\n[llm.anthropic]\nmodel = "claude-sonnet-5-5"\n')
    holder = {"llm": Counted()}
    monkeypatch.setattr(v2jobs, "create_app", functools.partial(create_app, services={"llm": lambda n: holder["llm"]}))
    s = request.getfixturevalue("studio")
    s.holder = holder
    return s


def run_state(c, bid, headers=None):
    for _ in range(400):
        st = c.get(f"/api/v2/books/{bid}/cast/run/state", headers=headers or {}).json()
        if st["state"] != "running":
            return st
        time.sleep(0.02)
    raise AssertionError("the run did not end")


def start(c, bid, cap, headers=None, mode="best", chapters=None):
    return c.post(f"/api/v2/books/{bid}/cast/run", json={"mode": mode, "chapters": chapters or [], "batch": False,
                                                         "max_cost": cap}, headers=headers or {})


def whole_run(rstudio, allowance=5.0):
    """A guest's book marked in one run with room to spare: (calls asked, what it cost)."""
    ann, p = rstudio.guest(allowance_usd=allowance)
    bid = rstudio.book(ann, text=RU_BOOK)
    assert start(ann, bid, allowance).status_code == 202
    st = run_state(ann, bid)
    assert st["state"] == "done", st
    return len(rstudio.holder["llm"].calls), rstudio.ui.ledger.spent(p), p


def test_the_estimate_prefills_a_cap_a_guest_can_pay(rstudio):
    ann, _ = rstudio.guest(allowance_usd=0.004)
    bid = rstudio.book(ann, text=RU_BOOK)
    got = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()
    assert got["usd"]["best"] > 0 and got["label"] is None and "Claude" not in str(got)
    assert got["left"] == pytest.approx(0.004)
    assert got["cap_prefill"] == pytest.approx(0.004)  # the estimate rounded up to the dollar, no more than is left
    owner_bid = rstudio.book(rstudio.owner, OWNER, RU_BOOK)
    mine = rstudio.owner.get(f"/api/v2/books/{owner_bid}/cast/run?mode=best", headers=OWNER).json()
    assert mine["label"] == "Claude Sonnet 5.5" and mine["left"] is None and mine["cap_prefill"] >= 1


@pytest.mark.parametrize("cap", [None, "", 0, -1, "lots", True])
def test_the_cap_is_required(rstudio, cap):
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    r = start(ann, bid, cap)
    assert r.status_code == 400 and r.json()["error"] == v2_cast.CAP_NEEDED, r.text
    assert rstudio.holder["llm"].calls == [] and rstudio.ui.ledger.open_reservations() == []


def test_the_cap_cannot_pass_what_is_left(rstudio):
    ann, p = rstudio.guest(allowance_usd=1.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    r = start(ann, bid, 1.5)
    assert r.status_code == 422, r.text
    [problem] = r.json()["problems"]
    assert problem["code"] == "over_cap" and problem["message"] == v2_cast.OVER_LEFT.format(cap="$1.50",
                                                                                              left="$1.00")
    assert rstudio.holder["llm"].calls == [] and rstudio.ui.ledger.open_reservations() == []
    assert start(ann, bid, 1.0).status_code == 202
    run_state(ann, bid)


def test_a_guests_run_is_charged_to_their_allowance(rstudio):
    calls, spent, p = whole_run(rstudio)
    assert calls > 0 and spent > 0
    assert rstudio.ui.ledger.open_reservations() == []
    assert rstudio.ui.ledger.month_spend(p, v2_cast.CAST_SPEND) == pytest.approx(spent)


def test_a_run_stops_at_the_cap_keeping_what_is_done(rstudio):
    calls, spent, _ = whole_run(rstudio)
    rstudio.holder["llm"] = Counted()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    assert start(ann, bid, spent * PART).status_code == 202
    st = run_state(ann, bid)
    assert (st["state"], st["reason"]) == ("cancelled", "cost_cap"), st
    assert 0 < len(rstudio.holder["llm"].calls) < calls
    assert 0 < rstudio.ui.ledger.spent(p) <= spent * PART + 1e-9  # never past the cap
    assert (rstudio.ui.data_dir / "characters" / f"{bid}.json").is_file()  # what it found is kept
    assert rstudio.ui.ledger.open_reservations() == []


@pytest.mark.parametrize("part", [PART, 0.9, 0.97])  # stopped in the second looks, or while marking
def test_raising_the_cap_goes_on_and_charges_nothing_twice(rstudio, part):
    calls, spent, _ = whole_run(rstudio)
    rstudio.holder["llm"] = Counted()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    start(ann, bid, spent * part)
    assert run_state(ann, bid)["reason"] == "cost_cap"
    first = rstudio.ui.ledger.spent(p)
    r = start(ann, bid, spent * 2)  # Raise the cap and go on: the cap is the run's whole
    assert r.status_code == 202, r.text
    assert run_state(ann, bid)["state"] == "done"
    assert len(rstudio.holder["llm"].calls) == calls  # every window asked once, across both runs
    assert rstudio.ui.ledger.spent(p) == pytest.approx(spent, rel=0.05)  # what one run costs, not more
    assert rstudio.ui.ledger.spent(p) > first


def test_a_resume_reserves_only_what_the_cap_has_left(rstudio):
    calls, spent, _ = whole_run(rstudio)
    rstudio.holder["llm"] = Counted()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    start(ann, bid, spent * PART)
    run_state(ann, bid)
    first = rstudio.ui.ledger.spent(p)
    held = []
    real = rstudio.ui.ledger.reserve
    rstudio.ui.ledger.reserve = lambda person, usd, what: held.append(usd) or real(person, usd, what)
    assert start(ann, bid, 1.0).status_code == 202
    run_state(ann, bid)
    assert held == [pytest.approx(1.0 - first)]


def test_a_resume_after_a_restart_pays_nothing_for_windows_already_answered(rstudio):
    calls, spent, _ = whole_run(rstudio)
    rstudio.holder["llm"] = Counted()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    start(ann, bid, spent * PART)
    run_state(ann, bid)
    rstudio.app, rstudio.owner = rstudio.make()  # the studio restarts
    ann = v2jobs.TestClient(rstudio.app, base_url=v2jobs.BASE, cookies=ann.cookies, follow_redirects=False)
    assert start(ann, bid, spent * 2).status_code == 202
    assert run_state(ann, bid)["state"] == "done"
    assert len(rstudio.holder["llm"].calls) == calls
    assert rstudio.ui.ledger.spent(p) == pytest.approx(spent, rel=0.05)


def test_two_starts_at_once_make_one_run(rstudio):
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    gate = __import__("threading").Event()
    slow = rstudio.holder["llm"]
    real = slow.complete_json
    slow.complete_json = lambda *a, **k: gate.wait(5) and real(*a, **k)
    assert start(ann, bid, 1.0).status_code == 202
    r = start(ann, bid, 1.0)
    assert r.status_code == 409 and r.json()["error"] == v2_cast.BUSY, r.text
    assert len(rstudio.ui.ledger.open_reservations()) == 1
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1})  # no split change while it reads the book
    assert r.status_code == 409, r.text
    assert ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": ""}).status_code == 200
    gate.set()
    run_state(ann, bid)
    assert rstudio.ui.ledger.open_reservations() == []


def test_stop_ends_the_run_and_charges_what_was_spent(rstudio):
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    gate = __import__("threading").Event()
    llm = rstudio.holder["llm"]
    real = llm.complete_json
    llm.complete_json = lambda *a, **k: (gate.wait(5), real(*a, **k))[1]
    start(ann, bid, 1.0)
    assert ann.post(f"/api/v2/books/{bid}/cast/run/cancel").status_code == 200
    gate.set()
    assert run_state(ann, bid)["state"] == "cancelled"
    assert rstudio.ui.ledger.open_reservations() == []


def test_a_guest_with_no_allowance_has_no_run(rstudio):
    ann, _ = rstudio.guest(allowance_usd=0.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    r = start(ann, bid, 1.0)
    assert r.status_code == 403 and r.json()["error"] == v2_cast.NO_ALLOWANCE, r.text
    assert ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").status_code == 403


def test_the_owner_runs_nothing_on_a_guests_book_and_pays_no_allowance_on_their_own(rstudio):
    ann, _ = rstudio.guest()
    bid = rstudio.book(ann, text=RU_BOOK)
    for r in (start(rstudio.owner, bid, 1.0, OWNER),
              rstudio.owner.get(f"/api/v2/books/{bid}/cast/run?mode=best", headers=OWNER),
              rstudio.owner.post(f"/api/v2/books/{bid}/cast/run/cancel", headers=OWNER)):
        assert r.status_code == 403 and r.json()["error"] == v2_cast.ONLY_BOOK_OWNER, r.text
    mine = rstudio.book(rstudio.owner, OWNER, RU_BOOK)
    assert start(rstudio.owner, mine, 2.0, OWNER).status_code == 202
    assert run_state(rstudio.owner, mine, OWNER)["state"] == "done"
    owner = rstudio.ui.people.get("owner")
    assert rstudio.ui.ledger.month_spend(owner, v2_cast.CAST_SPEND) > 0  # recorded, as a render's spend is


RUN_ROUTES = [("GET", "/cast/run", None), ("POST", "/cast/run", {"mode": "best", "max_cost": 1.0}),
              ("GET", "/cast/run/state", None), ("POST", "/cast/run/cancel", None)]


@pytest.mark.parametrize(("method", "suffix", "body"), RUN_ROUTES)
def test_route_matrix_cast_run(rstudio, method, suffix, body):
    ann, _ = rstudio.guest()
    bob, _ = rstudio.guest("Bob")
    bid = rstudio.book(ann, text=RU_BOOK)
    r = bob.request(method, f"/api/v2/books/{bid}{suffix}", json=body)
    assert r.status_code == 404, r.text
    assert rstudio.holder["llm"].calls == []




# ---- places to check (Task 10) ---------------------------------------------------------------------------------------

def test_the_places_to_check_say_why_and_who_reads_each_part(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    [place] = ann.get(f"/api/v2/books/{bid}/cast/doubts").json()["places"]
    assert (place["chapter"], place["b"], place["code"]) == (0, 3, "attribution")
    assert place["why"] == "The text names Anna, but this is marked as Bob's."
    quote = LINES[3][1][:LINES[3][1].index(" said")]
    assert place["parts"] == [{"text": quote, "speaker": 2, "name": "Bob"},
                              {"text": " said Bob.", "speaker": 0, "name": ""}]


def test_sounds_right_drops_the_place(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.post(f"/api/v2/books/{bid}/cast/doubts", json={"chapter": 0, "b": 3, "action": "fine"})
    assert r.status_code == 200, r.text
    assert ann.get(f"/api/v2/books/{bid}/cast/doubts").json()["places"] == []
    m = mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json")
    assert [s.speaker for s in m.chapters[0].spans if s.block == 3] == [2]  # who reads it is unchanged


def test_choosing_who_says_a_part_changes_its_reader_and_drops_the_place(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.post(f"/api/v2/books/{bid}/cast/doubts", json={"chapter": 0, "b": 3, "part": 0, "speaker": 1})
    assert r.status_code == 200, r.text
    m = mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json")
    assert [(s.start, s.speaker) for s in m.chapters[0].spans if s.block == 3] == [(0, 1)]
    assert m.chapters[0].review == []
    for bad in ({"chapter": 0, "b": 3, "part": 5, "speaker": 1}, {"chapter": 0, "b": 3, "part": 0, "speaker": 9},
                {"chapter": 0, "b": 3, "action": "maybe"}, {"chapter": 0, "b": "3", "action": "fine"}):
        assert ann.post(f"/api/v2/books/{bid}/cast/doubts", json=bad).status_code == 400, bad
    assert ann.post(f"/api/v2/books/{bid}/cast/doubts", json={"chapter": 7, "b": 0, "action": "fine"}
                    ).status_code == 404


def test_the_owner_reads_a_guests_places_but_settles_none(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    assert len(studio.owner.get(f"/api/v2/books/{bid}/cast/doubts", headers=OWNER).json()["places"]) == 1
    r = studio.owner.post(f"/api/v2/books/{bid}/cast/doubts", json={"chapter": 0, "b": 3, "action": "fine"},
                          headers=OWNER)
    assert r.status_code == 403 and r.json()["error"] == v2_cast.ONLY_BOOK_OWNER
