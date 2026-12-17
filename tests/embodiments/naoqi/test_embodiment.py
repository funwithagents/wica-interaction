"""Functional tests for the NAOqi embodiment (specs/naoqi-embodiment.md, "Testing").

Everything runs on the bridge's own ``fake`` backend — no robot, no ``qi``, no Docker: the devices
and the capabilities after ``enter()``, the voice speaking in sentences, the microphone that goes
silent while the robot speaks, the camera adapter.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from asr_engine.audio import AudioFormat
from naoqi_bridge import NaoqiBridge
from naoqi_bridge.fake_robot import FakeNaoqiRobot
from wica import Command
from wica.text_output import output_signature

from tests.capabilities.hand_signs.test_gesture_input import (
    ScriptedClassifier,
    ScriptedDetector,
    _scores,
)
from tests.embodiments.naoqi.fakes import (
    ALL,
    a_pepper,
    bridge_config,
    instant,
    naoqi_config,
    until,
)
from tests.fakes import utterance
from wica_interaction.capabilities.hand_signs.gesture_input import (
    GestureInput,
    GestureModels,
)
from wica_interaction.capability import Capability
from wica_interaction.device import CameraDevice, MicrophoneDevice
from wica_interaction.embodiment import Embodiment
from wica_interaction.embodiments.naoqi.config import MicrophoneConfig, VoiceConfig
from wica_interaction.embodiments.naoqi.embodiment import (
    NaoqiEmbodiment,
    RobotCameraFeed,
    RobotMicSource,
    Sentences,
    SpeechGate,
    speak_in_sentences,
)
from wica_interaction.embodiments.naoqi.people import PeopleCapability
from wica_interaction.embodiments.naoqi.touch import TouchCapability


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _entered(
    *capabilities: str,
    **config: Any,
) -> tuple[NaoqiEmbodiment, NaoqiBridge, FakeNaoqiRobot]:
    """An entered embodiment over a bridge of its own building, and that bridge's fake robot."""
    cfg = (
        naoqi_config(capabilities, **config) if capabilities else naoqi_config(**config)
    )
    bridge = NaoqiBridge(cfg.bridge)
    embodiment = NaoqiEmbodiment(cfg, bridge=bridge)
    await embodiment.enter()
    return embodiment, bridge, instant(bridge.robot)


def _spoken(robot: FakeNaoqiRobot) -> list[str]:
    return [args["text"] for name, args in robot.commands if name == "say"]


def _capability(embodiment: NaoqiEmbodiment, name: str) -> Capability:
    """The body's capability *name*, which must be there."""
    found = [c for c in embodiment.capabilities() if c.name == name]
    assert found, f"no {name!r} capability"
    return found[0]


def _names(capability: Capability) -> list[str]:
    return [
        c.tool.name if isinstance(c, Command) else c.__name__
        for c in capability.commands
    ]


_PREFERRED = AudioFormat(sample_rate=24000, channels=1, encoding="linear16")


def _mic(embodiment: NaoqiEmbodiment) -> RobotMicSource:
    source = embodiment.device("microphone", MicrophoneDevice).source(_PREFERRED)
    assert isinstance(source, RobotMicSource)
    return source


# --- connect() and what the body provides --------------------------------------------------------


def test_construction_does_no_io_and_enter_brings_the_body_up() -> None:
    async def scenario() -> None:
        cfg = naoqi_config()
        bridge = NaoqiBridge(cfg.bridge)
        embodiment = NaoqiEmbodiment(cfg, bridge=bridge)
        assert not bridge.running
        assert embodiment.capabilities() == ()
        assert embodiment.display_name == "NAOqi robot"
        assert list(embodiment.devices) == ["microphone"]  # the camera is not activated

        await embodiment.enter()
        try:
            assert bridge.running
            assert embodiment.missing == []
            # `people` not listed: the robot sees no people, so no people and no tracking.
            assert [c.name for c in embodiment.capabilities()] == [
                "speech",
                "robot_control",
                "touch",
            ]
            assert _capability(embodiment, "speech").output == embodiment.say
            assert embodiment.device("microphone", MicrophoneDevice).error is None
            control = _capability(embodiment, "robot_control")
            assert _names(control)[:4] == ["wake_up", "rest", "stand_up", "sit_down"]
            assert "start_tracking" not in _names(control)
            assert embodiment.display_name == "Nao"
            taught = control.instructions
            assert taught.startswith("## Your body") and "You are a Nao" in taught
            assert "## How you move" in taught and "`sit_down`" in taught
            for reaction in bridge.get_expressive_reaction_types():
                assert reaction in taught
            assert isinstance(_capability(embodiment, "touch"), TouchCapability)
        finally:
            await embodiment.exit()
        assert not bridge.running

    run(scenario())


