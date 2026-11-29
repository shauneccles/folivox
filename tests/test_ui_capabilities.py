"""Engine capabilities and voice rules: each rule pinned by one test."""
from pathlib import Path

import pytest

from folivox import config
from folivox.ui import capabilities as cap
from folivox.ui.capabilities import engine_caps, voice_kind, voice_reason
from folivox.ui.ownership import Owners
from folivox.voices import VoiceEntry

CLOUD = ("fish", "gemini", "openai", "elevenlabs", "cartesia")
FISH = ("fish-s2", "fish-drama3")


@pytest.fixture(autouse=True)
def _config(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_RUNTIME", raising=False)
    config.load.cache_clear()
    yield
    config.load.cache_clear()


@pytest.fixture
def owners(tmp_path):
    return Owners(tmp_path / "owners.json")


def make(owners, kind):
    """A voice of the given kind."""
    e = VoiceEntry(id=f"v-{kind}", name="Some Person (public)" if kind == "public" else f"Voice {kind}",
                   gender="f", lang="en", transcript="x", bundled=kind == "bundled",
                   path=Path(f"/data/{kind}.wav"))
    if kind in ("recorded", "designed"):
        owners.set("voice", e.id, "owner", origin=kind)
    return e


def allow_bundled(tmp_path):
    (tmp_path / "config.toml").write_text("[fish]\nallow_bundled_voices = true\n")
    config.load.cache_clear()

def test_cosyvoice3_bundled_ok(owners):
    assert voice_reason(make(owners, "bundled"), "cosyvoice3", owners) is None

def test_cosyvoice3_recorded_ok(owners):
    assert voice_reason(make(owners, "recorded"), "cosyvoice3", owners) is None

def test_cosyvoice3_designed_ok(owners):
    assert voice_reason(make(owners, "designed"), "cosyvoice3", owners) is None

def test_cosyvoice3_public_ok(owners):
    assert voice_reason(make(owners, "public"), "cosyvoice3", owners) is None

def test_fish_s2_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "fish-s2", owners) == cap.BUNDLED_ON_FISH


def test_fish_s2_bundled_ok_when_allowed(owners, tmp_path):
    allow_bundled(tmp_path)
    assert voice_reason(make(owners, "bundled"), "fish-s2", owners) is None


def test_fish_s2_recorded_ok(owners):
    assert voice_reason(make(owners, "recorded"), "fish-s2", owners) is None


def test_fish_s2_designed_ok(owners):
    assert voice_reason(make(owners, "designed"), "fish-s2", owners) is None


def test_fish_s2_public_refused_even_when_bundled_allowed(owners, tmp_path):
    allow_bundled(tmp_path)
    assert voice_reason(make(owners, "public"), "fish-s2", owners) == cap.PUBLIC_OFF_COSYVOICE

def test_fish_drama3_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "fish-drama3", owners) == cap.BUNDLED_ON_FISH


def test_fish_drama3_bundled_ok_when_allowed(owners, tmp_path):
    allow_bundled(tmp_path)
    assert voice_reason(make(owners, "bundled"), "fish-drama3", owners) is None


def test_fish_drama3_recorded_ok(owners):
    assert voice_reason(make(owners, "recorded"), "fish-drama3", owners) is None


def test_fish_drama3_designed_ok(owners):
    assert voice_reason(make(owners, "designed"), "fish-drama3", owners) is None


def test_fish_drama3_public_refused_even_when_bundled_allowed(owners, tmp_path):
    allow_bundled(tmp_path)
    assert voice_reason(make(owners, "public"), "fish-drama3", owners) == cap.PUBLIC_OFF_COSYVOICE

def test_fish_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "fish", owners) == cap.LOCAL_ON_CLOUD

def test_fish_recorded_refused(owners):
    assert voice_reason(make(owners, "recorded"), "fish", owners) == cap.LOCAL_ON_CLOUD

def test_fish_designed_refused(owners):
    assert voice_reason(make(owners, "designed"), "fish", owners) == cap.LOCAL_ON_CLOUD

def test_fish_public_refused(owners):
    assert voice_reason(make(owners, "public"), "fish", owners) == cap.LOCAL_ON_CLOUD

def test_gemini_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "gemini", owners) == cap.LOCAL_ON_CLOUD

def test_gemini_recorded_refused(owners):
    assert voice_reason(make(owners, "recorded"), "gemini", owners) == cap.LOCAL_ON_CLOUD

def test_gemini_designed_refused(owners):
    assert voice_reason(make(owners, "designed"), "gemini", owners) == cap.LOCAL_ON_CLOUD

def test_gemini_public_refused(owners):
    assert voice_reason(make(owners, "public"), "gemini", owners) == cap.LOCAL_ON_CLOUD

