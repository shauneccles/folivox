"""The automatic re-make (Wave 2, owner decision Q3): saving a respelling makes the parts it touches again.

A take's key includes its finalised text (journal.chunk_key), so a render of the same plan after a respelling makes
only the parts that read the word; the others' takes are reused. The parts a respelling touches are the planned parts
of the person's finished renders whose text has the word: the lexicon changes a part's text only where the word is.
"""
from __future__ import annotations

import re
from pathlib import Path

from folivox.ui import outputs
from folivox.ui.listen import journal_of


def _has(word: str):
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.I)


def _latest(state, pid: str, book_id: str | None = None) -> list:
    """The person's finished renders whose audio is still there, the latest per book and voice."""
    seen: dict[tuple, object] = {}
    for e in sorted(state.queue.entries(pid), key=lambda e: -e.created):
        if e.kind != "render" or e.state != "done" or e.payload.get("remake_of"):
            continue
        if book_id is not None and e.book_id != book_id:
            continue
        key = (e.book_id, e.payload.get("engine"), e.payload.get("voice"))
        if key in seen:
            continue
        rec = e.payload.get("output")
        if not rec or outputs.locate(rec, outputs.moved_dirs()) is None:
            continue
        seen[key] = e
    return list(seen.values())


def keys_with(work_dir: str | Path | None, word: str) -> tuple[list[str], int, int]:
    """The planned parts of a render's journal whose text has ``word``: (their keys, their characters, all the
    plan's characters)."""
    j = journal_of(work_dir)
    if j is None:
        return [], 0, 0
    try:
        chunks = j.chunks()
    finally:
        j.close()
    has = _has(word)
    hit = [c for c in chunks if has.search(c.source)]
    keys = list(dict.fromkeys(c.key for c in hit))
    return keys, sum(len(c.text) for c in hit), sum(len(c.text) for c in chunks)


def touched(state, pid: str, word: str, book_id: str | None = None) -> list[dict]:
    """``[{entry_id, book_id, title, keys}]``: for each of the person's finished renders (the latest per book and voice,
    its audio still there; only ``book_id``'s when given), the parts a respelling of ``word`` changes. Renders with
    none are left out. Nothing is planned or made."""
    out = []
    for e in _latest(state, pid, book_id):
        keys, _, _ = keys_with(e.payload.get("work_dir"), word)
        if keys:
            out.append({"entry_id": e.id, "book_id": e.book_id, "title": e.label, "keys": keys})
    return out


def paid(state, entry_id: str, keys: list[str]) -> float | None:
    """What making ``keys`` again costs on a paid reader, in USD: the render's own estimate, for the share of its
    characters those parts are. None on a free reader (or one whose price is not known)."""
    from folivox.ui import preflight
    from folivox.ui.capabilities import engine_caps

    e = state.queue.get(entry_id)
    if e is None:
        return None
    p = e.payload
    if not engine_caps(p["engine"]).paid:
        return None
    est = preflight.studio_env(state).estimate(e.book_id, p["engine"], list(p["chapters"]), "render",
                                               dict(p.get("options") or {}))
    if est.usd is None:
        return None
    j = journal_of(p.get("work_dir"))
    if j is None:
        return None
    try:
        chunks = j.chunks()
    finally:
        j.close()
    every = sum(len(c.text) for c in chunks)
    mine = sum(len(c.text) for c in chunks if c.key in set(keys))
    return est.usd * mine / every if every else None
