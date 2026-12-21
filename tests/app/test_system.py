"""Functional tests for the app's wiring + lifecycle (`system.py`).

Deterministic, no browser/mic/camera/network/body: the agent runs against WICA's `fake` provider (a
scripted model), the body is a `FakeEmbodiment` that only records, the ASR engine is an injected
fake, and only the wiring `run_app` does — minus the Gradio page — is exercised: `build_system`
(which adds each capability to the session, wiring it), then a `TranscriptLog` (and a
`ReactionLog`) the test builds itself, playing the UI's role exactly as `build_ui` would, then
`_start`. The session itself is tested from code in `tests/test_session.py`. Covers the two input paths (typed text, as the
page's `typed_input`, and a closed ASR segment, as `hearing`'s `speech_input`) reaching the agent and
its `say` reaching the body's `speech` (proving the output Command is set), the page's text-only
`say` without one, the model's private text reaching the transcript (outside the `<say>` tag), a
capability's Command routing back to the body, the capabilities' instructions seeded at startup in
order, the vision path, and the degrade and teardown paths.

The lifecycle is tested here *once*, over a fake body; each real embodiment pins its own protocol
members in `tests/<embodiment>/test_embodiment.py` (specs/testing.md).
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, cast

import gradio as gr
import numpy as np
import pytest
from asr_engine.config import ASREngineConfig
from asr_engine.segmenter import SpeechSegment
from opentelemetry import trace
from tts_engine.config import TTSEngineConfig
from vision_modules.hand import DetectedHand
from wica import Content, OutputStream, TextPart
from wica.contrib.gradio import ReactionLog, TranscriptLog

from tests.fakes import (
    FakeASREngine,
    FakeAudioSource,
    FakeEmbodiment,
    FakeMicrophoneDevice,
    FakeTTSEngine,
    ScriptedInput,
    agent_of,
    app_config,
    scripted_wica_config,
)
from wica_interaction import session as session_module
from wica_interaction.app import system as system_module
from wica_interaction.app.system import (
    AppSystem,
    _degraded_system,
    _serve,
    _shutdown,
    _start,
    build_system,
    run_app,
)
from wica_interaction.app.ui import display_entry, entry_display
from wica_interaction.capabilities.hand_signs.capability import (
    HAND_GESTURE_TTL,
    HandSignsConfig,
    _hand_gesture,
)
from wica_interaction.capabilities.hand_signs.gesture_input import GestureModels
from wica_interaction.capabilities.hearing.asr_bridge import DictatedPassage
from wica_interaction.capabilities.hearing.capability import (
    SPEECH_INPUT_TTL,
    HearingCapability,
    _speech_input,
)
from wica_interaction.capabilities.hearing.mic import MutableMic
from wica_interaction.capabilities.page.capability import (
    TEXT_ONLY_SECTION,
    TYPED_INPUT_TTL,
    TYPED_TEXT_SECTION,
)
from wica_interaction.capabilities.speech.capability import SpeechCapability
from wica_interaction.capability import BuildContext, Capability, ParseContext
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiment import Embodiment, InputEntry
from wica_interaction.latency import EffectStart


def _config(
    *,
    script: list[dict],
    vision: HandSignsConfig | None = None,
    persona: str = "You are a test double.",
    body: FakeEmbodiment | None = None,
    asr: FakeASREngine | None = None,
    asr_calls: list[Any] | None = None,
    models: GestureModels | None = None,
) -> WicaInteractionConfig:
    """An `WicaInteractionConfig` whose WICA section is the `fake` provider running *script*, activating
    `hearing` over *asr*, then *body*'s capabilities, then `hand_signs` over *models* when *vision*
    is given.

    The `hearing` settings are a real ASR config the fake engine never reads (loading it needs no
    key); the capability reads its trigger words for the bridge."""
    return app_config(
        scripted_wica_config(script),
        persona=persona,
        body=body,
        hearing=_asr_config(),
        hand_signs=vision,
        asr=asr,
        asr_calls=asr_calls,
        models=models,
    )


def _asr_config() -> ASREngineConfig:
    return ASREngineConfig.from_dict(
        {"module": {"type": "deepgram-v2", "api_key_env": "WICA_TEST_UNSET_ASR_KEY"}}
    )


def _say_once(text: str) -> list[dict]:
    """One step that speaks *text* through the `<say>` tag. The output's end wakes no further step
    (no `<next>` note), so one step is the whole reaction."""
    return [{"text": f"<say>{text}</say>"}]


def _wait_until(predicate: Any, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _build(
    embodiment: FakeEmbodiment,
    *,
    script: list[dict],
    asr: FakeASREngine | None = None,
    vision: HandSignsConfig | None = None,
    persona: str = "You are a test double.",
    models: GestureModels | None = None,
) -> AppSystem:
    """`build_system` over the fake body and a fake ASR engine — what every test below starts from."""
    return build_system(
        _config(
            script=script,
            vision=vision,
            persona=persona,
            body=embodiment,
            asr=asr,
            models=models,
        ),
        embodiment,
    )


def _wire(system: AppSystem) -> tuple[TranscriptLog, ReactionLog]:
    """Play the UI's role: build the two contrib presenters over the agent (exactly what `build_ui`
    creates, subscribing before start). The capabilities were wired as the session added them."""
    transcript = TranscriptLog(system.wica, display_entry)
    reactions = ReactionLog(system.wica, display_entry)
    return transcript, reactions


def _reaction_captured(reactions: ReactionLog) -> bool:
    """Whether a reasoning step sent a prompt, read off the reaction history the UI's panel polls."""
    return reactions.snapshot().count > 0


def _user_items(transcript: TranscriptLog) -> list[str]:
    return [
        m["content"] for m in transcript.snapshot().conversation if m["role"] == "user"
    ]


def _flat(content: Content) -> str:
    """The text of a rendered `Content` (the World's own rendering — every part here is text)."""
    return "".join(part.text for part in content if isinstance(part, TextPart))


# --- The body: entered, wired, torn down ---------------------------------------------------------


def test_typed_text_drives_agent_and_speaks_through_the_body() -> None:
    """A typed turn becomes the page's `typed_input`, the agent reasons, its `say` reaches the body's
    voice."""
    embodiment = FakeEmbodiment()
    system = _build(embodiment, script=_say_once("hello there"))
    try:
        assert embodiment.entered  # build_system entered the body on the app loop
        assert embodiment.loop is system.loop  # …on the loop the agent runs on
        assert system.embodiment is embodiment and system.bridge is not None
        _wire(
            system
        )  # sets `say` as the output Command — without it the model could not speak
        _start(system)
        # The typed-text box writes the page's own input, a one-shot like what is heard.
        system.submit_text("hi")
        assert _wait_until(lambda: embodiment.said == ["hello there"])
    finally:
        _shutdown(system)


def test_without_an_asr_section_the_person_types_and_nothing_is_reported() -> None:
    """No `asr` section is a choice, not a failure: no recognizer is built, the banner says nothing
    about ASR, and a typed turn still gets its spoken reply."""
    embodiment = FakeEmbodiment()
    system = build_system(
        app_config(scripted_wica_config(_say_once("hello there")), body=embodiment),
        embodiment,
    )
    try:
        assert system.bridge is None and system.mic is None
        assert not any(m.startswith("hearing:") for m in system.missing)
        assert system.wica is not None
        assert not system.wica.world.is_registered("speech_input")
        _wire(system)
        _start(system)
        system.submit_text("hi")
        assert _wait_until(lambda: embodiment.said == ["hello there"])
    finally:
        _shutdown(system)