def test_what_is_not_activated_is_built_and_what_cannot_be_served_is_unavailable() -> (
    None
):
    """Only `robot_control` activated, the robot builds its whole catalogue its config can serve,
    for the session to hold ready, its voice's language set; with people perception off, `people`
    and `tracking` are unavailable, with why (specs/activation.md, "The body's catalogue")."""

    async def scenario() -> None:
        embodiment, _, robot = await _entered(
            "robot_control", voice=VoiceConfig(language="French")
        )
        try:
            assert [c.name for c in embodiment.capabilities()] == [
                "speech",
                "robot_control",
                "touch",
            ]
            assert [a for name, a in robot.commands if name == "set_language"]
            assert sorted(embodiment.unavailable) == ["people", "tracking"]
            assert "people perception" in embodiment.unavailable["people"]
        finally:
            await embodiment.exit()

    run(scenario())


def test_the_bridge_is_readable_before_the_body_is_entered() -> None:
    embodiment = NaoqiEmbodiment(naoqi_config())
    bridge = embodiment.bridge
    assert not bridge.running
    assert bridge.config == embodiment.config.bridge
    assert embodiment.bridge is bridge  # built once

    async def scenario() -> None:
        await embodiment.enter()
        try:
            assert bridge.running
        finally:
            await embodiment.exit()

    run(scenario())


def test_entered_again_the_body_keeps_the_capabilities_it_built() -> None:
    async def scenario() -> None:
        embodiment, bridge, _ = await _entered(*ALL)
        held = embodiment.capabilities()
        await embodiment.exit()
        assert embodiment.capabilities() == held  # held across an exit

        await embodiment.enter()
        try:
            assert bridge.running and bridge.people.value.active
            assert embodiment.capabilities() == held
            assert await embodiment.say(utterance("Hello again.")) == "OK"
        finally:
            await embodiment.exit()

    run(scenario())


def test_its_capabilities_are_written_for_it_and_refused_by_another_body() -> None:
    async def scenario() -> None:
        embodiment, _, _ = await _entered(*ALL)
        try:
            assert {type(c).embodiment for c in embodiment.capabilities()} == {"naoqi"}
            other = Embodiment("workbench")
            with pytest.raises(ValueError, match="is for a naoqi embodiment"):
                other.add_capability(embodiment.capabilities()[0])
        finally:
            await embodiment.exit()

    run(scenario())


def test_on_a_pepper_the_body_is_a_pepper_without_sit_down() -> None:
    async def scenario() -> None:
        with a_pepper():
            embodiment = NaoqiEmbodiment(naoqi_config())
            await embodiment.enter()
            try:
                assert embodiment.display_name == "Pepper"
                control = _capability(embodiment, "robot_control")
                assert "sit_down" not in _names(control)
                taught = control.instructions
                assert "You are a Pepper" in taught and "You cannot sit" in taught
                assert "`sit_down`" not in taught.split("## How you move")[1]
                assert "**Robot:** Pepper" in embodiment.view().status
            finally:
                await embodiment.exit()

    run(scenario())


