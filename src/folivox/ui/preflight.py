"""Preflight: every reason a render or preview would not start, found before the click and listed at once.

:func:``check`` is pure: every lookup it needs comes through :class:``Env``, so the studio passes real ones
(:func:``studio_env``) and the tests pass fakes. No lookup loads a model, installs anything or calls a provider. The
messages are for a guest: no command lines, settings files or environment variables.
"""
from __future__ import annotations

import functools
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from folivox.providers import ProviderError
from folivox.tts.builds import OWNER_ONLY
from folivox.ui.allowance import money
from folivox.ui.capabilities import GUEST_REASONS, EngineCaps, engine_caps
from folivox.ui.people import Person
from folivox.voices import VoiceEntry

NO_CHAPTERS = "Pick at least one chapter."
ENGINE_NOT_ALLOWED = "This reader isn't available to you."
ENGINE_NOT_INSTALLED = "This reader isn't ready yet. Ask the studio's owner."
# the owner's set-up blockers name the am5 play, which owns engines, licences and keys (owner render controls)
ENGINE_NOT_INSTALLED_OWNER = ("This engine isn't installed yet. The am5 play installs the engines in narrate_engines: "
                              "run mise run apply:host am5 in homelab, then check again.")
LICENCE_NEEDED = "This reader's licence hasn't been accepted yet. Ask the studio's owner."
LICENCE_NEEDED_OWNER = ("This engine's licence hasn't been accepted yet. The am5 play accepts it when it installs the "
                        "engine: run mise run apply:host am5 in homelab, then check again.")
OWNER_ONLY_READER = "This reader is kept for the studio's owner. Pick another reader."  # a grant from before the guard
TERMS_NEEDED = "Before your first book with this reader, read its terms and accept them."
# A book in a language the reader cannot read is blocked only when detection over at least this many letters of its text
# agrees with the book's language; a short text ("Ann's own tale." reads as Czech) or a language from the file's
# details (an EPUB's dc:language, a DOCX's language property) that the text does not confirm is told as a note
LANGUAGE_SURE_LETTERS = 1000
SET_LANGUAGE = "set_language"  # the code and the fix of "This looks like Greek, not English." (Problem.lang)
LANGUAGE_DOUBT = "language_doubt"  # "This doesn't look like English.": the text's language can't be named
PICK_LANGUAGE = "pick_language"  # its fix: the Book step's language choice
MEMORY_BUSY = "The studio is busy right now. Try again in a few minutes."  # a guest's memory gate (the owner's: detail)
NO_KEY = "The online service isn't connected yet. Ask the studio's owner."
NO_KEY_OWNER = ("There's no key for this service on the server. The am5 play writes the keys from Secret Manager: "
                "run mise run apply:host am5 in homelab, then check again.")
# The services whose key the am5 play writes (homelab ansible/tasks/am5.yml: FISH_API_KEY). Running it again adds no
# other service's key, so the owner is not sent there for one.
PLAY_KEYS = frozenset({"fish"})
NO_KEY_OWNER_ELSEWHERE = ("There's no key for this service on the server, and the am5 play writes only the Fish key. "
                          "Pick another reader, or add this service's key to the play in homelab first.")


def no_key_owner(*engines: str) -> str:
    """The owner's line for a missing key: run the play when it writes one of these services' keys, else say it
    doesn't."""
    return NO_KEY_OWNER if PLAY_KEYS & set(engines) else NO_KEY_OWNER_ELSEWHERE
VOICE_UNKNOWN = "Pick a voice."
OWNERS_CLOUD_VOICE = "This voice is kept for the studio's owner. Pick one of the service's voices."

# Options the new studio may send, by what they need from the engine (see EngineCaps). Anything else is dropped:
# where files go, the engine itself, fragment sizes and the cloud voice modes are not the guest's to set.
COMMON_OPTIONS = frozenset({"depth", "preview_chars", "mp3", "bitrate", "max_chars"})
# The owner's render controls (owner render controls design, 2026-12-04): a guest's are dropped before the plan is made
OWNER_OPTIONS = frozenset({"takes", "qa_level", "max_chars", "tts_model"})
LOCAL_OPTIONS = frozenset({"stress"})  # stress marks are local-engine markup; a cloud voice would read them aloud
SPEED_OPTIONS = frozenset({"speed"})
DEVICE_OPTIONS = frozenset({"device"})
QUALITY_OPTIONS = frozenset({"qa", "qa_level", "takes"})
PAID_OPTIONS = frozenset({"tts_model", "max_cost"})
READINESS_UNKNOWN = "This reader can't be checked right now."  # a readiness lookup failed (see readiness)
ALLOWANCE_SPENT = "Nothing is left of your allowance, so an online reader can't read for you now."
PRICE_UNKNOWN = "The price of this service isn't known, so it can't be used from here. Ask the studio's owner."
COST_UNKNOWN_UNCONFIRMED = "The cost of this isn't known. Tick to confirm."
# several voices (the book's cast): its checks and their fix, which opens the Characters panel
OPEN_CAST = "open_cast"
NO_CAST = "This book has no cast yet. Find who speaks under Characters."
NO_CAST_CHOSEN = ("The chapters you chose aren't marked yet, so only the narrator would read them. Find who speaks "
                  "under Characters.")