def test_a_body_without_speech_answers_through_the_pages_text_only_say() -> None:
    """No `speech` capability: the page provides the output, a `say` that plays nothing, so the tag
    is still taught, the model is told its replies are read, and the reply shows in the transcript
    while nothing reaches the body."""
    embodiment = FakeEmbodiment(voice=False)
    system = _build(embodiment, script=_say_once("written, not spoken"))
    try:
        assert system.wica is not None
        assert TEXT_ONLY_SECTION in agent_of(system.wica).system_prompt
        transcript, _ = _wire(system)
        _start(system)
        assert agent_of(system.wica).output_command_name == "say"
        system.submit_text("hello")

        def reply_shown() -> bool:
            return any(
                "written, not spoken" in str(m["content"])
                for m in transcript.snapshot().conversation
            )

        assert _wait_until(reply_shown)
        assert embodiment.said == []
    finally:
        _shutdown(system)


def _tts_config() -> TTSEngineConfig:
    return TTSEngineConfig.from_dict({"module": {"type": "elevenlabs"}})


def test_a_defined_speech_is_the_voice_and_plays_through_the_bodys_speaker() -> None:
    """A body of devices only, like the computer: the `speech` a config defines is the output
    Command, built over the body's speaker device, and its section teaches where it plays."""
    embodiment = FakeEmbodiment(voice=False, commands=())
    embodiment.speaker.output_device = "Desk Speakers"
    tts = FakeTTSEngine()
    config = app_config(
        scripted_wica_config(_say_once("hello there")),
        body=embodiment,
        speech=_tts_config(),
        tts=tts,
    )
    system = build_system(config, embodiment)
    try:
        assert system.wica is not None and system.missing == []
        speech = system.session.find(SpeechCapability) if system.session else None
        assert speech is not None and system.output is speech.voice
        assert TEXT_ONLY_SECTION not in agent_of(system.wica).system_prompt
        assert "through the fake speaker" in agent_of(system.wica).system_prompt
        _wire(system)
        _start(system)
        system.submit_text("hi")
        assert _wait_until(lambda: tts.said == ["hello there"])
        assert embodiment.said == []  # the body has no voice of its own
    finally:
        _shutdown(system)


def test_a_speech_that_cannot_be_built_leaves_the_replies_on_the_page() -> None:
    """A definition like any other: the voice's key unset costs `speech` alone, with its banner
    line, and the page's text-only `say` takes over, so the tag is still taught."""
    embodiment = FakeEmbodiment(voice=False, commands=())
    config = app_config(
        scripted_wica_config(_say_once("written, not spoken")),
        body=embodiment,
        extra=(("speech", SpeechCapability, _tts_config()),),  # the real engine
    )
    system = build_system(config, embodiment)
    try:
        assert any(line.startswith("speech:") for line in system.missing)
        assert system.wica is not None
        assert TEXT_ONLY_SECTION in agent_of(system.wica).system_prompt
        assert agent_of(system.wica).output_command_name == "say"
    finally:
        _shutdown(system)


def test_a_device_that_failed_to_open_costs_the_capability_that_needs_it() -> None:
    """The slot is left empty: `hearing` is not built, with a line of its own next to the
    device's, and the rest of the app is up."""

    class Unplugged(FakeMicrophoneDevice):
        async def open(self) -> None:
            raise RuntimeError("device not found")

    embodiment = FakeEmbodiment(devices=("camera", "speaker"))
    embodiment.add_device("microphone", Unplugged())
    system = _build(embodiment, script=_say_once("still here"))
    try:
        assert "microphone: device not found" in system.missing
        assert any(
            line.startswith("hearing:") and "no microphone" in line
            for line in system.missing
        )
        assert system.bridge is None and system.wica is not None
        _wire(system)
        _start(system)
        system.submit_text("hi")
        assert _wait_until(lambda: embodiment.said == ["still here"])
    finally:
        _shutdown(system)


def test_with_speech_the_page_adds_no_text_only_section() -> None:
    system = _build(FakeEmbodiment(), script=[])
    try:
        assert system.wica is not None
        assert TEXT_ONLY_SECTION not in agent_of(system.wica).system_prompt
        assert TYPED_TEXT_SECTION in agent_of(system.wica).system_prompt
    finally:
        _shutdown(system)


def test_private_text_lands_in_the_transcript_and_only_the_tag_is_spoken() -> None:
    """The model's text outside its `<say>` tag is private: it reaches the transcript as the 💭 item
    and never the body's voice, which hears the tag's body alone."""
    embodiment = FakeEmbodiment()
    script = [{"text": "thinking out loud<say>hello</say>"}]
    system = _build(embodiment, script=script)
    try:
        transcript, _ = _wire(system)
        _start(system)
        system.submit_text("what are you thinking")

        def private_item_shown() -> bool:
            return any(
                m.get("metadata", {}).get("title") == "💭 private text"
                and m["content"] == "thinking out loud"
                for m in transcript.snapshot().conversation
            )

        assert _wait_until(private_item_shown)
        assert _wait_until(lambda: embodiment.said == ["hello"])
    finally:
        _shutdown(system)


def test_the_bodys_action_commands_are_registered_and_route_back_to_it() -> None:
    """A turn where the agent issues the body's action command reaches the body — proving `wire`
    registered each capability's Commands."""
    embodiment = FakeEmbodiment()
    script = [
        {"tool_calls": [{"name": "wave", "args": {}}]},
        {"text": "<noop/>"},
    ]
    system = _build(embodiment, script=script)
    try:
        _wire(system)
        _start(system)
        assert system.wica is not None and "wave" in agent_of(system.wica).commands
        system.submit_text("say hi with your hand")
        assert _wait_until(lambda: embodiment.waved == 1)
    finally:
        _shutdown(system)


def test_a_degraded_system_starts_and_stops_quietly() -> None:
    """A config that never loaded leaves a system with no session: starting and tearing it down do
    nothing (the banner already says why), so `run_app` stays linear in degraded mode."""
    system = _degraded_system("config unreadable")
    _start(system)  # must not raise
    _shutdown(system)
    assert system.wica is None and system.missing == ["config unreadable"]


def test_a_body_with_no_actions_registers_none() -> None:
    embodiment = FakeEmbodiment(commands=())
    system = _build(embodiment, script=[{"text": "<noop/>"}])
    try:
        _wire(system)
        assert system.wica is not None
        assert "wave" not in agent_of(system.wica).commands
        # The voice is still set — as the output Command, not one of the invokable ones.
        assert agent_of(system.wica).output_command_name == "say"
    finally:
        _shutdown(system)


def test_instructions_are_seeded_into_the_persona_in_activated_order() -> None:
    """Each capability's instructions are a prompt section after the persona, ahead of WICA's own
    primer, in the order `activated` gives: the body's first (named after the body), then the
    app's (here `hearing`, then `hand_signs`), the page's last."""
    embodiment = FakeEmbodiment(
        prompt_addendum="## Test section\n\nhello from the body"
    )
    system = _build(
        embodiment,
        script=[{"text": "<noop/>"}],
        vision=HandSignsConfig(fps=100.0),
        models=GestureModels(
            detector=_ScriptedDetector(), classifier=_ScriptedClassifier(fist=0.1)
        ),
    )
    try:
        assert system.wica is not None
        prompt = agent_of(system.wica).system_prompt
        assert prompt.startswith("You are a test double.\n\n## Test section")
        order = [
            prompt.index(heading)
            for heading in (
                "## Test section",
                "## Dictation",
                "## Hand signs",
                "## Typed text",
            )
        ]
        assert order == sorted(order)
        assert "\n\n## Test section\n\nhello from the body\n\n" in prompt
        assert list(system.wica.prompt_sections) == [
            "fake.actions",
            "hearing",
            "hand_signs",
            "page",
        ]
    finally:
        _shutdown(system)


def test_a_capability_the_body_did_not_provide_is_skipped_without_a_second_line() -> (
    None
):
    """A body capability `activated` names but the body did not return (it degraded inside
    `enter()`, its line already in `missing`) is skipped, adding nothing to the banner."""
    embodiment = FakeEmbodiment(missing=["TTS: no voice"], provides=("actions",))
    system = _build(embodiment, script=[])
    try:
        names = [b.capability.name for b in system.capabilities]
        assert "speech" not in names and "actions" in names
        assert system.missing == ["TTS: no voice"]
    finally:
        _shutdown(system)


