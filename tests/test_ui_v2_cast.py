"""The cast in /api/v2 (Characters phase 2): who speaks in a book, their voices, Everyone else, and the run that finds
them, paid from a guest's allowance."""
from __future__ import annotations

import functools
import logging
import math
import threading
import time

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
import test_ui_v2_jobs as v2jobs  # noqa: E402
from test_markup_llm import P1, P2, P3, P4, P5, FakeLLM  # noqa: E402
from test_ui_v2_jobs import EN_VOICE, OTHER_VOICE, OWNER, studio, until  # noqa: E402, F401

from folivox import markup as mk  # noqa: E402
from folivox import markup_cost as mc  # noqa: E402
from folivox import markup_llm as ml  # noqa: E402
from folivox import voices as catalog  # noqa: E402
from folivox.tts import saved  # noqa: E402
from folivox.ui import book_settings, capabilities  # noqa: E402
from folivox.ui.allowance import money  # noqa: E402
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
    assert got["everyone_else"] == {"voice": "", "voice_name": "", "narrator": True, "warning": None}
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


def test_the_cast_says_beside_each_voice_what_the_chosen_reader_cant_read(studio):  # noqa: F811
    """The panel's inline warning (Characters phase 3, Task 15): GET /cast?engine= says, for each character and for
    Everyone else, why that reader can't read their voice; nothing for a voice it can."""
    built_in = next(x.id for x in catalog.bundled() if x.lang == "en")
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann, anna=built_in)
    assert ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": built_in}).status_code == 200
    fish = ann.get(f"/api/v2/books/{bid}/cast?engine=fish-s2").json()
    anna = next(c for c in fish["characters"] if c["name"] == "Anna")
    assert anna["warning"].startswith("Anna: ") and fish["everyone_else"]["warning"]
    assert next(c for c in fish["characters"] if c["name"] == "Bob")["warning"] is None  # no voice: Everyone else's
    cosy = ann.get(f"/api/v2/books/{bid}/cast?engine=cosyvoice3").json()
    assert all(c["warning"] is None for c in cosy["characters"]) and cosy["everyone_else"]["warning"] is None


def test_the_cast_says_whether_the_reader_reads_kept_fish_voices(studio):  # noqa: F811
    """Review m3: a voice kept in the Fish Audio account reads only with Fish Audio online, as the preflight says."""
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    assert ann.get(f"/api/v2/books/{bid}/cast?engine=cosyvoice3").json()["reads_kept"] is False
    assert ann.get(f"/api/v2/books/{bid}/cast?engine=fish").json()["reads_kept"] is True