NO_CAST_SPEECH = "Only the narrator speaks in the chapters you chose. Make them with one voice."
# phase 4 adds its fix, "Mark them again"; until then it says what happened and offers nothing
NO_CAST_STALE = "The chapters you chose changed since their cast was found, so only the narrator would read them."
CAST_READER = "This reader can't read several voices. Try another reader."
CAST_READER_OWNER = "Several voices need CosyVoice 3, VoxCPM2 or a Fish reader."
# why a character's voice can't read for this plan: a warning, never a block (owner decision 6); the character is read
# by Everyone else's voice instead (owner decision 7), or by the narrator's
CAST_MADE_ONLINE = "{name}'s voice is made online, which this studio doesn't do."
CAST_FISH_ON_LOCAL = "{name}'s voice is a Fish Audio voice, which this reader can't use."
CAST_CATALOG_ON_FISH = "{name}'s voice can't be read by Fish Audio online."
CAST_NOT_FOR_READER = "{name}'s voice is one this reader can't use."  # a guest's words for the two above
CAST_GONE = "{name}'s voice isn't available."
EVERYONE_ELSE = "Everyone else"  # the cast's entry for every character without a voice of their own

_ENV_CLAUSE = re.compile(r",?\s*(?:or\s+)?set\s+[A-Z][A-Z0-9_]*=\S*[^.]*")  # "…, or set FOO=1 to start anyway"


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    blocking: bool
    fix: str | None = None  # a UI action name, never prose
    lang: str | None = None  # set_language's language: the one the text reads as
    speaker: int | None = None  # open_cast's character: the panel opens at them


@dataclass(frozen=True)
class Plan:
    person: Person
    book_id: str
    chapters: list[int]
    engine: str
    voice: str  # a catalog voice id for a local engine; for an online one, one of the provider's voices
    kind: Literal["preview", "render"]
    options: dict
    confirm_cost: bool
    voices: Literal["one", "cast"] = "one"  # one voice reads the book, or its cast (the markup's speakers) does


@dataclass(frozen=True)
class Estimate:
    seconds: float  # length of the audio
    usd: float | None  # 0.0 for local engines; None: the provider's price is not known


@dataclass(frozen=True)
class CastSpeaker:
    id: int
    name: str
    voice: str  # a catalog voice id, "fish:<id>", "fish-design:…", "fish-clone:…"; "": the narrator's voice


@dataclass(frozen=True)
class Cast:
    """A book's cast in the chapters being made, at one split: the speakers who read something there other than the
    narrator, the chosen chapters whose marking no longer matches their text, the places still to check in them, and
    the chosen chapters not marked at all (the narrator reads the last two kinds)."""
    speakers: list[CastSpeaker]
    stale: int
    doubts: int
    unmarked: int
    everyone_else: str = ""  # the voice reading every character without one of their own; "": the narrator's


@dataclass(frozen=True)
class Env:
    caps: Callable[[str], EngineCaps]  # raises for an unknown engine
    voice: Callable[[Person, str], VoiceEntry | None]  # a catalog voice this person may use, by id
    voice_reason: Callable[[VoiceEntry, str], str | None]  # (voice, engine): why the engine cannot use it
    installed: Callable[[str], bool]  # a local engine is ready to run
    weights_ready: Callable[[str], bool]  # a local engine's model is here: starting it downloads nothing
    licence_accepted: Callable[[str], bool]
    key_present: Callable[[str], bool]  # an online engine's key is in the environment or saved
    saved_voice: Callable[[str, str], bool]  # (engine, voice): one the owner kept in the provider account
    saved_shared: Callable[[str, str], bool]  # (engine, voice): one of those, shared with guests
    book_languages: Callable[[str, int], tuple[str, list[str]]]  # (book_id, depth) -> (its language, others most first)
    reads: Callable[[str, str], bool]  # (engine, language): the engine reads it here
    speaks: Callable[[str, str], bool]  # (engine, language): the engine reads a book written in it
    detected: Callable[[str, int], tuple[str | None, int]]  # (book_id, depth) -> (the text's language, letters read)
    language_chosen: Callable[[str], bool]  # book_id: the person saved its language (book_settings)
    language_name: Callable[[str], str]
    memory: Callable[[str], str | None]  # the memory gate's reason not to start a local engine
    estimate: Callable[[str, str, list[int], str, dict], Estimate]  # (book_id, engine, chapters, kind, options)
    left: Callable[[Person], float | None]  # allowance left; None: unlimited (the owner)
    price_known: Callable[[str], bool]  # an online engine publishes a price (a guest's allowance can hold it)
    guest_class: Callable[[str], str]  # guest-usable | guest-with-terms | owner-only (folivox.tts.builds)
    terms_due: Callable[[Person, str], bool]  # (person, engine): a licence this guest has yet to accept
    # (book_id, depth, chapters 1-based): the cast of those chapters; None: the book has no cast anywhere
    cast: Callable[[str, int, list[int]], Cast | None]
    markup_running: Callable[[str], bool]  # book_id: a markup run is changing its cast and tags now