def test_with_people_the_robot_sees_them_and_tracking_follows_them() -> None:
    async def scenario() -> None:
        embodiment, bridge, _ = await _entered(*ALL)
        try:
            assert bridge.people.value.active
            assert [c.name for c in embodiment.capabilities()] == [
                "speech",
                "robot_control",
                "people",
                "tracking",
                "touch",
            ]
            # Each is the class its catalogue names, described as that class says, so what the
            # check lists without building is what the agent is told once built.
            catalogue = type(embodiment).catalogue
            for capability in embodiment.capabilities():
                assert type(capability) is catalogue[capability.name]
                assert capability.description == catalogue[capability.name].description
            people = _capability(embodiment, "people")
            assert isinstance(people, PeopleCapability)
            assert people.producer is people.people
            assert "The people around you" in people.instructions
            tracking = _capability(embodiment, "tracking")
            assert _names(tracking) == ["start_tracking", "stop_tracking"]
            assert tracking.requires == ("people",)
            assert "start_tracking" in tracking.instructions
        finally:
            await embodiment.exit()

    run(scenario())


def test_the_voice_is_told_it_hears_nothing_only_when_the_gate_closes() -> None:
    async def scenario() -> None:
        deaf, _, _ = await _entered()
        try:
            taught = _capability(deaf, "speech").instructions
            assert taught.startswith("## How you speak")
            assert "in the robot's own voice" in taught
            assert "you hear nothing" in taught
        finally:
            await deaf.exit()
        open_mic, _, _ = await _entered(
            microphone=MicrophoneConfig(while_speaking=True)
        )
        try:
            assert (
                "you hear nothing" not in _capability(open_mic, "speech").instructions
            )
        finally:
            await open_mic.exit()

    run(scenario())


def test_the_voices_language_is_set_on_the_robot_at_enter() -> None:
    async def scenario() -> None:
        embodiment, _, robot = await _entered(voice=VoiceConfig(language="French"))
        try:
            languages = [a for name, a in robot.commands if name == "set_language"]
            assert languages == [{"language": "French"}]
        finally:
            await embodiment.exit()

    run(scenario())


def test_a_robot_that_cannot_be_reached_raises_with_the_offline_hint() -> None:
    class Unreachable(NaoqiBridge):
        backend = "real"  # type: ignore[assignment]

        async def start(self) -> None:
            raise ConnectionError("no robot at 10.0.0.9")

    embodiment = NaoqiEmbodiment(naoqi_config(), bridge=Unreachable(bridge_config()))
    with pytest.raises(RuntimeError, match="no robot at 10.0.0.9") as raised:
        run(embodiment.enter())
    assert '"fake"' in str(raised.value)
    assert embodiment.view().frame is None  # nothing to show, and no raise


# --- The voice -----------------------------------------------------------------------------------


def test_the_voice_is_a_streaming_output_command_named_say() -> None:
    async def scenario() -> None:
        embodiment, _, _ = await _entered()
        try:
            voice = _capability(embodiment, "speech").output
            assert voice is not None and voice.__name__ == "say"
            assert output_signature(voice).streams
        finally:
            await embodiment.exit()

    run(scenario())


def test_say_speaks_the_cleaned_text_through_the_robot_and_answers_ok() -> None:
    async def scenario() -> None:
        embodiment, _, robot = await _entered()
        try:
            reply = await embodiment.say(
                utterance("Hello **there**! ", "How are you? 🙂")
            )
            assert reply == "OK"
            assert " ".join(_spoken(robot)) == "Hello there! How are you?"
        finally:
            await embodiment.exit()

    run(scenario())


@pytest.mark.parametrize("body", [(), ("",), ("   ",), ("… !",), ("🙂",)])
def test_nothing_sayable_answers_the_empty_error_without_touching_the_robot(
    body: tuple[str, ...],
) -> None:
    async def scenario() -> None:
        embodiment, _, robot = await _entered()
        try:
            assert await embodiment.say(utterance(*body)) == (
                "TTS error: text must not be empty"
            )
            assert _spoken(robot) == []
        finally:
            await embodiment.exit()

    run(scenario())


def test_a_failing_robot_voice_is_a_readable_tts_error() -> None:
    async def scenario() -> None:
        embodiment, bridge, _ = await _entered()
        try:

            async def broken(text: str) -> None:
                raise RuntimeError("the speech engine is down")

            bridge.say = broken  # type: ignore[method-assign]
            assert await embodiment.say(utterance("Hello.")) == (
                "TTS error: the speech engine is down"
            )
        finally:
            await embodiment.exit()

    run(scenario())