def test_the_other_men_and_women_are_listed_as_groups(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    data = studio.ui.data_dir
    m = mk.Markup.load(data / "markup" / f"{bid}.json")
    m.ensure_speaker(14, "Other men")
    m.assign(0, 0, 0, 3, 14)
    m.save(data / "markup" / f"{bid}.json")
    bible = ml.Bible.load(data / "characters" / f"{bid}.json")
    bible.characters += [ml.Character("Guard", gender="m", id=14, shared=True, lines=1),
                         ml.Character("Porter", gender="m", id=14, shared=True, lines=1)]
    bible.save(data / "characters" / f"{bid}.json")
    rows = {c["name"]: c for c in ann.get(f"/api/v2/books/{bid}/cast").json()["characters"]}
    assert rows["Other men"]["shared"] is True and rows["Anna"]["shared"] is False


def test_everyone_else_is_the_narrator_until_a_voice_is_chosen(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": OTHER_VOICE})
    assert r.status_code == 200, r.text
    assert book_settings.load(studio.ui.data_dir, bid).everyone_else == OTHER_VOICE
    got = ann.get(f"/api/v2/books/{bid}/cast").json()["everyone_else"]
    assert got == {"voice": OTHER_VOICE, "voice_name": catalog.find(OTHER_VOICE).name, "narrator": False,
                   "warning": None}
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


# a cap of these shares of a whole run's cost stops it part way: one at a time after 3, 4 or 5 of its 6 calls; with
# Batch on, one strand each way (rstudio), after 2, 3 or 5: in the reading, the second looks and between marking rounds
PARTS = {False: (0.7, 0.9, 0.97), True: (0.6, 0.75, 0.97)}


def part(s, stop=0):
    return PARTS[s.batch][stop]


class Counted(FakeLLM):
    """The fake markup model, counting the calls it answers (a reply from the book's cache is no call)."""


class Batched(Counted):
    """The fake markup model with Message Batches (Batch is on by default): a batch's requests are answered, and
    counted as paid, when it is sent; its results come once it is let go (``hold``), with the usage they report
    (``dearer``: replies that cost that many times what they look like)."""

    batches = True

    def __init__(self, hold=False, dearer=1):
        super().__init__()
        self.sent, self.go, self.dearer, self.gone = {}, threading.Event(), dearer, set()
        if not hold:
            self.go.set()

    def batch_submit(self, items):
        bid = f"msgbatch_{len(self.sent)}"
        self.sent[bid] = {key: (self.complete_json(prompt, system), len(system) + len(prompt))
                          for key, prompt, system, *_ in items}
        return bid

    def batch_status(self, bid):
        if bid in self.gone:  # the provider no longer has it (a 404, or results archived)
            raise ml.BatchGone("not found")
        return "ended" if self.go.is_set() else "in_progress"

    def batch_results(self, bid):
        if bid in self.gone:
            raise ml.BatchGone("not found")
        per = mc.CHARS_PER_TOKEN  # as a reply that reports no usage is counted (one at a time)
        return {key: (reply, {"input": math.ceil(n / per),
                              "output": math.ceil(len(reply) / per * mc.THINKING_LIKELY) * self.dearer})
                for key, (reply, n) in self.sent[bid].items()}


def make_rstudio(tmp_path, monkeypatch, request, batch, strands=None):
    (tmp_path / "config.toml").write_text(
        '[providers]\nllm = "anthropic"\n[llm.anthropic]\nmodel = "claude-sonnet-5-5"\n')
    holder = {}

    def llm(name):
        (holder.get("before") or (lambda: None))()  # a test may hold the start here
        return holder["llm"]

    monkeypatch.setattr(v2jobs, "create_app", functools.partial(create_app, services={"llm": llm}))
    monkeypatch.setattr(ml.Runner, "BATCH_POLL", 0.01)
    if strands:  # rounds of one window: a stop can fall between two marking rounds
        monkeypatch.setattr(ml, "BATCH_READ_STRANDS", strands)
        monkeypatch.setattr(ml, "BATCH_MARK_STRANDS", strands)
    s = request.getfixturevalue("studio")
    s.holder, s.batch = holder, batch

    def fresh(**kw):
        holder["llm"] = Batched(**kw) if batch else Counted()
        return holder["llm"]

    s.fresh = fresh
    fresh()
    return s


@pytest.fixture(params=["one at a time", "batch"])
def rstudio(tmp_path, monkeypatch, request):
    """The v2 studio with the fake markup model, priced as Claude Sonnet 5.5: every money test runs with Batch off
    and on (on is the default)."""
    return make_rstudio(tmp_path, monkeypatch, request, request.param == "batch", strands=1)


@pytest.fixture
def bstudio(tmp_path, monkeypatch, request):
    """The studio with Batch on, for what happens to a batch."""
    return make_rstudio(tmp_path, monkeypatch, request, True)


def run_state(c, bid, headers=None):
    for _ in range(400):
        st = c.get(f"/api/v2/books/{bid}/cast/run/state", headers=headers or {}).json()
        if st["state"] != "running":
            return st
        time.sleep(0.02)
    raise AssertionError("the run did not end")


def start(c, bid, cap, headers=None, mode="best", chapters=None):
    return c.post(f"/api/v2/books/{bid}/cast/run", json={"mode": mode, "chapters": chapters or [], "batch": True,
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
    # no model's name for a guest; the recipient of the text is named (review m5)
    assert got["usd"]["best"] > 0 and got["label"] is None and "Sonnet" not in str(got)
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
    rstudio.fresh()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    assert start(ann, bid, spent * part(rstudio)).status_code == 202
    st = run_state(ann, bid)
    assert (st["state"], st["reason"]) == ("cancelled", "cost_cap"), st
    assert 0 < len(rstudio.holder["llm"].calls) < calls
    assert 0 < rstudio.ui.ledger.spent(p) <= spent * part(rstudio) + 1e-9  # never past the cap
    assert (rstudio.ui.data_dir / "characters" / f"{bid}.json").is_file()  # what it found is kept
    assert rstudio.ui.ledger.open_reservations() == []


@pytest.mark.parametrize("stop", [0, 1, 2])  # stopped while reading, in the second looks, or while marking
def test_raising_the_cap_goes_on_and_charges_nothing_twice(rstudio, stop):
    calls, spent, _ = whole_run(rstudio)
    rstudio.fresh()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    start(ann, bid, spent * part(rstudio, stop))
    assert run_state(ann, bid)["reason"] == "cost_cap"
    assert 0 < len(rstudio.holder["llm"].calls) < calls
    first = rstudio.ui.ledger.spent(p)
    r = start(ann, bid, spent * 2)  # Raise the cap and go on: the cap is the run's whole
    assert r.status_code == 202, r.text
    assert run_state(ann, bid)["state"] == "done"
    assert len(rstudio.holder["llm"].calls) == calls  # every window asked once, across both runs
    assert rstudio.ui.ledger.spent(p) == pytest.approx(spent, rel=0.05)  # what one run costs, not more
    assert rstudio.ui.ledger.spent(p) > first


def test_a_resume_reserves_only_what_the_cap_has_left(rstudio):
    calls, spent, _ = whole_run(rstudio)
    rstudio.fresh()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    start(ann, bid, spent * part(rstudio))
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
    rstudio.fresh()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    start(ann, bid, spent * part(rstudio))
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
              rstudio.owner.get(f"/api/v2/books/{bid}/cast/run?mode=best", headers=OWNER)):
        assert r.status_code == 403 and r.json()["error"] == v2_cast.ONLY_BOOK_OWNER, r.text
    mine = rstudio.book(rstudio.owner, OWNER, RU_BOOK)
    assert start(rstudio.owner, mine, 2.0, OWNER).status_code == 202
    assert run_state(rstudio.owner, mine, OWNER)["state"] == "done"
    owner = rstudio.ui.people.get("owner")
    assert rstudio.ui.ledger.month_spend(owner, v2_cast.CAST_SPEND) > 0  # recorded, as a render's spend is


def test_the_owner_can_stop_a_guests_run(rstudio):
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    gate = threading.Event()
    llm = rstudio.holder["llm"]
    real = llm.complete_json
    llm.complete_json = lambda *a, **k: (gate.wait(5), real(*a, **k))[1]
    assert start(ann, bid, 1.0).status_code == 202
    r = rstudio.owner.post(f"/api/v2/books/{bid}/cast/run/cancel", headers=OWNER)
    assert r.status_code == 200, r.text
    gate.set()
    assert run_state(ann, bid)["state"] == "cancelled"
    assert rstudio.ui.ledger.open_reservations() == []


def test_the_run_state_says_what_the_run_has_spent_so_far(rstudio):
    """The panel's status line, "Reading the book… 40% · $1.12 of $4.00" (Task 13): spent_now counts the run going."""
    calls, spent, _ = whole_run(rstudio)
    rstudio.fresh()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    gate = threading.Event()
    llm = rstudio.holder["llm"]
    real = llm.complete_json
    asked = []
    llm.complete_json = lambda *a, **k: (asked.append(1), gate.wait(5) if len(asked) > 2 else None, real(*a, **k))[2]
    assert start(ann, bid, 2.0).status_code == 202
    until(lambda: len(asked) > 2)
    st = ann.get(f"/api/v2/books/{bid}/cast/run/state").json()
    assert st["state"] == "running" and st["spent_now"] > 0 and st["spent_total"] == 0
    gate.set()
    st = run_state(ann, bid)
    assert st["spent_now"] == pytest.approx(st["spent_total"]) == pytest.approx(rstudio.ui.ledger.spent(p))


def test_the_estimate_says_how_long_each_way_takes(rstudio):
    ann, _ = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    got = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()
    assert got["secs"]["preview"] > 0 and got["secs"]["best"] >= got["secs"]["preview"]
    assert ("best_batch" in got["secs"]) == got["batch"]


def test_the_estimate_says_what_characters_cost_the_guest_so_far(rstudio):
    """The guest's spend line (Ruling 16): "Characters: $0.40 so far · $4.60 of your allowance left"."""
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    assert ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()["cast_spent"] == 0
    rstudio.ui.ledger.charge(p, 0.4, v2_cast.CAST_SPEND + bid)
    rstudio.ui.ledger.charge(p, 0.3, "render:x")  # not Characters
    got = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()
    assert got["cast_spent"] == pytest.approx(0.4) and got["left"] == pytest.approx(4.3)


def stopped_at_three(rstudio):
    """A guest's run stopped at its $3 cap with $3 spent, $2 of a $5 allowance left (review H1's probe)."""
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    depth = book_settings.load(rstudio.ui.data_dir, bid).depth
    v2_cast.save_run(rstudio.ui.data_dir, bid, {"ask": ["best", [], depth], "pid": p.id, "cap": 3.0, "spent": 3.0})
    rstudio.ui.ledger.charge(p, 3.0, v2_cast.CAST_SPEND + bid)
    return ann, p, bid


def test_a_raise_may_reach_what_the_run_spent_plus_what_is_left(rstudio):
    """Review H1: a run's cap is its whole, so a raise may go up to what it spent plus what is left."""
    ann, _, bid = stopped_at_three(rstudio)
    got = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()
    assert (got["spent"], got["left"], got["cap_max"]) == (pytest.approx(3), pytest.approx(2), pytest.approx(5))
    assert 3 < got["cap_prefill"] <= 5  # a prefill a raise can go on with
    # each way's own ceiling: a sample is a new ask, with nothing spent on it yet
    assert got["cap_max_by_mode"] == {"best": pytest.approx(5), "preview": pytest.approx(2)}
    r = start(ann, bid, 5.0)
    assert r.status_code == 202, r.text
    assert run_state(ann, bid)["state"] == "done"


def test_a_stopped_run_says_its_chapters_so_a_raise_goes_on_with_the_same_run(rstudio):
    """Review M1: a Mark them again stopped at its cap asked for chapters that are no longer the moved ones once some
    are marked. The run's state names its own, and the same ask counts what it spent: a raise to $5 holds $2."""
    ann, p = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    depth = book_settings.load(rstudio.ui.data_dir, bid).depth
    v2_cast.save_run(rstudio.ui.data_dir, bid, {"ask": ["best", [1], depth], "pid": p.id, "cap": 3.0, "spent": 3.0})
    rstudio.ui.ledger.charge(p, 3.0, v2_cast.CAST_SPEND + bid)
    assert ann.get(f"/api/v2/books/{bid}/cast/run/state").json()["chapters"] == [1]
    same = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best&chapters=1").json()
    assert (same["spent"], same["cap_max"]) == (pytest.approx(3), pytest.approx(5))  # $5 in all: $2 more
    assert ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()["spent"] == 0  # another ask: a new whole
    v2_cast.save_run(rstudio.ui.data_dir, bid, {"ask": ["best", [1], depth + 1], "pid": p.id, "cap": 3.0, "spent": 3.0})
    assert "chapters" not in ann.get(f"/api/v2/books/{bid}/cast/run/state").json()  # of another split: not this run


def test_the_ceiling_is_net_of_what_other_runs_hold(rstudio):
    ann, p, bid = stopped_at_three(rstudio)
    rstudio.ui.ledger.reserve(p, 1.5, "cast:another-book")
    got = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()
    assert got["cap_max"] == pytest.approx(3.5)
    assert start(ann, bid, 3.6).status_code == 422
    assert start(ann, bid, 3.5).status_code == 202
    run_state(ann, bid)


def test_the_owner_has_no_ceiling(rstudio):
    bid = rstudio.book(rstudio.owner, OWNER, RU_BOOK)
    assert rstudio.owner.get(f"/api/v2/books/{bid}/cast/run?mode=best", headers=OWNER).json()["cap_max"] is None


def test_the_estimate_names_who_the_text_is_sent_to(rstudio):
    """Review m5: a guest's privacy line names the recipient, not the model."""
    ann, _ = rstudio.guest(allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    got = ann.get(f"/api/v2/books/{bid}/cast/run?mode=best").json()
    assert got["sent_to"] == "Anthropic's Claude" and got["label"] is None


def test_two_starts_at_the_same_moment_make_one_run(rstudio):
    """Both pass the first look at once; the second is told the run is going, never that the cap is past what's left
    (the first holds all of it)."""
    ann, p = rstudio.guest(allowance_usd=1.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    other = v2jobs.TestClient(rstudio.app, base_url=v2jobs.BASE, cookies=ann.cookies, follow_redirects=False)
    gate, both = threading.Event(), threading.Barrier(2)
    llm = rstudio.holder["llm"]
    real = llm.complete_json
    llm.complete_json = lambda *a, **k: (gate.wait(5), real(*a, **k))[1]
    rstudio.holder["before"] = lambda: both.wait(5)
    got = []
    threads = [threading.Thread(target=lambda c=c: got.append(start(c, bid, 1.0))) for c in (ann, other)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(10)
    rstudio.holder.pop("before")
    assert sorted(r.status_code for r in got) == [202, 409], [r.text for r in got]
    assert next(r for r in got if r.status_code == 409).json()["error"] == v2_cast.BUSY
    gate.set()
    run_state(ann, bid)
    assert rstudio.ui.ledger.open_reservations() == []


def test_a_start_while_a_run_is_ending_waits_for_its_spend_to_be_recorded(rstudio):
    """The race between a run's end and Raise the cap and go on: a start is refused until the ending run's spend is
    in the record, so the record never loses it and the next run's room is cap less all that was spent."""
    calls, spent, _ = whole_run(rstudio)
    rstudio.fresh()
    ann, p = rstudio.guest("Cleo", allowance_usd=5.0)
    bid = rstudio.book(ann, text=RU_BOOK)
    settling, go = threading.Event(), threading.Event()
    real = rstudio.ui.ledger.settle
    rstudio.ui.ledger.settle = lambda rid, usd: (settling.set(), go.wait(5), real(rid, usd))[2]
    assert start(ann, bid, spent * part(rstudio)).status_code == 202
    assert settling.wait(5)
    r = start(ann, bid, spent * 2)
    assert r.status_code == 409, r.text
    go.set()
    run_state(ann, bid)
    rstudio.ui.ledger.settle = real
    assert start(ann, bid, spent * 2).status_code == 202
    st = run_state(ann, bid)
    assert st["state"] == "done" and st["spent_total"] == pytest.approx(rstudio.ui.ledger.spent(p))


# ---- a batch is charged to whoever started it, whoever collects it (review H1) ---------------------------------------

def stopped_mid_batch(s, allowance=5.0):
    """A guest's run stopped while its first batch runs: (client, book, person, the model)."""
    llm = s.fresh(hold=True)
    ann, p = s.guest("Cleo", allowance_usd=allowance)
    bid = s.book(ann, text=RU_BOOK)
    assert start(ann, bid, 1.0).status_code == 202
    until(lambda: llm.sent)
    assert ann.post(f"/api/v2/books/{bid}/cast/run/cancel").status_code == 200
    assert run_state(ann, bid)["state"] == "cancelled"
    return ann, bid, p, llm


@pytest.mark.parametrize("when", ["the daily sweep", "the next start of the studio"])
def test_a_batch_stopped_mid_run_is_charged_when_a_sweep_collects_it(bstudio, when):
    calls, spent, _ = whole_run(bstudio)
    ann, bid, p, llm = stopped_mid_batch(bstudio)
    before = bstudio.ui.ledger.spent(p)
    llm.go.set()  # the provider ends the batch all the same, and bills it
    if when != "the daily sweep":
        bstudio.app, bstudio.owner = bstudio.make()
        ann = v2jobs.TestClient(bstudio.app, base_url=v2jobs.BASE, cookies=ann.cookies, follow_redirects=False)
    assert bstudio.app.state.batch_sweeper.sweep_once().collected == 1
    assert bstudio.ui.ledger.spent(p) > before  # charged to the guest who started it
    assert run_state(ann, bid)["spent_total"] == pytest.approx(bstudio.ui.ledger.spent(p))  # and counted on the cap
    assert start(ann, bid, 1.0).status_code == 202  # going on: the collected windows are free, nothing is free twice
    assert run_state(ann, bid)["state"] == "done"
    assert len(llm.calls) == calls
    assert bstudio.ui.ledger.spent(p) == pytest.approx(spent, rel=0.05)


def test_a_batch_stopped_mid_run_is_charged_when_the_next_run_collects_it(bstudio):
    calls, spent, _ = whole_run(bstudio)
    ann, bid, p, llm = stopped_mid_batch(bstudio)
    llm.go.set()
    assert start(ann, bid, 1.0).status_code == 202
    st = run_state(ann, bid)
    assert st["state"] == "done" and len(llm.calls) == calls
    assert bstudio.ui.ledger.spent(p) == pytest.approx(spent, rel=0.05)
    assert st["spent_total"] == pytest.approx(bstudio.ui.ledger.spent(p))
    assert bstudio.ui.ledger.open_reservations() == []


def test_books_stopped_mid_batch_hold_their_batches_against_the_allowance(bstudio):
    """A batch still out holds its estimate against the allowance until it is collected (review M1): Stop on one book
    and start on the next can't take a guest past their allowance by a reading round a book."""
    calls, spent, _ = whole_run(bstudio)
    llm = bstudio.fresh(hold=True)
    ann, p = bstudio.guest("Cleo", allowance_usd=spent)  # room for one whole run
    books, got = [], []
    for i in range(4):
        bid = bstudio.book(ann, text=RU_BOOK + f"\nКонец {i}.\n")
        r = start(ann, bid, spent)
        got.append(r)
        if r.status_code == 202:
            books.append(bid)
            until(lambda: len(llm.sent) == len(books))
            assert ann.post(f"/api/v2/books/{bid}/cast/run/cancel").status_code == 200
            assert run_state(ann, bid)["state"] == "cancelled"
    assert [r.status_code for r in got] == [202, 422, 422, 422], [r.text for r in got]
    assert {r.json()["problems"][0]["code"] for r in got[1:]} == {"over_cap"}
    [held] = bstudio.ui.ledger.open_reservations()  # the batch out, held until it is collected
    assert held["usd"] > 0 and bstudio.ui.ledger.left(p) == pytest.approx(spent - held["usd"])
    llm.go.set()
    assert start(ann, books[0], spent).status_code == 202  # going on with that book: its batch is its own
    assert run_state(ann, books[0])["state"] in ("done", "cancelled")  # done, or stopped at the cap
    assert bstudio.ui.ledger.open_reservations() == []
    assert bstudio.ui.ledger.spent(p) <= spent + held["usd"]  # one round past the allowance at most


def test_a_batch_out_is_held_once_while_its_run_goes_on(bstudio):
    llm = bstudio.fresh(hold=True)
    ann, p = bstudio.guest("Cleo", allowance_usd=5.0)
    bid = bstudio.book(ann, text=RU_BOOK)
    assert start(ann, bid, 1.0).status_code == 202
    until(lambda: llm.sent)
    held = bstudio.ui.ledger.open_reservations()
    assert sum(r["usd"] for r in held) == pytest.approx(1.0) and len(held) == 2  # the run's cap, the batch inside it
    assert bstudio.ui.ledger.left(p) == pytest.approx(4.0)
    assert ann.post(f"/api/v2/books/{bid}/cast/run/cancel").status_code == 200
    run_state(ann, bid)
    [batch] = bstudio.ui.ledger.open_reservations()
    assert bstudio.ui.ledger.left(p) == pytest.approx(5.0 - batch["usd"])


@pytest.mark.parametrize("who", ["the sweep", "the next run"])
def test_a_lost_batch_gives_its_hold_back_and_charges_nothing(bstudio, who):
    calls, spent, _ = whole_run(bstudio)
    ann, bid, p, llm = stopped_mid_batch(bstudio)
    llm.gone.update(llm.sent)  # the provider lost it: nothing comes back, nothing is collected
    if who == "the sweep":
        bstudio.app, bstudio.owner = bstudio.make()  # through a restart too
        assert bstudio.app.state.batch_sweeper.sweep_once().lost == 1
        assert bstudio.ui.ledger.open_reservations() == [] and bstudio.ui.ledger.spent(p) == 0
        ann = v2jobs.TestClient(bstudio.app, base_url=v2jobs.BASE, cookies=ann.cookies, follow_redirects=False)
    assert bstudio.ui.ledger.spent(p) == 0  # the stopped run spent nothing; the lost batch is charged to nobody
    llm.go.set()
    assert start(ann, bid, 1.0).status_code == 202  # the lost work is not done: asked again, and paid for once
    st = run_state(ann, bid)
    assert st["state"] == "done" and len(llm.calls) > calls  # (a batch lost mid-run is asked again one at a time)
    assert bstudio.ui.ledger.open_reservations() == []
    assert v2_cast.load_run(bstudio.ui.data_dir, bid).get("batches") == {}
    assert 0 < bstudio.ui.ledger.spent(p) == pytest.approx(st["spent_total"])


def test_a_batch_held_by_a_stopped_run_is_kept_through_a_restart(bstudio):
    ann, bid, p, llm = stopped_mid_batch(bstudio)
    [held] = bstudio.ui.ledger.open_reservations()
    bstudio.app, bstudio.owner = bstudio.make()  # the studio restarts: what a dead job held goes back, not this
    assert [r["rid"] for r in bstudio.ui.ledger.open_reservations()] == [held["rid"]]
    llm.go.set()
    assert bstudio.app.state.batch_sweeper.sweep_once().collected == 1
    assert bstudio.ui.ledger.open_reservations() == [] and bstudio.ui.ledger.spent(p) > 0


def test_a_batch_that_costs_more_than_the_cap_is_charged_in_full_and_the_cap_shows_reached(bstudio, monkeypatch):
    logged = []
    monkeypatch.setattr(ml, "_log", lambda level, msg: logged.append((level, msg)))
    calls, spent, _ = whole_run(bstudio)
    llm = bstudio.fresh(dearer=1000)  # its replies are far longer than the estimate guessed
    ann, p = bstudio.guest("Cleo", allowance_usd=5.0)
    bid = bstudio.book(ann, text=RU_BOOK)
    assert start(ann, bid, spent).status_code == 202
    st = run_state(ann, bid)
    assert (st["state"], st["reason"]) == ("cancelled", "cost_cap"), st
    assert len(llm.sent) == 1 and len(llm.calls) < calls  # nothing more was sent after it
    paid = bstudio.ui.ledger.spent(p)
    assert paid > spent  # the true spend, past the cap: the provider billed it
    assert st["spent_total"] == pytest.approx(paid) and st["cap_reached"] is True
    assert st["spend_line"] == (f"Spent {money(paid, up=False)} of a {money(spent)} cap: the last batch finished "
                                "after the cap was reached")
    r = start(ann, bid, spent)
    assert r.status_code == 422 and r.json()["problems"][0]["code"] == "cap_reached"
    assert any(level == logging.WARNING and "Cleo" in msg and money(paid - spent) in msg for level, msg in logged)
    row = next(x for x in bstudio.owner.get("/api/v2/people", headers=OWNER).json() if x["id"] == p.id)
    assert row["cast_over_cap"] == pytest.approx(paid - spent)
    ann2, p2 = bstudio.guest("Dora", allowance_usd=5.0)
    bstudio.fresh()
    within = bstudio.book(ann2, text=RU_BOOK)
    start(ann2, within, 5.0)
    st = run_state(ann2, within)
    assert st["spend_line"] == f"Spent {money(st['spent_total'], up=False)} of a $5.00 cap"
    row = next(x for x in bstudio.owner.get("/api/v2/people", headers=OWNER).json() if x["id"] == p2.id)
    assert row["cast_over_cap"] == 0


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


def test_choosing_who_says_each_part_changes_their_readers_and_drops_the_place(studio):  # noqa: F811
    """Review L2: a place's parts are given their speakers together, so both of two wrong parts can be put right."""
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    quote = len(LINES[3][1][:LINES[3][1].index(" said")])
    r = ann.post(f"/api/v2/books/{bid}/cast/doubts", json={"chapter": 0, "b": 3, "speakers": [1, 2]})
    assert r.status_code == 200, r.text
    m = mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json")
    assert [(s.start, s.speaker) for s in m.chapters[0].spans if s.block == 3] == [(0, 1), (quote, 2)]
    assert m.chapters[0].review == []
    for bad in ({"chapter": 0, "b": 3, "speakers": [1]}, {"chapter": 0, "b": 3, "speakers": [1, 9]},
                {"chapter": 0, "b": 3, "speakers": [1, True]}, {"chapter": 0, "b": 3, "speakers": "1,2"},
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

