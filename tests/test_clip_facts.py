"""What the clip spike measured on 2026-12-01 (v0.9.4): which readers may share a render's server."""
import pytest

from folivox.ui import clip_facts


def test_the_release_and_the_fallback():
    assert clip_facts.RELEASE == "v0.9.4"
    assert clip_facts.SHARE == "never"


@pytest.mark.parametrize("family,expect", [("fish_audio", "queue"), ("cosyvoice3", "queue"), ("fish_drama3", "never"),
                                           ("some_new_family", "never"), (None, "never")])
def test_share_for_each_family(family, expect):
    assert clip_facts.share_for(family) == expect


def test_an_unmeasured_family_falls_back_to_SHARE(monkeypatch):
    monkeypatch.setattr(clip_facts, "SHARE", "retry")
    assert clip_facts.share_for("some_new_family") == "retry"
    assert clip_facts.share_for("fish_audio") == "queue"


def test_timings_are_the_spike_s():
    assert clip_facts.TIMINGS == {
        "fish_audio": clip_facts.Timing(load_s=14.0, clip_s=0.6, fragment_s=15.3),
        "cosyvoice3": clip_facts.Timing(load_s=6.0, clip_s=0.7, fragment_s=2.7),
        "fish_drama3": clip_facts.Timing(load_s=21.0, clip_s=7.6, fragment_s=89.0),
    }


def test_unmeasured_family_gets_the_default_timing():
    assert clip_facts.DEFAULT == clip_facts.Timing(load_s=60.0, clip_s=3.0, fragment_s=30.0)
    assert clip_facts.TIMINGS.get("some_new_family", clip_facts.DEFAULT) is clip_facts.DEFAULT
