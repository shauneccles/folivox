"""Expression tags in the studio: the model suggester on the markup's own route, the v2 tag routes, tag clips."""
from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("starlette")
pytest.importorskip("httpx")
pytest.importorskip("multipart")
from starlette.testclient import TestClient  # noqa: E402

from folivox import config  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402

TOKEN = "t0ken"
ANGRY = '"I\'m not a serpent!" said Alice indignantly. "Let me alone!"'
TALE = ("Chapter 1\n\nAlice was beginning to get very tired of sitting by her sister on the bank.\n\n" + ANGRY +
        "\n\nThe Pigeon said nothing more.\n")


class ModelSays:
    """A markup language model: every window gets the same answer."""

    def __init__(self, reply: dict):
        self.reply, self.prompts = json.dumps(reply), []

    def complete(self, prompt, system=None, temperature=0.3):
        self.prompts.append(prompt)
        return self.reply

    complete_json = complete


@pytest.fixture
def classic(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    config.load.cache_clear()
    holder = {"llm": None, "asked": []}

    def llm(name):
        holder["asked"].append(name)
        return holder["llm"]

    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", render=lambda b, o, e: o.output,
                     services={"llm": llm})
    c = TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Folivox-Token": TOKEN})
    c.holder, c.data_dir = holder, tmp_path / "ui"
    yield c
    config.load.cache_clear()


def wait(c, bid):
    for _ in range(200):
        st = c.get(f"/api/books/{bid}/llm/status").json()
        if st["state"] != "running":
            return st
        time.sleep(0.05)
    raise AssertionError("the task did not finish")


def test_the_model_suggests_tags_through_the_markup_route_and_changes_no_audio(classic):
    bid = classic.post("/api/books", files={"file": ("tale.txt", TALE.encode(), "text/plain")}).json()["book_id"]
    blocks = classic.get(f"/api/books/{bid}/text?chapter=0").json()["blocks"]
    b = next(x["b"] for x in blocks if x["text"] == ANGRY)
    classic.holder["llm"] = ModelSays({"tags": {str(b): {"tag": "angry", "before": "I'm"}}})
    r = classic.post(f"/api/books/{bid}/llm/start", json={"task": "tags", "llm": "openrouter"})
    assert r.status_code == 202, r.text
    st = wait(classic, bid)
    assert st["state"] == "done" and st["stats"] == {"suggested": 1}, st
    assert classic.holder["asked"] == ["openrouter"]  # the provider the markup is asked with
    sent = "\n".join(classic.holder["llm"].prompts)
    assert "Let me alone" in sent and "very tired of sitting" not in sent  # only paragraphs with speech
    mk = classic.get(f"/api/books/{bid}/markup").json()
    ch = mk["chapters"]["0"]
    assert ch["marks"] == [] and ch["suggestions"] == [{"b": b, "at": 1, "tag": "angry", "by": "model",
                                                        "why": "before “I'm”"}]


# ---- v2: a reader's tags -------------------------------------------------------------------------------------------

from test_ui_clips import clips, synth  # noqa: E402, F401
from test_ui_v2_jobs import EN_VOICE, studio, until  # noqa: E402, F401

from folivox import markup as mk  # noqa: E402

V2_TALE = "Chapter 1\n\nAlice sat down on the bank.\n\n" + ANGRY + "\n\nThe Pigeon said nothing more.\n"


def tags_of(c, bid, engine="fish-s2", chapter=0):
    r = c.get(f"/api/v2/books/{bid}/tags?chapter={chapter}&engine={engine}")
    assert r.status_code == 200, r.text
    return r.json()


def act(c, bid, what, item):
    return c.post(f"/api/v2/books/{bid}/tags/{what}", json={k: item[k] for k in ("chapter", "b", "at", "tag")})


def test_a_reader_accepts_a_suggested_tag_and_the_render_reads_it(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=V2_TALE)
    assert tags_of(ann, bid)["items"] == []
    r = ann.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0})
    assert r.status_code == 200 and r.json() == {"added": 1}, r.text
    [item] = tags_of(ann, bid)["items"]
    assert (item["state"], item["tag"], item["by"], item["word"]) == ("suggested", "angry", "rules", "I'm")
    assert item["after"].startswith("I'm not a serpent!") and item["used_here"] is True
    assert act(ann, bid, "accept", item).status_code == 200
    [used] = tags_of(ann, bid)["items"]
    assert used["state"] == "used"
    e = studio.queued(ann, book=bid)  # one voice: the render still reads the tags a person accepted
    until(lambda: len(studio.renders.seen) == 1)
    studio.renders.go.set()
    m = mk.Markup.load(studio.renders.seen[0].markup)
    assert [(x.block, x.at, x.tag) for x in m.chapters[0].marks] == [(item["b"], item["at"], "angry")]
    assert e["id"]