def test_the_first_sentence_is_spoken_before_the_tag_closes() -> None:
    async def scenario() -> None:
        embodiment, _, robot = await _entered()
        try:
            stream = utterance("One moment. I am ", close=False)
            saying = asyncio.ensure_future(embodiment.say(stream))
            assert await until(lambda: _spoken(robot) == ["One moment."])
            assert not saying.done()

            stream.push("still thinking.")
            stream.close()
            assert await saying == "OK"
            assert _spoken(robot) == ["One moment.", "I am still thinking."]
        finally:
            await embodiment.exit()

    run(scenario())


def test_cancelling_say_stops_the_robots_speech() -> None:
    async def scenario() -> None:
        embodiment, _, robot = await _entered()
        try:
            robot.speech_duration_s = 30.0
            saying = asyncio.ensure_future(embodiment.say(utterance("A long story.")))
            assert await until(lambda: robot.speaking)
            saying.cancel()
            with pytest.raises(asyncio.CancelledError):
                await saying
            assert not robot.speaking
            assert any(name == "stop_speech" for name, _ in robot.commands)
        finally:
            await embodiment.exit()

    run(scenario())


def test_sentences_written_while_the_robot_speaks_are_said_in_one_call() -> None:
    async def scenario() -> None:
        said: list[str] = []
        release = asyncio.Event()

        async def say(text: str) -> None:
            said.append(text)
            if len(said) == 1:
                await release.wait()

        async def words() -> AsyncIterator[str]:
            for piece in ("First. ", "Second. ", "Third! "):
                yield piece
                await asyncio.sleep(0)
            release.set()  # the robot finishes its first sentence: two more are waiting
            while len(said) < 2:
                await asyncio.sleep(0)
            yield "And the"
            yield " last"

        await speak_in_sentences(words(), say)
        assert said == ["First.", "Second. Third!", "And the last"]

    run(scenario())


def test_sentences_cut_only_at_a_finished_sentence() -> None:
    sentences = Sentences()
    sentences.feed("Hello there")
    assert sentences.take() == ""
    sentences.feed("! It is 3.5 metres")
    assert sentences.take() == "Hello there!"
    sentences.feed(" away.")
    assert (
        sentences.take() == ""
    )  # a full stop may still be followed by more of the number
    assert sentences.take(final=True) == "It is 3.5 metres away."
    assert sentences.take(final=True) == ""


# --- The microphone ------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 50.0

    def __call__(self) -> float:
        return self.now


def test_the_gate_closes_while_speaking_and_reopens_a_moment_after() -> None:
    clock = Clock()
    gate = SpeechGate(0.5, clock=clock)
    assert not gate.closed
    with gate.speaking():
        assert gate.closed
    assert gate.closed  # the loudspeakers' tail
    clock.now += 0.6
    assert not gate.closed

    always_open = SpeechGate(0.5, enabled=False, clock=clock)
    with always_open.speaking():
        assert not always_open.closed


def _loud(robot: FakeNaoqiRobot) -> bytes:
    """One loud buffer pushed as NAOqi would; the fake's own pushes are silence."""
    buffer = b"\x10\x27" * 1360
    robot.emit_audio(1, 1360, buffer)
    return buffer


def test_the_mic_source_declares_the_robots_format_and_passes_its_audio_on() -> None:
    async def scenario() -> None:
        embodiment, bridge, robot = await _entered()
        try:
            mic = _mic(embodiment)
            assert mic.audio_format == AudioFormat(
                sample_rate=bridge.mic.sample_rate, channels=1, encoding="linear16"
            )
            queue = mic.start()
            await asyncio.sleep(0.05)  # the pump subscribes
            loud = _loud(robot)

            async def heard() -> bytes:
                while True:
                    chunk = await queue.get()
                    if any(chunk):
                        return chunk

            assert await asyncio.wait_for(heard(), 2.0) == loud
            mic.stop()
            assert mic.capture_error is None
        finally:
            await embodiment.exit()

    run(scenario())


