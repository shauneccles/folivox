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