TYPED = ("[whispering] And here... creeping through the bedroom undergrowth, [soft tone] our hunter finally spots the "
         "elusive pair of pants. [pause] [whispering] Gently now... one sudden move, and they'll bolt straight back "
         "into the laundry.")


@pytest.mark.parametrize("engine,acts", [
    ("fish-drama3", {"whispering": None, "soft tone": None, "pause": None}),  # as written, like Fish S2
    ("fish-s2", {"whispering": None, "soft tone": None, "pause": None}),
    ("cosyvoice3", {"whispering": False, "soft tone": False, "pause": False}),
    ("voxcpm2", {"whispering": False, "soft tone": False, "pause": False}),
])
def test_directions_typed_into_the_book_are_listed_with_what_the_reader_does_with_them(studio, engine, acts):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text="Chapter 1\n\n" + TYPED + "\n")
    items = tags_of(ann, bid, engine)["items"]
    assert [(i["state"], i["tag"]) for i in items] == [("typed", "whispering"), ("typed", "soft tone"),
                                                        ("typed", "pause"), ("typed", "whispering")]
    for i in items:  # False: left out; None: given as written; else the reader's own spelling
        want = acts[i["tag"]]
        assert i["used_here"] is (want is not False) and i["given"] == (want or None), i
        assert i["left_out"] == (None if want is not False else "reader")
    soft = items[1]
    assert (soft["before"], soft["word"]) == ("creeping through the bedroom undergrowth,", "our")
    assert soft["after"].startswith("our hunter finally spots")


@pytest.mark.parametrize("engine", ["fish-drama3", "fish-s2", "cosyvoice3", "voxcpm2"])
def test_a_paired_tag_typed_into_the_book_is_listed_as_given_to_drama3_and_left_out_elsewhere(studio, engine):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text="Chapter 1\n\n<whisper>Gently now</whisper>, one sudden move.\n")
    [item] = tags_of(ann, bid, engine)["items"]
    assert (item["state"], item["tag"], item["word"]) == ("typed", "<whisper>…</whisper>", "Gently")
    assert item["paired"] is True
    want = (True, None, None) if engine == "fish-drama3" else (False, "reader", None)  # owner's listening test
    assert (item["used_here"], item["left_out"], item["given"]) == want
    assert (item["before"], item["after"]) == ("", "Gently now, one sudden move.")  # no raw </whisper>


def test_nested_paired_tags_are_both_listed(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text="Chapter 1\n\nShe said <slow><whisper>Very slow</whisper></slow> then.\n")
    items = tags_of(ann, bid, "fish-drama3")["items"]
    assert [(i["tag"], i["word"], i["before"], i["after"]) for i in items] == [
        ("<slow>…</slow>", "Very", "She said", "Very slow then."),
        ("<whisper>…</whisper>", "Very", "She said", "Very slow then.")]


def test_a_typed_direction_says_it_is_left_out_in_a_poem_or_with_tags_off(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text="Chapter 1\n\n" + TYPED + "\n")
    assert {i["left_out"] for i in tags_of(ann, bid, "fish-s2")["items"]} == {None}

    def tags_off(m):
        m.expression_tags = False

    tags_routes.change_markup(studio.ui, bid, tags_off)
    items = tags_of(ann, bid, "fish-s2")["items"]
    assert [(i["used_here"], i["left_out"], i["given"]) for i in items] == [(False, "off", None)] * 4


def test_a_typed_direction_in_a_poem_is_left_out(studio, monkeypatch):  # noqa: F811
    from folivox.book import Block, BlockKind, Chapter
    from folivox.ui import tags_routes

    ann, _ = studio.guest()
    bid = studio.book(ann, text=V2_TALE)
    poem = Chapter("Verse", [Block(BlockKind.POEM, "[whispering] The owl and the pussycat\nwent to sea")])
    monkeypatch.setattr(tags_routes, "_chapter", lambda state, b, m, n, E: ([poem], poem, False))
    [item] = tags_of(ann, bid, "fish-drama3")["items"]
    assert (item["tag"], item["used_here"], item["left_out"], item["given"]) == ("whispering", False, "poem", None)