def _usd(x: float, up: bool = True) -> str:
    return money(x, up)


def _without_env(message: str) -> str:
    return _ENV_CLAUSE.sub("", message)


def _applicable(caps: EngineCaps, options: dict, voices: str = "one") -> dict:
    keys = set(COMMON_OPTIONS)
    for wanted, group in ((caps.local, LOCAL_OPTIONS), (caps.speed, SPEED_OPTIONS), (caps.device, DEVICE_OPTIONS),
                          (caps.quality_check, QUALITY_OPTIONS), (caps.paid, PAID_OPTIONS)):
        if wanted:
            keys |= group
    # the plan's voices decide, never the posted options: one voice reads the book with the markup's languages and
    # tags only (build_options' language_markup); the cast reads it with the markup's speakers too
    return {**{k: v for k, v in options.items() if k in keys}, "use_markup": voices == "cast"}


def voices_of(payload: dict) -> str:
    """A queued job's voices, from its stored options: the cast when it read the markup's speakers. Whatever makes a
    job again as it was made (Try again, a voice's re-render) carries it."""
    return "cast" if (payload.get("options") or {}).get("use_markup") else "one"


def applicable_options(engine: str, options: dict, voices: str = "one") -> dict:
    """The options the engine uses, to build RenderOptions from; the rest are dropped instead of warned about after
    the click."""
    return _applicable(engine_caps(engine), options, voices)


def spending_cap(options: dict) -> float | None:
    """The options' max_cost in USD; None when there is none."""
    try:
        cap = options.get("max_cost")
        return float(cap) if cap not in (None, "") else None
    except (TypeError, ValueError):
        return None  # not a number: building the render options says so


def over_allowance(usd: float, left: float) -> Problem:
    said = f"This would cost about {_usd(usd)}, and you have {_usd(left, up=False)} left."
    return Problem("over_allowance", said, True)


def spend_problems(person: Person, usd: float | None, confirmed: bool, left: float | None) -> list[Problem]:
    """What stops a paid action before anything is sent: a cost not confirmed, a price nobody knows (a guest's
    allowance cannot hold it), an allowance it would pass. ``left`` None: unlimited (the owner)."""
    if person.role != "owner" and usd is None:  # no tick can help: a guest is not asked for one
        return [Problem("price_unknown", PRICE_UNKNOWN, True)]
    out = []
    if not confirmed:
        out.append(Problem("cost_unconfirmed", COST_UNKNOWN_UNCONFIRMED if usd is None
                           else f"This costs about {_usd(usd)}. Tick to confirm.", True, "confirm_cost"))
    if left is not None and usd is not None and usd > left + 1e-9:
        out.append(over_allowance(usd, left))
    return out


