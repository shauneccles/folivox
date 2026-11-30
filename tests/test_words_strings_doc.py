"""The PR's strings list names every string the Words to check feature pins, in the code as it is now."""
import re
from pathlib import Path

from folivox.ui import cliplane, words, words_routes

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "docs/superpowers/plans/2026-11-30-words-to-check-strings.md"

SERVER = {
    words: ["WORD_EMPTY", "WORD_TOO_LONG", "WORD_BAD", "SAY_BAD", "SAY_TOO_LONG", "SAY_EMPTY", "SCOPE_BAD",
            "FILE_TOO_BIG", "FILE_BAD", "FILE_DOCTYPE", "PHONEME_ALPHABET", "IMPORT_DUPLICATE", "FORMAT_BAD"],
    cliplane: ["BUSY", "NO_VOICE", "STOPPING", "FAILED"],
    words_routes: ["TOO_MANY", "CLIP_FAILED", "CLIP_CAP_REACHED"],
}


def test_every_server_string_is_listed():
    text = LIST.read_text(encoding="utf-8")
    missing = [f"{m.__name__}.{n}" for m, names in SERVER.items() for n in names
               if f"`{n}`" not in text or getattr(m, n) not in text]
    assert not missing


def test_every_words_copy_key_is_listed():
    copy = (ROOT / "web/src/copy.ts").read_text(encoding="utf-8")
    block = copy[copy.index("  words: {"):]
    block = block[:block.index("\n  },")]
    keys = re.findall(r"^    (\w+):", block, re.M)
    assert len(keys) > 25
    text = LIST.read_text(encoding="utf-8")
    missing = [k for k in keys if f"`words.{k}`" not in text]
    assert not missing


def test_removed_pronunciation_keys_are_listed():
    text = LIST.read_text(encoding="utf-8")
    for key in ("pron.heading", "pron.saved", "pron.advanced", "pron.add", "moreParts.pronunciations"):
        assert f"`{key}`" in text