def test_missing_lines_from_enter_reach_the_banner() -> None:
    """A component of the body that degraded inside `enter()` is one banner line; the body is up."""
    embodiment = FakeEmbodiment(
        missing=["TTS: key unset", "Audio processing: no binding"]
    )
    system = _build(embodiment, script=[{"text": "<noop/>"}])
    try:
        assert system.embodiment is embodiment
        assert "TTS: key unset" in system.missing
        assert "Audio processing: no binding" in system.missing
    finally:
        _shutdown(system)


def _engine_side(system: AppSystem, fake_asr: FakeASREngine) -> asyncio.Queue[bytes]:
    """Start the source the engine was built over on the app loop, as the engine does, and return
    the queue the engine reads."""
    assert system.loop is not None
    source = fake_asr.audio_source
    assert isinstance(source, MutableMic)

    async def start() -> asyncio.Queue[bytes]:
        return source.start()

    return asyncio.run_coroutine_threadsafe(start(), system.loop).result(2.0)


def _stop_engine_side(system: AppSystem) -> None:
    """Stop the mic as the real engine does on its stop (the fake engine does not), so its pump is
    not left pending when the loop closes."""
    if isinstance(system.mic, MutableMic) and system.loop is not None:
        system.loop.call_soon_threadsafe(system.mic.stop)


def _read_on(system: AppSystem, queue: asyncio.Queue[bytes]) -> bytes:
    assert system.loop is not None
    return asyncio.run_coroutine_threadsafe(
        asyncio.wait_for(queue.get(), 1.0), system.loop
    ).result(2.0)


def _feed_on(system: AppSystem, source: FakeAudioSource, chunk: bytes) -> None:
    assert system.loop is not None
    system.loop.call_soon_threadsafe(source.feed, chunk)


def test_the_mic_is_what_the_asr_engine_reads() -> None:
    """The engine reads the source of the body's microphone device through the mutable mic, and
    the device's health reaches the ASR panel through the bridge's status."""
    mic = FakeAudioSource()
    embodiment = FakeEmbodiment(mic=mic, mic_error="mic stream ended")
    fake_asr = FakeASREngine()
    system = _build(embodiment, script=[], asr=fake_asr)
    try:
        # What the engine reads is the body's mic — not the laptop's: dropping the hand-off would
        # leave the robot listening through the wrong microphone, echo and all.
        assert system.mic is fake_asr.audio_source
        queue = _engine_side(system, fake_asr)
        _feed_on(system, mic, b"\x01\x02")
        assert _read_on(system, queue) == b"\x01\x02"
        assert system.bridge is not None
        assert system.bridge.status()["capture_error"] == "mic stream ended"
    finally:
        _stop_engine_side(system)
        _shutdown(system)


def test_muting_feeds_the_engine_silence_and_unmuting_restores_the_mic() -> None:
    mic = FakeAudioSource()
    fake_asr = FakeASREngine()
    system = _build(FakeEmbodiment(mic=mic), script=[], asr=fake_asr)
    try:
        assert system.mic is not None and not system.mic.muted  # the app starts unmuted
        queue = _engine_side(system, fake_asr)
        system.mic.muted = True
        _feed_on(system, mic, b"\x01\x02\x03\x04")
        assert _read_on(system, queue) == b"\x00\x00\x00\x00"
        system.mic.muted = False
        _feed_on(system, mic, b"\x05\x06")
        assert _read_on(system, queue) == b"\x05\x06"
    finally:
        _stop_engine_side(system)
        _shutdown(system)


def test_an_utterance_closed_while_muted_is_still_delivered() -> None:
    """The mute is upstream of the recognizer only: a sentence the engine closes as the mute
    begins (what was said before it) reaches the agent as usual."""
    embodiment = FakeEmbodiment(mic=FakeAudioSource())
    fake_asr = FakeASREngine()
    system = _build(embodiment, script=_say_once("heard you"), asr=fake_asr)
    try:
        _wire(system)
        _start(system)
        assert system.mic is not None
        system.mic.muted = True
        _emit_segment(system, fake_asr, _final_segment("before the mute"))
        assert _wait_until(lambda: embodiment.said == ["heard you"])
    finally:
        _shutdown(system)


def test_empty_typed_text_is_ignored() -> None:
    """Whitespace-only typed input never wakes the agent. Proven by ordering against a real turn, not
    by sleeping on an absence: the empties go in first, and by the time the real turn's reply lands the
    transcript shows that real turn as the only input the agent ever reacted to."""
    embodiment = FakeEmbodiment()
    system = _build(embodiment, script=_say_once("real reply"))
    try:
        transcript, _ = _wire(system)
        _start(system)
        system.submit_text("   ")
        system.submit_text("")
        system.submit_text("a real turn")
        assert _wait_until(lambda: embodiment.said == ["real reply"])
        # Any trigger (an erroneous empty one included) is recorded before its step's reply, so the
        # transcript is complete for inputs by now.
        assert _user_items(transcript) == ['⌨️ "a real turn"']
    finally:
        _shutdown(system)


# --- Speech in -----------------------------------------------------------------------------------


def _final_segment(transcript: str) -> SpeechSegment:
    return SpeechSegment(
        transcript=transcript, is_final=True, end_reason="utterance", utterances=[]
    )


def _emit_segment(
    system: AppSystem, fake_asr: FakeASREngine, segment: SpeechSegment
) -> None:
    """Emit *segment* the way the real ASREngine does: await its `on_speech_segment` callback (which
    the bridge wired to itself) on the app loop."""
    assert system.loop is not None
    assert (
        fake_asr.on_speech_segment is not None
    )  # the bridge claimed the engine's callback
    asyncio.run_coroutine_threadsafe(
        fake_asr.on_speech_segment(segment), system.loop
    ).result(2.0)


def test_closed_segment_reaches_agent_like_typed_text() -> None:
    """A closed ASR segment emitted by the engine flows engine callback → bridge → World and wakes the
    agent, whose `say` reaches the body's voice — the same outcome as a typed turn."""
    embodiment = FakeEmbodiment()
    fake_asr = FakeASREngine()
    system = _build(embodiment, script=_say_once("segment reply"), asr=fake_asr)
    try:
        _wire(system)
        _start(system)
        _emit_segment(system, fake_asr, _final_segment("please reply"))
        assert _wait_until(lambda: embodiment.said == ["segment reply"])
    finally:
        _shutdown(system)


def test_a_dictated_passage_reaches_the_prompt_as_complete() -> None:
    """A segment that closed a dictation (here on a trigger word) flows engine → bridge → World and
    reaches the model's prompt marked as the complete passage."""
    embodiment = FakeEmbodiment()
    fake_asr = FakeASREngine()
    system = _build(embodiment, script=_say_once("noted"), asr=fake_asr)
    try:
        _, reactions = _wire(system)
        _start(system)
        _emit_segment(
            system,
            fake_asr,
            SpeechSegment(
                transcript="buy milk",
                is_final=True,
                end_reason="trigger_word",
                utterances=[],
            ),
        )
        assert _wait_until(lambda: embodiment.said == ["noted"])
        prompt = reactions.prompt_text(0)
        assert prompt is not None
        assert (
            'Dictation is over. You heard this complete dictated passage: "buy milk"'
            in prompt
        )
    finally:
        _shutdown(system)


def test_empty_final_segment_wakes_agent() -> None:
    """A final that closed on silence (empty transcript) still reaches the agent, so it can react to
    the user saying nothing — unlike an empty typed line, which is ignored."""
    embodiment = FakeEmbodiment()
    fake_asr = FakeASREngine()
    system = _build(embodiment, script=_say_once("you went quiet"), asr=fake_asr)
    try:
        _wire(system)
        _start(system)
        _emit_segment(system, fake_asr, _final_segment(""))
        assert _wait_until(lambda: embodiment.said == ["you went quiet"])
    finally:
        _shutdown(system)


