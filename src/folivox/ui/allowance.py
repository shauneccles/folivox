"""Spending allowance: what each guest may still spend, kept in spend.json.

A job reserves its estimated cost first, then settles at the actual cost (or releases the
reservation if nothing was spent). The check and the reservation happen under one lock, so two
concurrent jobs cannot together pass the allowance.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

from .people import Person


class OverAllowance(Exception):
    def __init__(self, left: float):
        super().__init__(f"only ${left:.2f} left")
        self.left = left


class Ledger:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self.clock = clock
        self._lock = threading.Lock()
        # rid -> {"pid", "usd", "what", "ts", "open"}; ts is the reservation time, then the settle time
        self._entries: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = self.path.read_bytes()
        except OSError:
            return  # missing: start fresh
        try:
            d = json.loads(raw.decode("utf-8"))
            if not isinstance(d, dict):
                raise ValueError("not an object")
            entries = {}
            for rid, e in d.get("entries", {}).items():
                entries[str(rid)] = {"pid": str(e["pid"]), "usd": float(e["usd"]), "what": str(e.get("what", "")),
                                     "ts": float(e["ts"]), "open": bool(e["open"])}
        except (ValueError, TypeError, KeyError, AttributeError):
            self._set_aside()
            return
        self._entries = entries

    def _set_aside(self) -> None:
        """Keep an unparseable file as spend.json.bad (timestamped if one exists) before starting fresh."""
        bad = self.path.with_suffix(".json.bad")
        if bad.exists():
            bad = self.path.with_suffix(f".json.bad.{int(self.clock())}")
        try:
            os.replace(self.path, bad)
        except OSError:
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".json.part")
        part.write_text(json.dumps({"entries": self._entries}, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def _in_period(self, person: Person, ts: float) -> bool:
        if person.allowance_period == "once":
            return True
        a, b = time.localtime(ts), time.localtime(self.clock())
        return (a.tm_year, a.tm_mon) == (b.tm_year, b.tm_mon)

    def _spent(self, person: Person) -> float:
        return sum(e["usd"] for e in self._entries.values()
                   if e["pid"] == person.id and not e["open"] and self._in_period(person, e["ts"]))

    def _held(self, person: Person) -> float:
        return sum(e["usd"] for e in self._entries.values() if e["pid"] == person.id and e["open"])

    def _left(self, person: Person) -> float:
        return max(0.0, person.allowance_usd - self._spent(person) - self._held(person))

    def left(self, person: Person) -> float | None:
        if person.role == "owner":
            return None
        with self._lock:
            return self._left(person)

    def spent(self, person: Person) -> float:
        with self._lock:
            return self._spent(person)

    def reserve(self, person: Person, usd: float, what: str) -> str:
        with self._lock:
            if person.role != "owner":
                left = self._left(person)
                if usd > left + 1e-9:
                    raise OverAllowance(left)
            rid = secrets.token_hex(8)
            self._entries[rid] = {"pid": person.id, "usd": float(usd), "what": what, "ts": self.clock(),
                                  "open": True}
            self._save()
            return rid

    def settle(self, rid: str, usd: float) -> None:
        with self._lock:
            e = self._entries.get(rid)
            if e is None or not e["open"]:
                return
            e.update(usd=float(usd), ts=self.clock(), open=False)
            self._save()

    def release(self, rid: str) -> None:
        with self._lock:
            e = self._entries.get(rid)
            if e is not None and e["open"]:
                del self._entries[rid]
                self._save()