def check(plan: Plan, env: Env) -> tuple[list[Problem], Estimate]:
    out: list[Problem] = []

    def problem(code: str, message: str, fix: str | None = None, blocking: bool = True) -> None:
        out.append(Problem(code, message, blocking, fix))

    if not plan.chapters:
        problem("no_chapters", NO_CHAPTERS, "pick_all_chapters")
    owner = plan.person.role == "owner"
    not_installed = (ENGINE_NOT_INSTALLED_OWNER, "check_again") if owner else (ENGINE_NOT_INSTALLED, None)
    caps = None
    if plan.engine not in plan.person.engines:
        problem("engine_not_allowed", ENGINE_NOT_ALLOWED, "pick_engine")
    else:
        try:
            caps = env.caps(plan.engine)
        except ProviderError:  # one of theirs the studio no longer has (a plugin removed): not set up here
            problem("engine_not_installed", *not_installed)
    if caps is not None and (refused := licence_gate(plan.person, plan.engine, env)) is not None:
        out.append(refused)
    if caps is None:
        if not plan.voice:
            problem("voice_unknown", VOICE_UNKNOWN, "pick_voice")
        return out, Estimate(0.0, 0.0)

    installed = True
    if caps.local:  # a guest never downloads a model: the owner's render may, as the classic one does
        installed = env.installed(plan.engine) and (owner or env.weights_ready(plan.engine))
        if not installed:
            problem("engine_not_installed", *not_installed)
        if not env.licence_accepted(plan.engine):
            problem("licence_needed", *((LICENCE_NEEDED_OWNER, "check_again") if owner else (LICENCE_NEEDED, None)))
    elif not env.key_present(plan.engine):
        if owner:
            fixable = plan.engine in PLAY_KEYS
            problem("no_key", no_key_owner(plan.engine), "check_again" if fixable else "pick_engine")
        else:
            problem("no_key", NO_KEY, None)

    entry = env.voice(plan.person, plan.voice) if plan.voice else None
    reason = None
    if entry is not None:
        reason = env.voice_reason(entry, plan.engine)
        if reason and not owner:
            reason = GUEST_REASONS.get(reason, reason)
        if reason:
            problem("voice_unusable", reason, "pick_voice")
    elif not plan.voice or caps.local:  # an online engine's own voices are not in the catalog
        problem("voice_unknown", VOICE_UNKNOWN, "pick_voice")
    elif kept_from(plan.person, plan.engine, plan.voice, env):
        problem("voice_unusable", OWNERS_CLOUD_VOICE, "pick_voice")

    options = _applicable(caps, plan.options, plan.voices)
    est = env.estimate(plan.book_id, plan.engine, plan.chapters, plan.kind, options)
    if caps.paid:
        out.extend(spend_problems(plan.person, est.usd, plan.confirm_cost, env.left(plan.person)))
        cap = spending_cap(options)
        if owner and cap is not None and est.usd is not None and cap < est.usd:
            problem("cap_below_estimate", f"The spending cap is below the estimate of {_usd(est.usd)}.", "raise_cap")

    depth = int(options.get("depth", 2))
    book_lang, others = env.book_languages(plan.book_id, depth)
    seen, letters = env.detected(plan.book_id, depth)
    chosen = env.language_chosen(plan.book_id)
    other = None if chosen else other_language(book_lang, seen, letters)
    if other is not None:  # the book's language is the wrong one: offer the text's, not another reader
        out.append(Problem(SET_LANGUAGE, f"This looks like {env.language_name(other)}, not "
                                         f"{env.language_name(book_lang)}.", False, SET_LANGUAGE, other))
    elif not chosen and language_doubted(book_lang, seen, letters):  # wrong too, but which it is can't be said
        out.append(Problem(LANGUAGE_DOUBT, f"This doesn't look like {env.language_name(book_lang)}.", False,
                           PICK_LANGUAGE))
    elif not env.speaks(plan.engine, book_lang):
        sure = seen == book_lang and letters >= LANGUAGE_SURE_LETTERS
        problem("language_unsupported", f"This reader can't read {env.language_name(book_lang)}. Pick another reader.",
                "pick_engine", blocking=sure)
    if entry is not None and not reason and entry.lang and entry.lang != book_lang:
        problem("voice_language", f"This voice speaks {env.language_name(entry.lang)}; your book is in "
                                  f"{env.language_name(book_lang)}.", "pick_voice", blocking=False)
    for lang in others:
        if not env.reads(plan.engine, lang):
            problem("language", f"This reader can't read {env.language_name(lang)}; those parts will be read in "
                                f"{env.language_name(book_lang)}.", "pick_engine", blocking=False)

    if plan.voices == "cast":
        out.extend(cast_problems(plan, caps, depth, env))
    if caps.local and installed:
        why = env.memory(plan.engine)
        if why:
            problem("memory", _without_env(why) if owner else MEMORY_BUSY)
    return out, est


def _count(n: int, one: str, many: str) -> str:
    return (one if n == 1 else many).format(n=n)


def cast_problems(plan: Plan, caps: EngineCaps, depth: int, env: Env) -> list[Problem]:
    """What stops the book's cast reading it (several voices), and what it should know first. Only the local readers
    and Fish Audio online read several voices. A character's voice this reader or this person can't use, or one made
    online (designed or cloned in the provider's account, not made from the new studio), is a warning: Everyone else's
    voice reads that character, or the narrator's (owner decisions 6 and 7; :func:`cast_markup` does it)."""
    from folivox.ui.v2.common import MARKUP_RUNNING

    owner = plan.person.role == "owner"
    if env.markup_running(plan.book_id):
        return [Problem("cast_running", MARKUP_RUNNING, True)]
    cast = env.cast(plan.book_id, depth, list(plan.chapters))
    if cast is None:
        return [Problem("no_cast", NO_CAST, True, OPEN_CAST)]
    if not cast.speakers:  # in the chosen chapters: marked on another split, not marked, or the narrator's alone
        if cast.stale:
            return [Problem("no_cast", NO_CAST_STALE, True)]
        return [Problem("no_cast", NO_CAST_CHOSEN if cast.unmarked else NO_CAST_SPEECH, True, OPEN_CAST)]
    fish_online = reads_kept(plan.engine)
    if not (caps.local or fish_online):
        return [Problem("cast_reader", CAST_READER_OWNER if owner else CAST_READER, True, "pick_engine")]
    out: list[Problem] = []
    everyone_else = cast.everyone_else.strip()
    if everyone_else and (why := _speaker_voice(plan, CastSpeaker(0, EVERYONE_ELSE, everyone_else), fish_online,
                                                owner, env)):
        out.append(Problem("cast_everyone_else", f"{why} The narrator reads everyone without a voice of their own "
                                                 "instead.", False, OPEN_CAST))
        everyone_else = ""
    who = "Everyone else's voice" if everyone_else else "the narrator"
    for sp in cast.speakers:
        why = _speaker_voice(plan, sp, fish_online, owner, env)
        if why:
            name = sp.name or f"Character {sp.id}"
            out.append(Problem("cast_voice", f"{why} {who[0].upper()}{who[1:]} reads {name} instead.", False,
                               OPEN_CAST, speaker=sp.id))
    unvoiced = sum(1 for sp in cast.speakers if not sp.voice.strip())
    if unvoiced:
        out.append(Problem("cast_unvoiced", _count(
            unvoiced, f"1 character has no voice of its own: {who} reads it.",
            f"{{n}} characters have no voice of their own: {who} reads them."), False, OPEN_CAST))
    if cast.unmarked:
        out.append(Problem("cast_unmarked", _count(
            cast.unmarked, "1 of the chosen chapters isn't marked yet: the narrator reads it.",
            "{n} of the chosen chapters aren't marked yet: the narrator reads them."), False, OPEN_CAST))
    if cast.stale:
        out.append(Problem("cast_stale", _count(
            cast.stale, "1 marked chapter no longer matches the text: the narrator reads it.",
            "{n} marked chapters no longer match the text: the narrator reads them."), False))
    if cast.doubts:
        out.append(Problem("cast_doubts", _count(cast.doubts, "1 place is still to check.",
                                                 "{n} places are still to check."), False, OPEN_CAST))
    return out