def test_openai_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "openai", owners) == cap.LOCAL_ON_CLOUD

def test_openai_recorded_refused(owners):
    assert voice_reason(make(owners, "recorded"), "openai", owners) == cap.LOCAL_ON_CLOUD

def test_openai_designed_refused(owners):
    assert voice_reason(make(owners, "designed"), "openai", owners) == cap.LOCAL_ON_CLOUD

def test_openai_public_refused(owners):
    assert voice_reason(make(owners, "public"), "openai", owners) == cap.LOCAL_ON_CLOUD

def test_elevenlabs_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "elevenlabs", owners) == cap.LOCAL_ON_CLOUD

def test_elevenlabs_recorded_refused(owners):
    assert voice_reason(make(owners, "recorded"), "elevenlabs", owners) == cap.LOCAL_ON_CLOUD

def test_elevenlabs_designed_refused(owners):
    assert voice_reason(make(owners, "designed"), "elevenlabs", owners) == cap.LOCAL_ON_CLOUD

def test_elevenlabs_public_refused(owners):
    assert voice_reason(make(owners, "public"), "elevenlabs", owners) == cap.LOCAL_ON_CLOUD

def test_cartesia_bundled_refused(owners):
    assert voice_reason(make(owners, "bundled"), "cartesia", owners) == cap.LOCAL_ON_CLOUD

def test_cartesia_recorded_refused(owners):
    assert voice_reason(make(owners, "recorded"), "cartesia", owners) == cap.LOCAL_ON_CLOUD

def test_cartesia_designed_refused(owners):
    assert voice_reason(make(owners, "designed"), "cartesia", owners) == cap.LOCAL_ON_CLOUD

def test_cartesia_public_refused(owners):
    assert voice_reason(make(owners, "public"), "cartesia", owners) == cap.LOCAL_ON_CLOUD


def test_voice_kind_precedence(owners):
    e = VoiceEntry(id="p", name="Famous (public)", gender="m", lang="en", transcript="x", bundled=True)
    owners.set("voice", "p", "owner", origin="designed")
    assert voice_kind(e, owners) == "public"
    e2 = VoiceEntry(id="d", name="Mine", gender="m", lang="en", transcript="x", bundled=True)
    owners.set("voice", "d", "owner", origin="designed")
    assert voice_kind(e2, owners) == "designed"
    owners.set("voice", "d", "owner", origin="recorded")
    assert voice_kind(e2, owners) == "recorded"
    owners.drop("voice", "d")
    assert voice_kind(e2, owners) == "bundled"


def test_voice_kind_bundled_by_path(owners):
    from folivox.voices import PACKAGE_DIR

    e = VoiceEntry(id="b", name="Reader", gender="f", lang="en", transcript="x", path=PACKAGE_DIR / "b.wav")
    assert voice_kind(e, owners) == "bundled"


def test_labels_are_the_guest_facing_names():
    assert engine_caps("cosyvoice3").label == "CosyVoice 3 \u2014 free, on the studio's computer"
    assert engine_caps("fish-s2").label == "Fish S2 Pro \u2014 free, on the studio's computer"
    assert engine_caps("fish-drama3").label == "Fish Drama 3 \u2014 free, on the studio's computer"
    assert engine_caps("fish").label == "Fish Audio online \u2014 paid"
    assert engine_caps("gemini").label == "Gemini online \u2014 paid"


def test_local_and_paid_flags():
    for n in ("cosyvoice3", *FISH):
        assert engine_caps(n).local and not engine_caps(n).paid
    for n in CLOUD:
        assert engine_caps(n).paid and not engine_caps(n).local and engine_caps(n).voice_kinds == frozenset()


def test_speed_only_on_cosyvoice3():
    assert engine_caps("cosyvoice3").speed
    assert not any(engine_caps(n).speed for n in (*FISH, *CLOUD))


def test_device_only_for_cosyvoice3_on_pytorch(monkeypatch):
    monkeypatch.setenv("FOLIVOX_RUNTIME", "pytorch")
    assert engine_caps("cosyvoice3").device
    assert not any(engine_caps(n).device for n in (*FISH, *CLOUD))
    monkeypatch.setenv("FOLIVOX_RUNTIME", "native")
    assert not engine_caps("cosyvoice3").device


def test_unknown_engine_raises():
    with pytest.raises(Exception):
        engine_caps("nope")


def test_reasons_have_no_cli_or_config():
    for r in (cap.BUNDLED_ON_FISH, cap.PUBLIC_OFF_COSYVOICE, cap.LOCAL_ON_CLOUD):
        assert "folivox " not in r and "config.toml" not in r and "_" not in r