def test_dismissed_and_removed_tags_stay_gone(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=V2_TALE)
    ann.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0})
    [item] = tags_of(ann, bid)["items"]
    assert act(ann, bid, "dismiss", item).status_code == 200
    assert tags_of(ann, bid)["items"] == []
    assert ann.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0}).json() == {"added": 0}
    assert act(ann, bid, "accept", item).status_code == 404  # nothing left to accept
    assert ann.post(f"/api/v2/books/{bid}/tags/add", json={**{k: item[k] for k in ("chapter", "b", "at")},
                                                             "tag": "whisper"}).status_code == 200
    [mine] = tags_of(ann, bid)["items"]
    assert (mine["state"], mine["tag"], mine["by"]) == ("used", "whisper", "")
    assert act(ann, bid, "remove", mine).status_code == 200
    assert tags_of(ann, bid)["items"] == []


def test_a_tag_the_reader_does_not_use_says_so(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=V2_TALE)
    ann.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0})
    assert tags_of(ann, bid, engine="cosyvoice3")["items"][0]["used_here"] is False  # CosyVoice 3 has no "angry"
    assert tags_of(ann, bid, engine="fish-s2")["items"][0]["used_here"] is True
    item = tags_of(ann, bid)["items"][0]
    ann.post(f"/api/v2/books/{bid}/tags/add", json={"chapter": 0, "b": item["b"], "at": 5, "tag": "laughing"})
    laugh = next(i for i in tags_of(ann, bid, engine="cosyvoice3")["items"] if i["tag"] == "laughing")
    assert laugh["own_sound"] == "laughter"  # "CosyVoice 3 reads this as its own laughter sound."
    assert all(i["own_sound"] is None for i in tags_of(ann, bid, engine="fish-s2")["items"])


def test_tags_are_the_books_owners(studio):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    bid = studio.book(ann, text=V2_TALE)
    assert bob.get(f"/api/v2/books/{bid}/tags?chapter=0").status_code in (403, 404)
    assert bob.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0}).status_code in (403, 404)


def test_a_tag_is_heard_with_and_without(clips, synth):  # noqa: F811
    ann, _ = clips.guest()
    bid = clips.book(ann, text=V2_TALE)
    blocks = [i for i, line in enumerate(V2_TALE.split("\n\n")[1:]) if line.startswith('"I')]
    tone = {"chapter": 0, "b": blocks[0], "at": ANGRY.index("Let"), "tag": "laughing"}
    for with_tag in (True, False):
        r = ann.post("/api/v2/clips", json={"book_id": bid, "engine": "cosyvoice3", "voice": EN_VOICE,
                                            "tone": {**tone, "with": with_tag}})
        assert r.status_code == 200, r.text
    (_, _, heard_with), (_, _, heard_without) = synth.seen[-2:]
    assert "[laughter] Let me alone" in heard_with  # CosyVoice 3's own token, in front of its word
    assert "[" not in heard_without and "Let me alone" in heard_without


# ---- v2: the model suggester for each book's owner (Wave 2, A1) -----------------------------------------------------

import functools  # noqa: E402

import test_ui_v2_jobs as v2jobs  # noqa: E402

from folivox import markup_cost as mc  # noqa: E402
from folivox import tag_suggest as ts  # noqa: E402
from folivox.ui import tags_routes  # noqa: E402

SPEECH = ['"Let me alone!" said Alice.', '"I\'m a serpent!" said the Pigeon.', '"I\'m a little girl," said Alice.']
PLAIN = ["Alice sat down on the bank.", "The Pigeon said nothing more.", "The wood was very quiet."]


@pytest.fixture
def mstudio(tmp_path, monkeypatch, request):
    """The v2 studio with a fake markup model, priced as Claude Sonnet 5.5."""
    (tmp_path / "config.toml").write_text(
        '[providers]\nllm = "anthropic"\n[llm.anthropic]\nmodel = "claude-sonnet-5-5"\n')
    holder = {"llm": ModelSays({"tags": {}}), "asked": []}

    def llm(name):
        holder["asked"].append(name)
        return holder["llm"]

    monkeypatch.setattr(v2jobs, "create_app", functools.partial(create_app, services={"llm": llm}))
    s = request.getfixturevalue("studio")
    s.holder = holder
    return s


def angry_block(c, bid):
    return next(i for i, t in enumerate(V2_TALE.split("\n\n")[1:]) if t.startswith('"I'))


def model_state(c, bid, headers=None):
    for _ in range(200):
        st = c.get(f"/api/v2/books/{bid}/tags/model/state", headers=headers or {}).json()
        if st["state"] != "running":
            return st
        time.sleep(0.05)
    raise AssertionError("the model run did not finish")


