"""The word lists: a person's and a book's, the names a book needs, and the two routes the section reads."""
from __future__ import annotations

import os

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from starlette.testclient import TestClient  # noqa: E402

from folivox import voices as catalog  # noqa: E402
from folivox.text import names  # noqa: E402
from folivox.ui import words  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
OWNER = {"X-Folivox-Token": TOKEN}
EN_VOICE = next(v.id for v in catalog.bundled() if v.lang == "en")
FILLER = "The quiet soul went on along the old road and the evening light fell on the hills. "


def lecture(extra: str = "", pad: int = 330) -> str:
    """About 30k characters of plain English with the given sentences spread through it."""
    return (FILLER * pad) + extra


MYSTERY = ("Then, as the dark came, we spoke of Ahriman. " * 5) + ("And we came to Golgotha. " * 2) + \
    "Once more it was said of Lucifer that he fell. "
TWICE = ["Aldric", "Bretton", "Cardiv", "Dorrin", "Eskel", "Falkor", "Garvik", "Halden", "Ismar", "Jorvik", "Kellan",
         "Lorcan", "Marrow", "Norrin"]


def make(tmp_path):
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                     render=lambda b, o, e: o.output)
    return app, TestClient(app, base_url=BASE, follow_redirects=False)


def guest_client(app, name):
    person, code = app.state.ui.people.invite(name)
    c = TestClient(app, base_url=BASE, follow_redirects=False)
    assert c.post(f"/join/{code}").status_code == 303
    return c, person