def kept_from(person: Person, engine: str, voice: str, env: Env) -> bool:
    """A voice the owner kept in the provider account and hasn't shared: never a guest's, as narrator or in a cast (one
    rule, owner decision 5); the owner's always."""
    return person.role != "owner" and env.saved_voice(engine, voice) and not env.saved_shared(engine, voice)


def speaker_voice_why(person: Person, engine: str, name: str, voice: str, env: Env) -> str | None:
    """Why ``engine`` can't read this character (``name``) in ``voice`` for ``person``, as the preflight would warn
    (None: it can, or the voice is "", Everyone else's). The Characters panel says it beside the voice."""
    plan = Plan(person=person, book_id="", chapters=[], engine=engine, voice="", kind="render", options={},
                confirm_cost=False, voices="cast")
    return _speaker_voice(plan, CastSpeaker(0, name, voice), engine == "fish", person.role == "owner", env)


def reads_kept(engine: str) -> bool:
    """The reader reads voices kept in the Fish Audio account (fish: voices): Fish Audio online only."""
    return engine == "fish"


def castable(person: Person, voice: str, env: Env) -> bool:
    """A voice this person may give a character (or Everyone else): "" (Everyone else's, or the narrator's), a
    catalog voice they can see, or a Fish Audio voice (a preset, or one the owner kept and shared with them). Voices
    made online (designed or cloned in the account) are not made from the new studio."""
    voice = voice.strip()
    if not voice:
        return True
    if voice.startswith(("fish-design:", "fish-clone:")):
        return False
    if voice.startswith("fish:"):
        return bool(voice.removeprefix("fish:")) and not kept_from(person, "fish", voice.removeprefix("fish:"), env)
    return env.voice(person, voice) is not None


def _speaker_voice(plan: Plan, sp: CastSpeaker, fish_online: bool, owner: bool, env: Env) -> str | None:
    """Why this speaker's voice can't read for this plan, as a sentence (None: it can, or it has none). The voices
    shared with this person are theirs to cast, Fish saved voices included (owner decision 5)."""
    ref, name = sp.voice.strip(), sp.name or f"Character {sp.id}"
    if not ref:
        return None
    if ref.startswith(("fish-design:", "fish-clone:")):
        return CAST_MADE_ONLINE.format(name=name)
    if ref.startswith("fish:"):
        if not fish_online:
            return (CAST_FISH_ON_LOCAL if owner else CAST_NOT_FOR_READER).format(name=name)
        return CAST_GONE.format(name=name) if kept_from(plan.person, plan.engine, ref.removeprefix("fish:"), env) \
            else None
    if fish_online:
        return (CAST_CATALOG_ON_FISH if owner else CAST_NOT_FOR_READER).format(name=name)
    entry = env.voice(plan.person, ref)
    if entry is None:  # gone, not theirs to use, or a recording path: the new studio casts catalog voices only
        return CAST_GONE.format(name=name)
    reason = env.voice_reason(entry, plan.engine)
    if reason:
        return f"{name}: {reason if owner else GUEST_REASONS.get(reason, reason)}"
    return None


