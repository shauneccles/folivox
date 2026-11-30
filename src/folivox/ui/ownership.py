"""Who owns what in the studio: books, voices, jobs and generations belong to a person, kept in owners.json.

Anything without a record belongs to the owner, so everything made before people existed is the owner's.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Literal

from starlette.requests import Request

from folivox.ui.people import OWNER_ID
from folivox.ui.sessions import person_of

Kind = Literal["book", "voice", "job", "gen"]


class Owners:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, dict]] = {}  # kind -> id -> {"pid", **meta}
        try:
            d = json.loads(self.path.read_bytes().decode("utf-8"))
            for kind, items in d.items():
                if isinstance(items, dict):
                    self._records[kind] = {oid: r for oid, r in items.items()
                                           if isinstance(r, dict) and isinstance(r.get("pid"), str)}
        except (OSError, ValueError, AttributeError):
            self._records = {}  # missing or unreadable: everything is the owner's

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".json.part")
        part.write_text(json.dumps(self._records, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def set(self, kind: Kind, oid: str, pid: str, **meta) -> None:
        with self._lock:
            self._records.setdefault(kind, {})[oid] = {"pid": pid, **meta}
            self._save()

    def set_meta(self, kind: Kind, oid: str, owner_pid: str = OWNER_ID, **meta) -> None:
        """Change a record's meta in place, keeping whoever holds it; a thing with no record yet (the owner's, made
        before people existed) gets one for `owner_pid`."""
        with self._lock:
            rec = self._records.setdefault(kind, {}).setdefault(oid, {"pid": owner_pid})
            rec.update(meta)
            self._save()

    # Reads take the lock too: job threads record jobs while requests read, and a dict must not change size while
    # it is iterated.
    def owner_of(self, kind: Kind, oid: str) -> str:
        with self._lock:
            rec = self._records.get(kind, {}).get(oid)
            return rec["pid"] if rec else OWNER_ID

    def has(self, kind: Kind, oid: str) -> bool:
        """Whether anyone's record is kept for it (the owner's things made before people existed have none)."""
        with self._lock:
            return oid in self._records.get(kind, {})

    def meta(self, kind: Kind, oid: str) -> dict:
        with self._lock:
            rec = self._records.get(kind, {}).get(oid) or {}
            return {k: v for k, v in rec.items() if k != "pid"}

    def ids_of(self, kind: Kind, pid: str) -> set[str]:
        with self._lock:
            items = list(self._records.get(kind, {}).items())
        return {oid for oid, r in items if r["pid"] == pid}

    def drop(self, kind: Kind, oid: str) -> None:
        with self._lock:
            if self._records.get(kind, {}).pop(oid, None) is not None:
                self._save()


def visible(request: Request, kind: Kind, oid: str) -> bool:
    """The owner sees everything; a guest only what is theirs."""
    person = person_of(request)
    return person.id == OWNER_ID or request.app.state.ui.owners.owner_of(kind, oid) == person.id


def require(request: Request, kind: Kind, oid: str) -> None:
    from folivox.ui.app import ApiError

    if not visible(request, kind, oid):
        raise ApiError("Not found", 404)
