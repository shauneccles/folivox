#!/usr/bin/env python3
"""Rebuild where each reader's own tags come from, in src/folivox/tts/expression_tags.json (one-off, never at runtime).

    python tools/reader_tags.py --weights DIR --audiocpp SRC [--listening FILE]

--weights holds the readers' GGUFs (any depth); --audiocpp is an audio.cpp clone holding commit AUDIOCPP (the files are
read at that commit with git show, so the record doesn't move with the clone). For each reader it records:

- **tokenizer**: the added and special tokens of the tokenizer embedded in the GGUF (audio.cpp packs the model's
  tokenizer.json, tokenizer_config.json and special_tokens_map.json into ``audiocpp.embedded_files``), and the text tags
  among them. CosyVoice 3's GGUF carries only its base Qwen tokenizer; its tags are the tokens audio.cpp adds in
  src/models/cosyvoice3/tokenizer_text.cpp, read from there. None of the Fish or VoxCPM2 tokenizers has a bracketed text
  tag: Fish models take any words in brackets.
- **docs**: the bracketed tags in the model card embedded in the GGUF (README.md, the Hugging Face card) and, for
  Drama 3, in audio.cpp's docs/models/fish_drama3.md.
- **listening**: tags a listening test kept. The 2026-12-01 spike measured ``[whisper]`` (a whisper, -13 dB) and
  ``[pause]`` (a 0.9-1.0 s gap) on Drama 3, never read aloud; --listening adds a later test's verdicts, a JSON object
  ``{"id": "listen-2026-12-04", "note": "...", "fish-drama3": {"tag": true | false}}`` (true: kept).

Drama 3 takes free words, like Fish S2 ("free": Fish's emotion reference and Drama 3 page, and the 2026-12-04 listening
test, in which the owner heard all 25 tags work). The tags a listening test kept are marked "drama3" in the database.
The header is read without the tensors, so a 20 GB GGUF takes seconds. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import subprocess
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "src" / "folivox" / "tts" / "expression_tags.json"
FAMILY = {"cosyvoice3": "cosyvoice3", "fish_audio": "fish-s2", "fish_drama3": "fish-drama3", "voxcpm2": "voxcpm2"}
AUDIOCPP = "a694a70cf5c82a893bbac341e622898893baf56c"  # audio.cpp main, read 2026-12-04
_BLOB = f"https://github.com/0xShug0/audio.cpp/blob/{AUDIOCPP}"
SOURCES = {
    "audiocpp-d3": {"url": f"{_BLOB}/docs/models/fish_drama3.md"},
    "cv3-tokenizer": {"url": f"{_BLOB}/src/models/cosyvoice3/tokenizer_text.cpp"},
    "fish-emotion-reference": {
        "url": "https://docs.fish.audio/api-reference/emotion-reference",
        "note": "read 2026-12-04: \"S3 Pro and Drama 3 accept the same [bracket] cues, plus paired scoped tags that "
                "change only the words they wrap\"; \"Bracket cues can use natural language descriptions and are not "
                "limited to a fixed set of tags\""},
    "fish-drama3-page": {
        "url": "https://fish.audio/drama-3/",
        "note": "read 2026-12-04: \"Put a direction or a sound in square brackets where it should happen\"; \"Try "
                "natural-language directions, beyond the preset tags\"; paired tags <whisper>, <slow>, <stress> "
                "\"apply only to the words you select\""},
    "listen-2026-12-01": {
        "note": "Folivox expressive-tags spike, 2026-12-01, audio.cpp v0.9.4, seeds 7 and 11: on Drama 3 [whisper] "
                "whispered (-13.4 dB) and [pause] made a 0.9-1.0 s gap; neither was read aloud"},
}
MEASURED = {"listen-2026-12-01": {"fish-drama3": {"whisper": True, "pause": True}}}
CARD = {"fish-drama3": "d3card", "fish-s2": "s2card"}
# why a reader takes free words: Fish S2's card, and for Drama 3 Fish's docs plus the owner's listening test
FREE = {"fish-s2": ["s2card"], "fish-drama3": ["fish-emotion-reference", "fish-drama3-page", "listen-2026-12-04"]}
_TYPES = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
# a bracketed tag in prose or an example; not a Markdown link [text](url) or [ref]: url, not a pip extra .[extra]
_TAG = re.compile(r"(?<![\w.])\[([a-z][a-z \-]{1,30})\](?![(\[:])")


def header(path: Path) -> dict:
    """A GGUF's key/value header, without its tensors."""
    with path.open("rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError(f"{path} is not a GGUF")
        f.read(4)
        _, n = struct.unpack("<QQ", f.read(16))

        def string() -> str:
            (k,) = struct.unpack("<Q", f.read(8))
            return f.read(k).decode("utf-8", "replace")

        def value(t: int):
            if t == 8:
                return string()
            if t == 9:
                (et,) = struct.unpack("<I", f.read(4))
                (k,) = struct.unpack("<Q", f.read(8))
                if et in _TYPES:
                    fmt = _TYPES[et]
                    return list(struct.unpack(f"<{k}{fmt[1]}", f.read(k * struct.calcsize(fmt))))
                return [value(et) for _ in range(k)]
            fmt = _TYPES[t]
            return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]

        out = {}
        for _ in range(n):
            key = string()
            (t,) = struct.unpack("<I", f.read(4))
            out[key] = value(t)
        return out


def embedded(h: dict) -> dict[str, bytes]:
    names, offs = h.get("audiocpp.embedded_files.names", []), h.get("audiocpp.embedded_files.offsets", [])
    data = bytes(h.get("audiocpp.embedded_files.data", []))
    return {n: data[offs[i]:offs[i + 1]] for i, n in enumerate(names)}


