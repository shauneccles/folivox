"""The spike's verdict is unmeasured until the owner runs it, so the facts hold the safe fallback."""
from folivox.ui import clip_facts


def test_unmeasured_defaults_never_share_a_render_server():
    assert clip_facts.RELEASE == "v0.9.4"
    assert clip_facts.SHARE == "never"
    assert clip_facts.TIMINGS == {}


def test_unmeasured_family_gets_the_default_timing():
    assert clip_facts.DEFAULT == clip_facts.Timing(load_s=60.0, clip_s=3.0, fragment_s=30.0)
    assert clip_facts.TIMINGS.get("fish_audio", clip_facts.DEFAULT) is clip_facts.DEFAULT
