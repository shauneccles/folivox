"""People of the studio: the owner and the guests invited by single-use codes, kept in people.json."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Literal

from folivox.tts import ENGINES

INVITE_TTL = 7 * 86400
OWNER_DEFAULT_TTL = 30.0  # seconds the owner's default engine is reused: finding it probes the hardware
DEFAULT_TEMPLATE = {"engines": ["cosyvoice3"], "default_engine": "cosyvoice3", "default_voice": "",
                    "may_design": False, "allowance_usd": 0.0, "allowance_period": "month", "deliver_abs": False}
OWNER_ID = "owner"


@dataclass
class Person:
    id: str
    name: str
    role: Literal["owner", "guest"]
    engines: list[str]
    default_engine: str
    default_voice: str
    may_design: bool
    allowance_usd: float
    allowance_period: Literal["once", "month"]
    deliver_abs: bool
    created: float
    revoked: bool = False
    # licences this guest accepted before using a reader that needs them: {licence id: {version, sha256, accepted_at}}
    terms: dict = field(default_factory=dict)


_PERSON_FIELDS = {f.name for f in fields(Person)}


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def studio_default_engine() -> str:
    """The engine the classic studio reads with when none is picked: the configured one, else the best one
    installed here."""
    from folivox import config
    from folivox.tts import builds

    return config.provider("tts") or builds.default_engine()


class People:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time,
                 default_engine: Callable[[], str] = studio_default_engine):
        self.path = Path(path)
        self.clock = clock
        self._default_engine, self._default_until = default_engine, 0.0
        self._lock = threading.Lock()
        self._guests: dict[str, Person] = {}
        self._template: dict = dict(DEFAULT_TEMPLATE)
        self._codes: dict[str, dict] = {}  # sha256(code) -> {"pid", "expires"}
        self._reader_order: list[str] | None = None  # the owner's order for the studio's pick; None: the default
        self._owner = Person(OWNER_ID, "Owner", "owner", [], "", "", True, 0.0, "month", True, self.clock())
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
            template = {**DEFAULT_TEMPLATE, **d.get("template", {})}
            codes = dict(d.get("codes", {}))
            records = list(d.get("guests", []))
            order = d.get("reader_order")
        except (ValueError, TypeError):
            self._set_aside()
            return
        for g in records:
            try:  # one bad record is skipped, the rest are kept
                p = Person(**{k: v for k, v in g.items() if k in _PERSON_FIELDS})
            except (TypeError, AttributeError):
                continue
            if not isinstance(p.terms, dict):
                p.terms = {}  # unreadable: asked again
            self._guests[p.id] = p
        self._template = template
        if isinstance(order, list) and all(isinstance(x, str) for x in order):
            self._reader_order = order
        self._restart()  # a start reader the owner once picked by hand gives way to the order
        self._codes = {h: c for h, c in codes.items() if isinstance(c, dict) and c.get("pid") in self._guests}

    def _set_aside(self) -> None:
        """Keep an unparseable file as people.json.bad (timestamped if one exists) before starting fresh."""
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
        data = {"template": self._template, "guests": [asdict(g) for g in self._guests.values()],
                "codes": self._codes}
        if self._reader_order is not None:
            data["reader_order"] = self._reader_order
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def owner(self) -> Person:
        self._owner.engines = ENGINES.names()  # the owner has every engine there is, plugins included
        now = time.monotonic()
        if now >= self._default_until:  # the studio's default, as the classic page has it
            self._owner.default_engine, self._default_until = self._default_engine(), now + OWNER_DEFAULT_TTL
        return self._owner

    def get(self, pid: str) -> Person | None:
        if pid == OWNER_ID:
            return self.owner()
        return self._guests.get(pid)

    def list(self) -> list[Person]:
        return [self.owner(), *sorted(self._guests.values(), key=lambda g: g.created)]

    def template(self) -> dict:
        return {**self._template, "engines": list(self._template["engines"])}

    def start_engine(self, engines: list[str]) -> str:
        """The reader a guest starts with, before a book is open: the first of theirs in the owner's order, else the
        first they were given (review I3: the owner no longer picks it per guest, the order does)."""
        return next((e for e in self.reader_order() if e in engines), engines[0] if engines else "")

    def _restart(self) -> None:
        """Every guest's and the template's start reader, as the order and their readers say now."""
        self._template["default_engine"] = self.start_engine(self._template["engines"])
        for g in self._guests.values():
            g.default_engine = self.start_engine(g.engines)

    def set_template(self, **fields_: object) -> dict:
        bad = set(fields_) - set(DEFAULT_TEMPLATE)
        if bad:
            raise ValueError(f"not a template field: {', '.join(sorted(bad))}")
        with self._lock:
            self._template.update(fields_)
            self._restart()
            self._save()
        return self.template()

    def reader_order(self) -> list[str]:
        """The order the studio picks a guest's reader in (folivox.ui.reader_pick): the owner's, else the default."""
        from folivox.ui.reader_pick import DEFAULT_ORDER

        return list(self._reader_order if self._reader_order is not None else DEFAULT_ORDER)

    def set_reader_order(self, order: list[str]) -> list[str]:
        """Keep the owner's order (the route checks it names this studio's local readers, each once)."""
        with self._lock:
            self._reader_order = list(order)
            self._restart()
            self._save()
        return self.reader_order()

    def _new_code(self, pid: str) -> str:
        code = secrets.token_urlsafe(24)
        self._codes = {h: c for h, c in self._codes.items() if c["pid"] != pid}  # older codes stop working
        self._codes[_hash(code)] = {"pid": pid, "expires": self.clock() + INVITE_TTL}
        return code

    def _guest_template(self) -> dict:
        """The template as a new guest gets it: never an owner-only reader (one a template saved before the guard
        holds is left out, and the start reader moves to the first one left)."""
        from folivox.tts import builds

        t = self.template()
        engines = [e for e in t["engines"] if builds.guest_class(e) != builds.OWNER_ONLY] or ["cosyvoice3"]
        start = self.start_engine(engines)
        if t["default_engine"] != start:
            t["default_engine"], t["default_voice"] = start, ""
        return {**t, "engines": engines}

    def invite(self, name: str) -> tuple[Person, str]:
        with self._lock:
            pid = "g-" + secrets.token_hex(4)
            while pid in self._guests:
                pid = "g-" + secrets.token_hex(4)
            p = Person(id=pid, name=name, role="guest", created=self.clock(), **self._guest_template())
            self._guests[pid] = p
            code = self._new_code(pid)
            self._save()
            return p, code

    def redeem(self, code: str) -> Person | None:
        with self._lock:
            entry = self._codes.pop(_hash(code), None)
            if entry is None:
                return None
            self._save()
            p = self._guests.get(entry["pid"])
            if p is None or p.revoked or self.clock() > entry["expires"]:
                return None
            return p

    def invited(self, code: str) -> Person | None:
        """Who :meth:`redeem` would sign in with this code now (None: nobody). Spends nothing and writes nothing."""
        with self._lock:
            entry = self._codes.get(_hash(code))
            if entry is None or self.clock() > entry["expires"]:
                return None
            p = self._guests.get(entry["pid"])
            return p if p is not None and not p.revoked else None

    def valid(self, code: str) -> bool:
        """Whether :meth:`redeem` would accept this code now. Spends nothing and writes nothing."""
        return self.invited(code) is not None

    def reissue(self, pid: str) -> str:
        with self._lock:
            if pid not in self._guests:
                raise ValueError(f"unknown person: {pid}")
            code = self._new_code(pid)
            self._save()
            return code

    def update(self, pid: str, **fields_: object) -> Person:
        bad = set(fields_) - _PERSON_FIELDS
        if bad:
            raise ValueError(f"unknown field: {', '.join(sorted(bad))}")
        if {"id", "role"} & set(fields_):
            raise ValueError("id and role cannot change")
        if pid == OWNER_ID:
            raise ValueError("the owner cannot be changed here")
        with self._lock:
            p = self._guests.get(pid)
            if p is None:
                raise ValueError(f"unknown person: {pid}")
            for k, v in fields_.items():
                setattr(p, k, v)
            p.default_engine = self.start_engine(p.engines)
            self._save()
            return p

    def accept_terms(self, pid: str, lic) -> dict:
        """Record that a guest accepted a licence (a :class:`folivox.tts.builds.Licence`) as it is now: its version,
        the sha256 of the text they were shown and when (UTC). A newer text asks again (see capabilities.terms_due)."""
        if pid == OWNER_ID:
            raise ValueError("the owner accepts licences in the classic studio")
        record = {"version": lic.version, "sha256": lic.text_sha256,
                  "accepted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))}
        with self._lock:
            p = self._guests.get(pid)
            if p is None:
                raise ValueError(f"unknown person: {pid}")
            p.terms = {**p.terms, lic.id: record}
            self._save()
        return record

    def revoke(self, pid: str) -> Person:
        if pid == OWNER_ID:
            raise ValueError("the owner cannot be revoked")
        return self.update(pid, revoked=True)
