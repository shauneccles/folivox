"""What a guest reads instead of the studio's own words.

The classic code and the providers speak to the studio's owner: their errors and warnings name settings, keys,
environment variables, commands and paths on the server. Every rewording a guest gets is here, so one module decides
what a guest may read; the owner keeps reading the raw words.
"""
from __future__ import annotations

import re

from folivox.ui.preflight import NO_KEY

BUSY = "The online service is busy. Try again later."
FAILED = "The online service couldn't make this voice. Try again later."
RENDER_FAILED = "Something went wrong making this audio. Try again, or ask the studio's owner."
STOPPED = "Stopped."
OUT_OF_MEMORY = "The studio's computer ran out of memory. Try again later, or with fewer chapters."
ASR_OFF = "Speech recognition isn't available here, so please type what you said."
DESIGN_OFF = "Making voices from a description isn't turned on for you."
DESCRIBE = "Describe the voice in a few words."
TOO_LONG = "The description is too long: 1000 characters at most."
DESIGN_LANGUAGE = "Voices can't be made from a description in this language yet."
DESIGN_REFUSED = "A voice can't be made from this description. Try other words."
BOOK_UNREADABLE = "This book couldn't be read. Try another file or paste the text."
VOICE_WORDS_LONG = ("The words for this recording seem longer than what it says, so the voice may sound less like "
                    "the speaker. Check that they match the recording.")
VOICE_WORDS_SHORT = ("The words for this recording seem shorter than what it says, so the voice may sound less like "
                     "the speaker. Check that they match the recording.")
VOICE_LANGUAGE = "The words for this recording don't look like the language you chose. Check the Language choice."
VOICE_CHECK = "Listen to the recording again: it may not make a good voice."

# words the studio already wrote for a guest: passed on as they are
_PLAIN = frozenset({NO_KEY, BUSY, FAILED, RENDER_FAILED, STOPPED, OUT_OF_MEMORY, DESIGN_OFF})
# a 401 or 403 counts only after HTTP, status or code: "line 401" or "403 chunks" is no key trouble (review I5)
_AUTH = re.compile(r"api key|\b(?:HTTP(?:/[\d.]+)?|status(?: code)?|code)[\s:=]*40[13]\b|unauthori[sz]ed|forbidden",
                   re.IGNORECASE)
_MEMORY = re.compile(r"out of memory|OutOfMemoryError", re.IGNORECASE)
_BUSY = re.compile(r"rate limit|request limit|quota|credits|\b429\b|too many requests", re.IGNORECASE)
_NATIVE = re.compile(r"native (runtime|engine).*not installed", re.IGNORECASE)

# Why a job failed, as a code the page words for the guest and the owner alike (review I5). One list, here.
CAUSES = ("stopped", "native_missing", "out_of_memory", "no_key", "busy", "failed")
# the guest's words for each, as the API has always sent them in `error`
_GUEST_WORDS = {"stopped": STOPPED, "native_missing": RENDER_FAILED, "out_of_memory": OUT_OF_MEMORY, "no_key": NO_KEY,
                "busy": BUSY, "failed": RENDER_FAILED}
_KNOWN = {STOPPED: "stopped", OUT_OF_MEMORY: "out_of_memory", NO_KEY: "no_key", BUSY: "busy", FAILED: "failed",
          RENDER_FAILED: "failed"}


def cause(text: str | None, state: str | None = None) -> str | None:
    """Why a job or queue entry failed, as one of :data:`CAUSES`; None when nothing failed."""
    if state == "cancelled":
        return "stopped"
    if text is None:
        return None
    if text in _KNOWN:
        return _KNOWN[text]
    if _NATIVE.search(text):
        return "native_missing"
    if _MEMORY.search(text):
        return "out_of_memory"
    if _AUTH.search(text):
        return "no_key"
    if _BUSY.search(text):
        return "busy"
    return "failed"


def service_error(e: BaseException) -> str:
    """What a guest is told when an online service fails. An ApiError from the classic code keeps the provider's
    error as its cause."""
    kind = getattr(e, "kind", "") or getattr(e.__cause__, "kind", "")
    status = getattr(e, "status", None)
    if kind == "auth" or status == 412:
        return NO_KEY
    if kind in ("rate_limit", "quota") or status == 429:
        return BUSY
    return FAILED


def job_error(text: str | None, state: str | None = None) -> str | None:
    """A job's or queue entry's error, which crossed from the render process as text."""
    if text is None:
        return None
    if text in _PLAIN and state != "cancelled":
        return text
    return _GUEST_WORDS[cause(text, state) or "failed"]


def job(summary: dict) -> dict:
    """A guest's view of :meth:`Job.summary`: no result (the file is fetched by the download route, never by its
    path), the error in plain words."""
    out = {k: v for k, v in summary.items() if k not in ("result", "timings")}
    out["error"] = job_error(summary.get("error"), summary.get("state"))
    return out


def event(ev: dict) -> dict | None:
    """A guest's view of one job event; None: the guest does not see it. Warnings are advice to the owner; a stage
    keeps its name, not its detail; a download its progress, not its file."""
    kind = ev.get("type")
    if kind in ("warning", "timings"):  # timings: the owner's diagnostics
        return None
    if kind == "stage":
        return {k: v for k, v in ev.items() if k in ("type", "t", "name")}
    if kind in ("download", "done"):
        return {k: v for k, v in ev.items() if k not in ("name", "result")}
    if kind in ("error", "cancelled") and "message" in ev:
        return {**ev, "message": STOPPED if kind == "cancelled" else job_error(ev["message"])}
    return ev


_CODE = re.compile(r"\([a-z]{2,3}(?:-[A-Za-z]{2,4})?\)")  # a language code in brackets: "(ru)", "(zh-CN)"


def voice_warning(message: str) -> str:
    """What a guest is told about a recording they added: the studio's notes name the transcript, the recogniser and
    language codes."""
    if message.startswith("The transcript is too long"):
        return VOICE_WORDS_LONG
    if message.startswith("The transcript is too short"):
        return VOICE_WORDS_SHORT
    if message.startswith("The transcript does not look like the sample language"):
        return VOICE_LANGUAGE
    if "transcri" in message.lower() or "recogniser" in message.lower() or _CODE.search(message):
        return VOICE_CHECK
    return message  # already plain: the sample's length


def design_refusal(message: str) -> str:
    """Why a description cannot become a voice, as the classic generation check says it (a button the new studio
    has not, language codes)."""
    if message.startswith("Describe the voice"):
        return DESCRIBE
    if message.startswith("The description is too long"):
        return TOO_LONG
    if "does not list" in message or "language" in message.lower():
        return DESIGN_LANGUAGE
    return DESIGN_REFUSED