def test_the_recognizer_hears_silence_while_the_robot_speaks() -> None:
    async def scenario() -> None:
        embodiment, _, robot = await _entered(
            microphone=MicrophoneConfig(resume_after_s=0.0)
        )
        try:
            mic = _mic(embodiment)
            queue = mic.start()
            await asyncio.sleep(0.05)
            robot.speech_duration_s = 30.0
            saying = asyncio.ensure_future(embodiment.say(utterance("A long story.")))
            assert await until(lambda: robot.speaking)
            while not queue.empty():
                queue.get_nowait()

            loud = _loud(robot)  # the robot's own voice, back in its microphones
            await asyncio.sleep(0.1)
            heard = [queue.get_nowait() for _ in range(queue.qsize())]
            assert heard and not any(any(chunk) for chunk in heard)
            assert sum(len(chunk) for chunk in heard) >= len(loud)  # silence, not a gap

            saying.cancel()
            with pytest.raises(asyncio.CancelledError):
                await saying
            _loud(robot)
            assert await until(
                lambda: any(any(queue.get_nowait()) for _ in range(queue.qsize()))
            )
            mic.stop()
        finally:
            await embodiment.exit()

    run(scenario())


def test_a_session_that_ends_under_the_mic_is_a_capture_error() -> None:
    async def scenario() -> None:
        embodiment, bridge, _ = await _entered()
        mic = _mic(embodiment)
        device = embodiment.device("microphone", MicrophoneDevice)
        mic.start()
        await asyncio.sleep(0.05)
        await bridge.stop()
        assert await until(lambda: device.error == "mic stream ended")
        mic.start()  # restartable: the error is cleared, then set again by the dead session
        assert await until(lambda: device.error is not None)
        mic.stop()

    run(scenario())


# --- The camera ----------------------------------------------------------------------------------


def test_the_camera_feed_forwards_the_bridges_top_camera_and_never_stops_it() -> None:
    async def scenario() -> None:
        embodiment, bridge, _ = await _entered(camera=True)
        try:
            feed = embodiment.device("camera", CameraDevice).feed(fps=5.0)
            assert isinstance(feed, RobotCameraFeed)
            top = bridge.cameras["top"]
            assert await until(lambda: top.latest() is not None)
            feed.open()
            assert feed.latest() is top.latest()
            assert feed.published_count == top.published_count
            assert feed.capture_error is None
            feed.close()
            assert top.running  # the session's feed, not the adapter's to stop
        finally:
            await embodiment.exit()

    run(scenario())


class AlwaysAHand(ScriptedDetector):
    """A hand in every frame: the fake robot's test pattern starts on a black pixel."""

    def detect(self, image_bgr: Any, ts: float) -> Any:
        return super().detect(image_bgr | 1, ts)


def test_a_sign_on_the_robots_camera_reaches_the_gesture_input() -> None:
    """The robot path end to end over the fake's frames, with the scripted hand models."""

    async def scenario() -> list[tuple[int, str | None]]:
        embodiment, bridge, _ = await _entered(camera=True)
        delivered: list[tuple[int, str | None]] = []
        try:
            assert await until(lambda: bridge.cameras["top"].latest() is not None)
            gesture = GestureInput(
                embodiment.device("camera", CameraDevice).feed(fps=20.0),
                on_gesture=lambda hand, sign: delivered.append((hand, sign)),
                fps=20.0,
                hold_s=0.0,
                models=GestureModels(
                    detector=AlwaysAHand(),
                    classifier=ScriptedClassifier(_scores("fist", 0.9)),
                ),
            )
            await asyncio.to_thread(gesture.start)
            try:
                assert await until(lambda: delivered, timeout=5.0)
            finally:
                await asyncio.to_thread(gesture.stop)
        finally:
            await embodiment.exit()
        return delivered

    assert run(scenario())[0] == (1, "stop")


# --- Exclusive behaviors -------------------------------------------------------------------------