def other_language(book_lang: str, seen: str | None, letters: int) -> str | None:
    """The language the text is sure to be in when it isn't the book's: the largest share by letters, over at least
    LANGUAGE_SURE_LETTERS letters, a language the studio knows. None: no other language to offer, and always None
    for a book in a language the detector can't name (detect.NAMED), which it reads as a neighbour (review H1)."""
    from folivox import lang as languages
    from folivox.lang import detect

    if not language_doubted(book_lang, seen, letters) or seen not in detect.UNMISTAKEN:  # review N2
        return None
    try:
        return languages.get(seen).code
    except ValueError:
        return None


def language_doubted(book_lang: str, seen: str | None, letters: int) -> bool:
    """The text is sure not to be in the book's language: over LANGUAGE_SURE_LETTERS letters read as another, and the
    book's language one the detector can name (detect.NAMED; any other it reads as a neighbour, review H1)."""
    from folivox.lang import detect

    return bool(seen) and seen != book_lang and letters >= LANGUAGE_SURE_LETTERS and book_lang in detect.NAMED


def text_language(use: dict) -> tuple[str | None, int]:
    """From a book's language use (StudioCore.language_use): the language its text reads as (the largest share by
    letters) and how many letters were read."""
    shares = use["shares"]
    letters = sum(n for used in use["used"].values() for n in used.values())
    return max(shares, key=shares.get, default=None), letters


class LicenceRefused(Exception):
    """A guest's synthesis the licence gate refused; ``problem`` says why, in the preflight's words."""

    def __init__(self, problem: Problem):
        super().__init__(problem.message)
        self.problem = problem


def licence_gate(person: Person | None, engine: str, env: Env | None = None) -> Problem | None:
    """The one licence check every synthesis for a person passes: a render or preview (:func:`check`), a part made
    again or a re-make (the queue's requeue, and the start of any queued render), a word clip and a voice check's test
    line (the clip lane). A guest never uses an owner-only reader, nor a reader whose licence they have yet to accept
    (this very text: a new one asks again). None: allowed (the owner always is). ``env`` None: the catalog and the
    person's own record."""
    if person is None or person.role == "owner":
        return None
    if env is not None:
        guest_class, due = env.guest_class(engine), env.terms_due(person, engine)
    else:
        from folivox.tts import builds
        from folivox.ui.capabilities import terms_due

        guest_class, due = builds.guest_class(engine), terms_due(person, engine) is not None
    if guest_class == OWNER_ONLY:
        return Problem("owner_only", OWNER_ONLY_READER, True, "pick_engine")
    if due:
        return Problem("terms_needed", TERMS_NEEDED, True, "read_terms")
    return None


CAST_UNREADABLE = "The book's cast couldn't be read, so it wasn't made: one voice never stands in for it."


def cast_copy(data_dir: Path, book_id: str, entry_id: str) -> Path:
    """Where a cast render's copy of the cast is kept: deleted with its entry and with its book."""
    return Path(data_dir) / "markup-cast" / f"{Path(book_id).name}.{Path(entry_id).name}.json"


def cast_markup(state, person: Person, book_id: str, payload: dict, out: Path) -> Path | None:
    """The markup a cast render reads, written to ``out``: the book's, with every character this render can't read in
    their own voice (none set, or one this reader or this person can't use now) given Everyone else's voice, or the
    narrator's ("") when there is none this render can use. Read as the render starts, so a voice unshared since the
    click is never read (Review Focus 3). None: no markup to read."""
    from folivox import markup as mk
    from folivox.ui.markup_routes import book_files

    try:
        markup = mk.Markup.load(book_files(state, book_id)[1])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    options = dict(payload.get("options") or {})
    plan = Plan(person=person, book_id=book_id, chapters=list(payload["chapters"]), engine=payload["engine"],
                voice=payload.get("voice") or "", kind="render", options=options, confirm_cost=False, voices="cast")
    env, fish_online, owner = studio_env(state), payload["engine"] == "fish", person.role == "owner"
    from folivox.ui import book_settings

    everyone_else = book_settings.load(state.data_dir, book_id).everyone_else.strip()
    if everyone_else and _speaker_voice(plan, CastSpeaker(0, EVERYONE_ELSE, everyone_else), fish_online, owner, env):
        everyone_else = ""
    for sp in markup.speakers:
        if sp.id and (not sp.voice.strip() or _speaker_voice(plan, CastSpeaker(sp.id, sp.name, sp.voice), fish_online,
                                                             owner, env)):
            sp.voice = everyone_else
    out.parent.mkdir(parents=True, exist_ok=True)
    markup.save(out)
    return out


class CastRefused(LicenceRefused):
    """A job made by its cast, made again (a part made again, the automatic re-make) when its cast can't read it now;
    met wherever a licence refusal is, with ``problem`` in the preflight's words (review m3)."""