# --- Transient inputs: the serializers and the TTLs (specs/app.md, "Inputs are transient") ------


def test_speech_serializer_renders_an_utterance_and_omits_none() -> None:
    """An utterance (an empty one included — a passage that closed on silence) is a line saying what
    was heard, not who said it; `None` — nothing said yet, or the last utterance expired — is an
    empty `Content`, which WICA turns into no entry at all."""
    assert _flat(_speech_input("hello", None)) == 'You hear someone say: "hello"'
    assert _flat(_speech_input("", "hello")) == 'You hear someone say: ""'
    assert _speech_input(None, None) == []
    assert (
        _speech_input(None, "hello") == []
    )  # expired: still nothing, not "nothing yet"


def test_speech_serializer_says_a_dictated_passage_is_complete() -> None:
    """A passage that closed a dictation says the dictation is over, so the model reads it as the
    whole note, not one more sentence of it — empty included."""
    assert (
        _flat(_speech_input(DictatedPassage("buy milk"), None))
        == 'Dictation is over. You heard this complete dictated passage: "buy milk"'
    )
    assert (
        _flat(_speech_input(DictatedPassage(""), None))
        == 'Dictation is over. You heard this complete dictated passage: ""'
    )


def test_hand_serializer_renders_a_sign_and_omits_none() -> None:
    """A sign is a gesture detected on a hand, not something the person is said to be doing."""
    assert (
        _flat(_hand_gesture(2)("three", None))
        == 'Hand gesture detected on hand 2: "three".'
    )
    assert _hand_gesture(1)(None, None) == []
    assert (
        _hand_gesture(1)(None, "three") == []
    )  # dropped or expired: omitted, not "no sign"


def test_an_utterance_is_gone_from_the_world_and_the_prompt_after_its_ttl() -> None:
    """The step an utterance triggers observes it; `SPEECH_INPUT_TTL` later the World has cleared
    it on its own — a reset that wakes no step — and the World renders no `speech_input` block."""
    embodiment = FakeEmbodiment()
    fake_asr = FakeASREngine()
    system = _build(embodiment, script=_say_once("hello there"), asr=fake_asr)
    try:
        assert system.wica is not None
        world = system.wica.world
        assert world.get_config("speech_input").ttl == SPEECH_INPUT_TTL
        _, reactions = _wire(system)
        _start(system)
        assert "speech_input" not in _flat(
            world.render_full_prompt()
        )  # nothing said yet
        _emit_segment(system, fake_asr, _final_segment("hi"))
        assert _wait_until(lambda: embodiment.said == ["hello there"])
        prompt = reactions.prompt_text(0)
        assert prompt is not None
        assert 'You hear someone say: "hi"' in prompt
        # The say finishing wakes no step (no `<next>` note): one reaction, and nothing else may.
        assert _wait_until(lambda: reactions.snapshot().count == 1)

        assert _wait_until(
            lambda: world.get("speech_input") is None,
            timeout=SPEECH_INPUT_TTL.total_seconds() + 1.0,
        )
        assert "speech_input" not in _flat(world.render_full_prompt())
        time.sleep(0.3)  # long enough for a step the reset might (wrongly) have woken
        assert reactions.snapshot().count == 1
    finally:
        _shutdown(system)


def test_a_typed_line_reads_as_typed_and_is_gone_after_its_ttl() -> None:
    """A typed line is the page's `typed_input`, never `speech_input`: the prompt says it was typed,
    the transcript shows it as typed, and `TYPED_INPUT_TTL` later it is cleared like speech."""
    embodiment = FakeEmbodiment()
    system = _build(embodiment, script=_say_once("hello there"))
    try:
        assert system.wica is not None
        world = system.wica.world
        assert world.get_config("typed_input").ttl == TYPED_INPUT_TTL
        transcript, reactions = _wire(system)
        _start(system)
        system.submit_text("  hi  ")
        assert _wait_until(lambda: embodiment.said == ["hello there"])
        prompt = reactions.prompt_text(0)
        assert prompt is not None
        assert 'Someone typed: "hi"' in prompt
        assert "You hear someone say" not in prompt
        assert world.get("speech_input") is None
        assert _user_items(transcript) == ['⌨️ "hi"']
        assert _wait_until(
            lambda: world.get("typed_input") is None,
            timeout=TYPED_INPUT_TTL.total_seconds() + 1.0,
        )
    finally:
        _shutdown(system)


# --- Degraded start ------------------------------------------------------------------------------


def test_a_body_that_fails_to_enter_degrades_but_the_agent_still_reasons() -> None:
    """A body that cannot come up is captured in `missing` under its own name; nothing that needs it
    is built, and WICA still runs on typed text."""
    embodiment = FakeEmbodiment(raise_on_enter="no daemon reachable")
    built_over: list[Any] = []
    system = build_system(
        _config(script=[{"text": "<noop/>"}], body=embodiment, asr_calls=built_over),
        embodiment,
    )
    try:
        assert system.embodiment is None  # the failed enter degraded it to None
        assert (
            system.display_name == "fake body"
        )  # … but the page still names what was launched
        # No body ⇒ no mic ⇒ no speech-in: the engine is not even built.
        assert built_over == []
        assert system.bridge is None
        assert any(
            m.startswith("fake body:") and "no daemon reachable" in m
            for m in system.missing
        )
        # The fake agent built fine, and still reasons over typed input: a step runs (a prompt is
        # captured).
        assert system.wica is not None
        _, reactions = _wire(system)
        # No body ⇒ no voice: the page's text-only `say` answers …
        assert agent_of(system.wica).output_command_name == "say"
        assert "wave" not in agent_of(system.wica).commands  # … and no action commands
        _start(system)
        system.submit_text("are you there")
        assert _wait_until(lambda: _reaction_captured(reactions))
    finally:
        _shutdown(system)


def test_no_body_means_no_prompt_addendum() -> None:
    """Without a body there is nothing to seed: the agent builds over the plain persona."""
    embodiment = FakeEmbodiment(
        raise_on_enter="no body", prompt_addendum="\n\n## Test section\n\nhi"
    )
    system = build_system(
        _config(script=[{"text": "<noop/>"}], body=embodiment), embodiment
    )
    try:
        assert system.wica is not None
        assert "Test section" not in agent_of(system.wica).system_prompt
    finally:
        _shutdown(system)


def _asr_degrade_config(body: FakeEmbodiment) -> WicaInteractionConfig:
    """A real ASR config referencing an unset env var (so `ASREngine` construction raises), with a
    fake WICA agent — `hearing` alone should degrade."""
    asr = ASREngineConfig.from_dict(
        {"module": {"type": "deepgram-v2", "api_key_env": "WICA_TEST_UNSET_ASR_KEY"}}
    )
    # The real type, not `app_config`'s fake: its recognizer is what fails.
    return app_config(
        scripted_wica_config([]),
        body=body,
        extra=(("hearing", HearingCapability, asr),),
        persona="double",
    )


def test_missing_asr_key_degrades_but_the_body_survives(monkeypatch: Any) -> None:
    """With the body up but the ASR key unset, ASR degrades (bridge None) while the voice survives."""
    monkeypatch.delenv("WICA_TEST_UNSET_ASR_KEY", raising=False)
    embodiment = FakeEmbodiment()
    # The real `hearing`: it builds a real ASREngine over the mic, which raises.
    system = build_system(_asr_degrade_config(embodiment), embodiment)
    try:
        assert embodiment.entered
        assert system.embodiment is not None  # the body is up …
        assert system.output == embodiment.say  # … so its voice is the output …
        assert system.bridge is None  # … while hearing degraded
        assert any(m.startswith("hearing:") for m in system.missing)
        assert not any(m.startswith("fake body:") for m in system.missing)
    finally:
        _shutdown(system)