def test_model_estimate_counts_only_speech():
    from folivox.book import Block, BlockKind, Chapter

    price = mc.price_of("anthropic", "claude-sonnet-5-5")
    mixed = [Chapter("One", [Block(BlockKind.PARAGRAPH, t) for pair in zip(PLAIN, SPEECH, strict=True) for t in pair])]
    spoken = [Chapter("One", [Block(BlockKind.PARAGRAPH, t) for t in SPEECH])]
    a = ts.model_estimate(mixed, "en", price, {0})
    assert a is not None and a > 0
    assert a == pytest.approx(ts.model_estimate(spoken, "en", price, {0}))
    assert ts.model_estimate(mixed, "en", price, {1}) == 0  # a chapter not asked for costs nothing
    assert ts.model_estimate(mixed, "en", None, {0}) is None  # the price is not known


def test_a_guest_runs_the_model_on_their_own_book(mstudio):
    ann, ann_p = mstudio.guest(allowance_usd=1.0)
    bid = mstudio.book(ann, text=V2_TALE)
    b = angry_block(ann, bid)
    mstudio.holder["llm"] = ModelSays({"tags": {str(b): {"tag": "angry", "before": "Let"}}})
    r = ann.get(f"/api/v2/books/{bid}/tags/model?chapter=0")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["label"] is None and got["why"] is None  # no model's name for a guest
    assert "Claude" not in r.text
    assert got["usd"] > 0 and got["left"] == pytest.approx(1.0)
    r = ann.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0})
    assert r.status_code == 202 and r.json() == {"state": "running"}, r.text
    st = model_state(ann, bid)
    assert st["state"] == "done" and st["stats"] == {"suggested": 1}, st
    [item] = tags_of(ann, bid)["items"]
    assert (item["by"], item["tag"], item["state"]) == ("model", "angry", "suggested")
    spent = mstudio.ui.ledger.spent(ann_p)
    assert 0 < spent <= tags_routes.ceil_cent(got["usd"]) + 1e-9


def test_model_tags_over_the_cap_spend_nothing(mstudio):
    ann, ann_p = mstudio.guest(allowance_usd=0.001)
    bid = mstudio.book(ann, text=V2_TALE)
    shown = ann.get(f"/api/v2/books/{bid}/tags/model?chapter=0").json()
    before = mstudio.ui.ledger.open_reservations(), mstudio.ui.ledger.spent(ann_p)
    r = ann.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0})
    assert r.status_code == 422, r.text
    [p] = r.json()["problems"]
    assert p["code"] == "over_cap"
    assert p["message"] == tags_routes.OVER_CAP.format(usd=tags_routes.money(shown["usd"]), left="$0.00")
    assert "Suggest tags still works, free, on this computer." in p["message"]
    assert mstudio.holder["llm"].prompts == []  # no model call
    assert (mstudio.ui.ledger.open_reservations(), mstudio.ui.ledger.spent(ann_p)) == before
    assert ann.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0}).status_code == 200  # the rules work


def test_the_studio_owner_gets_no_model_on_a_guests_book(mstudio):
    ann, ann_p = mstudio.guest()
    bid = mstudio.book(ann, text=V2_TALE)
    owner = mstudio.owner
    listed = owner.get(f"/api/v2/books/{bid}/tags?chapter=0", headers=v2jobs.OWNER).json()
    assert listed["person"] == {"id": ann_p.id, "name": "Ann"}  # whose book it is: the page hides the model button
    for r in (owner.get(f"/api/v2/books/{bid}/tags/model?chapter=0", headers=v2jobs.OWNER),
              owner.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0}, headers=v2jobs.OWNER)):
        assert r.status_code == 403 and r.json()["error"] == tags_routes.ONLY_BOOK_OWNER, r.text
    assert mstudio.holder["asked"] == []
    ann.post(f"/api/v2/books/{bid}/tags/suggest", json={"chapter": 0})
    [item] = tags_of(ann, bid)["items"]
    r = owner.post(f"/api/v2/books/{bid}/tags/accept", headers=v2jobs.OWNER,
                   json={k: item[k] for k in ("chapter", "b", "at", "tag")})
    assert r.status_code == 200, r.text