def cast_refusal(state, person: Person | None, book_id: str, payload: dict) -> Problem | None:
    """For a queued job made again as it was made: the first of the cast checks a Make would have stopped at now
    (None: none, or the job is read by one voice). The narrator's voice is not checked again here, as before."""
    if person is None or voices_of(payload) != "cast":
        return None
    options = dict(payload.get("options") or {})
    plan = Plan(person=person, book_id=book_id, chapters=list(payload["chapters"]), engine=payload["engine"],
                voice=payload.get("voice") or "", kind="render", options=options, confirm_cost=False, voices="cast")
    env = studio_env(state)
    try:
        caps = env.caps(plan.engine)
    except ProviderError:
        return None  # a reader the studio no longer has: the render's start says so
    return next((p for p in cast_problems(plan, caps, int(options.get("depth", 2)), env) if p.blocking), None)


def require_cast(state, person: Person | None, book_id: str, payload: dict) -> None:
    """:func:`cast_refusal`, raising :class:`CastRefused` when there is one."""
    refused = cast_refusal(state, person, book_id, payload)
    if refused is not None:
        raise CastRefused(refused)


def require_licence(person: Person | None, engine: str, env: Env | None = None) -> None:
    """:func:`licence_gate`, raising :class:`LicenceRefused` when it refuses."""
    refused = licence_gate(person, engine, env)
    if refused is not None:
        raise LicenceRefused(refused)


def readiness(person: Person, caps: EngineCaps, env: Env) -> str | None:
    """Why this reader cannot run for this person, in the words the preflight would use; None: it can. The same
    checks as :func:`check`, with no book: installed (a guest's model already here), licence accepted, a key for an
    online reader, and a price a guest's allowance can hold."""
    owner = person.role == "owner"
    if not owner and env.guest_class(caps.name) == OWNER_ONLY:
        return OWNER_ONLY_READER
    if caps.local:
        if not env.installed(caps.name) or not (owner or env.weights_ready(caps.name)):
            return ENGINE_NOT_INSTALLED_OWNER if owner else ENGINE_NOT_INSTALLED
        if not env.licence_accepted(caps.name):
            return LICENCE_NEEDED_OWNER if owner else LICENCE_NEEDED
        return None
    if not env.key_present(caps.name):
        return no_key_owner(caps.name) if owner else NO_KEY
    if caps.paid and not owner and not env.price_known(caps.name):
        return PRICE_UNKNOWN
    return None


def engine_reads(engine: str, lang: str) -> bool:
    """Whether a fragment in this language is read in it, or falls back to the book's language (as the chunker
    decides: a language without text rules here, or one the engine cannot read)."""
    from folivox import lang as languages
    from folivox.pipeline import engine_languages

    try:
        languages.get(lang)
    except ValueError:
        return False
    speaks = engine_languages(engine)
    return speaks is None or lang in speaks


def engine_speaks(engine: str, lang: str) -> bool:
    """Whether the engine reads a book whose main language this is: in its own list of languages (the one the chunker
    checks fragments against), or any language when it publishes none (an online engine)."""
    from folivox.pipeline import engine_languages

    speaks = engine_languages(engine)
    return speaks is None or lang in speaks


def language_name(code: str) -> str:
    from folivox import lang as languages

    try:
        return languages.get(code).name
    except ValueError:
        return code