def test_bad_persona_file_degrades(tmp_path: Path) -> None:
    """A `persona_file` that doesn't exist lands in the banner as an `Agent:` line (the app's
    own persona read raises WICA's ConfigError, before Wica.init) rather than crashing; the rest of
    the system still builds."""
    wica = scripted_wica_config([])
    missing_persona = str(tmp_path / "no-such-prompt.md")
    embodiment = FakeEmbodiment()
    config = app_config(
        wica, body=embodiment, hearing=_asr_config(), persona_path=missing_persona
    )
    system = build_system(config, embodiment)
    try:
        assert system.wica is None
        assert any(
            m.startswith("Agent:") and "no-such-prompt.md" in m for m in system.missing
        )
        assert system.embodiment is not None  # the body is unaffected
    finally:
        _shutdown(system)
    assert embodiment.exited


# --- Teardown -------------------------------------------------------------------------------------


def test_shutdown_stops_asr_before_the_body_exits() -> None:
    """Teardown stops the ASR bridge (cancelling the mic pump) *before* the body is released, then
    exits it — the order specs/app.md lists."""
    log: list[str] = []
    embodiment = FakeEmbodiment(log=log)
    fake_asr = FakeASREngine(log=log)
    system = _build(
        embodiment,
        script=[{"text": "<noop/>"}],
        asr=fake_asr,
    )
    _start(system)
    assert fake_asr.started  # capture was live before teardown

    _shutdown(system)

    assert not fake_asr.started
    assert embodiment.exited
    assert log == ["asr.stop", "embodiment.stop", "embodiment.exit"]
    assert system.wica is not None and not system.wica.is_running


class _NeverLaunched:
    """Stands in for the built page in `_serve`: something raises first, so `launch` must never run."""

    def launch(self, **_options: object) -> None:
        raise AssertionError("launch() must not be reached when an earlier step raises")


def _never_launched_ui(system: AppSystem) -> gr.Blocks:
    """Stand in for `build_ui` (no browser): a real transcript, a page that must not launch."""
    TranscriptLog(system.wica, display_entry)
    return cast(gr.Blocks, _NeverLaunched())


def _loop_stopped(system: AppSystem) -> bool:
    """Wait for the app loop's thread to leave run_forever (loop.stop is scheduled, not immediate)."""
    loop = system.loop
    assert loop is not None
    return _wait_until(lambda: not loop.is_running())


def test_start_failure_still_tears_down_the_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A raise while starting — after build_system has entered the body — still exits it and stops
    the loop, instead of leaking both (the UI is never launched)."""
    monkeypatch.setattr(system_module, "build_ui", _never_launched_ui)
    embodiment = FakeEmbodiment()
    system = _build(embodiment, script=[{"text": "<noop/>"}])
    assert embodiment.entered and system.wica is not None

    def broken_start() -> None:
        raise RuntimeError("the agent could not start")

    monkeypatch.setattr(system.wica, "start", broken_start)

    with pytest.raises(RuntimeError, match="could not start"):
        _serve(system)

    assert embodiment.exited
    assert _loop_stopped(system)
    assert system.wica is not None and not system.wica.is_running


def test_a_page_that_fails_to_build_still_tears_down_the_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The body is entered by `build_system`, before the page exists: a raise while building the
    page must exit it (a robot session, a spawned daemon) like a raise while starting does."""

    def _broken_ui(_system: AppSystem) -> Any:
        raise RuntimeError("gradio could not build the page")

    monkeypatch.setattr(system_module, "build_ui", _broken_ui)
    embodiment = FakeEmbodiment()
    system = _build(embodiment, script=[])

    with pytest.raises(RuntimeError, match="could not build the page"):
        _serve(system)

    assert embodiment.exited
    assert _loop_stopped(system)


def test_a_command_name_taken_twice_drops_that_capability_only() -> None:
    """The body's actions offer two Commands under one name, which WICA rejects: the session drops
    that capability with one banner line, its section and its first Command undone, and the rest of
    the app comes up and answers (specs/session.md). Before the session, this raised while wiring
    and stopped the app."""

    async def wave() -> str:
        """A second `wave`, colliding with the first."""
        return "OK"

    embodiment = FakeEmbodiment(commands=None)
    embodiment._commands = (embodiment.wave, wave)
    system = _build(embodiment, script=_say_once("still here"))
    try:
        assert any(m.startswith("actions:") and "wave" in m for m in system.missing), (
            system.missing
        )
        assert system.wica is not None
        assert "wave" not in agent_of(system.wica).commands
        assert "fake.actions" not in system.wica.prompt_sections
        _wire(system)
        _start(system)
        system.submit_text("hi")
        assert _wait_until(lambda: embodiment.said == ["still here"])
    finally:
        _shutdown(system)


def test_shutdown_isolates_a_failing_step() -> None:
    """An ASR stop that raises is logged and skipped past: the body still exits, the loop stops."""
    embodiment = FakeEmbodiment()
    system = _build(
        embodiment,
        script=[{"text": "<noop/>"}],
        asr=FakeASREngine(raise_on_stop="provider socket broke"),
    )
    _start(system)

    _shutdown(system)  # must not raise

    assert embodiment.exited
    assert _loop_stopped(system)


def test_shutdown_bounds_a_hung_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """An ASR stop that never returns is abandoned after the per-step timeout; teardown continues."""
    monkeypatch.setattr(session_module, "_SHUTDOWN_TIMEOUT_S", 0.1)
    embodiment = FakeEmbodiment()
    system = _build(
        embodiment,
        script=[{"text": "<noop/>"}],
        asr=FakeASREngine(hang_on_stop=True),
    )
    _start(system)

    _shutdown(system)

    assert embodiment.exited
    assert _loop_stopped(system)


def test_shutdown_skips_never_started_bridge() -> None:
    """A bridge that was built but never started (nothing ran _start) is not stopped at teardown —
    the running-guard holds — while the body is still released."""
    log: list[str] = []
    embodiment = FakeEmbodiment(log=log)
    system = _build(
        embodiment,
        script=[{"text": "<noop/>"}],
        asr=FakeASREngine(log=log),
    )

    _shutdown(system)

    assert log == ["embodiment.stop", "embodiment.exit"]  # no "asr.stop"
    assert _loop_stopped(system)


# --- The entry point ------------------------------------------------------------------------------