def test_while_an_exclusive_app_plays_say_answers_why_and_the_mic_is_silent() -> None:
    async def scenario() -> None:
        embodiment, bridge, robot = await _entered(
            microphone=MicrophoneConfig(resume_after_s=0.0),
            exclusive={"kinds": ["app"]},
        )
        try:
            control = _capability(embodiment, "robot_control")
            [run_app] = [
                c
                for c in control.commands
                if isinstance(c, Command) and c.tool.name == "run_app"
            ]
            app = bridge.get_app_behaviors()[0].id
            mic = _mic(embodiment)
            queue = mic.start()
            await bridge.wake_up()
            robot.behavior_duration_s = 30.0
            playing = asyncio.ensure_future(run_app.tool.ainvoke({"name": app}))
            assert await until(lambda: robot.running_behaviors)

            reply = await embodiment.say(utterance("Hello!"))
            assert reply == (
                f"Not said: app '{app}' is playing and runs alone. Cancel it with "
                "cancel_command, or wait for it to end."
            )
            assert _spoken(robot) == []

            while not queue.empty():
                queue.get_nowait()
            _loud(robot)  # the app's voice, back in the robot's microphones
            await asyncio.sleep(0.1)
            heard = [queue.get_nowait() for _ in range(queue.qsize())]
            assert heard and not any(any(chunk) for chunk in heard)

            playing.cancel()
            await asyncio.gather(playing, return_exceptions=True)
            _loud(robot)
            assert await until(
                lambda: any(any(queue.get_nowait()) for _ in range(queue.qsize()))
            )
            mic.stop()
        finally:
            await embodiment.exit()

    run(scenario())


# --- The hooks (specs/embodiment-switch.md, "The hooks") ----------------------------------------


def test_activated_it_does_not_wake_and_deactivated_it_rests() -> None:
    """Waking a robot makes it stand: the app never does it on its own. Left, it rests."""

    async def scenario() -> list[str]:
        embodiment, _bridge, robot = await _entered()
        try:
            await embodiment.on_activation()
            assert "wake_up" not in [name for name, _ in robot.commands]
            await embodiment.on_deactivation()
            return [name for name, _ in robot.commands]
        finally:
            await embodiment.exit()

    assert "rest" in run(scenario())


def test_with_wake_on_activation_it_wakes_when_activated_and_says_so() -> None:
    async def scenario() -> None:
        embodiment, _bridge, robot = await _entered(wake_on_activation=True)
        try:
            section = _capability(embodiment, "robot_control").instructions
            assert (
                "Your motors come on by themselves when you become this body" in section
            )
            assert "Do not wake up just to talk" not in section
            await embodiment.on_activation()
            assert await until(
                lambda: "wake_up" in [name for name, _ in robot.commands]
            )
        finally:
            await embodiment.exit()

    run(scenario())


def test_without_wake_on_activation_the_section_says_the_motors_are_off_at_start() -> (
    None
):
    async def scenario() -> str:
        embodiment, _bridge, _robot = await _entered()
        try:
            return _capability(embodiment, "robot_control").instructions
        finally:
            await embodiment.exit()

    section = run(scenario())
    assert "Your motors are off when you start" in section
    assert "come on by themselves" not in section


def test_a_wake_in_progress_is_cancelled_when_the_body_is_deactivated() -> None:
    """A Pepper takes longer to get up than a hook is given: the wake runs in the background, and
    leaving the body before it ends cancels it, then rests the robot."""

    async def scenario() -> None:
        embodiment, bridge, robot = await _entered(wake_on_activation=True)
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def slow_wake() -> None:
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        bridge.wake_up = slow_wake  # type: ignore[method-assign]
        try:
            await asyncio.wait_for(embodiment.on_activation(), 1.0)
            await asyncio.wait_for(started.wait(), 1.0)
            await asyncio.wait_for(embodiment.on_deactivation(), 2.0)
            assert cancelled.is_set()
            assert "rest" in [name for name, _ in robot.commands]
        finally:
            await embodiment.exit()

    run(scenario())
