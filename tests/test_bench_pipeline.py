"""scripts/perf/bench_pipeline.py reads what a render records (folivox.timing) and sums up its repeats."""

import importlib.util
import json
from pathlib import Path

from folivox import timing
from folivox.journal import Journal, Take

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "perf" / "bench_pipeline.py"


def load():
    spec = importlib.util.spec_from_file_location("bench_pipeline", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_with(synth):
    now = [0.0]
    t = timing.Timings(clock=lambda: now[0])
    t.add("model_load", 0.0, 2.0)
    t.add("synth", 2.0, 2.0 + synth)
    t.fragment(synth, 0.0, 30.0, 1)
    now[0] = 2.0 + synth + 1.0
    t.stop()
    return t.summary()


def test_the_bench_reads_a_journals_runs_and_takes_the_median(tmp_path):
    bench = load()
    runs = []
    for i, synth in enumerate((5.0, 9.0, 6.0)):
        work = tmp_path / f"r{i}" / "work"
        j = Journal(work / "Book.folivox")
        j.add_run(0.0, "render", "done", run_with(synth))
        j.close()
        runs.append({"exit": 0, "host_wall": 10.0 + synth, **bench.read_journal(work)})
    s = bench.summarize(runs)
    assert s["stages"]["synth"] == {"median": 6.0, "min": 5.0, "max": 9.0}
    assert s["stages"]["model_load"]["median"] == 2.0 and s["stages"]["idle"]["median"] == 1.0
    assert s["rtf"]["median"] == round(9.0 / 30.0, 4) and s["host_wall_median"] == 16.0
    json.dumps(s)  # written to the results file


def test_a_journal_from_before_the_timings_still_gives_rtf(tmp_path):
    bench = load()
    work = tmp_path / "work"
    j = Journal(work / "Book.folivox")
    j.db.execute("DROP TABLE runs")
    j.record(Take("k1", 20.0, None, None, 1, 4.0))
    j.record(Take("k2", 10.0, None, None, 2, 3.0))
    j.close()
    got = bench.read_journal(work)
    assert got == {"takes_only": {"fragments": 2, "audio": 30.0, "synth_seconds": 7.0, "takes": 3}}
    s = bench.summarize([{"exit": 0, "host_wall": 15.0, **got}])
    assert s["rtf"]["median"] == 0.5