def test_run_app_requires_a_config_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bare run (no --config) exits with usage guidance before loading anything — it never falls
    back to a default file (the committed examples are templates to copy and adapt, not configs meant
    to run unmodified)."""
    monkeypatch.setattr(sys, "argv", ["wica-interaction-fake"])
    loaded: list[str] = []

    def _load(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
        loaded.append(path)
        raise AssertionError("load must not be reached")

    with pytest.raises(SystemExit) as exc:
        run_app(description="a fake body", load=_load)

    assert exc.value.code == 2
    assert "--config" in capsys.readouterr().err
    assert loaded == []  # no body was ever constructed


def test_run_app_degrades_a_bad_config_into_the_banner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A `ValueError` from the embodiment's own loader opens the UI with the message in the banner
    rather than a traceback: nothing is built, nothing is served."""
    monkeypatch.setattr(sys, "argv", ["wica-interaction-fake", "--config", "nope.json"])
    seen: list[AppSystem] = []
    monkeypatch.setattr(system_module, "_serve", seen.append)

    def _load(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
        raise ValueError(f"could not read config file {path!r}")

    run_app(description="a fake body", load=_load)

    assert len(seen) == 1
    assert seen[0].wica is None and seen[0].embodiment is None
    assert seen[0].display_name is None  # no config ⇒ no body to name the page after
    assert seen[0].missing == ["could not read config file 'nope.json'"]


# --- Vision in: the hand-sign input (specs/gesture-input.md, "The `hand_signs` capability") ----------------


_HAND_FRAME = np.full((48, 64, 3), 200, dtype=np.uint8)


class _ScriptedDetector:
    """One centered hand in any non-black frame."""

    def detect(self, image_bgr: np.ndarray, ts: float) -> tuple[DetectedHand, ...]:
        if int(image_bgr[0, 0, 0]) == 0:
            return ()
        return (DetectedHand(box=(0.25, 0.25, 0.75, 0.75), score=0.95),)

    def close(self) -> None:
        pass


class _ScriptedClassifier:
    """Scores one label (`fist` ⇒ the `stop` sign by default) against the unmapped `call`, so a low
    score means "no sign at all", not another sign."""

    labels = ("fist", "call")

    def __init__(self, fist: float, label: str = "fist") -> None:
        self.fist = fist
        self.label = label

    def classify(self, image_bgr: np.ndarray) -> dict[str, float]:
        return {self.label: self.fist, "call": 1.0 - self.fist}

    def close(self) -> None:
        pass


def _vision_system(
    embodiment: FakeEmbodiment, classifier: _ScriptedClassifier, script: list[dict]
) -> AppSystem:
    return _build(
        embodiment,
        script=script,
        # No hold: these tests are about the wiring, not the filter (tested with the module).
        vision=HandSignsConfig(fps=100.0, hold_s=0.0),
        models=GestureModels(detector=_ScriptedDetector(), classifier=classifier),
    )


def _camera_frames(embodiment: FakeEmbodiment) -> int:
    """Frames the body's camera feed(s) published so far."""
    return sum(camera.published_count for camera in embodiment.cameras)


def _sign_steps(reactions: ReactionLog, hand: int) -> int:
    """How many reasoning steps a sign on *hand* triggered, read off the reaction labels (each step
    is labelled by its trigger through `display_entry`)."""
    return sum(
        f"✋ hand {hand}:" in label and "no sign" not in label
        for label, _ in reactions.snapshot().choices
    )


def test_a_sign_wakes_the_agent_and_is_gone_from_the_prompt_after_its_ttl() -> None:
    """The body's camera → pipeline → `hand_gesture_1` → one reasoning step whose prompt names the
    sign that hand shows and carries no line for the sign-less hand 2; the sign held over many frames
    wakes the agent only once; after `HAND_GESTURE_TTL` the World has cleared it (no step for that)
    and the World renders no hand entry at all; the hand then dropping does not wake the agent."""
    embodiment = FakeEmbodiment(frames=_HAND_FRAME)
    classifier = _ScriptedClassifier(fist=0.9)
    system = _vision_system(embodiment, classifier, _say_once("okay, stopping"))
    try:
        assert system.gesture is not None
        assert system.wica is not None
        world = system.wica.world
        # One entry per hand the pipeline can publish (`max_hands`, 2 by default), each expiring.
        assert world.is_registered("hand_gesture_1")
        assert world.is_registered("hand_gesture_2")
        assert not world.is_registered("hand_gesture_3")
        assert world.get_config("hand_gesture_1").ttl == HAND_GESTURE_TTL
        # And the vocabulary is in the prompt, seeded from gesture_input at startup.
        assert "## Hand signs" in agent_of(system.wica).system_prompt
        _, reactions = _wire(system)
        _start(system)
        assert _wait_until(lambda: embodiment.said == ["okay, stopping"])
        prompt = reactions.prompt_text(0)
        assert prompt is not None
        assert 'detected on hand 1: "stop"' in prompt
        assert "hand 2" not in prompt  # a sign-less hand is omitted, not described

        # Still shown, many frames later: no second step for it (the `say` finishing re-triggers one
        # step of its own — WICA's completion re-trigger — which is labelled by the say, not a sign).
        frames_then = _camera_frames(embodiment)
        assert _wait_until(lambda: _camera_frames(embodiment) >= frames_then + 10)
        assert _sign_steps(reactions, 1) == 1

        # Expired: the World cleared the sign on its own (the hand is still up — the gesture input
        # still holds `stop` and re-delivers nothing) with no step, and renders no hand entry.
        assert _wait_until(
            lambda: world.get("hand_gesture_1") is None,
            timeout=HAND_GESTURE_TTL.total_seconds() + 3,
        )
        assert system.gesture.status()["signs"][0] == "stop"
        assert _sign_steps(reactions, 1) == 1
        assert "hand_gesture" not in _flat(world.render_full_prompt())

        # Gone: the entry updates (silently), the agent is not woken.
        classifier.fist = 0.1
        assert _wait_until(lambda: system.gesture.status()["signs"][0] is None)  # type: ignore[union-attr]
        frames_then = _camera_frames(embodiment)
        assert _wait_until(lambda: _camera_frames(embodiment) >= frames_then + 10)
        assert _sign_steps(reactions, 1) == 1
        assert not any("no sign" in label for label, _ in reactions.snapshot().choices)
        assert embodiment.said == ["okay, stopping"]
    finally:
        _shutdown(system)


def test_another_sign_wakes_the_agent_again() -> None:
    """A hand switching sign with no sign-less frame between is a second trigger: `sign_shown` fires
    on `stop → five` too, and the new prompt carries the new sign."""
    embodiment = FakeEmbodiment(frames=_HAND_FRAME)
    classifier = _ScriptedClassifier(fist=0.9)
    # One step per trigger, each speaking: the second is the one the new sign wakes.
    script = [
        {"text": "<say>okay, stopping</say>"},
        {"text": "<say>five it is</say>"},
    ]
    system = _vision_system(embodiment, classifier, script)
    try:
        assert system.wica is not None
        _, reactions = _wire(system)
        _start(system)
        assert _wait_until(lambda: embodiment.said == ["okay, stopping"])
        classifier.label = "palm"  # stop → five, no gap
        assert _wait_until(
            lambda: system.wica.world.get("hand_gesture_1") == "five"  # type: ignore[union-attr]
        )
        assert _wait_until(lambda: embodiment.said == ["okay, stopping", "five it is"])
        assert _sign_steps(reactions, 1) == 2
        prompt = reactions.prompt_text(reactions.snapshot().count - 1)
        assert prompt is not None
        assert 'detected on hand 1: "five"' in prompt
    finally:
        _shutdown(system)


def test_hand_signs_are_off_unless_activated() -> None:
    system = _build(FakeEmbodiment(), script=[])
    try:
        assert system.gesture is None
        assert system.wica is not None
        assert not system.wica.world.is_registered("hand_gesture_1")
        assert "## Hand signs" not in agent_of(system.wica).system_prompt
        assert not any(m.startswith("hand_signs:") for m in system.missing)
    finally:
        _shutdown(system)


def test_vision_max_hands_fps_and_hold_reach_the_gesture_input() -> None:
    """The configured hand cap, rate and hold are what the pipeline (and the body's camera) run
    with, not the library's or the module's defaults."""
    embodiment = FakeEmbodiment(frames=_HAND_FRAME)
    system = _build(
        embodiment,
        script=[],
        vision=HandSignsConfig(max_hands=1, fps=20.0, hold_s=0.25, release_hold_s=0.75),
        models=GestureModels(
            detector=_ScriptedDetector(), classifier=_ScriptedClassifier(fist=0.9)
        ),
    )
    try:
        assert system.gesture is not None
        assert system.gesture.status()["max_hands"] == 1
        assert system.gesture.status()["target_fps"] == 20.0
        assert system.gesture.status()["hold_s"] == 0.25
        assert system.gesture.status()["release_hold_s"] == 0.75
        # The camera the body handed over was asked for the same rate.
        assert [camera.fps for camera in embodiment.cameras] == [20.0]
    finally:
        _shutdown(system)


def test_vision_needs_a_body() -> None:
    """No body ⇒ no camera ⇒ no gesture input and no `hand_gesture_<n>` entry (the agent is never
    told about hands it cannot see); the banner carries only the body's line."""
    no_body = FakeEmbodiment(raise_on_enter="no body")
    system = build_system(
        _config(script=[], vision=HandSignsConfig(), body=no_body),
        no_body,
    )
    try:
        assert system.gesture is None
        assert system.wica is not None
        assert not system.wica.world.is_registered("hand_gesture_1")
        assert "## Hand signs" not in agent_of(system.wica).system_prompt
        assert [m for m in system.missing if m.startswith("hand_signs:")] == []
    finally:
        _shutdown(system)


def test_shutdown_stops_vision_before_the_body_exits() -> None:
    embodiment = FakeEmbodiment(frames=_HAND_FRAME)
    system = _vision_system(embodiment, _ScriptedClassifier(fist=0.1), [])
    try:
        _wire(system)
        _start(system)
        assert system.gesture is not None and system.gesture.running
        assert _wait_until(lambda: _camera_frames(embodiment) > 0)
    finally:
        _shutdown(system)
    assert system.gesture is not None and not system.gesture.running
    assert embodiment.exited
    frames_then = _camera_frames(embodiment)
    time.sleep(0.05)
    assert (
        _camera_frames(embodiment) == frames_then
    )  # the released camera publishes nothing


# --- A capability's entries and producer (specs/capability.md, "The unit") --------------------


def _producers(system: AppSystem) -> list[ScriptedInput]:
    """The scripted producers the system holds (each `senses_<n>` capability of the fake body)."""
    return [
        b.capability.producer
        for b in system.capabilities
        if isinstance(b.capability.producer, ScriptedInput)
    ]


def _input_steps(reactions: ReactionLog) -> int:
    """How many reasoning steps the scripted input's triggering entry woke, read off the reaction
    labels — each labelled through the entry's own `display_fn` (`👀 <value>`)."""
    return sum("👀" in label for label, _ in reactions.snapshot().choices)


def _noop_script() -> list[dict]:
    return [{"text": "<noop/>"}]


def test_a_body_input_is_registered_delivered_and_wakes_the_agent() -> None:
    """The body describes its entries and plays the producer; the lifecycle registers them as
    declared, starts the producer on the app loop once the agent runs, and what it delivers reaches
    the prompt — the triggering entry waking a step labelled by the body's own wording, the standing
    one waking none and still rendered."""
    body_input = ScriptedInput()
    embodiment = FakeEmbodiment(inputs=(body_input,))
    system = _build(embodiment, script=_say_once("a cat, how nice"))
    try:
        assert system.wica is not None
        world = system.wica.world
        assert world.is_registered("seen") and world.is_registered("around")
        assert world.get_config("seen").triggers_llm_call
        assert not world.get_config("around").triggers_llm_call
        assert body_input.started == 0  # nothing runs before the agent does
        display = entry_display(system)
        transcript = TranscriptLog(system.wica, display)
        reactions = ReactionLog(system.wica, display)
        _start(system)
        assert body_input.started == 1 and body_input.loop is system.loop
        assert body_input.deliver is not None

        body_input.deliver("around", "a table")  # standing: no step
        time.sleep(0.4)  # past the coalescing window a trigger would have opened
        assert not _reaction_captured(reactions)

        body_input.deliver("seen", "a cat")
        assert _wait_until(lambda: embodiment.said == ["a cat, how nice"])
        prompt = reactions.prompt_text(0)
        assert prompt is not None
        assert "Seen: a cat" in prompt and "Seen: a table" in prompt
        assert _input_steps(reactions) == 1
        assert "👀 a cat" in _user_items(transcript)
    finally:
        _shutdown(system)


def test_an_input_writes_only_its_own_keys() -> None:
    """`deliver` takes the keys the input declared: another — the app's own `speech_input` — is
    dropped, never written, and wakes nothing."""
    body_input = ScriptedInput()
    system = _build(FakeEmbodiment(inputs=(body_input,)), script=_noop_script())
    try:
        _, reactions = _wire(system)
        _start(system)
        assert body_input.deliver is not None and system.wica is not None
        body_input.deliver("speech_input", "pretending to be heard")
        time.sleep(0.4)
        assert system.wica.world.get("speech_input") is None
        assert not _reaction_captured(reactions)
    finally:
        _shutdown(system)


def test_a_delivery_outside_the_running_agent_is_dropped() -> None:
    """Before the agent starts and after teardown, a delivery is dropped, not raised — as speech and
    signs are."""
    body_input = ScriptedInput()
    system = _build(FakeEmbodiment(inputs=(body_input,)), script=_noop_script())
    (built,) = [b for b in system.capabilities if b.capability.producer is body_input]
    deliver = built.deliver
    assert deliver is not None
    try:
        deliver("seen", "too early")  # the World is not running yet
        _wire(system)
        _start(system)
    finally:
        _shutdown(system)
    deliver("seen", "too late")  # the World is stopped: dropped, no raise
    assert system.wica is not None and system.wica.world.get("seen") is None


def test_an_entry_the_world_refuses_drops_that_input_with_a_banner_line() -> None:
    """A capability declaring a key the World already holds (here the first one's `seen`) is
    dropped whole — its other entry unregistered — with a line naming it; another is unaffected and
    the agent runs."""
    fine = ScriptedInput(instructions="## Fine\n\nYou see things.")
    clashing = ScriptedInput(
        entries=(
            InputEntry("fine_so_far", str, serialize_fn=lambda v, p: []),
            InputEntry("seen", str, serialize_fn=lambda v, p: []),
        ),
        instructions="## Clashing\n\nYou see other things.",
    )
    system = _build(
        FakeEmbodiment(inputs=(fine, clashing)), script=_say_once("still here")
    )
    try:
        assert system.wica is not None
        assert any(m.startswith("senses_2:") and "seen" in m for m in system.missing)
        assert not system.wica.world.is_registered("fine_so_far")
        # The dropped capability teaches the model nothing: no section of its own.
        assert "## Fine" in agent_of(system.wica).system_prompt
        assert "## Clashing" not in agent_of(system.wica).system_prompt
        assert _producers(system) == [fine]
        _wire(system)
        _start(system)
        assert clashing.started == 0 and fine.started == 1
    finally:
        _shutdown(system)


def test_an_input_that_fails_to_start_leaves_the_app_running() -> None:
    """A producer whose `start` raises is logged and stays silent; the next input still starts and
    typed text still drives the agent."""
    failing = ScriptedInput(
        entries=(InputEntry("broken", str, serialize_fn=lambda v, p: []),),
        raise_on_start="no camera",
    )
    fine = ScriptedInput()
    embodiment = FakeEmbodiment(inputs=(failing, fine))
    system = _build(embodiment, script=_say_once("hello"))
    try:
        _wire(system)
        _start(system)
        assert failing.started == 1 and fine.started == 1
        system.submit_text("hi")
        assert _wait_until(lambda: embodiment.said == ["hello"])
    finally:
        _shutdown(system)


def test_no_inputs_without_a_body_or_without_an_agent(tmp_path: Path) -> None:
    """A body that failed to enter is not asked for its inputs; a body with no agent to deliver to
    has them neither registered nor started."""
    no_body = FakeEmbodiment(raise_on_enter="unplugged", inputs=(ScriptedInput(),))
    system = _build(no_body, script=_noop_script())
    try:
        assert _producers(system) == [] and no_body.capabilities_built == 0
    finally:
        _shutdown(system)

    body_input = ScriptedInput()
    wica = scripted_wica_config([])
    missing_persona = str(tmp_path / "no-such-prompt.md")
    embodiment = FakeEmbodiment(inputs=(body_input,))
    system = build_system(
        app_config(
            wica, body=embodiment, hearing=_asr_config(), persona_path=missing_persona
        ),
        embodiment,
    )
    try:
        assert system.wica is None
        assert all(b.deliver is None for b in system.capabilities)
        _start(system)
        assert body_input.started == 0
    finally:
        _shutdown(system)
    assert body_input.stopped == 0


def test_shutdown_stops_the_inputs_right_after_the_agent() -> None:
    """Teardown stops the producers in the reverse of their start, before the body exits: the
    agent first, then `hearing`'s bridge, then the body's input (started first), then the body —
    the order specs/app.md lists."""
    log: list[str] = []
    body_input = ScriptedInput(log=log)
    embodiment = FakeEmbodiment(log=log, inputs=(body_input,))
    system = _build(embodiment, script=_noop_script(), asr=FakeASREngine(log=log))
    _wire(system)
    _start(system)

    _shutdown(system)

    assert body_input.stopped == 1
    assert log == ["asr.stop", "input.stop", "embodiment.stop", "embodiment.exit"]


# --- The latency view's collection (specs/latency-view.md) --------------------------------------


class _SoundingBody(FakeEmbodiment):
    """A body whose voice opens a span of its own with a `sound` event a moment after it starts,
    and declares that event as the voice's effect start."""

    def __init__(self) -> None:
        super().__init__(
            effects={"say": EffectStart("fake.voice", "sound", latency_s=0.01)}
        )

    async def say(self, text: OutputStream) -> str:
        with trace.get_tracer("tests").start_as_current_span("fake.voice") as span:
            await asyncio.sleep(0.05)
            span.add_event("sound")
            self.said.append(await text.read())
        return "OK"


def test_a_typed_turn_is_measured_from_its_write_to_the_voices_declared_sound() -> None:
    embodiment = _SoundingBody()
    system = _build(embodiment, script=_say_once("hello there"))
    try:
        assert system.latency is not None
        _wire(system)
        _start(system)
        system.submit_text("hi")
        latency = system.latency

        def complete() -> bool:
            records = latency.snapshot().records
            return bool(records) and records[0].complete

        assert _wait_until(complete)
        (record,) = latency.snapshot().records
        assert record.trigger == "typed" and record.origin_measured
        assert record.effect_command == "say"
        say = next(s for s in record.steps if s.lane == "Voice")
        # The effect is the voice's own `sound`, 50 ms into the Command, plus its declared 10 ms.
        assert record.effect_at is not None
        assert (record.effect_at - say.started_at).total_seconds() >= 0.06
        names = {s.name for s in record.steps}
        assert {
            "reaching the agent",
            "gathering inputs",
            "building the prompt",
        } <= names
        assert (
            "first (cold)" in record.flags
        )  # the run's first reaction that called the model
    finally:
        _shutdown(system)


def test_an_exporter_that_cannot_be_had_is_a_banner_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WICA_INTERACTION_TRACES", "zipkin")
    system = _build(FakeEmbodiment(), script=_noop_script())
    try:
        assert any("WICA_INTERACTION_TRACES" in line for line in system.missing)
        assert system.latency is not None  # collection itself goes on
    finally:
        _shutdown(system)


def test_each_definition_is_prepared_before_the_body_is_entered() -> None:
    """A capability type's ``prepare`` runs with its parsed settings before the body is entered
    (where the hand models' imports must happen), for what is activated and for what is ready."""
    embodiment = FakeEmbodiment()
    prepared: list[tuple[Any, bool]] = []

    class Prepared(Capability):
        type_name = "prepared"

        @classmethod
        def parse(cls, settings: Any, context: ParseContext) -> Any:
            return settings

        @classmethod
        def prepare(cls, settings: Any) -> None:
            prepared.append((settings, embodiment.entered))

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Prepared:
            return cls(name, "prepared")

    config = app_config(
        scripted_wica_config([]),
        body=embodiment,
        extra=(("first", Prepared, {"n": 1}),),
        ready=(("second", Prepared, {"n": 2}),),
    )
    system = build_system(config, embodiment)
    try:
        assert prepared == [({"n": 1}, False), ({"n": 2}, False)]
        assert embodiment.entered
        assert "first" in {a.capability.name for a in system.capabilities}
        assert system.session is not None
        held = {h.name: h.activated for h in system.session.held}
        assert held["first"] and not held["second"]
    finally:
        _shutdown(system)


def test_with_no_agent_there_is_nothing_to_measure(tmp_path: Path) -> None:
    wica = scripted_wica_config([])
    missing_persona = str(tmp_path / "no-such-prompt.md")
    body = FakeEmbodiment()
    system = build_system(
        app_config(
            wica, body=body, hearing=_asr_config(), persona_path=missing_persona
        ),
        body,
    )
    try:
        assert system.wica is None and system.latency is None
    finally:
        _shutdown(system)


# --- What the model sees, for a committed template (specs/capability.md, "Lifecycle") ----------


def test_the_computer_templates_prompt_is_its_persona_then_each_capabilitys_section() -> (
    None
):
    """The computer template, loaded as a user runs it, gives the agent its persona file followed
    by `speech`'s "How you speak", `hearing`'s "Dictation", `hand_signs`' "Hand signs" and the
    page's "Typed text", in that order, and the dictation Commands; the `speech` it defines is
    the voice."""
    from wica_interaction.capabilities.hand_signs.gesture_input import (
        hand_signs_prompt_section,
    )
    from wica_interaction.capabilities.hearing.capability import DICTATION_SECTION
    from wica_interaction.config import WicaInteractionConfig
    from wica_interaction.voice import speaking_prompt_section

    repo = Path(__file__).resolve().parents[2]
    loaded = WicaInteractionConfig.from_json_file(
        str(repo / "examples/configs/computer.json")
    )
    assert loaded.persona_file is not None
    persona = Path(loaded.persona_file).read_text(encoding="utf-8")
    # Like the computer: devices only, no capability of its own.
    embodiment = FakeEmbodiment(voice=False, commands=())
    config = app_config(
        scripted_wica_config([]),
        persona_path=loaded.persona_file,
        body=embodiment,
        speech=next(d.settings for d in loaded.capabilities if d.name == "speech"),
        hearing=next(d.settings for d in loaded.capabilities if d.name == "hearing"),
        hand_signs=next(
            d.settings for d in loaded.capabilities if d.name == "hand_signs"
        ),
        models=GestureModels(
            detector=_ScriptedDetector(), classifier=_ScriptedClassifier(fist=0.1)
        ),
    )
    assert [d.name for d in config.capabilities] == [
        d.name for d in loaded.capabilities
    ]
    system = build_system(config, embodiment)
    try:
        assert system.wica is not None
        sections = dict(system.wica.prompt_sections)
        assert list(sections.items()) == [
            ("speech", speaking_prompt_section(embodiment.speaker.played)),
            ("hearing", DICTATION_SECTION),
            ("hand_signs", hand_signs_prompt_section()),
            ("page", TYPED_TEXT_SECTION),
        ]
        expected = "\n\n".join(
            [persona.rstrip("\n"), *(t.strip("\n") for t in sections.values())]
        )
        assert agent_of(system.wica).system_prompt.startswith(expected)
        assert {"start_dictation", "stop_dictation"} <= set(
            agent_of(system.wica).commands
        )
        assert agent_of(system.wica).output_command_name == "say"
    finally:
        _shutdown(system)


# --- The check at launch (specs/setup.md, "The check at launch") ------------------------------------


def test_a_blocked_capability_and_agent_are_not_built_and_the_body_is_up() -> None:
    embodiment = FakeEmbodiment()
    built_over: list[Any] = []
    config = _config(
        script=[{"text": "<noop/>"}], body=embodiment, asr_calls=built_over
    )
    system = build_system(
        config,
        embodiment,
        blocked={"hearing": "DEEPGRAM_API_KEY: not set", "agent": "WICA_KEY: not set"},
    )
    try:
        assert built_over == []  # the recognizer was never built
        assert system.bridge is None
        assert "hearing: DEEPGRAM_API_KEY: not set" in system.missing
        assert "Agent: WICA_KEY: not set" in system.missing
        assert system.wica is None
        assert system.embodiment is embodiment and embodiment.entered
    finally:
        _shutdown(system)


def test_a_blocked_starting_body_is_never_entered_and_the_agent_still_builds() -> None:
    embodiment = FakeEmbodiment()
    config = _config(script=[{"text": "<noop/>"}], body=embodiment)
    name = config.body.name
    system = build_system(config, embodiment, blocked={name: "Docker is not running"})
    try:
        assert system.embodiment is None
        assert not embodiment.entered
        assert f"{name}: Docker is not running" in system.missing
        assert system.wica is not None
    finally:
        _shutdown(system)