def test_the_owner_runs_the_model_on_their_own_book_with_no_allowance(mstudio):
    bid = mstudio.book(mstudio.owner, headers=v2jobs.OWNER, text=V2_TALE)
    got = mstudio.owner.get(f"/api/v2/books/{bid}/tags/model?chapter=0", headers=v2jobs.OWNER).json()
    assert got["left"] is None and got["usd"] > 0
    assert got["label"] == "Claude Sonnet 5.5"  # the owner reads which model it is
    r = mstudio.owner.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0}, headers=v2jobs.OWNER)
    assert r.status_code == 202, r.text
    assert model_state(mstudio.owner, bid, v2jobs.OWNER)["state"] == "done"
    assert mstudio.ui.ledger.open_reservations() == []  # the owner's run is not paid from an allowance


MODEL_ROUTES = [("GET", "?chapter=0"), ("POST", ""), ("GET", "/state"), ("POST", "/cancel")]


@pytest.mark.parametrize("method,suffix", MODEL_ROUTES)
def test_route_matrix_model_tags(mstudio, method, suffix):
    ann, _ = mstudio.guest()
    bob, _ = mstudio.guest("Bob")
    bid = mstudio.book(ann, text=V2_TALE)
    body = {"chapter": 0} if method == "POST" else None
    r = bob.request(method, f"/api/v2/books/{bid}/tags/model{suffix}", json=body)
    assert r.status_code == 404, r.text
    assert mstudio.holder["asked"] == []


# ---- v2: finding a line, each reader's tag list (Wave 2, A3) -------------------------------------------------------

ALICE = ("Chapter 1\n\nAlice was beginning to get very tired of sitting by her sister on the bank, and of having "
         "nothing to do: once or twice she had peeped into the book her sister was reading, but it had no pictures "
         "or conversations in it, \u201cand what is the use of a book,\u201d thought Alice \u201cwithout pictures or "
         "conversations?\u201d\n\nSo she was considering in her own mind (as well as she could, for the hot day "
         "made her feel very sleepy and stupid), whether the pleasure of making a daisy-chain would be worth the "
         "trouble of getting up and picking the daisies, when suddenly a White Rabbit with pink eyes ran close by "
         "her.\n")


def test_vocabulary_route(studio):  # noqa: F811
    ann, _ = studio.guest()
    r = ann.get("/api/v2/tags/vocabulary?engine=cosyvoice3")
    assert r.status_code == 200 and r.json()["free"] is False
    assert ann.get("/api/v2/tags/vocabulary?engine=fish-s2").json()["free"] is True


def test_lines_find_a_sentence_and_its_word_offsets(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=ALICE)
    r = ann.get(f"/api/v2/books/{bid}/tags/lines", params={"chapter": 0, "q": "Very  SLEEPY"})
    assert r.status_code == 200, r.text
    [line] = r.json()["lines"]
    assert line["text"].startswith("So she was considering") and "made her feel very sleepy and stupid" in line["text"]
    block = ALICE.split("\n\n")[1:][line["b"]]
    assert block[line["start"]:].startswith("So she was")
    hers = [w for w in line["words"] if w["word"] == "her"]
    assert len(hers) == 3
    at = next(w["at"] for w in hers if block[w["at"]:].startswith("her feel"))
    r = ann.post(f"/api/v2/books/{bid}/tags/add", json={"chapter": 0, "b": line["b"], "at": at, "tag": "sad",
                                                         "engine": "fish-s2"})
    assert r.status_code == 200, r.text
    [item] = tags_of(ann, bid)["items"]
    assert item["word"] == "her" and item["after"].startswith("her feel very sleepy")
    assert ann.get(f"/api/v2/books/{bid}/tags/lines", params={"chapter": 0, "q": "a"}).json() == {"lines": []}
    assert len(ann.get(f"/api/v2/books/{bid}/tags/lines", params={"chapter": 0, "q": "her"}).json()["lines"]) == 2


def test_lines_are_the_books_owners(studio):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    bid = studio.book(ann, text=ALICE)
    assert bob.get(f"/api/v2/books/{bid}/tags/lines", params={"chapter": 0, "q": "sleepy"}).status_code == 404


def test_free_words_only_on_fish_s2(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=V2_TALE)
    b = next(i for i, x in enumerate(V2_TALE.split("\n\n")[1:]) if x.startswith('"I'))
    place = {"chapter": 0, "b": b, "at": 1, "tag": "speaking slowly, half asleep"}
    r = ann.post(f"/api/v2/books/{bid}/tags/add", json={**place, "engine": "cosyvoice3"})
    assert r.status_code == 400 and r.json()["error"] == tags_routes.NOT_FREE
    assert ann.post(f"/api/v2/books/{bid}/tags/add", json={**place, "engine": "fish-s2"}).status_code == 200
    assert ann.post(f"/api/v2/books/{bid}/tags/add", json={**place, "tag": "sigh", "at": 5,
                                                            "engine": "cosyvoice3"}).status_code == 200


