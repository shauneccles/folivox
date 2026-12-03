"""What each engine can take: which voices, and whether speed, device and the quality check apply.

One place for the rules the studio shows a guest; the engine rules themselves live where they are enforced
(fish_check, consent, builds, pipeline) and are only asked here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from folivox.ui.ownership import Owners
from folivox.ui.people import OWNER_ID
from folivox.voices import VoiceEntry

VoiceKind = Literal["bundled", "recorded", "designed", "public"]

# A reader's name, as the owner reads it in a sentence. Where it runs and what it costs are `local` and `paid`
# (review M2: a suffix in the name had to be cut off by every caller).
LABELS = {
    "cosyvoice3": "CosyVoice 3",
    "fish-s2": "Fish S2 Pro",
    "fish-drama3": "Fish Drama 3",
    "voxcpm2": "VoxCPM2",
    "fish": "Fish Audio online",
    "gemini": "Gemini online",
    "openai": "OpenAI online",
    "elevenlabs": "ElevenLabs online",
    "cartesia": "Cartesia online",
}

BUNDLED_ON_FISH = ("These built-in voices are recordings of real readers, so Fish engines can't use them. "
                   "Pick your own voice or a made one, or switch to CosyVoice 3.")
PUBLIC_OFF_COSYVOICE = "This voice is of a public figure, so it only works with CosyVoice 3."
LOCAL_ON_CLOUD = "Online engines use their own voices."
# A guest names readers by what they are good at, never a model's name (reader choice, review 2026-12-03): the reasons
# above that name one, in a guest's words. The owner's keep the names.
GUEST_REASONS = {
    BUNDLED_ON_FISH: ("These built-in voices are recordings of real readers, so some of the studio's readers can't use "
                      "them. Pick your own voice or a made one, or try another reader."),
    PUBLIC_OFF_COSYVOICE: "This voice is of a public figure, so only one of the studio's readers can use it.",
}


@dataclass(frozen=True)
class EngineCaps:
    name: str
    label: str
    local: bool
    paid: bool
    voice_kinds: frozenset[VoiceKind]  # local voices this engine accepts; empty for cloud preset-only engines
    speed: bool
    device: bool
    quality_check: bool
    attribution: str | None = None  # "Built with Fish Audio": shown wherever the reader is chosen or shown


def engine_caps(name: str) -> EngineCaps:
    from folivox.pipeline import is_cloud
    from folivox.tts import consent, runtime
    from folivox.tts.builds import is_fish_engine
    from folivox.tts.fish_check import bundled_voices_allowed

    cloud = is_cloud(name)  # raises for an unknown engine
    fish = is_fish_engine(name)
    kinds: set[VoiceKind] = set()
    if not cloud and fish:
        kinds = {"recorded", "designed"} | ({"bundled"} if bundled_voices_allowed() else set())
    elif not cloud:  # a public figure's voice reads only with CosyVoice 3 (tts.consent)
        kinds = {"bundled", "recorded", "designed"} | ({"public"} if name == consent.ENGINE else set())
    return EngineCaps(
        name=name, label=LABELS.get(name, name), local=not cloud, paid=cloud, voice_kinds=frozenset(kinds),
        speed=not cloud and not fish,
        device=name == "cosyvoice3" and runtime.resolve(name) == "pytorch",
        quality_check=not cloud, attribution=attribution(name) if not cloud else None)


def sample_too_long(entry: VoiceEntry, engine: str) -> str | None:
    """VoxCPM2 takes a sample only as long as its server's encoder has room for (tts.voxcpm2.capacity): a longer one
    is said here, before the click, rather than refused by the server mid-render (2026-12-04)."""
    if engine != "voxcpm2":
        return None
    from folivox.tts import voxcpm2

    secs = voxcpm2.clip_seconds(entry.path)
    return None if secs is None else voxcpm2.too_long(secs)


def attribution(engine: str) -> str | None:
    """The line the engine's licence asks the studio to show (both Fish licences: "Built with Fish Audio")."""
    from folivox.tts import licences
    from folivox.tts.builds import is_fish_engine

    return licences.ATTRIBUTION if is_fish_engine(engine) else None


def guest_class(engine: str) -> str:
    """guest-usable, guest-with-terms or owner-only, as the catalog says (see folivox.tts.builds)."""
    from folivox.tts import builds

    return builds.guest_class(engine)


def terms_due(person, engine: str):
    """The licence this guest has to accept before using the engine, or None: the engine needs none, the person is
    the owner (who accepts in the classic studio), or they accepted this very text (same version and sha256)."""
    from folivox.tts import builds, licences

    if person.role == "owner":
        return None
    lic = builds.guest_terms(engine)
    if lic is None:
        return None
    record = person.terms.get(lic.id) if isinstance(person.terms, dict) else None
    return None if isinstance(record, dict) and licences.is_accepted(lic, {lic.id: record}) else lic


def voice_kind(entry: VoiceEntry, owners: Owners) -> VoiceKind:
    """Public beats designed beats recorded beats bundled."""
    from folivox.tts.consent import is_public
    from folivox.tts.fish_check import is_bundled_voice

    if is_public(entry.name):
        return "public"
    origin = owners.meta("voice", entry.id).get("origin")
    if origin == "designed":
        return "designed"
    if origin == "recorded":
        return "recorded"
    return "bundled" if entry.bundled or is_bundled_voice(entry.path or None) else "recorded"


def voice_shared(entry: VoiceEntry, owners: Owners) -> bool:
    """An owner's own voice (recorded or designed) that the owner has switched on for every guest."""
    from folivox.tts.consent import is_public
    from folivox.tts.fish_check import is_bundled_voice

    return (owners.meta("voice", entry.id).get("shared") is True and owners.owner_of("voice", entry.id) == OWNER_ID
            and not (entry.bundled or is_bundled_voice(entry.path or None) or is_public(entry.name)))


def saved_voice_key(engine: str, voice_id: str) -> str:
    """The ownership record of a voice the owner kept in a provider account (tts/saved.py): its share flag lives
    there, as a catalog voice's does."""
    return f"{engine}:{voice_id}"


def saved_voice_shared(engine: str, voice: str, owners: Owners) -> bool:
    """A voice kept in the provider account (by id or name) that the owner shares with guests."""
    from folivox.tts import saved

    found = saved.find(engine, voice)
    return found is not None and owners.meta("voice", saved_voice_key(engine, found["id"])).get("shared") is True


def voice_visible(entry: VoiceEntry, pid: str, owners: Owners) -> bool:
    """Guests see the built-in voices, the owner's shared ones and their own; the owner, every voice."""
    from folivox.tts.fish_check import is_bundled_voice

    return (pid == OWNER_ID or entry.bundled or is_bundled_voice(entry.path or None)
            or owners.owner_of("voice", entry.id) == pid or voice_shared(entry, owners))


def voice_reason(entry: VoiceEntry, engine: str, owners: Owners) -> str | None:
    """Why this engine cannot use the voice, in words a guest can act on; None when it can."""
    caps = engine_caps(engine)
    kind = voice_kind(entry, owners)
    if kind in caps.voice_kinds:
        return sample_too_long(entry, engine)
    if not caps.local:
        return LOCAL_ON_CLOUD
    if kind == "public":
        return PUBLIC_OFF_COSYVOICE
    return BUNDLED_ON_FISH
