"""Browser sessions of the studio's people: a cookie value that stands for one person, kept in sessions.json."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

from starlette.requests import Request

from folivox.ui.people import Person

SESSION_TTL = 180 * 86400


def _hash(sid: str) -> str:
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()


class Sessions:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self.clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}  # sha256(sid) -> {"pid", "expires"[, "ended": True]}
        self._load()

    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_bytes().decode("utf-8"))
            sessions = d["sessions"]
            self._sessions = {h: s for h, s in sessions.items()
                              if isinstance(s, dict) and isinstance(s.get("pid"), str)
                              and isinstance(s.get("expires"), (int, float))}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._sessions = {}  # missing or unreadable: everyone signs in again

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".json.part")
        part.write_text(json.dumps({"sessions": self._sessions}), encoding="utf-8")
        os.replace(part, self.path)

    def create(self, pid: str) -> str:
        sid = secrets.token_urlsafe(32)
        now = self.clock()
        with self._lock:
            self._sessions = {h: s for h, s in self._sessions.items() if s["expires"] > now}
            self._sessions[_hash(sid)] = {"pid": pid, "expires": now + SESSION_TTL}
            self._save()
        return sid

    def person(self, sid: str) -> str | None:
        """The person id the cookie value stands for; None when unknown, expired or ended."""
        with self._lock:
            s = self._sessions.get(_hash(sid))
            if s is None or s.get("ended") or s["expires"] <= self.clock():
                return None
            return s["pid"]

    def ended(self, sid: str) -> str | None:
        """The person whose access this cookie value stood for, when it was ended (and has not expired since)."""
        with self._lock:
            s = self._sessions.get(_hash(sid))
            if s is None or not s.get("ended") or s["expires"] <= self.clock():
                return None
            return s["pid"]

    def end_all(self, pid: str) -> int:
        """End every live session of the person; each is kept as ended until it would have expired, so the browser
        that holds it can be told its access ended."""
        with self._lock:
            live = [s for s in self._sessions.values() if s["pid"] == pid and not s.get("ended")]
            for s in live:
                s["ended"] = True
            if live:
                self._save()
            return len(live)


def person_of(request: Request) -> Person:
    """Who is asking; set by the server's request check for every request that reaches an /api/ route."""
    person = request.scope.get("folivox.person")
    if person is None:
        raise LookupError("request reached a handler without a person")
    return person
