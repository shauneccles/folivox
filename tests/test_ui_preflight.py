"""Preflight: every reason a render or preview would not start, found before the click, in words a guest can act on."""
from __future__ import annotations

import re
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from folivox import config
from folivox.providers import ProviderError
from folivox.tts import ENGINES, builds
from folivox.ui import capabilities as cap
from folivox.ui import preflight
from folivox.ui.capabilities import engine_caps, voice_reason
from folivox.ui.ownership import Owners
from folivox.ui.people import Person
from folivox.ui.preflight import (
    CAST_READER,
    CAST_READER_OWNER,
    NO_CAST,
    OPEN_CAST,
    Cast,
    CastSpeaker,
    Env,
    Estimate,
    Plan,
    Problem,
    applicable_options,
    check,
    engine_reads,
)
from folivox.ui.v2.common import MARKUP_RUNNING
from folivox.voices import PACKAGE_DIR, VoiceEntry

USD = 1.25  # what the fake estimate says a paid engine costs


@pytest.fixture(autouse=True)
def _config(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_RUNTIME", raising=False)
    config.load.cache_clear()
    yield
    config.load.cache_clear()


@pytest.fixture
def owners(tmp_path):
    o = Owners(tmp_path / "owners.json")
    o.set("voice", "mine", "g-ann", origin="recorded")
    return o


VOICES = {
    "bundled": VoiceEntry(id="bundled", name="Reader", gender="f", lang="en", transcript="x", bundled=True,
                          path=PACKAGE_DIR / "bundled.wav"),
    "mine": VoiceEntry(id="mine", name="My voice", gender="f", lang="en", transcript="x", path=Path("/v/mine.wav")),
    "famous": VoiceEntry(id="famous", name="Famous Person (public)", gender="m", lang="en", transcript="x",
                         path=Path("/v/famous.wav")),
}


def person(role="guest", engines=None, allowance=5.0):
    return Person(id="owner" if role == "owner" else "g-ann", name="Ann", role=role,
                  engines=list(engines if engines is not None else ENGINES.names()), default_engine="cosyvoice3",
                  default_voice="", may_design=False, allowance_usd=allowance, allowance_period="month",
                  deliver_abs=False, created=0.0)


OWNER = person("owner")
GUEST = person()


def fake_env(owners, **over) -> Env:
    """Everything fine; each test breaks the one lookup it is about."""
    base = dict(
        caps=engine_caps,
        voice=lambda who, vid: VOICES.get(vid),
        voice_reason=lambda entry, engine: voice_reason(entry, engine, owners),
        installed=lambda engine: True,
        weights_ready=lambda engine: True,
        licence_accepted=lambda engine: True,
        key_present=lambda engine: True,
        saved_voice=lambda engine, voice: False,
        saved_shared=lambda engine, voice: False,
        book_languages=lambda book_id, depth: ("en", []),
        reads=lambda engine, lang: True,
        speaks=lambda engine, lang: True,
        detected=lambda book_id, depth: ("en", 100_000),
        language_chosen=lambda book_id: False,
        language_name=lambda code: {"en": "English", "ru": "Russian", "nl": "Dutch"}[code],
        memory=lambda engine: None,
        estimate=lambda book_id, engine, chapters, kind, options: Estimate(3600.0, 0.0 if engine_caps(engine).local
                                                                          else USD),
        left=lambda who: None if who.role == "owner" else who.allowance_usd,
        price_known=lambda engine: True,
        guest_class=builds.guest_class,
        terms_due=lambda who, engine: False,
        cast=lambda book_id, depth, chapters: Cast([CastSpeaker(1, "Anna", "mine")], 0, 0, 0),
        markup_running=lambda book_id: False)
    env = {**base, **over}
    if "detected" not in over:  # the text reads as the book's own language unless a test says otherwise
        env["detected"] = lambda book_id, depth: (env["book_languages"](book_id, depth)[0], 100_000)
    return Env(**env)


def plan(who=OWNER, engine="cosyvoice3", voice="mine", chapters=(1,), kind="render", options=None,
         confirm_cost=False, voices="one") -> Plan:
    return Plan(person=who, book_id="b1", chapters=list(chapters), engine=engine, voice=voice, kind=kind,
                options=dict(options or {}), confirm_cost=confirm_cost, voices=voices)


def problems(p: Plan, env: Env) -> list[Problem]:
    return check(p, env)[0]


def test_clean_plan_has_no_problems(owners):
    assert problems(plan(), fake_env(owners)) == []
    assert check(plan(), fake_env(owners))[1] == Estimate(3600.0, 0.0)


def test_no_chapters(owners):
    assert problems(plan(chapters=()), fake_env(owners)) == [
        Problem("no_chapters", "Pick at least one chapter.", True, "pick_all_chapters")]


def test_engine_not_allowed(owners):
    want = [Problem("engine_not_allowed", "This reader isn't available to you.", True, "pick_engine")]
    assert problems(plan(person(engines=["cosyvoice3"]), engine="fish-s2"), fake_env(owners)) == want
    assert problems(plan(engine="no-such-engine"), fake_env(owners)) == want  # the owner too


def test_a_guest_never_renders_an_owner_only_reader(owners):
    """A future owner-only model, played by Drama 3 (none is owner-only today), granted before the guard."""
    env = fake_env(owners, guest_class=lambda e: builds.OWNER_ONLY if e == "fish-drama3" else builds.guest_class(e))
    want = Problem("owner_only", preflight.OWNER_ONLY_READER, True, "pick_engine")
    assert want in problems(plan(GUEST, engine="fish-drama3"), env)
    assert want not in problems(plan(OWNER, engine="fish-drama3"), env)
    assert want not in problems(plan(GUEST, engine="fish-drama3"), fake_env(owners))  # Drama 3 itself: guests may
    assert preflight.readiness(GUEST, engine_caps("fish-drama3"), env) == preflight.OWNER_ONLY_READER
    assert preflight.readiness(OWNER, engine_caps("fish-drama3"), env) is None


def test_a_guest_accepts_the_terms_before_the_first_s2_book(owners):
    due = fake_env(owners, terms_due=lambda who, engine: engine == "fish-s2")
    want = Problem("terms_needed", "Before your first book with this reader, read its terms and accept them.", True,
                   "read_terms")
    assert want in problems(plan(GUEST, engine="fish-s2"), due)
    assert want in problems(plan(GUEST, engine="fish-s2", kind="preview"), due)
    assert want not in problems(plan(GUEST, engine="fish-s2"), fake_env(owners))
    assert want not in problems(plan(OWNER, engine="fish-s2"), due)  # the owner accepts in the classic studio
    assert preflight.readiness(GUEST, engine_caps("fish-s2"), due) is None  # still offered: the check asks for them


def test_terms_are_due_until_the_guest_accepts_this_text():
    lic = builds.load().licences["fish-research"]
    ann = person(engines=["cosyvoice3", "fish-s2"])
    assert cap.terms_due(ann, "fish-s2") == lic
    record = {"version": lic.version, "sha256": lic.text_sha256, "accepted_at": "2026-12-02T09:00:00Z"}
    assert cap.terms_due(replace(ann, terms={"fish-research": record}), "fish-s2") is None
    old = {**record, "sha256": "0" * 64}  # accepted an earlier text: asked again
    assert cap.terms_due(replace(ann, terms={"fish-research": old}), "fish-s2") == lic
    assert cap.terms_due(ann, "cosyvoice3") is None
    assert cap.terms_due(replace(ann, terms={"fish-research": record}), "fish-drama3").id == "fish-community"
    assert cap.terms_due(OWNER, "fish-s2") is None


def test_engine_not_installed(owners):
    env = fake_env(owners, installed=lambda e: False)
    assert problems(plan(GUEST, engine="fish-s2", voice="mine"), env) == [
        Problem("engine_not_installed", "This reader isn't ready yet. Ask the studio's owner.", True)]
    # the owner is the one who sets it up: told where, never to ask themselves
    assert problems(plan(OWNER, engine="fish-s2"), env) == [
        Problem("engine_not_installed", preflight.ENGINE_NOT_INSTALLED_OWNER, True, "check_again")]


def test_an_engine_the_studio_no_longer_has_is_not_installed(owners):
    """A reader on the person's list that the studio cannot find any more (a plugin removed) is not set up; one
    that was never on their list is not theirs."""
    def caps(name):
        if name == "gone":
            raise ProviderError("Unknown tts provider 'gone'")
        return engine_caps(name)

    env = fake_env(owners, caps=caps)
    assert [(x.code, x.message) for x in problems(plan(person(engines=["gone"]), engine="gone"), env)] == [
        ("engine_not_installed", preflight.ENGINE_NOT_INSTALLED)]
    assert [x.code for x in problems(plan(person(engines=["cosyvoice3"]), engine="gone"), env)] == [
        "engine_not_allowed"]


def test_licence_needed_tells_the_owner_where(owners):
    env = fake_env(owners, licence_accepted=lambda e: False)
    assert problems(plan(OWNER, engine="fish-s2"), env) == [
        Problem("licence_needed", preflight.LICENCE_NEEDED_OWNER, True, "check_again")]


def test_guest_never_starts_a_model_download(owners):
    env = fake_env(owners, weights_ready=lambda e: e != "cosyvoice3")
    assert problems(plan(GUEST, engine="cosyvoice3"), env) == [
        Problem("engine_not_installed", "This reader isn't ready yet. Ask the studio's owner.", True)]
    assert problems(plan(OWNER, engine="cosyvoice3"), env) == []  # the owner's render may download, as it always did


@pytest.mark.parametrize("over,engine,guest_why,owner_why", [
    ({}, "cosyvoice3", None, None),
    ({"installed": lambda e: False}, "fish-s2", preflight.ENGINE_NOT_INSTALLED, preflight.ENGINE_NOT_INSTALLED_OWNER),
    ({"weights_ready": lambda e: False}, "cosyvoice3", preflight.ENGINE_NOT_INSTALLED, None),  # the owner's downloads
    ({"licence_accepted": lambda e: False}, "fish-s2", preflight.LICENCE_NEEDED, preflight.LICENCE_NEEDED_OWNER),
    ({"key_present": lambda e: False}, "fish", preflight.NO_KEY, preflight.NO_KEY_OWNER),
    ({"price_known": lambda e: False}, "gemini", preflight.PRICE_UNKNOWN, None),
])
def test_readiness_says_why_a_reader_cannot_run(owners, over, engine, guest_why, owner_why):
    env = fake_env(owners, **over)
    assert preflight.readiness(GUEST, engine_caps(engine), env) == guest_why
    assert preflight.readiness(OWNER, engine_caps(engine), env) == owner_why


def test_licence_needed(owners):
    assert problems(plan(GUEST, engine="fish-s2"), fake_env(owners, licence_accepted=lambda e: False)) == [
        Problem("licence_needed", "This reader's licence hasn't been accepted yet. "
                "Ask the studio's owner.", True)]


def test_no_key(owners):
    env = fake_env(owners, key_present=lambda e: False)
    assert problems(plan(GUEST, engine="gemini", voice="Kore", confirm_cost=True), env) == [
        Problem("no_key", "The online service isn't connected yet. Ask the studio's owner.", True)]
    assert problems(plan(OWNER, engine="gemini", voice="Kore", confirm_cost=True), env) == [
        Problem("no_key", "There's no key for this service on the server, and the am5 play writes only the Fish key. "
                "Pick another reader, or add this service's key to the play in homelab first.", True, "pick_engine")]
    assert preflight.NO_KEY_OWNER == ("There's no key for this service on the server. The am5 play writes the keys "
                                      "from Secret Manager: run mise run apply:host am5 in homelab, then check again.")


def test_voice_unusable(owners):
    assert problems(plan(engine="fish-s2", voice="bundled"), fake_env(owners)) == [
        Problem("voice_unusable", cap.BUNDLED_ON_FISH, True, "pick_voice")]


def test_a_guests_voice_problem_names_no_model(owners):
    """Reader choice (review 2026-12-03): a guest reads readers by what they are good at, never a model's name."""
    for voice, said in (("bundled", cap.BUNDLED_ON_FISH), ("famous", cap.PUBLIC_OFF_COSYVOICE)):
        got = problems(plan(GUEST, engine="fish-s2", voice=voice), fake_env(owners))
        assert [(x.code, x.message) for x in got] == [("voice_unusable", cap.GUEST_REASONS[said])]
        assert not re.search(r"CosyVoice|VoxCPM|Fish|Drama", got[0].message)


def test_owners_kept_online_voice_is_not_a_guests(owners):
    env = fake_env(owners, saved_voice=lambda engine, voice: (engine, voice) == ("gemini", "My voice"))
    assert problems(plan(GUEST, engine="gemini", voice="My voice", confirm_cost=True), env) == [
        Problem("voice_unusable", preflight.OWNERS_CLOUD_VOICE, True, "pick_voice")]
    assert problems(plan(OWNER, engine="gemini", voice="My voice", confirm_cost=True), env) == []
    assert problems(plan(GUEST, engine="gemini", voice="Kore", confirm_cost=True), env) == []


def test_voice_unknown(owners):
    want = [Problem("voice_unknown", "Pick a voice.", True, "pick_voice")]
    assert problems(plan(voice=""), fake_env(owners)) == want
    assert problems(plan(voice="not-a-voice"), fake_env(owners)) == want  # a local engine reads catalog voices only
    assert problems(plan(engine="gemini", voice="", confirm_cost=True), fake_env(owners)) == want


def test_cost_unconfirmed(owners):
    assert problems(plan(engine="gemini", voice="Kore"), fake_env(owners)) == [
        Problem("cost_unconfirmed", "This costs about $1.25. Tick to confirm.", True, "confirm_cost")]
    assert problems(plan(engine="gemini", voice="Kore", confirm_cost=True), fake_env(owners)) == []


def no_price(book_id, engine, chapters, kind, options):
    return Estimate(3600.0, 0.0 if engine_caps(engine).local else None)


def test_price_unknown_blocks_guest(owners):
    env = fake_env(owners, estimate=no_price, left=lambda who: 100.0)
    unknown = [Problem("price_unknown", "The price of this service isn't known, so it can't be used from here. "
                       "Ask the studio's owner.", True)]
    assert problems(plan(GUEST, engine="gemini", voice="Kore", confirm_cost=True), env) == unknown
    # a tick cannot help: the guest is not asked for one
    assert problems(plan(GUEST, engine="gemini", voice="Kore"), env) == unknown
    assert problems(plan(GUEST, engine="cosyvoice3"), env) == []  # local engines cost nothing


def test_price_unknown_owner_must_confirm(owners):
    env = fake_env(owners, estimate=no_price)
    p = plan(OWNER, engine="gemini", voice="Kore", options={"max_cost": 1.0})
    assert problems(p, env) == [
        Problem("cost_unconfirmed", "The cost of this isn't known. Tick to confirm.", True, "confirm_cost")]
    assert problems(replace(p, confirm_cost=True), env) == []
    assert check(p, env)[1].usd is None


def test_over_allowance(owners):
    env = fake_env(owners, left=lambda who: 0.5)
    assert problems(plan(GUEST, engine="gemini", voice="Kore", confirm_cost=True), env) == [
        Problem("over_allowance", "This would cost about $1.25, and you have $0.50 left.", True)]


def test_cap_below_estimate(owners):
    p = plan(engine="gemini", voice="Kore", confirm_cost=True, options={"max_cost": 1.0})
    assert problems(p, fake_env(owners)) == [
        Problem("cap_below_estimate", "The spending cap is below the estimate of $1.25.", True, "raise_cap")]


def test_language(owners):
    env = fake_env(owners, book_languages=lambda b, d: ("en", ["ru"]), reads=lambda e, lang: lang != "ru")
    assert problems(plan(), env) == [
        Problem("language", "This reader can't read Russian; those parts will be read in English.", False,
                "pick_engine")]


def test_memory(owners):
    b = builds.load().build("s2pro-mlx-8bit")
    gate = builds.memory_gate(b, builds.Hardware("darwin", "arm64", 64.0, 1.0))
    assert builds.IGNORE_MEMORY_ENV in gate  # the classic message names the variable; a guest's must not
    assert problems(plan(engine="fish-s2"), fake_env(owners, memory=lambda e: gate)) == [
        Problem("memory", f"Only 1 GB of memory is free and {b.title} needs 7 GB just for its weights (up to 18 GB "
                "at the peak). Close heavy applications (virtual machines, containers) and try again.", True)]


def test_memory_for_a_guest_is_a_busy_studio(owners):
    b = builds.load().build("s2pro-mlx-8bit")
    gate = builds.memory_gate(b, builds.Hardware("darwin", "arm64", 64.0, 1.0))
    assert problems(plan(GUEST, engine="fish-s2", voice="mine"), fake_env(owners, memory=lambda e: gate)) == [
        Problem("memory", "The studio is busy right now. Try again in a few minutes.", True)]


def test_a_book_the_reader_cannot_read_blocks(owners):
    """The text, read over enough letters, says the same language as the book: the reader can't read it."""
    env = fake_env(owners, book_languages=lambda b, d: ("nl", []), speaks=lambda engine, lang: lang != "nl",
                   detected=lambda b, d: ("nl", preflight.LANGUAGE_SURE_LETTERS))
    got = [x for x in problems(plan(), env) if x.code == "language_unsupported"]
    assert got == [Problem("language_unsupported", "This reader can't read Dutch. Pick another reader.", True,
                           "pick_engine")]


def test_a_language_from_the_files_details_that_the_text_does_not_confirm_is_a_note(owners):
    """An EPUB's dc:language or a DOCX's language property can be wrong, but the text can't say so for Dutch: the
    detector names no Dutch, and real Dutch reads as English or Spanish to it. The reader's note stays, never a block,
    and no other language is offered."""
    env = fake_env(owners, book_languages=lambda b, d: ("nl", []), speaks=lambda engine, lang: lang != "nl",
                   detected=lambda b, d: ("en", 50_000))
    got = problems(plan(), env)
    assert [x for x in got if x.code in ("language_unsupported", "set_language")] == [
        Problem("language_unsupported", "This reader can't read Dutch. Pick another reader.", False, "pick_engine")]
    assert not any(x.blocking for x in got)


def test_a_short_book_the_reader_cannot_read_is_a_note(owners):
    """Under LANGUAGE_SURE_LETTERS letters the detected language may be wrong: the same words, never a block."""
    env = fake_env(owners, book_languages=lambda b, d: ("nl", []), speaks=lambda engine, lang: lang != "nl",
                   detected=lambda b, d: ("nl", preflight.LANGUAGE_SURE_LETTERS - 1))
    got = problems(plan(), env)
    assert [x for x in got if x.code == "language_unsupported"] == [
        Problem("language_unsupported", "This reader can't read Dutch. Pick another reader.", False, "pick_engine")]
    assert not any(x.blocking for x in got)


def test_a_voice_in_another_language_is_a_note(owners):
    env = fake_env(owners, book_languages=lambda b, d: ("ru", []))
    assert problems(plan(voice="mine"), env) == [
        Problem("voice_language", "This voice speaks English; your book is in Russian.", False, "pick_voice")]
    assert problems(plan(voice=""), env) == [Problem("voice_unknown", "Pick a voice.", True, "pick_voice")]
    # an online engine's own voices are the provider's: no language is known for them here
    assert problems(plan(engine="gemini", voice="Kore", confirm_cost=True), env) == []


def test_all_blockers_reported_at_once(owners):
    # Fish Audio online: paid, so its cost needs a tick, and it uses its own voices, not the bundled ones
    got = problems(plan(engine="fish", voice="bundled", chapters=()), fake_env(owners))
    assert [x.code for x in got] == ["no_chapters", "voice_unusable", "cost_unconfirmed"]


def test_appendix_1_fish_bundled(owners):
    for engine in ("fish-s2", "fish-drama3"):
        assert [(x.code, x.message) for x in problems(plan(engine=engine, voice="bundled"), fake_env(owners))] == [
            ("voice_unusable", cap.BUNDLED_ON_FISH)]
        # "Automatic" resolved to a bundled voice after the click; here no voice is no voice
        assert [x.code for x in problems(plan(engine=engine, voice=""), fake_env(owners))] == ["voice_unknown"]
    assert problems(plan(engine="fish-s2", voice="mine"), fake_env(owners)) == []


def test_appendix_2_fish_bundled_speaker_not_offered(owners):
    # several voices come from the book's markup; one voice reads the book, so a bundled speaker never reaches Fish
    for engine in ("fish-s2", "fish-drama3", "cosyvoice3", "gemini"):
        assert applicable_options(engine, {"use_markup": True})["use_markup"] is False
        assert applicable_options(engine, {})["use_markup"] is False


def test_several_voices_keep_the_markup():
    """A cast Make reads the markup's speakers: use_markup follows the plan's voices, never the posted options."""
    assert applicable_options("cosyvoice3", {}, "cast")["use_markup"] is True
    assert applicable_options("cosyvoice3", {"use_markup": True}, "one")["use_markup"] is False


def test_appendix_3_public(owners):
    for engine in ("fish-s2", "fish-drama3"):
        assert problems(plan(engine=engine, voice="famous"), fake_env(owners)) == [
            Problem("voice_unusable", cap.PUBLIC_OFF_COSYVOICE, True, "pick_voice")]
    assert problems(plan(engine="cosyvoice3", voice="famous"), fake_env(owners)) == []


def test_appendix_4_hidden_voice_not_posted(owners):
    for voice in ("mine", "bundled", "famous"):
        assert problems(plan(engine="gemini", voice=voice, confirm_cost=True), fake_env(owners)) == [
            Problem("voice_unusable", cap.LOCAL_ON_CLOUD, True, "pick_voice")]
    assert problems(plan(engine="gemini", voice="Kore", confirm_cost=True), fake_env(owners)) == []  # its own


def test_appendix_8_language_warning(owners):
    assert not engine_reads("cosyvoice3", "nl") and engine_reads("fish-s2", "nl")
    assert not engine_reads("fish-s2", "xx")  # no text rules here: read in the book's language too
    env = fake_env(owners, book_languages=lambda b, d: ("en", ["nl"]), reads=engine_reads)
    got = problems(plan(engine="cosyvoice3"), env)
    assert [(x.code, x.blocking, x.message) for x in got] == [
        ("language", False, "This reader can't read Dutch; those parts will be read in English.")]
    assert problems(plan(engine="fish-s2"), env) == []


def test_appendix_9_unsupported_options_dropped(monkeypatch):
    posted = {"speed": 1.3, "device": "cuda", "qa": True, "takes": 4, "stress": "all", "max_cost": 2.0,
              "output_dir": "/etc", "tts": "openai", "max_chars": 80, "depth": 2}
    fish = applicable_options("fish-s2", posted)
    assert "speed" not in fish and "device" not in fish and "max_cost" not in fish
    assert fish["qa"] is True and fish["takes"] == 4 and fish["stress"] == "all" and fish["depth"] == 2
    monkeypatch.setenv("FOLIVOX_RUNTIME", "pytorch")
    cosy = applicable_options("cosyvoice3", posted)
    assert cosy["speed"] == 1.3 and cosy["device"] == "cuda"
    online = applicable_options("gemini", posted)
    assert online["max_cost"] == 2.0
    assert not {"speed", "device", "qa", "takes", "stress"} & set(online)
    for out in (fish, cosy, online):  # never posted by the new studio: where files go, the engine
        assert not {"output_dir", "tts"} & set(out)
        assert out["max_chars"] == 80  # the owner's longest fragment, for every reader (a guest's is dropped earlier)


def test_appendix_14_cap_below_estimate(owners):
    p = plan(engine="gemini", voice="Kore", confirm_cost=True, options={"max_cost": 1.0})
    assert [x.code for x in problems(p, fake_env(owners))] == ["cap_below_estimate"]
    assert problems(replace(p, options={"max_cost": 2.0}), fake_env(owners)) == []
    # a guest's cap is the allowance
    over = fake_env(owners, left=lambda who: 1.0)
    assert [x.code for x in problems(replace(p, person=GUEST), over)] == ["over_allowance"]


def every_problem(owners) -> list[Problem]:
    b = builds.load().build("s2pro-mlx-8bit")
    gate = builds.memory_gate(b, builds.Hardware("darwin", "arm64", 64.0, 1.0))
    broken = fake_env(owners, installed=lambda e: False, licence_accepted=lambda e: False,
                      key_present=lambda e: False, left=lambda who: 0.1, memory=lambda e: gate,
                      saved_voice=lambda e, v: v == "My voice",
                      book_languages=lambda b, d: ("en", ["ru"]), reads=lambda e, lang: False,
                      speaks=lambda e, lang: False)
    out = []
    for p in (plan(person(engines=[]), engine="fish-s2", chapters=()),
              plan(engine="fish-s2", voice="bundled"), plan(engine="fish-s2", voice="famous"),
              plan(engine="cosyvoice3", voice=""),
              plan(GUEST, engine="gemini", voice="mine"), plan(GUEST, engine="gemini", voice="My voice"),
              plan(OWNER, engine="gemini", voice="Kore",
                                                                 options={"max_cost": 0.5})):
        out += problems(p, broken)
    out += problems(plan(engine="fish-s2"), fake_env(owners, installed=lambda e: True, memory=lambda e: gate))
    out += problems(plan(GUEST), fake_env(owners, weights_ready=lambda e: False))
    out += problems(plan(GUEST, engine="fish-s2", voice="mine"), fake_env(owners, memory=lambda e: gate))
    out += problems(plan(), fake_env(owners, book_languages=lambda b, d: ("ru", [])))  # a voice in another language
    for who in (GUEST, OWNER):  # a provider whose price is not known
        out += problems(plan(who, engine="gemini", voice="Kore"), fake_env(owners, estimate=no_price))
    return out


def test_messages_have_no_cli_or_config(owners):
    got = every_problem(owners)
    assert {x.code for x in got} == {"no_chapters", "engine_not_allowed", "engine_not_installed", "licence_needed",
                                     "no_key", "voice_unusable", "voice_unknown", "cost_unconfirmed",
                                     "over_allowance", "cap_below_estimate", "language", "memory", "price_unknown",
                                     "language_unsupported", "voice_language"}
    assert "The cost of this isn't known. Tick to confirm." in {x.message for x in got}
    for x in got:
        assert "folivox " not in x.message and "config" not in x.message and "`" not in x.message, x
        assert not re.search(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b", x.message), x  # no environment variable
        assert "--" not in x.message and "=" not in x.message, x
        assert x.fix is None or re.fullmatch(r"[a-z_]+", x.fix), x


# -- the route -----------------------------------------------------------------------------------------------

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from starlette.testclient import TestClient  # noqa: E402

from folivox import voices as catalog  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402
from folivox.ui.preflight import studio_env  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
HEADERS = {"X-Folivox-Token": TOKEN}
BOOK = ("Tale.txt", ("Chapter 1\n\n" + "Once there was a fox in a quiet village. " * 30).encode())
MAC = builds.Hardware("darwin", "arm64", 64.0, 50.0)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(builds, "engines_root", lambda: tmp_path / "engines")
    monkeypatch.setattr(builds, "detect_hardware", lambda: MAC)
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                     render=lambda b, o, e: o.output)
    return app, TestClient(app, base_url=BASE, follow_redirects=False)


def guest(app, engines=("cosyvoice3",)):
    person_, code = app.state.ui.people.invite("Ann")
    app.state.ui.people.update(person_.id, engines=list(engines))
    c = TestClient(app, base_url=BASE, follow_redirects=False)
    assert c.post(f"/join/{code}").status_code == 303
    return c, app.state.ui.people.get(person_.id)


def test_preflight_route_matches_check(studio):
    app, owner = studio
    ann, ann_p = guest(app)
    book = ann.post("/api/v2/books", files={"file": BOOK}).json()["book_id"]
    reader = catalog.bundled()[0].id
    for c, who, headers, engine in ((ann, ann_p, {}, "fish-s2"), (ann, ann_p, {}, "cosyvoice3"),
                                    (owner, app.state.ui.people.owner(), HEADERS, "fish-s2")):
        body = {"book_id": book, "chapters": [1], "engine": engine, "voice": reader, "kind": "render",
                "options": {"speed": 1.1}, "confirm_cost": False}
        r = c.post("/api/v2/preflight", json=body, headers=headers)
        assert r.status_code == 200, r.text
        want, est = check(Plan(person=who, book_id=book, chapters=[1], engine=engine, voice=reader, kind="render",
                               options={"speed": 1.1}, confirm_cost=False), studio_env(app.state.ui))
        assert r.json() == {"problems": [asdict(x) for x in want], "estimate": asdict(est)}
    codes = [p["code"] for p in r.json()["problems"]]  # the owner, Fish S2 Pro not installed, a bundled voice
    assert codes == ["engine_not_installed", "licence_needed", "voice_unusable"]
    assert r.json()["estimate"]["usd"] == 0.0 and r.json()["estimate"]["seconds"] > 0


def test_preflight_route_refuses_other_books_and_bad_bodies(studio):
    app, owner = studio
    ann, _ = guest(app)
    bob, _ = guest(app)
    book = ann.post("/api/v2/books", files={"file": BOOK}).json()["book_id"]
    body = {"book_id": book, "chapters": [1], "engine": "cosyvoice3", "voice": "", "kind": "render"}
    assert bob.post("/api/v2/preflight", json=body).status_code == 404
    assert ann.post("/api/v2/preflight", json={**body, "kind": "nope"}).status_code == 400
    assert ann.post("/api/v2/preflight", json={**body, "chapters": ["x"]}).status_code == 400
    assert ann.post("/api/v2/preflight", json=[1]).status_code == 400


def test_guest_cannot_use_another_persons_voice(studio, tmp_path, monkeypatch):
    app, _ = studio
    _, ann_p = guest(app)
    _, bob_p = guest(app)
    entry = VoiceEntry(id="anns", name="Ann", gender="f", lang="en", transcript="x", path=tmp_path / "anns.wav")
    app.state.ui.owners.set("voice", "anns", ann_p.id, origin="recorded")
    find = catalog.find
    monkeypatch.setattr(catalog, "find", lambda vid: entry if vid == "anns" else find(vid))
    env = studio_env(app.state.ui)
    assert env.voice(ann_p, "anns") is entry
    assert env.voice(bob_p, "anns") is None  # Bob's preflight says "Pick a voice."
    assert env.voice(app.state.ui.people.owner(), "anns") is entry
    assert env.voice(bob_p, catalog.bundled()[0].id) is not None  # the built-in voices are everyone's


NAMES = {"en": "English", "de": "German", "nl": "Dutch", "ru": "Russian", "el": "Greek", "ko": "Korean"}


def test_a_book_sure_to_be_another_language_offers_it(owners):
    """Greek is written in its own script: nothing the detector can't name reads as Greek."""
    env = fake_env(owners, book_languages=lambda b, d: ("en", []), detected=lambda b, d: ("el", 5000),
                   language_name=NAMES.get)
    assert Problem("set_language", "This looks like Greek, not English.", False, "set_language", "el") in \
        problems(plan(), env)


@pytest.mark.parametrize(("lang", "seen"), [("sv", "de"), ("pt", "es")])
def test_a_text_the_detector_could_be_mistaking_names_no_language(owners, lang, seen):
    """Review N2: real Swedish reads as German and Portuguese as Spanish. In a book labelled English the text is
    plainly not English, but which language it is the detector can't say: the line names none, and its fix opens the
    language choice."""
    got_seen, letters = read_as((LANG_SAMPLES / f"{lang}.txt").read_text(encoding="utf-8"))
    assert got_seen == seen
    env = fake_env(owners, book_languages=lambda b, d: ("en", []), detected=lambda b, d: (got_seen, letters),
                   language_name=NAMES.get)
    got = [x for x in problems(plan(), env) if x.code in ("set_language", "language_doubt")]
    assert got == [Problem("language_doubt", "This doesn't look like English.", False, "pick_language")]
    assert preflight.other_language("en", got_seen, letters) is None


@pytest.mark.parametrize("seen", [("de", preflight.LANGUAGE_SURE_LETTERS - 1), ("en", 5000), (None, 0), ("xx", 5000)])
def test_unsure_detection_offers_nothing(owners, seen):
    env = fake_env(owners, book_languages=lambda b, d: ("en", []), detected=lambda b, d: seen, language_name=NAMES.get)
    assert not [x for x in problems(plan(), env) if x.code == "set_language"]


LANG_SAMPLES = Path(__file__).parent / "data" / "lang"  # public-domain prose: SOURCES.txt


def read_as(text: str) -> tuple[str | None, int]:
    """What the studio's detector makes of a text: its largest share and the letters read (as language_use counts)."""
    from folivox.lang import detect

    shares = detect.shares(text)
    return max(shares, key=shares.get, default=None), len(re.findall(r"[^\W\d_]", text))


@pytest.mark.parametrize("lang", ["nl", "pt", "sv", "uk"])
def test_a_rightly_labelled_book_the_detector_cannot_name_is_offered_nothing(owners, lang):
    """Review H1: real Dutch reads as Spanish or English to the detector, Portuguese as Spanish, Swedish as German and
    Ukrainian as Russian, each sure. A book rightly labelled in such a language is never offered another."""
    seen, letters = read_as((LANG_SAMPLES / f"{lang}.txt").read_text(encoding="utf-8"))
    assert seen is not None and seen != lang and letters >= preflight.LANGUAGE_SURE_LETTERS  # the trap is real
    env = fake_env(owners, book_languages=lambda b, d: (lang, []), detected=lambda b, d: (seen, letters),
                   language_name=lambda code: code)
    assert not [x for x in problems(plan(), env) if x.code in ("set_language", "language_doubt")]
    assert preflight.other_language(lang, seen, letters) is None


@pytest.mark.parametrize("seen", ["de", "el"])
def test_a_language_the_person_chose_is_never_second_guessed(owners, seen):
    """Review H1: once the person saved the book's language (Chapters look wrong? or Use German), it stays theirs."""
    env = fake_env(owners, book_languages=lambda b, d: ("en", []), detected=lambda b, d: (seen, 5000),
                   language_name=NAMES.get, language_chosen=lambda b: True)
    assert not [x for x in problems(plan(), env) if x.code in ("set_language", "language_doubt")]


def test_set_language_replaces_the_dead_end(owners):
    env = fake_env(owners, book_languages=lambda b, d: ("en", []), speaks=lambda engine, lang: lang != "en",
                   detected=lambda b, d: ("el", 5000), language_name=NAMES.get)
    codes = [x.code for x in problems(plan(), env)]
    assert "set_language" in codes and "language_unsupported" not in codes


def test_after_the_switch_a_reader_without_it_blocks(owners):
    env = fake_env(owners, book_languages=lambda b, d: ("de", []), speaks=lambda engine, lang: lang == "en",
                   detected=lambda b, d: ("de", 5000), language_name=NAMES.get)
    got = problems(plan(), env)
    assert Problem("language_unsupported", "This reader can't read German. Pick another reader.", True,
                   "pick_engine") in got
    assert not [x for x in got if x.code == "set_language"]


# ---- several voices: the cast's checks (Characters phase 1, Rulings 5-10) -----------------------------------------

CAST_CODES = {"no_cast", "cast_reader", "cast_voice", "cast_running", "cast_unvoiced", "cast_stale", "cast_doubts",
              "cast_unmarked", "cast_everyone_else"}


def cast_of(*speakers, stale=0, doubts=0, unmarked=0, everyone_else=""):
    return lambda book_id, depth, chapters: Cast(
        [CastSpeaker(i, name, voice) for i, (name, voice) in enumerate(speakers, 1)], stale, doubts, unmarked,
        everyone_else)


def cast_found(p: Plan, env: Env) -> list[tuple[str, str, bool, str | None]]:
    return [(x.code, x.message, x.blocking, x.fix) for x in problems(p, env) if x.code in CAST_CODES]


def test_a_cast_plan_with_a_good_cast_has_no_problems(owners):
    assert problems(plan(voices="cast"), fake_env(owners)) == []


def test_a_one_voice_plan_has_no_cast_checks(owners):
    env = fake_env(owners, cast=cast_of(("Anna", "fish-clone:mine"), ("Bob", ""), stale=2, doubts=3),
                   markup_running=lambda book_id: True)
    assert cast_found(plan(), env) == []
    assert cast_found(plan(engine="openai", voice="alloy"), env) == []


def test_no_cast_blocks(owners):
    assert cast_found(plan(voices="cast"), fake_env(owners, cast=lambda book_id, depth, chapters: None)) == [
        ("no_cast", NO_CAST, True, OPEN_CAST)]
    # the chosen chapters are marked, and only the narrator speaks in them
    assert cast_found(plan(voices="cast"), fake_env(owners, cast=cast_of())) == [
        ("no_cast", preflight.NO_CAST_SPEECH, True, OPEN_CAST)]


def test_chosen_chapters_not_marked_yet(owners):
    """Review M1: the cast is that of the chapters being made; those not marked yet are read by the narrator."""
    assert cast_found(plan(voices="cast"), fake_env(owners, cast=cast_of(unmarked=2))) == [
        ("no_cast", preflight.NO_CAST_CHOSEN, True, OPEN_CAST)]
    env = fake_env(owners, cast=cast_of(("Anna", "mine"), unmarked=2))
    assert cast_found(plan(voices="cast"), env) == [
        ("cast_unmarked", "2 of the chosen chapters aren't marked yet: the narrator reads them.", False, OPEN_CAST)]


def test_a_cast_lost_to_a_new_split_names_no_control_that_isnt_there(owners):
    """Review minor: until "Mark them again" exists (phase 4) the line says what happened and offers nothing."""
    env = fake_env(owners, cast=cast_of(stale=2))
    [(code, message, blocking, fix)] = cast_found(plan(voices="cast"), env)
    assert (code, blocking, fix) == ("no_cast", True, None)
    assert message == ("The chapters you chose changed since their cast was found, so only the narrator would read "
                       "them.")


def test_a_reader_without_several_voices_blocks(owners):
    env = fake_env(owners)
    assert cast_found(plan(engine="openai", voice="alloy", voices="cast", confirm_cost=True), env) == [
        ("cast_reader", CAST_READER_OWNER, True, "pick_engine")]
    assert cast_found(plan(who=GUEST, engine="openai", voice="alloy", voices="cast", confirm_cost=True), env) == [
        ("cast_reader", CAST_READER, True, "pick_engine")]
    assert "engine" not in CAST_READER and "CosyVoice" not in CAST_READER  # a guest reads "reader", no model names
    for engine in ("cosyvoice3", "fish-s2", "fish-drama3", "voxcpm2"):
        assert cast_found(plan(engine=engine, voices="cast"), env) == [], engine
    fish = fake_env(owners, cast=cast_of(("Anna", "fish:abc")))
    assert cast_found(plan(engine="fish", voice="v1", voices="cast", confirm_cost=True), fish) == []


INSTEAD = " The narrator reads Anna instead."


@pytest.mark.parametrize(("engine", "voice", "message"), [
    ("fish", "fish-clone:mine", "Anna's voice is made online, which this studio doesn't do." + INSTEAD),
    ("fish", "fish-clone:bundled", "Anna's voice is made online, which this studio doesn't do." + INSTEAD),
    ("fish", "fish-design:a warm old man", "Anna's voice is made online, which this studio doesn't do." + INSTEAD),
    ("cosyvoice3", "fish:abc", "Anna's voice is a Fish Audio voice, which this reader can't use." + INSTEAD),
    ("fish", "mine", "Anna's voice can't be read by Fish Audio online." + INSTEAD),
    ("cosyvoice3", "gone", "Anna's voice isn't available." + INSTEAD),
    ("cosyvoice3", "/v/somewhere.wav", "Anna's voice isn't available." + INSTEAD),
    ("fish-s2", "bundled", f"Anna: {cap.BUNDLED_ON_FISH}" + INSTEAD),
    ("voxcpm2", "famous", f"Anna: {cap.PUBLIC_OFF_COSYVOICE}" + INSTEAD),
])
def test_a_speaker_voice_the_reader_cant_use_warns_and_falls_to_everyone_else(owners, engine, voice, message):
    """Owner decision 6: a voice limit warns, naming what happens; the Make goes on, never blocked by it."""
    env = fake_env(owners, cast=cast_of(("Anna", voice)))
    p = plan(engine=engine, voice="v1" if engine == "fish" else "mine", voices="cast", confirm_cost=True)
    assert cast_found(p, env) == [("cast_voice", message, False, OPEN_CAST)]


def test_a_speaker_voice_warning_names_the_character_for_its_fix(owners):
    """open_cast opens the Characters panel at the character a warning names (Characters phase 3, Task 16)."""
    env = fake_env(owners, cast=cast_of(("Anna", "gone"), ("Bob", "")))
    [voice] = [x for x in problems(plan(voices="cast"), env) if x.code == "cast_voice"]
    assert voice.speaker == 1
    assert all(x.speaker is None for x in problems(plan(voices="cast"), env) if x.code != "cast_voice")


def test_everyone_else_reads_the_characters_without_a_voice_it_can_use(owners):
    """Owner decision 7: Everyone else's voice reads the characters without a voice of their own, and those whose
    voice this reader can't use."""
    env = fake_env(owners, cast=cast_of(("Anna", "gone"), ("Bob", ""), everyone_else="mine"))
    assert cast_found(plan(voices="cast"), env) == [
        ("cast_voice", "Anna's voice isn't available. Everyone else's voice reads Anna instead.", False, OPEN_CAST),
        ("cast_unvoiced", "1 character has no voice of its own: Everyone else's voice reads it.", False, OPEN_CAST)]


def test_an_everyone_else_the_reader_cant_use_falls_to_the_narrator(owners):
    env = fake_env(owners, cast=cast_of(("Anna", "mine"), ("Bob", ""), everyone_else="fish:abc"))
    assert cast_found(plan(voices="cast"), env) == [
        ("cast_everyone_else", "Everyone else's voice is a Fish Audio voice, which this reader can't use. The "
                               "narrator reads everyone without a voice of their own instead.", False, OPEN_CAST),
        ("cast_unvoiced", "1 character has no voice of its own: the narrator reads it.", False, OPEN_CAST)]


@pytest.mark.parametrize(("engine", "voice"), [("cosyvoice3", "fish:abc"), ("fish", "mine")])
def test_a_guest_reads_reader_not_the_services_name(owners, engine, voice):
    """Review m2: a guest's line names no service; the owner's says which kind of voice it is."""
    env = fake_env(owners, cast=cast_of(("Anna", voice)))
    p = plan(who=GUEST, engine=engine, voice="v1" if engine == "fish" else "mine", voices="cast", confirm_cost=True)
    assert cast_found(p, env) == [("cast_voice", "Anna's voice is one this reader can't use." + INSTEAD, False,
                                   OPEN_CAST)]


def test_a_guest_reads_the_guest_words_for_a_speakers_voice(owners):
    env = fake_env(owners, cast=cast_of(("Anna", "bundled")))
    assert cast_found(plan(who=GUEST, engine="fish-s2", voices="cast"), env) == [
        ("cast_voice", f"Anna: {cap.GUEST_REASONS[cap.BUNDLED_ON_FISH]}" + INSTEAD, False, OPEN_CAST)]


@pytest.mark.parametrize("shared", [False, True])
def test_a_saved_fish_voice_is_a_guests_only_when_shared(owners, shared):
    """Owner decision 5, one rule for the narrator and the cast (re-check n1): a voice the owner kept in the provider
    account is a guest's to use only once the owner shares it; the owner's, always."""
    env = fake_env(owners, cast=cast_of(("Anna", "fish:kept")), saved_voice=lambda engine, voice: voice == "kept",
                   saved_shared=lambda engine, voice: shared)
    narrator = plan(who=GUEST, engine="fish", voice="kept", confirm_cost=True)
    cast = plan(who=GUEST, engine="fish", voice="v1", voices="cast", confirm_cost=True)
    assert [(x.code, x.message) for x in problems(narrator, env)] == (
        [] if shared else [("voice_unusable", preflight.OWNERS_CLOUD_VOICE)])
    assert cast_found(cast, env) == ([] if shared else [
        ("cast_voice", "Anna's voice isn't available." + INSTEAD, False, OPEN_CAST)])
    assert problems(replace(narrator, person=OWNER), env) == []
    assert cast_found(replace(cast, person=OWNER), env) == []


def test_good_speaker_voices_pass(owners):
    env = fake_env(owners, cast=cast_of(("Anna", "fish:abc")))
    assert cast_found(plan(engine="fish", voice="v1", voices="cast", confirm_cost=True), env) == []
    env = fake_env(owners, cast=cast_of(("Anna", "mine"), ("Bob", "famous")))
    assert cast_found(plan(engine="cosyvoice3", voices="cast"), env) == []


def test_cast_notes(owners):
    env = fake_env(owners, cast=cast_of(("Anna", "mine"), ("Bob", ""), ("Cleo", ""), stale=3, doubts=2))
    assert cast_found(plan(voices="cast"), env) == [
        ("cast_unvoiced", "2 characters have no voice of their own: the narrator reads them.", False, OPEN_CAST),
        ("cast_stale", "3 marked chapters no longer match the text: the narrator reads them.", False, None),
        ("cast_doubts", "2 places are still to check.", False, OPEN_CAST)]
    one = fake_env(owners, cast=cast_of(("Anna", "mine"), ("Bob", ""), stale=1, doubts=1))
    assert [m for _, m, _, _ in cast_found(plan(voices="cast"), one)] == [
        "1 character has no voice of its own: the narrator reads it.",
        "1 marked chapter no longer matches the text: the narrator reads it.",
        "1 place is still to check."]


def test_a_running_markup_blocks_a_cast_make_only(owners):
    env = fake_env(owners, markup_running=lambda book_id: True)
    assert cast_found(plan(voices="cast"), env) == [("cast_running", MARKUP_RUNNING, True, None)]
    assert cast_found(plan(), env) == []


def test_the_cast_is_read_at_the_plans_split(owners):
    seen = []
    env = fake_env(owners, cast=lambda book_id, depth, chapters: seen.append((book_id, depth, chapters)) or None)
    problems(plan(voices="cast", options={"depth": 3}, chapters=(2, 4)), env)
    assert seen == [("b1", 3, [2, 4])]


def test_owner_set_up_blockers_name_the_play():
    """The owner's set-up blockers say where the fix is (the am5 play), never /classic (owner render controls)."""
    assert preflight.ENGINE_NOT_INSTALLED_OWNER == (
        "This engine isn't installed yet. The am5 play installs the engines in narrate_engines: run mise run "
        "apply:host am5 in homelab, then check again.")
    assert preflight.LICENCE_NEEDED_OWNER == (
        "This engine's licence hasn't been accepted yet. The am5 play accepts it when it installs the engine: run "
        "mise run apply:host am5 in homelab, then check again.")
    for words in (preflight.ENGINE_NOT_INSTALLED_OWNER, preflight.LICENCE_NEEDED_OWNER, preflight.NO_KEY_OWNER):
        assert "mise run apply:host am5" in words and "classic" not in words


@pytest.mark.parametrize("engine", ["elevenlabs", "openai", "gemini", "cartesia"])
def test_an_owners_missing_key_the_play_does_not_write_is_not_sent_to_the_play(owners, engine):
    # the am5 play writes only the Fish key (homelab ansible/tasks/am5.yml, FISH_API_KEY): running it again adds no
    # other service's key, so the owner is not told it would
    env = fake_env(owners, key_present=lambda e: False)
    why = preflight.readiness(OWNER, engine_caps(engine), env)
    assert why == preflight.no_key_owner(engine) == preflight.NO_KEY_OWNER_ELSEWHERE
    assert "only the Fish key" in why and "check again" not in why
    fish = preflight.readiness(OWNER, engine_caps("fish"), env)
    assert fish == preflight.no_key_owner("fish") == preflight.NO_KEY_OWNER
    [got] = problems(plan(OWNER, engine=engine, voice="x", confirm_cost=True), env)
    assert (got.code, got.message, got.fix) == ("no_key", preflight.NO_KEY_OWNER_ELSEWHERE, "pick_engine")


def test_guest_set_up_blockers_are_unchanged(owners):
    env = fake_env(owners, installed=lambda e: False, licence_accepted=lambda e: False, key_present=lambda e: False)
    got = problems(plan(GUEST, engine="fish-s2", voice="mine"), env)
    assert [(p.message, p.fix) for p in got] == [(preflight.ENGINE_NOT_INSTALLED, None),
                                                 (preflight.LICENCE_NEEDED, None)]
    assert problems(plan(GUEST, engine="gemini", voice="Kore", confirm_cost=True), env) == [
        Problem("no_key", "The online service isn't connected yet. Ask the studio's owner.", True)]