def test_a_tag_over_80_characters_is_refused(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=V2_TALE)
    b = next(i for i, x in enumerate(V2_TALE.split("\n\n")[1:]) if x.startswith('"I'))
    r = ann.post(f"/api/v2/books/{bid}/tags/add", json={"chapter": 0, "b": b, "at": 1, "tag": "x" * 81,
                                                         "engine": "fish-s2"})
    assert r.status_code == 400



class Blocking(ModelSays):
    """A markup model that answers only once told to."""

    def __init__(self, reply: dict):
        super().__init__(reply)
        import threading

        self.entered, self.go = threading.Event(), threading.Event()

    def complete(self, prompt, system=None, temperature=0.3):
        self.entered.set()
        assert self.go.wait(20)
        return super().complete(prompt, system, temperature)

    complete_json = complete


def test_edits_made_while_the_model_runs_are_kept(mstudio):
    """Review I4: the model's suggestions join the tags as they are when it ends; a tag added meanwhile stays."""
    ann, _ = mstudio.guest(allowance_usd=1.0)
    bid = mstudio.book(ann, text=V2_TALE)
    b = angry_block(ann, bid)
    mstudio.holder["llm"] = m = Blocking({"tags": {str(b): {"tag": "angry", "before": "Let"}}})
    assert ann.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0}).status_code == 202
    assert m.entered.wait(20)
    r = ann.post(f"/api/v2/books/{bid}/tags/add", json={"chapter": 0, "b": 0, "at": 0, "tag": "whisper",
                                                           "engine": "fish-s2"})
    assert r.status_code == 200, r.text
    m.go.set()
    assert model_state(ann, bid)["state"] == "done"
    got = {(i["tag"], i["by"], i["state"]) for i in tags_of(ann, bid)["items"]}
    assert ("whisper", "", "used") in got and ("angry", "model", "suggested") in got, got


def test_one_model_run_at_a_time_and_one_reservation(mstudio):
    """Review I4: the busy check and the start are one step: a second start while one runs is refused, and holds
    nothing."""
    from folivox import markup_cost as mc
    from folivox.ui import markup_routes

    ann, ann_p = mstudio.guest(allowance_usd=1.0)
    bid = mstudio.book(ann, text=V2_TALE)
    mstudio.holder["llm"] = m = Blocking({"tags": {}})
    assert ann.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0}).status_code == 202
    assert m.entered.wait(20)
    with pytest.raises(markup_routes.Busy):
        markup_routes.run_tags(mstudio.ui, bid, {0}, m, "claude-sonnet-5-5", mc.Budget(None, None))
    r = ann.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0})
    assert r.status_code == 409, r.text
    assert len(mstudio.ui.ledger.open_reservations()) == 1
    m.go.set()
    assert model_state(ann, bid)["state"] == "done"


def test_a_model_run_that_cannot_start_holds_nothing(mstudio, monkeypatch):
    """Review M12: a start that fails before its thread runs gives the reservation back."""
    from folivox.ui import markup_routes

    ann, ann_p = mstudio.guest(allowance_usd=1.0)
    bid = mstudio.book(ann, text=V2_TALE)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(markup_routes, "run_tags", broken)
    with pytest.raises(OSError):
        ann.post(f"/api/v2/books/{bid}/tags/model", json={"chapter": 0})
    assert mstudio.ui.ledger.open_reservations() == []


PARTS_TEXT = """PART ONE

CHAPTER 1

Once there was a fox who lived by the river and watched the boats.

CHAPTER 2

The fox went to the town and saw the market and its people.

PART TWO

CHAPTER 3

At the end the fox came home again and slept.
"""


def test_tags_follow_the_saved_split(studio):  # noqa: F811
    from folivox import markup as mk

    ann, _ = studio.guest()
    bid = studio.book(ann, text=PARTS_TEXT)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    r = ann.post(f"/api/v2/books/{bid}/tags/add", json={"chapter": 0, "b": 0, "at": 0, "tag": "whisper"})
    assert r.status_code == 200, r.text
    saved = mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json")
    assert saved.depth == 1
    first = studio.ui.book(bid)["book"].chapters(1)[0]
    assert saved.chapters[0].sig == mk.chapter_sig(first)