def added_tokens(files: dict[str, bytes]) -> list[str]:
    toks: list[str] = []
    for name, blob in files.items():
        if not name.endswith(("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json")):
            continue
        d = json.loads(blob)
        toks += [t["content"] for t in d.get("added_tokens", [])]
        toks += [v["content"] for v in d.get("added_tokens_decoder", {}).values()]
        toks += [t if isinstance(t, str) else t.get("content", "") for t in d.get("additional_special_tokens", [])]
    return list(dict.fromkeys(t for t in toks if t))


def text_tags(tokens: list[str]) -> list[str]:
    """The tokens that are bracketed tags a text can carry (not <|control|> tokens)."""
    return [t for t in tokens if re.fullmatch(r"\[[a-z][a-z_\-]*\]", t)]


def at_commit(audiocpp: Path, path: str) -> str:
    """``path`` in audio.cpp as it is at AUDIOCPP."""
    return subprocess.run(["git", "-C", str(audiocpp), "show", f"{AUDIOCPP}:{path}"], check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout


def cosyvoice3_tokens(audiocpp: Path) -> list[str]:
    """The text tags audio.cpp adds to CosyVoice 3's tokenizer: [breath], <strong>, … up to its phoneme tokens ([AA],
    then the pinyin initials and finals), which are pronunciation, not tags."""
    src = at_commit(audiocpp, "src/models/cosyvoice3/tokenizer_text.cpp")
    out = []
    for tok in re.findall(r'emplace_back\("([^"]+)",\s*\d+\)', src):
        if re.fullmatch(r"\[[A-Z]+\d?\]", tok):
            break
        if re.fullmatch(r"\[[a-z][a-z_\-]*\]|</?[a-z]+>", tok):
            out.append(tok)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, required=True)
    ap.add_argument("--audiocpp", type=Path, required=True)
    ap.add_argument("--listening", type=Path)
    a = ap.parse_args()
    db = json.loads(DB.read_text(encoding="utf-8"))
    readers: dict[str, dict] = {}
    measured = dict(MEASURED)
    if a.listening:
        test = json.loads(a.listening.read_text(encoding="utf-8"))
        SOURCES[test["id"]] = {"note": test["note"]}
        measured[test["id"]] = {k: v for k, v in test.items() if k not in ("id", "note")}
    for gguf in sorted(a.weights.rglob("*.gguf")):
        h = header(gguf)
        reader = FAMILY.get(h.get("audiocpp.model_spec.family", ""))
        if reader is None or reader in readers:
            continue
        files = embedded(h)
        tokens = added_tokens(files)
        r = readers[reader] = {"gguf": gguf.name, "added_tokens": len(tokens), "tokenizer_tags": text_tags(tokens),
                               "tags": {}}
        card = files.get("README.md", b"").decode("utf-8", "replace")
        if reader in CARD:
            for tag in sorted(set(_TAG.findall(card)) - {"tag"}):
                r["tags"].setdefault(tag, []).append(CARD[reader])
    cv = readers.setdefault("cosyvoice3", {"tags": {}})
    cv["tokenizer_tags"] = cosyvoice3_tokens(a.audiocpp)  # audio.cpp adds them; the GGUF has only the base BPE
    for tok in cv["tokenizer_tags"]:
        cv["tags"].setdefault(tok.strip("[]<>/"), []).append("cv3-tokenizer")
    d3 = readers.setdefault("fish-drama3", {"tags": {}})
    doc = at_commit(a.audiocpp, "docs/models/fish_drama3.md")
    for tag in set(_TAG.findall(doc)):
        d3["tags"].setdefault(tag, []).append("audiocpp-d3")
    for sid, verdicts in measured.items():
        for reader, tags in verdicts.items():
            for tag, kept in tags.items():
                if kept:
                    readers.setdefault(reader, {"tags": {}})["tags"].setdefault(tag, []).append(sid)
    by_id = {s["id"]: s for s in db["sources"]}
    for k, v in SOURCES.items():  # a source already listed gets this record (a pinned URL replaces main)
        if k in by_id:
            by_id[k].clear()
            by_id[k].update({"id": k, **v})
        else:
            db["sources"].append({"id": k, **v})
            by_id[k] = db["sources"][-1]
    for reader, why in FREE.items():  # any words in brackets
        if reader in readers and all(s in by_id for s in why):
            readers[reader]["free"] = True
            readers[reader]["free_sources"] = why
    by_tag = {t["tag"]: t for t in db["tags"]}
    for tag, srcs in readers["fish-drama3"]["tags"].items():  # the tags heard or documented on Drama 3
        entry = by_tag.get(tag)
        if entry is None:
            entry = by_tag[tag] = {"tag": tag, "category": "sound", "models": [], "sources": []}
            db["tags"].append(entry)
        entry["models"] = sorted({*entry["models"], "drama3"}, key=["s2", "drama3"].index)
        entry["sources"] = list(dict.fromkeys([*entry["sources"], *srcs]))
    for r in readers.values():
        r["tags"] = {k: sorted(set(v)) for k, v in sorted(r["tags"].items())}
    db["readers"] = {"note": "Where each reader's own tags come from: tokenizer (a token of the model), a source id "
                             "from 'sources' (card, docs) or a listening test. Rebuilt by tools/reader_tags.py.",
                     **dict(sorted(readers.items()))}
    DB.write_text(json.dumps(db, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, r in sorted(readers.items()):
        print(f"{name}: {len(r['tags'])} tags; tokenizer tags: {r.get('tokenizer_tags', [])}")


if __name__ == "__main__":
    main()
