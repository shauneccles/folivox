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
ASR_OFF = "Speech recognition isn't available here, so please type what you said."
DESIGN_OFF = "Making voices from a description isn't turned on for you."
DESCRIBE = "Describe the voice in a few words."
TOO_LONG = "The description is too long: 1000 characters at most."
DESIGN_LANGUAGE = "Voices can't be made from a description in this language yet."
DESIGN_REFUSED = "A voice can't be made from this description. Try other words."

# words the studio already wrote for a guest: passed on as they are
_PLAIN = frozenset({NO_KEY, BUSY, FAILED, RENDER_FAILED, STOPPED, DESIGN_OFF})
_AUTH = re.compile(r"api key|\b40[13]\b|unauthori[sz]ed|forbidden", re.IGNORECASE)
_BUSY = re.compile(r"rate limit|request limit|quota|credits|\b429\b|too many requests", re.IGNORECASE)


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
    if state == "cancelled":
        return STOPPED
    if text in _PLAIN:
        return text
    if _AUTH.search(text):
        return NO_KEY
    if _BUSY.search(text):
        return BUSY
    return RENDER_FAILED


def job(summary: dict) -> dict:
    """A guest's view of :meth:`Job.summary`: no result (the file is fetched by the download route, never by its
    path), the error in plain words."""
    out = {k: v for k, v in summary.items() if k != "result"}
    out["error"] = job_error(summary.get("error"), summary.get("state"))
    return out


def event(ev: dict) -> dict | None:
    """A guest's view of one job event; None: the guest does not see it. Warnings are advice to the owner; a stage
    keeps its name, not its detail; a download its progress, not its file."""
    kind = ev.get("type")
    if kind == "warning":
        return None
    if kind == "stage":
        return {k: v for k, v in ev.items() if k in ("type", "t", "name")}
    if kind in ("download", "done"):
        return {k: v for k, v in ev.items() if k not in ("name", "result")}
    if kind in ("error", "cancelled") and "message" in ev:
        return {**ev, "message": STOPPED if kind == "cancelled" else job_error(ev["message"])}
    return ev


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
