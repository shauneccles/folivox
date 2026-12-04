"""What the /api/v2 modules share: their words, limits and the voice and slug rules."""
from __future__ import annotations

import hashlib
import re
import unicodedata

from folivox.lang.ru import TRANSLIT
from folivox.ui.people import DEFAULT_TEMPLATE, OWNER_ID

BOOK_HANDLERS = (("/meta", "GET", "get_meta"), ("/meta", "PUT", "put_meta"),
                 ("/pronounce", "GET", "get_pronounce"), ("/pronounce", "PUT", "put_pronounce"),
                 ("/cover", "GET", "get_cover"), ("/cover", "PUT", "put_cover"), ("/audio", "GET", "book_audio"))
CONSENT = "Please confirm this is your voice, or the voice of someone who agreed."
PUBLIC_IS_THE_OWNERS = "Only the studio's owner can add a public figure's voice."
NAME_TAKEN = "That name is taken"
OWNERS_ONLY = "Only the studio's owner can do this."
READER_ORDER_BAD = "order must list this studio's local readers, each once"
NOT_STARTED = "This job hasn't started yet"
STOP_FIRST = "Stop it first."
NOT_READY = "Not ready yet."
# what a job's stored options hold beyond what was asked (depth: the split it was made at, which Try again and a voice's
# re-render keep; a new Make takes the book's saved split, plan_of)
ADDED_OPTIONS = ("tts", "tts_voice", "use_markup", "depth")
PERSON_FIELDS = (*DEFAULT_TEMPLATE, "name")  # what the owner may change on a guest
DESIGN_TAKES = 3  # candidates a description makes, as the classic page asks for
TERMS_UNAVAILABLE = "The terms can't be shown right now. Try again in a while."
TERMS_MISMATCH = "The terms can't be shown right now. Ask the studio's owner."
TERMS_NOT_YOURS = "None of your readers needs these terms."
TERMS_CHANGED = "These terms have changed. Read them again."
OWNER_ACCEPTS_CLASSIC = "The am5 play accepts the owner's licences when it installs the engines."
DEPTH_BAD = "depth must be a whole number from 1 to 6"
BOOK_BUSY = "This book is being made into an audiobook. Stop it first."
MARKUP_RUNNING = "This book's cast and tags are being made. Try again when they're done."
LANGUAGE_UNKNOWN = "Unknown language"
CHOSEN_BAD = "chosen must be a list of chapter numbers"
VOICES_BAD = "voices must be one or cast"
STRESS_BAD = "stress must be one of none, yo, all"
ENGINE_NOT_YOURS = "engine must be one of your readers"
VOICE_BAD = "voice must be a voice's id"
SPEED_BAD = "speed must be one of 0.8, 0.9, 1, 1.1, 1.2"


def owner_only_grant(engine: str) -> str:
    from folivox.ui.capabilities import LABELS

    name = LABELS.get(engine, engine)
    return f"{name} can't be given to guests: its licence keeps it for the studio's owner."


def slug(name: str) -> str:
    s = unicodedata.normalize("NFD", "".join(TRANSLIT.get(c, c) for c in name.lower()))
    return re.sub(r"[^a-z0-9]+", "-", re.sub("[\u0300-\u036f]", "", s)).strip("-")[:40]


def voice_id(pid: str, name: str) -> str:
    """A person's voice is "<person>-<name>"; the owner's is the name alone, as upstream names it. A name with no
    latin letters or digits gets a short hash of itself."""
    base = slug(name) or hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    return base if pid == OWNER_ID else f"{pid}-{base}"[:41].rstrip("-")
