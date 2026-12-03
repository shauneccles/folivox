"""What the classic page and /api/v2 share about files (folivox.ui.media)."""
from __future__ import annotations

import pytest

pytest.importorskip("starlette")
from folivox.ui import media  # noqa: E402


@pytest.mark.parametrize(("text", "title"), [  # the cases web/src/studio/BookStep.test.tsx gives its placeholder
    ("a" * 70, "a" * 60),
    ("word " * 12, ("word " * 12)[:60].rstrip()),
    ("\n\n  First line  \nsecond", "First line"),
    ('A/B: "C" - D', "A B   C  – D"),
    ("...", "Pasted text"),
    (" . \nreal", "Pasted text"),
])
def test_pasted_text_is_titled_by_one_rule(text, title):
    """Review I9: the rule lived in app.py, v2_routes.py and the page; v2 and the classic page now share this one."""
    assert media.pasted_title(text) == title


def test_a_given_title_is_cleaned_the_same_way():
    assert media.pasted_title("ignored", "  My/notes  - today ") == "My notes – today"


def test_an_upload_over_the_limit_is_refused_in_words():
    assert media.upload_refusal(media.MAX_UPLOAD, "File") is None
    assert media.upload_refusal(media.MAX_UPLOAD + 1, "Text") == "Text is too large"