def studio_env(state) -> Env:
    """The real lookups, from the functions the render path itself uses; hardware is probed once per Env."""
    from folivox import voices as catalog
    from folivox.lang import usage
    from folivox.pipeline import is_cloud
    from folivox.tts import builds, cost, licences
    from folivox.tts import runtime as tts_runtime
    from folivox.tts.cloud import CHARS_PER_SECOND, generator_class
    from folivox.ui import book_settings
    from folivox.ui.capabilities import saved_voice_shared, terms_due, voice_reason, voice_visible
    from folivox.ui.media import PREVIEW_CHARS, key_state

    hardware = functools.cache(builds.detect_hardware)

    @functools.cache
    def build(engine: str):
        """The build "auto" runs, as the classic check finds it; None when none fits this computer."""
        try:
            return builds.build_for(engine, "auto", hardware(), runtime=tts_runtime.resolve(engine, None))
        except builds.CatalogError:
            return None

    def fish(engine: str) -> bool:
        return builds.is_fish_engine(engine)

    def installed(engine: str) -> bool:
        from folivox.pipeline import engine_class

        reader = engine_class(engine)
        if getattr(reader, "native_family", None):  # a native-only reader (VoxCPM2): its server and its model file
            return not reader.problem()
        return not fish(engine) or (build(engine) is not None and builds.is_installed(build(engine)))

    def weights_ready(engine: str) -> bool:
        if engine != "cosyvoice3":  # a Fish build is its model ("installed" says it); other engines bring their own
            return True
        if tts_runtime.cosyvoice_native(engine):  # the native runtime's own check, as a render makes it
            try:
                tts_runtime.require_ready()
            except ProviderError:
                return False
            return True
        from folivox.tts import weights

        return not weights.needs_download(None, "rl")

    def licence_accepted(engine: str) -> bool:
        b = build(engine) if fish(engine) else None
        return b is None or licences.is_accepted(builds.load().licences[b.licence])  # no build: "not set up" says it

    def memory(engine: str) -> str | None:
        b = build(engine) if fish(engine) else None
        return builds.memory_gate(b, hardware()) if b is not None else None

    def voice(person: Person, voice_id: str) -> VoiceEntry | None:
        v = catalog.find(voice_id)
        return v if v is not None and voice_visible(v, person.id, state.owners) else None

    def key_present(engine: str) -> bool:
        ks = key_state(generator_class(engine))
        return bool(ks["key_in_env"] or ks["key_saved"])

    def saved_voice(engine: str, voice: str) -> bool:
        from folivox.tts import saved

        return saved.find(engine, voice) is not None

    def letters_of(book_id: str, depth: int) -> dict[str, int]:
        letters: dict[str, int] = {}
        for used in state.core.language_use(book_id, depth)["used"].values():
            for code, n in used.items():
                letters[code] = letters.get(code, 0) + n
        return letters

    def book_languages(book_id: str, depth: int) -> tuple[str, list[str]]:
        lang = state.book(book_id)["book"].lang
        return lang, [code for code in usage.significant(letters_of(book_id, depth)) if code != lang]

    def detected(book_id: str, depth: int) -> tuple[str | None, int]:
        """The language the text reads as (the largest share by letters, as the studio detects it), and the letters
        that were read."""
        return text_language(state.core.language_use(book_id, depth))

    def language_chosen(book_id: str) -> bool:
        return book_settings.load(state.data_dir, book_id).lang is not None

    def estimate(book_id: str, engine: str, chapters: list[int], kind: str, options: dict) -> Estimate:
        if not chapters:
            return Estimate(0.0, 0.0)
        book = state.book(book_id)["book"]
        preview = int(options.get("preview_chars", PREVIEW_CHARS)) if kind == "preview" else None
        chars = cost.chosen_chars(book, chapters, int(options.get("depth", 2)), preview)
        usd: float | None = 0.0
        if is_cloud(engine):
            price = cost.estimate_with(engine, chars, options, book.lang)["usd"]
            usd = None if price is None else float(price)
        return Estimate(round(chars / CHARS_PER_SECOND, 1), usd)

    def price_known(engine: str) -> bool:
        return cost.estimate_with(engine, 1000, {}, "")["usd"] is not None  # list prices: no call to the provider

    def cast(book_id: str, depth: int, chosen: list[int]) -> Cast | None:
        """The book's markup bound to its chapters at this split, as the render binds it, read in the chosen chapters
        (1-based). None: no speaker but the narrator anywhere in it."""
        from folivox import markup as mk
        from folivox.ui.markup_routes import book_files

        f = book_files(state, book_id)[1]
        if not f.is_file():
            return None
        try:
            markup = mk.Markup.load(f)
        except (OSError, ValueError, KeyError, TypeError):  # MarkupError is a ValueError
            return None
        if not markup.used_speakers() - {0}:
            return None
        chapters = state.book(book_id)["book"].chapters(depth)
        bound, _ = mk.bind(markup, chapters)
        wanted = {n - 1 for n in chosen if 1 <= n <= len(chapters)}
        stale = set(mk.stale_chapters(markup, chapters)) & wanted
        mine = {i: cm for i, cm in bound.chapters.items() if i in wanted}
        used = {s.speaker for cm in mine.values() for s in cm.spans} - {0}
        speakers = [CastSpeaker(sid, sp.name if sp else "", sp.voice if sp else "")
                    for sid in sorted(used) for sp in [bound.speaker(sid)]]
        from folivox import markup_llm as ml

        # a chapter with no speech has no one to find (Mark them again never offers it): it isn't flagged (review N2)
        spoken = {i for i in wanted - stale if ml.windows([chapters[i]], ml.WINDOW_CHARS, only_speech=True)}
        unmarked = [i for i in spoken if not (i in mine and (mine[i].done or mine[i].spans))]
        return Cast(speakers, len(stale), sum(len(cm.review) for cm in mine.values()), len(unmarked),
                    book_settings.load(state.data_dir, book_id).everyone_else)

    def markup_running(book_id: str) -> bool:
        task = getattr(state, "markup_tasks", {}).get(book_id)
        return task is not None and task.state == "running"

    return Env(caps=engine_caps, voice=voice, voice_reason=lambda e, engine: voice_reason(e, engine, state.owners),
               installed=installed, weights_ready=weights_ready, licence_accepted=licence_accepted,
               key_present=key_present, saved_voice=saved_voice,
               saved_shared=lambda engine, voice: saved_voice_shared(engine, voice, state.owners),
               book_languages=book_languages, reads=engine_reads,
               speaks=engine_speaks, detected=detected, language_chosen=language_chosen,
               language_name=language_name, memory=memory, estimate=estimate, left=state.ledger.left,
               price_known=price_known, guest_class=builds.guest_class,
               terms_due=lambda person, engine: terms_due(person, engine) is not None, cast=cast,
               markup_running=markup_running)
