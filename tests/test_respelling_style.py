"""The 2026-12-02 rule: the respellings the studio writes or teaches are lower case with hyphens, no stress marks
(re-review m3). Every language's pronunciation placeholder and stress line, and the classic page's own copy."""
import html
import json
import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src" / "folivox" / "ui" / "static"
STYLE = re.compile(r"^[a-z]+(-[a-z]+)*$")
LANGS = sorted(STATIC.glob("i18n/*.json"))


def respellings(placeholder: str) -> list[str]:
    return [line.split("=", 1)[1].strip() for line in placeholder.splitlines()
            if "=" in line and not line.lstrip().startswith("#")]


@pytest.mark.parametrize("path", LANGS, ids=lambda p: p.stem)
def test_each_language_teaches_the_house_style(path):
    strings = json.loads(path.read_text(encoding="utf-8"))
    said = respellings(strings["s1.pron.ph"])
    assert said and all(STYLE.match(s) for s in said), said
    assert re.findall(r"<code>([^<]*)</code>", strings["s1.pron.stress"]) == ["mir-an-del"]


def test_the_classic_page_teaches_the_house_style():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    placeholder = html.unescape(re.search(r'id="pron-text"[^>]*placeholder="([^"]*)"', page)[1])
    said = respellings(placeholder)
    assert said and all(STYLE.match(s) for s in said), said
