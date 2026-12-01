"""Taking a person's words with them: the list as CSV or W3C PLS, and a file loaded back into a list."""
from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")

from folivox.ui import words  # noqa: E402
from folivox.ui.v2_routes import OWNERS_ONLY  # noqa: E402
from tests.test_ui_words import OWNER, guest_client, make, paste  # noqa: E402

PLS = "{http://www.w3.org/2005/01/pronunciation-lexicon}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
ANN_LIST = ("# mine\nZarathustra = Zah-rah-thoos-trah  # from the Golgotha lecture\nKvothe = /K W OW1 TH/ | Quothe\n"
            "Tolkien* = Tolkeen\n")
GERMAN = "Der alte Mann ging langsam durch den dunklen Wald und dachte an die Zeit, die verging. " * 400


def write_list(app, pid, text):
    f = words.person_file(app.state.ui.data_dir, pid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return f


def ann_with_list(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    write_list(app, ann_p.id, ANN_LIST)
    return app, ann, ann_p


def load(c, data, replace=False, query="", name="words.csv", headers=None):
    form = {"replace": "true"} if replace else {}
    return c.post(f"/api/v2/words/import{query}", files={"file": (name, data)}, data=form, headers=headers or {})


def csv_of(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8")


def pls_of(*lexemes, root=""):
    return (f'<?xml version="1.0" encoding="UTF-8"?><lexicon version="1.0" '
            f'xmlns="http://www.w3.org/2005/01/pronunciation-lexicon" alphabet="x-arpabet" xml:lang="en"{root}>'
            + "".join(lexemes) + "</lexicon>").encode("utf-8")


def test_a_csv_round_trip_keeps_words_says_and_notes(tmp_path):
    app, ann, ann_p = ann_with_list(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    r = ann.get("/api/v2/words/export?format=csv")
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    assert r.headers["content-disposition"] == 'attachment; filename="folivox-words-ann.csv"'
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")))) == [
        ["word", "say", "note"], ["Zarathustra", "Zah-rah-thoos-trah", "from the Golgotha lecture"],
        ["Kvothe", "/K W OW1 TH/ | Quothe", ""], ["Tolkien*", "Tolkeen", ""]]
    got = load(bob, r.content)
    assert got.status_code == 200 and got.json() == {"added": 3, "replaced": 0, "kept": 0, "refused": []}
    ui = app.state.ui
    mine, theirs = (words.listed(words.person_file(ui.data_dir, p.id)) for p in (ann_p, bob_p))
    assert mine == theirs


def test_pls_puts_respellings_in_alias_and_phonemes_in_x_arpabet(tmp_path):
    app, ann, ann_p = ann_with_list(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    r = ann.get("/api/v2/words/export?format=pls")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/pls+xml")
    assert r.headers["content-disposition"] == 'attachment; filename="folivox-words-ann.pls"'
    root = ET.fromstring(r.content)
    assert root.tag == PLS + "lexicon" and root.get("version") == "1.0" and root.get(XML_LANG) == "en"
    lexemes = {x.find(PLS + "grapheme").text: x for x in root.findall(PLS + "lexeme")}
    assert lexemes["Zarathustra"].find(PLS + "alias").text == "Zah-rah-thoos-trah"
    assert lexemes["Zarathustra"].find(PLS + "phoneme") is None
    kvothe = lexemes["Kvothe"]
    assert kvothe.find(PLS + "phoneme").text == "K W OW1 TH"
    assert kvothe.find(PLS + "phoneme").get("alphabet") == "x-arpabet"
    assert kvothe.find(PLS + "alias").text == "Quothe"
    german = paste(ann, GERMAN)
    de = ann.get(f"/api/v2/words/export?format=pls&book_id={german}")
    assert ET.fromstring(de.content).get(XML_LANG) == app.state.ui.book(german)["book"].lang == "de"
    got = load(bob, r.content, name="words.pls")
    assert got.json() == {"added": 3, "replaced": 0, "kept": 0, "refused": []}
    ui = app.state.ui
    assert [(x.word, x.say) for x in words.listed(words.person_file(ui.data_dir, bob_p.id))] == [
        (x.word, x.say) for x in words.listed(words.person_file(ui.data_dir, ann_p.id))]
    assert ann.get("/api/v2/words/export?format=pls&book_id=nobody-here").status_code == 404


def test_a_load_adds_new_words_and_keeps_yours_unless_you_replace(tmp_path):
    app, _ = make(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    f = write_list(app, bob_p.id, "Zarathustra = A\n")
    data = csv_of([["word", "say"], ["Zarathustra", "B"], ["Golgotha", "Gol-go-tha"]])
    assert load(bob, data).json() == {"added": 1, "replaced": 0, "kept": 1, "refused": []}
    assert f.read_text(encoding="utf-8") == "Zarathustra = A\nGolgotha = Gol-go-tha\n"
    assert load(bob, data, replace=True).json() == {"added": 0, "replaced": 1, "kept": 1, "refused": []}
    assert f.read_text(encoding="utf-8") == "Zarathustra = B\nGolgotha = Gol-go-tha\n"


def test_a_load_keeps_other_lines_and_notes_a_new_word_carries(tmp_path):
    app, _ = make(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    f = write_list(app, bob_p.id, "# mine\nZarathustra = A  # old\n")
    data = csv_of([["word", "say", "note"], ["Golgotha", "Gol-go-tha", "the hill"]])
    assert load(bob, data).json()["added"] == 1
    assert f.read_text(encoding="utf-8") == "# mine\nZarathustra = A  # old\nGolgotha = Gol-go-tha  # the hill\n"


def test_refused_rows_say_why_and_the_rest_still_loads(tmp_path):
    app, _ = make(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    data = csv_of([["word", "say"], ["Golgotha", "Gol-go-tha"], ["a=b", "x"], ["Kvothe", "/K W"], ["golgotha", "G"],
                   ["", "x"]])
    r = load(bob, data)
    assert r.status_code == 200
    assert r.json() == {"added": 1, "replaced": 0, "kept": 0, "refused": [
        {"row": 3, "word": "a=b", "reason": words.WORD_BAD},
        {"row": 4, "word": "Kvothe", "reason": "phonemes need a closing \u00ab/\u00bb"},
        {"row": 5, "word": "golgotha", "reason": words.IMPORT_DUPLICATE},
        {"row": 6, "word": "", "reason": words.WORD_EMPTY}]}
    assert words.person_file(app.state.ui.data_dir, bob_p.id).read_text(encoding="utf-8") == "Golgotha = Gol-go-tha\n"


def test_an_xxe_payload_is_refused(tmp_path):
    app, _ = make(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    f = write_list(app, bob_p.id, "Zarathustra = A\n")
    xxe = (b'<?xml version="1.0"?><!DOCTYPE lexicon [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
           b'<lexicon version="1.0" xmlns="http://www.w3.org/2005/01/pronunciation-lexicon" alphabet="x-arpabet" '
           b'xml:lang="en"><lexeme><grapheme>Foo</grapheme><alias>&x;</alias></lexeme></lexicon>')
    laughs = (b'<?xml version="1.0"?><!dOcTyPe lexicon [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;&a;"><!ENTITY c '
              b'"&b;&b;&b;&b;">]><lexicon version="1.0" xmlns="http://www.w3.org/2005/01/pronunciation-lexicon">'
              b'<lexeme><grapheme>Foo</grapheme><alias>&c;</alias></lexeme></lexicon>')
    for payload in (xxe, laughs):
        r = load(bob, payload, name="words.pls")
        assert r.status_code == 400 and r.json() == {"error": words.FILE_DOCTYPE}
        assert "root:" not in r.text
    assert f.read_text(encoding="utf-8") == "Zarathustra = A\n"


def test_a_file_that_is_too_big_or_not_a_list_is_refused_whole(tmp_path):
    app, _ = make(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    f = write_list(app, bob_p.id, "Zarathustra = A\n")
    before = f.read_bytes()
    cases = [
        (b"a" * 100_001, words.FILE_TOO_BIG),
        (b"a" * 400_001, words.FILE_TOO_BIG),
        (b"\x89PNG\r\n\x1a\n\x00\xff\xfe", words.FILE_BAD),
        (csv_of([["Golgotha", "Gol-go-tha"]]), words.FILE_BAD),
        (b"<html><body>hi</body></html>", words.FILE_BAD),
        (b"<lexicon", words.FILE_BAD),
    ]
    for data, error in cases:
        r = load(bob, data)
        assert (r.status_code, r.json()) == (400, {"error": error}), data[:20]
        assert f.read_bytes() == before
    assert load(bob, b"").status_code == 400
    assert bob.post("/api/v2/words/import").status_code == 400
    names = ("N" + "".join(chr(97 + i // 26**k % 26) for k in range(3)) for i in range(1300))
    rows = [["word", "say"], *([n, "y" * 50] for n in names)]
    big = csv_of(rows)
    assert len(big) < 100_000
    f.write_text("".join(f"Old{i} = {'z' * 50}\n" for i in range(1000)), encoding="utf-8")
    before = f.read_bytes()
    r = load(bob, big)
    assert r.status_code == 400 and r.json()["error"].startswith("The pronunciations are longer than 100000 characters")
    assert f.read_bytes() == before


def test_a_phoneme_in_another_alphabet(tmp_path):
    app, _ = make(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    data = pls_of('<lexeme><grapheme>Kvothe</grapheme><phoneme alphabet="ipa">kvo\u028a\u03b8</phoneme></lexeme>',
                  '<lexeme><grapheme>Zarathustra</grapheme><phoneme alphabet="ipa">\u0251\u02d0</phoneme>'
                  '<alias>Zah-rah-thoos-trah</alias></lexeme>')
    r = load(bob, data, name="words.pls")
    assert r.json() == {"added": 1, "replaced": 0, "kept": 0, "refused": [
        {"row": 1, "word": "Kvothe", "reason": words.PHONEME_ALPHABET}]}
    assert words.person_file(app.state.ui.data_dir, bob_p.id).read_text(encoding="utf-8") == "Zarathustra = Zah-rah-thoos-trah\n"


def test_spreadsheet_formulas_are_neutralised_and_come_back(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bob, bob_p = guest_client(app, "Bob")
    write_list(app, ann_p.id, 'Zarathustra = Zah-rah-thoos-trah  # =HYPERLINK("x")\n')
    r = ann.get("/api/v2/words/export?format=csv")
    assert list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))[1] == [
        "Zarathustra", "Zah-rah-thoos-trah", "'=HYPERLINK(\"x\")"]
    assert load(bob, r.content).json()["added"] == 1
    assert words.listed(words.person_file(app.state.ui.data_dir, bob_p.id))[0].note == '=HYPERLINK("x")'


def test_a_guest_has_only_their_own_list_and_the_owner_any(tmp_path):
    app, ann, ann_p = ann_with_list(tmp_path)
    bob, bob_p = guest_client(app, "Bob")
    for r in (ann.get(f"/api/v2/words/export?format=csv&person={bob_p.id}"),
              load(ann, b"word,say\r\nFoo,bar\r\n", query=f"?person={bob_p.id}")):
        assert r.status_code == 403 and r.json() == {"error": OWNERS_ONLY}
    assert ann.get(f"/api/v2/words/export?format=csv&person={ann_p.id}").status_code == 200  # themselves
    owner = ann.__class__(app, base_url=ann.base_url, follow_redirects=False)
    r = owner.get(f"/api/v2/words/export?format=csv&person={ann_p.id}", headers=OWNER)
    assert r.status_code == 200 and b"Zarathustra" in r.content
    assert r.headers["content-disposition"].endswith('folivox-words-ann.csv"')
    assert load(owner, b"word,say\r\nFoo,bar\r\n", query=f"?person={ann_p.id}", headers=OWNER).json()["added"] == 1
    assert "Foo = bar" in words.person_file(app.state.ui.data_dir, ann_p.id).read_text(encoding="utf-8")
    assert owner.get("/api/v2/words/export?format=csv&person=nobody", headers=OWNER).json() == {"error": "Not found"}
    assert load(owner, b"x", query="?person=nobody", headers=OWNER).status_code == 404
    r = ann.get("/api/v2/words/export?format=txt")
    assert r.status_code == 400 and r.json() == {"error": words.FORMAT_BAD}


def test_the_words_say_whose_list_they_read(tmp_path):
    app, ann, ann_p = ann_with_list(tmp_path)
    bid = paste(ann, "Then, as the dark came, we spoke of Zarathustra. " * 40)
    owner = ann.__class__(app, base_url=ann.base_url, follow_redirects=False)
    want = {"id": ann_p.id, "name": "Ann"}
    assert owner.get(f"/api/v2/books/{bid}/words", headers=OWNER).json()["person"] == want  # the book's owner
    assert ann.get(f"/api/v2/books/{bid}/words").json()["person"] == want
    mine = paste(owner, "Then, as the dark came, we spoke of Zarathustra. " * 40, headers=OWNER)
    assert owner.get(f"/api/v2/books/{mine}/words", headers=OWNER).json()["person"]["id"] == "owner"


def test_an_empty_list_exports_a_header_alone_or_an_empty_lexicon(tmp_path):
    app, _ = make(tmp_path)
    bob, _ = guest_client(app, "Bob")
    assert bob.get("/api/v2/words/export?format=csv").content.decode("utf-8-sig") == "word,say,note\r\n"
    root = ET.fromstring(bob.get("/api/v2/words/export?format=pls").content)
    assert root.tag == PLS + "lexicon" and len(root) == 0


def test_a_pls_is_written_with_its_values_escaped():
    text = words.to_pls([words.Listed("Tom & Jerry", 'say "<it>"', "")], "en")
    lexeme = ET.fromstring(text.encode("utf-8")).find(PLS + "lexeme")
    assert lexeme.find(PLS + "grapheme").text == "Tom & Jerry"
    assert lexeme.find(PLS + "alias").text == 'say "<it>"'


def test_an_edit_that_shrinks_a_file_over_the_limit_is_allowed(tmp_path):
    f = tmp_path / "list.txt"
    f.write_text("".join(f"Word{i:04d} = {'z' * 50}\n" for i in range(2000)), encoding="utf-8")
    assert len(f.read_text(encoding="utf-8")) > words.PRONOUNCE_LIMIT
    words.set_entry(f, "Word0000", "")  # smaller: allowed though the file is still over
    assert not f.read_text(encoding="utf-8").startswith("Word0000")
    with pytest.raises(words.WordError):  # longer: refused
        words.set_entry(f, "Brand", "new")
