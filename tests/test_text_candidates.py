"""The readings a round of "Which sounds right?" offers: the first round, then readings near the pick, widened (a
syllable more or less, letter clusters, two changes at once), never one heard already. The last test is the CPU
stand-in for the acceptance run (tools/perf/pron/pron_tune_sim.py on the GPU): a listener who picks the offered
reading nearest the target reaches 13 of the spike's 15 names within three rounds."""
import json
from pathlib import Path

from folivox.text import candidates as C
from folivox.text import readings as R

HERE = Path(__file__).parent
WORDS = json.loads((HERE / "fixtures" / "espeak_en.json").read_text("utf-8"))["words"]
TARGETS = json.loads((HERE / "fixtures" / "pron_targets.json").read_text("utf-8"))["names"]


def run(word: str) -> str:
    return WORDS[word]


def distance(a: R.Reading, b: R.Reading) -> int:
    """Phones to change, plus one when the loud syllable is another."""
    x, y = a.phones, b.phones
    d = list(range(len(y) + 1))
    for i, p in enumerate(x, 1):
        prev, d[0] = d[0], i
        for j, q in enumerate(y, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (p != q))
    return d[-1] + (a.stress != b.stress and len(a.syls) > 1)


def test_first_round_has_three_distinct():
    for word in TARGETS:
        offered = C.first_round(word, run=run)
        assert len(offered) == 3 and len({r.key() for r in offered}) == 3, word


def label(r: R.Reading) -> tuple[str, str]:
    """What a row shows: the respelling, and the loud part when another row has the same respelling."""
    return R.respell(r), R.loud(r)


def test_no_round_offers_the_same_label_twice_or_one_already_heard():
    for word in TARGETS:
        offered = C.first_round(word, run=run)
        assert len({label(r) for r in offered}) == len(offered), word
        heard = list(offered)
        for pick in offered:
            more = C.more_like(pick, {r.key() for r in heard}, word=word, run=run, shown={label(r) for r in heard})
            labels = [label(r) for r in more]
            assert len(set(labels)) == len(labels) and not set(labels) & {label(r) for r in heard}, (word, labels)


def test_never_repeats():
    pick = R.espeak_reading("Persephone", run=run)
    heard = {pick.key()}
    for _ in range(6):
        offered = C.more_like(pick, heard, word="Persephone", run=run)
        assert offered and not {r.key() for r in offered} & heard
        heard |= {r.key() for r in offered}
        pick = offered[0]


def test_offers_a_syllable_more_and_less():
    short = R.espeak_reading("Clytemnestra", run=run)  # klyt-mnes-truh: a syllable short
    assert len(short.syls) == 3
    heard, seen = {short.key()}, set()
    for _ in range(2):
        offered = C.more_like(short, heard, word="Clytemnestra", run=run)
        heard |= {r.key() for r in offered}
        seen |= {len(r.syls) for r in offered}
    assert 4 in seen
    four = R.from_arpabet("T AY0 R IY1 S IY0 AH0 S")
    heard, seen = {four.key()}, set()
    for _ in range(4):
        offered = C.more_like(four, heard, word="Tiresias", run=run)
        heard |= {r.key() for r in offered}
        seen |= {len(r.syls) for r in offered}
    assert 3 in seen


def rounds_to(word: str, target: R.Reading, limit: int = 3) -> int | None:
    """Rounds a nearest-pick listener needs to hear the target; "as written" (espeak-ng's reading here) comes first."""
    written = R.espeak_reading(word, run=run)
    offered = [written, *C.first_round(word, run=run)]
    heard = {r.key() for r in offered}
    pick = min(offered, key=lambda r: distance(r, target))
    for rnd in range(1, limit + 1):
        if distance(pick, target) == 0:
            return rnd
        if rnd == limit:
            return None
        offered = C.more_like(pick, heard, word=word, run=run)
        heard |= {r.key() for r in offered}
        pick = min([pick, *offered], key=lambda r: distance(r, target))
    return None


def test_reaches_the_targets():
    reached = {w: rounds_to(w, R.from_arpabet(t)) for w, t in TARGETS.items()}
    assert sum(r is not None for r in reached.values()) >= 13, reached
