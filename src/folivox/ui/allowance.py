"""Spending allowance: what each guest may still spend, kept in spend.json.

A job reserves its estimated cost first, then settles at the actual cost (or releases the
reservation if nothing was spent). The check and the reservation happen under one lock, so two
concurrent jobs cannot together pass the allowance.
"""
from __future__ import annotations

import json
import math
import os
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .people import Person


def money(usd: float, up: bool = True) -> str:
    """Dollars to the cent, the one price format (review I7): a price rounds up, so one that costs is never "$0.00";
    an amount held (`up=False`: left, spent) rounds down. The page writes prices the same way (copy.ts price)."""
    cents = round(usd * 100, 6)
    whole = math.ceil(cents) if up else math.floor(cents)
    if up and usd > 0:
        whole = max(1, whole)
    return f"${whole / 100:.2f}"


class OverAllowance(Exception):
    def __init__(self, left: float):
        super().__init__(f"only {money(left, up=False)} left")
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

    def _save(self, entries: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".json.part")
        part.write_text(json.dumps({"entries": entries}, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def _commit(self, entries: dict[str, dict]) -> None:
        """Save the new state, and only then make it the live one: a failed save changes nothing."""
        self._save(entries)
        self._entries = entries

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

    def spent_on(self, person: Person, prefix: str) -> float:
        """What this person spent, in their allowance period, on entries whose `what` starts with `prefix` (settled
        only: a run still going holds, it hasn't spent)."""
        with self._lock:
            return sum(e["usd"] for e in self._entries.values()
                       if e["pid"] == person.id and not e["open"] and e["what"].startswith(prefix)
                       and self._in_period(person, e["ts"]))

    def month_spend(self, person: Person, prefix: str) -> float:
        """The USD of this person's entries whose `what` starts with `prefix` in the current calendar month, open
        reservations included (whatever the person's allowance period)."""
        now = time.localtime(self.clock())
        with self._lock:
            return sum(e["usd"] for e in self._entries.values()
                       if e["pid"] == person.id and e["what"].startswith(prefix)
                       and time.localtime(e["ts"])[:2] == now[:2])

    def reserve(self, person: Person, usd: float, what: str) -> str:
        with self._lock:
            if person.role != "owner":
                left = self._left(person)
                if usd > left + 1e-9:
                    raise OverAllowance(left)
            rid = secrets.token_hex(8)
            self._commit({**self._entries, rid: {"pid": person.id, "usd": float(usd), "what": what,
                                                 "ts": self.clock(), "open": True}})
            return rid

    def hold(self, person: Person, usd: float, what: str) -> str:
        """Hold ``usd`` against the allowance without the check: money already committed (a Message Batch sent, the
        provider bills it whatever happens to the run) is held until it is settled at its true cost."""
        with self._lock:
            rid = secrets.token_hex(8)
            self._commit({**self._entries, rid: {"pid": person.id, "usd": float(usd), "what": what,
                                                 "ts": self.clock(), "open": True}})
            return rid

    def hold_from(self, rid: str | None, usd: float, what: str) -> str:
        """Hold ``usd`` on its own entry, taken out of the open reservation ``rid`` (which shrinks by as much, never
        below zero): money a run held, now committed to one Message Batch, is held once, not twice."""
        with self._lock:
            src = self._entries.get(rid) if rid else None
            new = secrets.token_hex(8)
            pid = src["pid"] if src else None
            entries = dict(self._entries)
            if src is not None and src["open"]:
                entries[rid] = {**src, "usd": max(0.0, src["usd"] - float(usd))}
            entries[new] = {"pid": pid, "usd": float(usd), "what": what, "ts": self.clock(), "open": True}
            if pid is None:
                raise ValueError("hold_from needs an open reservation")
            self._commit(entries)
            return new

    def fold(self, rid: str, into: str | None) -> None:
        """Give an open hold back to the open reservation ``into`` (released when ``into`` is not open)."""
        with self._lock:
            e, dst = self._entries.get(rid), self._entries.get(into) if into else None
            if e is None or not e["open"]:
                return
            entries = {k: v for k, v in self._entries.items() if k != rid}
            if dst is not None and dst["open"] and dst["pid"] == e["pid"]:
                entries[into] = {**dst, "usd": dst["usd"] + e["usd"]}
            self._commit(entries)

    def charge(self, person: Person, usd: float, what: str) -> None:
        """Record a spend already made, without the allowance check: a Message Batch the provider billed, collected
        after the run that sent it ended. What it takes past the allowance leaves nothing left, never less."""
        with self._lock:
            rid = secrets.token_hex(8)
            self._commit({**self._entries, rid: {"pid": person.id, "usd": float(usd), "what": what,
                                                 "ts": self.clock(), "open": False}})

    def settle(self, rid: str, usd: float) -> None:
        with self._lock:
            e = self._entries.get(rid)
            if e is None or not e["open"]:
                return
            self._commit({**self._entries, rid: {**e, "usd": float(usd), "ts": self.clock(), "open": False}})

    def release(self, rid: str) -> None:
        with self._lock:
            e = self._entries.get(rid)
            if e is not None and e["open"]:
                self._commit({k: v for k, v in self._entries.items() if k != rid})

    def open_reservations(self) -> list[dict]:
        with self._lock:
            return [{"rid": rid, "pid": e["pid"], "usd": e["usd"], "what": e["what"], "created": e["ts"]}
                    for rid, e in self._entries.items() if e["open"]]

    def reap(self, keep: set[str]) -> int:
        """Release every open reservation whose id is not in keep (left behind by a crash); returns the count."""
        with self._lock:
            kept = {k: v for k, v in self._entries.items() if not v["open"] or k in keep}
            n = len(self._entries) - len(kept)
            if n:
                self._commit(kept)
            return n
