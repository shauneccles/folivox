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


MYSTERY = ("Then, as the dark came, we spoke of Zarathustra. " * 5) + ("And we came to Golgotha. " * 2) + \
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
    assert got["words"] == [{"word": "Zarathustra", "count": 5, "say": "", "from": None, "heard": False},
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


def test_an_unknown_reader_has_no_price_and_hides_nothing(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    got = listed(ann, paste(ann, lecture(MYSTERY)), "?engine=a-reader-long-gone")
    assert got["clip_usd"] is None and [r["word"] for r in got["words"]] == ["Zarathustra", "Golgotha"]


def test_your_word_is_used_by_every_book_and_the_book_wins(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    b1, b2 = paste(ann, lecture(MYSTERY)), paste(ann, lecture(MYSTERY, 331))
    ui = app.state.ui
    r = put(ann, b1, "Zarathustra", "Zah-rah-thoos-trah", "yours")
    assert r.status_code == 200 and r.json()["warnings"] == []
    assert row(ann, b2, "Zarathustra") == {"word": "Zarathustra", "count": 5, "say": "Zah-rah-thoos-trah", "from": "yours",
                                       "heard": False}
    assert put(ann, b2, "Zarathustra", "Ar-i-man", "book").json()["from"] == "book"
    assert (row(ann, b2, "Zarathustra")["from"], row(ann, b2, "Zarathustra")["say"]) == ("book", "Ar-i-man")
    assert row(ann, b1, "Zarathustra")["say"] == "Zah-rah-thoos-trah"
    opts = ui.core.build_options({"book_id": b2, "voice": EN_VOICE, "options": {}}, ui.book(b2), "render")
    assert opts.pronounce == (words.person_file(ui.data_dir, ann_p.id), words.book_file(ui.data_dir, b2))


def test_a_word_picked_by_ear_shows_its_respelling_and_a_typed_edit_drops_the_sound(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    file = words.book_file(app.state.ui.data_dir, bid)
    r = ann.put(f"/api/v2/books/{bid}/words/Zarathustra",
                json={"say": "zar-uh-thoo-struh", "phonemes": "Z AE2 R AH0 TH UW1 S T R AH0", "scope": "book"})
    assert r.status_code == 200, r.text
    assert r.json()["say"] == "zar-uh-thoo-struh" and r.json()["tuned"] is True
    assert r.json()["phonemes"] == "Z AE2 R AH0 TH UW1 S T R AH0"  # hidden: the sheet plays the word as saved
    assert r.json()["loud"] == "thoo"  # for "loud on thoo" when a choice has the same respelling
    assert "Zarathustra = /Z AE2 R AH0 TH UW1 S T R AH0/ | zar-uh-thoo-struh" in file.read_text("utf-8")
    assert row(ann, bid, "Zarathustra")["say"] == "zar-uh-thoo-struh"
    assert put(ann, bid, "Zarathustra", "zar-uh-thoos-truh", "book").status_code == 200
    assert "Zarathustra = zar-uh-thoos-truh\n" in file.read_text("utf-8")
    assert "tuned" not in row(ann, bid, "Zarathustra") and "phonemes" not in row(ann, bid, "Zarathustra")


def test_a_word_set_by_sound_alone_never_shows_its_phonemes(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    file = words.book_file(app.state.ui.data_dir, bid)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("Zarathustra = /Z AE2 R AH0 TH UW1 S T R AH0/\n",
                    "utf-8")
    got = row(ann, bid, "Zarathustra")
    assert got["say"] == "" and got["by_sound"] is True and got["tuned"] is True
    assert got["phonemes"] == "Z AE2 R AH0 TH UW1 S T R AH0"  # hidden: the sheet and ▶ play it by its sound


def test_a_long_name_picked_by_ear_round_trips_through_download_and_load(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    sounds = "N EH2 B Y AH0 K AH0 D N EH1 Z ER0 AH0 S T R AH0 T AH0 S"  # 7 syllables
    say = "neb-yuh-kuhd-nez-er-uh-struh-tuhs"
    r = ann.put(f"/api/v2/books/{bid}/words/Nebuchadnezzarastratus",
                json={"say": say, "phonemes": sounds, "scope": "book"})
    assert r.status_code == 200, r.text
    file = words.book_file(app.state.ui.data_dir, bid)
    (got,) = [x for x in words.listed(file) if x.word == "Nebuchadnezzarastratus"]
    assert got.say == f"/{sounds}/ | {say}" and len(got.say) > words.SAY_LIMIT
    rows, refused = words.read_import(words.to_csv([got]).encode("utf-8"))
    assert refused == [] and rows[0].say == got.say


def test_a_respelling_cannot_carry_a_readers_control_tag():
    for bad in ("x | <|phoneme_start|>K<|phoneme_end|>", "zar<|"):
        with pytest.raises(words.WordError):
            words.check_say("Zarathustra", bad)


def test_a_save_by_ear_is_checked_like_a_typed_one(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    bad = ann.put(f"/api/v2/books/{bid}/words/Zarathustra", json={"say": "zar", "phonemes": "Z XX", "scope": "book"})
    assert bad.status_code == 400 and "XX" in bad.text
    long = ann.put(f"/api/v2/books/{bid}/words/Zarathustra",
                   json={"say": "zar", "phonemes": " ".join(["Z AE1"] * 40), "scope": "book"})
    assert long.status_code == 400
    # the respelling has the limit it always had; the sounds have their own
    ok = ann.put(f"/api/v2/books/{bid}/words/Zarathustra",
                 json={"say": "zar-uh-thoo-struh", "phonemes": " ".join(["Z AE1"] * 8), "scope": "book"})
    assert ok.status_code == 200, ok.text


def test_a_render_reads_the_book_owners_lists_whoever_makes_it(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    ui = app.state.ui
    assert put(ann, bid, "Zarathustra", "Zah-rah-thoos-trah", "yours").status_code == 200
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
    f.write_text("# notes\nKvothe = Quothe\nZarathustra = X\nzarathustra = Y\n", encoding="utf-8")
    assert put(ann, bid, "Zarathustra", "Zah-rah-thoos-trah", "book").status_code == 200
    assert f.read_text(encoding="utf-8") == "# notes\nKvothe = Quothe\nZarathustra = Zah-rah-thoos-trah\n"
    assert put(ann, bid, "Zarathustra", "", "book").status_code == 200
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
    assert r.json() == {"word": "Zorblat", "count": 0, "say": "", "from": None, "heard": False, "warnings": [],
                        "remake": None}  # no book of hers reads it: nothing to make again


def test_a_listed_word_the_finder_missed_counts_its_matches(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    assert put(ann, bid, "quiet", "kwy-et", "book").json()["count"] == 330


@pytest.mark.parametrize("word,say,scope,error", [
    ("%20", "x", "yours", words.WORD_EMPTY),
    ("a" * 61, "x", "yours", words.WORD_TOO_LONG),
    ("a=b", "x", "yours", words.WORD_BAD),
    ("Zarathustra", "/K W", "yours", "phonemes need a closing «/»"),
    ("Zarathustra", "x # y", "yours", words.SAY_BAD),
    ("Zarathustra", "x" * 61, "yours", words.SAY_TOO_LONG),
    ("Zarathustra", "x", "all", words.SCOPE_BAD),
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
    r = put(ann, bid, "Zarathustra", "Zah-rah-thoos-trah", "book")
    assert r.status_code == 400 and r.json() == {"error": "The pronunciations are longer than 10 characters"}
    assert not words.book_file(app.state.ui.data_dir, bid).exists()


def test_heard_words_are_kept_with_the_book_and_go_with_it(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY))
    ui = app.state.ui
    assert put(ann, bid, "Lucifer", "Loo-si-fer", "yours").status_code == 200
    words.mark_heard(ui.data_dir, bid, "Zarathustra")
    got = listed(ann, bid)["words"]
    # unchecked first though it is used less; Lucifer has a say, so it follows
    assert [(r["word"], r["heard"]) for r in got] == [("Golgotha", False), ("Zarathustra", True), ("Lucifer", False)]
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


def test_a_listed_word_shows_only_in_a_book_that_uses_it(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = paste(ann, lecture(MYSTERY + "Kvothe's road ran to Saint-Malo. "))
    ui = app.state.ui
    for word, say, scope in (("Zorblat", "Zor-blat", "yours"), ("Kvothe", "Quothe", "yours"),
                             ("Lucifer", "Loo-si-fer", "book"), ("Narnia", "Nar-nee-a", "book"),
                             ("Saint-Malo", "San Ma-lo", "yours"), ("hill*", "hil", "yours"),
                             ("Mont Blanc", "Mon Blon", "yours")):
        saved = put(ann, bid, word, say, scope).json()
        assert (saved["word"], saved["say"], saved["from"]) == (word, say, scope)  # a save answers its row
    got = listed(ann, bid)
    assert {r["word"]: r["count"] for r in got["words"] if r["from"]} == {
        "Kvothe": 1, "Lucifer": 1, "Saint-Malo": 1, "hill*": 330}
    assert got["more"] == 0 and len(got["words"]) == 6  # with Zarathustra and Golgotha: the heading counts these
    export = ann.get("/api/v2/words/export?format=csv").text
    assert "Zorblat" in export and "Mont Blanc" in export  # the whole list still goes with the person
    opts = ui.core.build_options({"book_id": bid, "voice": EN_VOICE, "options": {}}, ui.book(bid), "render")
    assert opts.pronounce == (words.person_file(ui.data_dir, ann_p.id), words.book_file(ui.data_dir, bid))


def test_a_book_is_counted_once_per_version_and_a_few_books_are_kept(tmp_path, monkeypatch):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    built = []
    real = words._index
    monkeypatch.setattr(words, "_index", lambda book, stamp: built.append(stamp) or real(book, stamp))
    monkeypatch.setattr(words, "_books", words._Books(cap=2))
    b1, b2, b3 = (paste(ann, lecture(MYSTERY, pad)) for pad in (330, 331, 332))
    assert put(ann, b1, "quiet", "kwy-et", "yours").json()["count"] == 330
    assert put(ann, b1, "soul", "sole", "yours").json()["count"] == 330  # the list changed: the book is not read again
    assert listed(ann, b1)["words"] and len(built) == 1
    listed(ann, b2)
    listed(ann, b3)
    assert len(built) == 3
    listed(ann, b1)  # the oldest of three went
    assert len(built) == 4
    path = app.state.ui.book(b1)["path"]
    later = path.stat().st_mtime + 1
    os.utime(path, (later, later))
    listed(ann, b1)  # a new version of the book is read again
    assert len(built) == 5


def test_a_long_list_on_a_long_book_loads_in_under_2_s(tmp_path):
    import random
    import time

    rng = random.Random(7)
    syll = ["ka", "ri", "mo", "zu", "te", "va", "lo", "ni", "sha", "dre", "qua", "fen"]

    def coined():
        return "".join(rng.choice(syll) for _ in range(4)).capitalize()
    listed_words = sorted({coined() for _ in range(5000)})[:3000]
    lines = [f"{w} = {w.lower()}-a" for w in listed_words[:2900]]  # one word each, then two words, then wildcards
    lines += [f"{w} Vale = x-a" for w in listed_words[2900:2950]] + [f"{w}* = y-a" for w in listed_words[2950:]]
    used = listed_words[:2900:60] + [f"{listed_words[2940]} Vale", f"{listed_words[2970]}*"]  # 51 are in the book
    told = [w.rstrip("*") + ("ish" if w.endswith("*") else "") for w in used]
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    f = words.person_file(app.state.ui.data_dir, ann_p.id)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    story = "".join(f"On the way we met {w} by the old road. " for w in told)
    bid = paste(ann, lecture(story, pad=12_200))
    assert app.state.ui.book(bid)["book"].chars > 1_000_000
    began = time.monotonic()
    got = listed(ann, bid, "?all=1")
    took = time.monotonic() - began
    print(f"3,000-word list, {app.state.ui.book(bid)['book'].chars} characters: {took:.2f} s")
    assert took < 2.0
    assert {r["word"]: r["count"] for r in got["words"] if r["from"] == "yours"} == dict.fromkeys(used, 1)


def test_a_listed_word_the_phoneme_check_flagged_comes_first_with_its_fragments(tmp_path):
    """A render's phoneme check (folivox.qa.phonemes) flags a fragment; Words to check shows the word first, with
    the chapter and fragment to listen to, and the job and take to play it from."""
    from folivox.journal import Journal, Take
    from folivox.qa.phonemes import Flag
    from folivox.text.chunk import Chunk
    from folivox.ui.jobs import Job

    app, c = make(tmp_path)
    bid = paste(c, lecture(MYSTERY), OWNER)
    assert put(c, bid, "Golgotha", "Gol-go-tha", "book", OWNER).status_code == 200
    ui = app.state.ui
    opts = ui.core.build_options({"book_id": bid, "voice": EN_VOICE, "options": {}}, ui.book(bid), "render")
    opts.work_dir = tmp_path / "work"
    j = Journal(opts.work_dir)
    j.set_plan([("One", [Chunk(0, "And we came to Gol-go-tha.", "And we came to Gol-go-tha.", 0.3, "p"),
                         Chunk(1, "Then, as the dark came.", "Then, as the dark came.", 0.3, "p")])], "v", "s")
    key = j.chunks()[0].key
    j.audio_path(key).write_bytes(b"x")
    j.record(Take(key, 1.0, 0.0, "and we came to golgotha", 1, 1.0))
    j.flag_words(key, [Flag("Golgotha", "Gol-go-tha", -1.6, 0.6, 1.2)])
    j.close()
    job = Job("render", bid, opts)
    ui.manager.jobs[job.id] = job
    got = listed(c, bid, "", OWNER)["words"]
    assert got[0]["word"] == "Golgotha"
    assert got[0]["listen"] == [{"job": job.id, "key": key, "chapter": 1, "fragment": 1, "score": -1.6,
                                  "entry": None, "title": None}]
    assert all("listen" not in r for r in got[1:])
    # the render's queue entry names it: the row's Listen pill opens that render's places (Wave 2)
    from types import SimpleNamespace
    kept = SimpleNamespace(id="e1", job_id=job.id, label="The Mystery", book_id=bid, created=0.0, payload={})
    entries = ui.queue.entries
    ui.queue.entries = lambda pid=None: [kept, *entries(pid)]
    got = listed(c, bid, "", OWNER)["words"]
    assert got[0]["listen"][0]["entry"] == "e1" and got[0]["listen"][0]["title"] == "The Mystery"
    ui.queue.entries = entries
    j = Journal(opts.work_dir)
    j.flag_words(key, [])  # the fragment rendered again and heard right
    j.close()
    assert all("listen" not in r for r in listed(c, bid, "", OWNER)["words"])
