#!/usr/bin/env python3
"""Time from a finished m4b to "abs-deliver: delivered <title>", against a test Audiobookshelf (never the live library).

Plays Folivox's chapter outbox as a single-chapter book: chapter 001 .m4a and book.json (done false), then, GAP_S later,
the .m4b and book.json done true (the 11.6 s outbox-to-m4b gap measured on a 30-minute book). abs_deliver.py runs as its
own loop (its main()) with the given INTERVAL_S and SETTLE_S, started a random fraction of an interval before the chapter,
as a long-running loop is at a random phase when a render ends. Each repeat uses a fresh title, so ABS's duplicate rule
never applies.

    python3 abs_deliver_latency.py --script .../abs_deliver.py --abs-url http://TEST_ABS_HOST --token-file token \
        --library LIB --folder FOLDER --work DIR --interval 10 --settle 30 --repeats 3
"""
import argparse, json, os, random, re, subprocess, sys, time
from pathlib import Path

GAP_S = 11.6


def chapter_audio(path: Path, minutes: float) -> None:
    if path.exists():
        return
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=d={minutes * 60}:c=pink:a=0.05",
                    "-ac", "1", "-ar", "24000", "-c:a", "aac", "-b:a", "64k", "-f", "mp4", str(path)], check=True)


def tagged(src: Path, dst: Path, title: str, chapter: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-c", "copy", "-metadata", f"title={chapter}",
                    "-metadata", f"album={title}", "-metadata", "artist=Aesop", "-metadata", "album_artist=Aesop",
                    "-metadata", "track=1/1", "-f", "mp4", str(dst)], check=True)


def one(a: argparse.Namespace, n: int, audio: Path) -> float:
    title = f"Perf Fables {int(time.time())}-{n}"
    stem = f"Aesop - {title}"
    src = Path(a.work) / f"src-{a.interval}-{a.settle}-{n}"
    folder = src / ".chapters" / stem
    folder.mkdir(parents=True)
    env = {"PATH": os.environ["PATH"], "ABS_URL": a.abs_url, "ABS_TOKEN_FILE": a.token_file, "ABS_LIBRARY_ID": a.library,
           "ABS_FOLDER_ID": a.folder, "SRC_DIR": str(src), "INTERVAL_S": str(a.interval), "SETTLE_S": str(a.settle),
           "HEARTBEAT_FILE": str(src / ".alive"), "PYTHONUNBUFFERED": "1"}
    log = src / "deliver.log"
    with log.open("w") as out:
        proc = subprocess.Popen([sys.executable, "-I", a.script], env=env, stdout=out, stderr=subprocess.STDOUT)
    try:
        time.sleep(random.uniform(0, a.interval))
        name = "001 - The Fox and the Grapes.m4a"
        tagged(audio, folder / f".{name}.part", title, "The Fox and the Grapes")
        os.replace(folder / f".{name}.part", folder / name)
        book = {"title": title, "author": "Aesop", "series": "", "chapter_count": 1, "done": False,
                "chapters": [{"n": 1, "title": "The Fox and the Grapes", "file": name, "duration": a.minutes * 60}]}
        (folder / "book.json").write_text(json.dumps(book))
        time.sleep(GAP_S)
        tagged(audio, src / f".{stem}.m4b.part", title, title)
        os.replace(src / f".{stem}.m4b.part", src / f"{stem}.m4b")
        (folder / "book.json").write_text(json.dumps({**book, "done": True}))
        t0 = time.time()
        while time.time() - t0 < a.limit:
            if re.search(rf"abs-deliver: delivered {re.escape(title)}$", log.read_text(), re.M):
                return time.time() - t0
            if "failed" in log.read_text():
                raise SystemExit(log.read_text())
            time.sleep(0.2)
        raise SystemExit(f"not delivered in {a.limit} s:\n{log.read_text()}")
    finally:
        proc.terminate()
        proc.wait(10)


def main() -> None:
    p = argparse.ArgumentParser()
    for k in ("script", "abs_url", "token_file", "library", "folder", "work"):
        p.add_argument("--" + k.replace("_", "-"), required=True)
    p.add_argument("--interval", type=int, default=10)
    p.add_argument("--settle", type=float, default=30)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--minutes", type=float, default=30, help="length of the test chapter")
    p.add_argument("--limit", type=float, default=600)
    a = p.parse_args()
    audio = Path(a.work) / f"noise-{a.minutes:g}min.m4a"
    chapter_audio(audio, a.minutes)
    runs = [one(a, n, audio) for n in range(a.repeats)]
    print(json.dumps({"interval": a.interval, "settle": a.settle, "seconds": [round(r, 1) for r in runs],
                      "median": round(sorted(runs)[len(runs) // 2], 1)}))


if __name__ == "__main__":
    main()