def paste(c, text, headers=None) -> str:
    r = c.post("/api/v2/books/text", json={"title": "Lecture", "text": text}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()["book_id"]


def listed(c, bid, query="", headers=None):
    r = c.get(f"/api/v2/books/{bid}/words{query}", headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def row(c, bid, word, headers=None):
    return next(r for r in listed(c, bid, "?all=1", headers)["words"] if r["word"] == word)


def put(c, bid, word, say, scope, headers=None):
    return c.put(f"/api/v2/books/{bid}/words/{word}", json={"say": say, "scope": scope}, headers=headers or {})


def test_the_names_a_book_needs_are_listed_when_it_opens(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    got = listed(ann, paste(ann, lecture(MYSTERY)))
    assert got["more"] == 0 and got["lang"] == "en" and got["clip_usd"] == 0
    assert got["words"] == [{"word": "Ahriman", "count": 5, "say": "", "from": None, "heard": False},
                            {"word": "Golgotha", "count": 2, "say": "", "from": None, "heard": False}]


def test_twelve_are_shown_then_the_rest_on_asking(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture("".join(f"So we met {n} there and {n} again. " for n in TWICE)))
    got = listed(ann, bid)
    assert (len(got["words"]), got["more"]) == (12, 2)
    got = listed(ann, bid, "?all=1")
    assert (len(got["words"]), got["more"]) == (14, 0)


def test_a_paid_reader_names_the_price_of_a_clip(tmp_path, monkeypatch):
    from folivox.tts import cost

    seen = []
    monkeypatch.setattr(cost, "estimate_with", lambda *a: seen.append(a) or {"usd": 0.002})
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    assert listed(ann, bid, "?engine=openai")["clip_usd"] == 0.002
    assert seen == [("openai", 20, {"takes": 1, "qa": False})]
    assert listed(ann, bid, "?engine=cosyvoice3")["clip_usd"] == 0


def test_your_word_is_used_by_every_book_and_the_book_wins(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    b1, b2 = paste(ann, lecture(MYSTERY)), paste(ann, lecture(MYSTERY, 331))
    ui = app.state.ui
    r = put(ann, b1, "Ahriman", "Ah-ree-mahn", "yours")
    assert r.status_code == 200 and r.json()["warnings"] == []
    assert row(ann, b2, "Ahriman") == {"word": "Ahriman", "count": 5, "say": "Ah-ree-mahn", "from": "yours",
                                       "heard": False}
    assert put(ann, b2, "Ahriman", "Ar-i-man", "book").json()["from"] == "book"
    assert (row(ann, b2, "Ahriman")["from"], row(ann, b2, "Ahriman")["say"]) == ("book", "Ar-i-man")
    assert row(ann, b1, "Ahriman")["say"] == "Ah-ree-mahn"
    opts = ui.core.build_options({"book_id": b2, "voice": EN_VOICE, "options": {}}, ui.book(b2), "render")
    assert opts.pronounce == (words.person_file(ui.data_dir, ann_p.id), words.book_file(ui.data_dir, b2))


def test_a_render_reads_the_book_owners_lists_whoever_makes_it(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    ui = app.state.ui
    assert put(ann, bid, "Ahriman", "Ah-ree-mahn", "yours").status_code == 200
    mine = words.person_file(ui.data_dir, "owner")
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_text("Golgotha = Gol-go-tha\n", encoding="utf-8")
    opts = ui.core.build_options({"book_id": bid, "voice": EN_VOICE, "options": {}}, ui.book(bid), "render")
    assert opts.pronounce == (words.person_file(ui.data_dir, ann_p.id),)  # Ann's file, not the owner's
    assert words.lexicon_files(ui.data_dir, "owner", bid) == (mine,)


def test_a_save_keeps_every_other_line_and_comment(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    f = words.book_file(app.state.ui.data_dir, bid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# notes\nKvothe = Quothe\nAhriman = X\nahriman = Y\n", encoding="utf-8")
    assert put(ann, bid, "Ahriman", "Ah-ree-mahn", "book").status_code == 200
    assert f.read_text(encoding="utf-8") == "# notes\nKvothe = Quothe\nAhriman = Ah-ree-mahn\n"
    assert put(ann, bid, "Ahriman", "", "book").status_code == 200
    assert f.read_text(encoding="utf-8") == "# notes\nKvothe = Quothe\n"
    f.write_text("\n\nKvothe = Quothe\n", encoding="utf-8")
    assert put(ann, bid, "Kvothe", "", "book").status_code == 200
    assert not f.exists()  # a file left with nothing but blank lines is deleted


def test_removing_a_word_that_was_never_listed_answers_a_zero_row(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    r = put(ann, bid, "Zorblat", "", "yours")
    assert r.status_code == 200
    assert r.json() == {"word": "Zorblat", "count": 0, "say": "", "from": None, "heard": False, "warnings": []}


def test_a_listed_word_the_finder_missed_counts_its_matches(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    assert put(ann, bid, "quiet", "kwy-et", "book").json()["count"] == 330


@pytest.mark.parametrize("word,say,scope,error", [
    ("%20", "x", "yours", words.WORD_EMPTY),
    ("a" * 61, "x", "yours", words.WORD_TOO_LONG),
    ("a=b", "x", "yours", words.WORD_BAD),
    ("Ahriman", "/K W", "yours", "phonemes need a closing «/»"),
    ("Ahriman", "x # y", "yours", words.SAY_BAD),
    ("Ahriman", "x" * 61, "yours", words.SAY_TOO_LONG),
    ("Ahriman", "x", "all", words.SCOPE_BAD),
])
def test_refused_words_and_values_change_nothing(tmp_path, word, say, scope, error):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    ui = app.state.ui
    before = {f: f.read_bytes() for f in (words.person_file(ui.data_dir, ann_p.id), words.book_file(ui.data_dir, bid))
              if f.exists()}
    r = put(ann, bid, word, say, scope)
    assert r.status_code == 400 and r.json() == {"error": error}
    for f in (words.person_file(ui.data_dir, ann_p.id), words.book_file(ui.data_dir, bid)):
        assert (f.read_bytes() if f.exists() else None) == before.get(f)


def test_a_list_that_would_pass_the_limit_is_refused(tmp_path, monkeypatch):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    monkeypatch.setattr(words, "PRONOUNCE_LIMIT", 10)
    r = put(ann, bid, "Ahriman", "Ah-ree-mahn", "book")
    assert r.status_code == 400 and r.json() == {"error": "The pronunciations are longer than 10 characters"}
    assert not words.book_file(app.state.ui.data_dir, bid).exists()


def test_heard_words_are_kept_with_the_book_and_go_with_it(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    ui = app.state.ui
    assert put(ann, bid, "Kvothe", "Quothe", "yours").status_code == 200
    words.mark_heard(ui.data_dir, bid, "Ahriman")
    got = listed(ann, bid)["words"]
    # unchecked first though it is used less; Kvothe has a say, so it follows
    assert [(r["word"], r["heard"]) for r in got] == [("Golgotha", False), ("Ahriman", True), ("Kvothe", False)]
    assert words.heard_file(ui.data_dir, bid).is_file()
    assert ann.delete(f"/api/v2/books/{bid}").status_code == 200
    assert not words.heard_file(ui.data_dir, bid).exists()
    assert words.person_file(ui.data_dir, ann_p.id).is_file()


def test_the_name_finder_runs_once_per_book_version(tmp_path, monkeypatch):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    entry = app.state.ui.book(bid)
    calls = []
    real = names.candidates
    monkeypatch.setattr(names, "candidates", lambda *a, **k: calls.append(1) or real(*a, **k))
    finder = words.Names()
    first = finder.of(bid, entry["path"], entry["book"])
    assert finder.of(bid, entry["path"], entry["book"]) is first and len(calls) == 1
    later = entry["path"].stat().st_mtime + 1
    os.utime(entry["path"], (later, later))
    finder.of(bid, entry["path"], entry["book"])
    assert len(calls) == 2


def test_a_mark_and_a_save_at_once_lose_nothing(tmp_path):
    import threading

    f = tmp_path / "list.txt"
    threads = [threading.Thread(target=words.set_entry, args=(f, f"Word{i}", f"say{i}")) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(f.read_text(encoding="utf-8").splitlines()) == 20
