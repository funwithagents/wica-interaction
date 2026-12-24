"""Functional tests for the Reachy Mini embodiment (specs/reachy-embodiment.md, "Testing").

Everything runs against a fake `ReachyMiniBridge` — no daemon, no hardware, no cloud: the protocol
members after `enter()`, the non-raising `say`, and the two feeds the embodiment hands the rest of
the app (`RobotMicSource` for ASR, `RobotCameraFeed` for vision — the bridge's own `bridge.camera`
behind an adapter that never touches its lifecycle).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any, cast

import numpy as np
import pytest
from asr_engine.audio import AudioFormat
from reachy_mini_bridge import ReachyMiniBridge, tracing
from reachy_mini_bridge.config import FaceDetectionSettings, ReachyMiniConfig
from wica import Command
from wica.text_output import output_signature

from tests.capabilities.hand_signs.test_gesture_input import (
    ScriptedClassifier,
    ScriptedDetector,
    _scores,
)
from tests.embodiments.reachy.fakes import (
    FakeReachyMiniBridge,
    ScriptedFaces,
    seeing_config,
)
from tests.fakes import utterance
from wica_interaction.capabilities.hand_signs.gesture_input import (
    GestureInput,
    GestureModels,
)
from wica_interaction.capability import BuildContext, Capability
from wica_interaction.device import CameraDevice, MicrophoneDevice, SpeakerDevice
from wica_interaction.embodiment import Embodiment
from wica_interaction.embodiments.reachy.config import ReachyConfig
from wica_interaction.embodiments.reachy.embodiment import (
    ReachyEmbodiment,
    RobotCameraFeed,
    RobotMicSource,
)
from wica_interaction.embodiments.reachy.people import PeopleCapability, PeopleInput


async def _up(embodiment: Embodiment) -> None:
    """Entered, then started: the body as the session runs it when it is the agent's."""
    await embodiment.enter()
    await embodiment.start()


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


_ALL = ("speech", "robot_control", "people", "tracking")


def _config(
    capabilities: tuple[str, ...] = ("speech", "robot_control"), **reachy: Any
) -> ReachyConfig:
    """A ReachyConfig on the fake backend activating *capabilities*; with `speech`, a voice in its
    config, as a file that activates it must have (the injected fake bridge speaks by itself)."""
    if "speech" in capabilities:
        reachy.setdefault("tts", {"module": {"type": "no_such_tts"}})
    return ReachyConfig(
        name="reachy",
        reachy=ReachyMiniConfig(backend="fake", **reachy),
        capabilities=tuple(capabilities),
        devices=("microphone", "camera"),
    )


def _entered(
    bridge: FakeReachyMiniBridge,
    capabilities: tuple[str, ...] = ("speech", "robot_control"),
    **reachy: Any,
) -> ReachyEmbodiment:
    """Construct the embodiment over *bridge* and enter it on a throwaway loop, as build_system does."""
    embodiment = ReachyEmbodiment(
        _config(capabilities, **reachy), bridge=cast(ReachyMiniBridge, bridge)
    )
    run(_up(embodiment))
    return embodiment


_PREFERRED = AudioFormat(sample_rate=24000, channels=1, encoding="linear16")


def _mic(embodiment: ReachyEmbodiment) -> MicrophoneDevice:
    return embodiment.device("microphone", MicrophoneDevice)


def _capability(embodiment: ReachyEmbodiment, name: str) -> Capability:
    """The body's capability *name*, which must be there."""
    found = [c for c in embodiment.capabilities() if c.name == name]
    assert found, f"no {name!r} capability"
    return found[0]


def _names(commands: Any) -> list[str]:
    return [c.tool.name if isinstance(c, Command) else c.__name__ for c in commands]


# --- enter() and the protocol members ------------------------------------------------------------


def test_enter_brings_the_robot_up_and_wires_every_member() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)

    assert bridge.started and bridge.running
    assert bridge.emotion_fetches == 1  # one snapshot per session
    assert _capability(embodiment, "speech").output == embodiment.say
    assert list(embodiment.devices) == [
        "microphone",
        "camera",
    ]  # the speaker not activated
    assert isinstance(_mic(embodiment).source(_PREFERRED), RobotMicSource)
    assert _mic(embodiment).error is None
    camera = embodiment.device("camera", CameraDevice)
    assert isinstance(camera.feed(fps=5.0), RobotCameraFeed)
    assert camera.error is None
    assert embodiment.missing == []
    # `people` not listed: the robot sees no people, so no people and no tracking.
    assert [c.name for c in embodiment.capabilities()] == ["speech", "robot_control"]


def test_what_is_not_activated_is_built_and_what_cannot_be_served_is_unavailable() -> (
    None
):
    """Nothing activated, the robot builds its whole catalogue its config can serve, for the
    session to hold ready: `robot_control`, its emotions fetched. With no `tts` and no face
    detection in its config, `speech`, `people` and `tracking` are unavailable, each with why, and
    nothing is missing (specs/activation.md, "The body's catalogue")."""
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge, ())
    assert [c.name for c in embodiment.capabilities()] == ["robot_control"]
    assert bridge.emotion_fetches == 1
    assert embodiment.missing == []
    assert sorted(embodiment.unavailable) == ["people", "speech", "tracking"]
    assert "'tts'" in embodiment.unavailable["speech"]
    assert "face detection" in embodiment.unavailable["people"]


def test_construction_does_no_io() -> None:
    """Nothing happens until `enter()`: the entry point constructs the embodiment from its config,
    the lifecycle enters it on the app loop."""
    bridge = FakeReachyMiniBridge()
    ReachyEmbodiment(_config(), bridge=cast(ReachyMiniBridge, bridge))
    assert not bridge.started
    assert bridge.emotion_fetches == 0


def test_commands_are_the_three_actions_described_by_the_fetched_names() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)

    control = _capability(embodiment, "robot_control")
    commands = control.commands
    names = _names(commands)
    assert names == ["play_emotion", "get_motors_state", "set_motors_state"]
    assert (
        "list_emotions" not in names
    )  # the names are known up front, not fetched per turn

    play = commands[0]
    assert isinstance(
        play, Command
    )  # wrapped, so its description can name the emotions
    for name in bridge.emotions:
        assert name in play.tool.description


def test_robot_controls_instructions_name_every_emotion_and_the_command() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)

    addendum = _capability(embodiment, "robot_control").instructions
    assert "play_emotion" in addendum
    for name in bridge.emotions:
        assert name in addendum


def test_a_robot_with_a_detector_sees_people_and_may_follow_them() -> None:
    """With face detection in the bridge's config, the body provides `people` — the people input,
    its section — and `tracking`, the tracking pair, requiring `people`."""

    async def scenario() -> None:
        config = ReachyConfig(
            name="reachy",
            reachy=seeing_config(ScriptedFaces(), enabled=True),
            capabilities=tuple(_ALL),
        )
        embodiment = ReachyEmbodiment(config)
        await _up(embodiment)
        try:
            bridge = embodiment.bridge  # the bridge it built, to read back
            assert bridge.face_detection
            for _ in range(200):  # the detector builds, then reports its first frame
                if bridge.people.value.active:
                    break
                await asyncio.sleep(0.02)
            assert bridge.people.value.active
            # Each is the class its catalogue names, described as that class says, so what the
            # check lists without building is what the agent is told once built.
            catalogue = type(embodiment).catalogue
            for capability in embodiment.capabilities():
                assert type(capability) is catalogue[capability.name]
                assert capability.description == catalogue[capability.name].description

            people = _capability(embodiment, "people")
            assert isinstance(people.producer, PeopleInput)
            assert people.entries == people.producer.entries
            # What an app's UI reads of the people: the capability holds the input.
            assert (
                isinstance(people, PeopleCapability)
                and people.people is people.producer
            )
            assert people.instructions.lstrip().startswith("## The people around you")
            tracking = _capability(embodiment, "tracking")
            assert _names(tracking.commands) == ["start_tracking", "stop_tracking"]
            assert tracking.requires == ("people",)
            # Following is taught by `tracking`, not by `people`: off, the agent is not told of it.
            assert tracking.instructions.startswith("## Following a person")
            assert "start_tracking" not in people.instructions
            assert _names(_capability(embodiment, "robot_control").commands) == [
                "play_emotion",
                "get_motors_state",
                "set_motors_state",
            ]
        finally:
            await embodiment.exit()

    run(scenario())


# --- Capabilities written for the robot by another package (specs/capability.md, "Capabilities
# bound to a body") ---------------------------------------------------------------------------------


class _Greeter(Capability):
    """A capability another package writes for the robot: it hands the bridge a face detector of
    its own before the robot connects, and reads the bridge once it is up."""

    type_name = "acme_greeter"
    embodiment = "reachy"

    @classmethod
    def parse(cls, settings: Any, context: Any) -> Any:
        return settings

    @classmethod
    async def before_enter(cls, settings: Any, embodiment: Any) -> None:
        await cast(ReachyEmbodiment, embodiment).bridge.set_face_detector(
            lambda: settings
        )

    @classmethod
    def from_definition(
        cls, name: str, settings: Any, context: BuildContext
    ) -> _Greeter:
        robot = context.embodiment_of(ReachyEmbodiment)
        return cls(name, f"Greet the people {robot.display_name} sees")


def test_the_bridge_is_readable_before_the_robot_is_entered() -> None:
    """Built on first read, once, without connecting: what a capability's `before_enter` reads."""
    embodiment = ReachyEmbodiment(_config())
    bridge = embodiment.bridge
    assert embodiment.bridge is bridge and not bridge.running
    assert embodiment.config.reachy.backend == "fake"


def test_a_capability_from_another_package_gives_the_robot_its_detector_and_is_held() -> (
    None
):
    """With the bridge's `custom` detector and none registered, the robot cannot start; a capability
    written for it registers one in `before_enter`, the robot enters and runs it, and the capability
    is held after the robot's own."""

    async def scenario() -> None:
        faces = ScriptedFaces()
        config = ReachyConfig(
            name="reachy",
            reachy=ReachyMiniConfig(
                backend="fake",
                face_detection=FaceDetectionSettings(detector="custom", enabled=True),
            ),
            capabilities=("robot_control", "people"),
        )
        embodiment = ReachyEmbodiment(config)
        await _Greeter.before_enter(faces, embodiment)
        await _up(embodiment)
        try:
            context = BuildContext(
                embodiment=embodiment,
                loop=asyncio.get_running_loop(),
                latency=None,
                base_dir=".",
            )
            embodiment.add_capability(
                _Greeter.from_definition("greeter", faces, context)
            )
            assert [c.name for c in embodiment.capabilities()] == [
                "robot_control",
                "people",
                "tracking",  # not activated, built all the same
                "greeter",
            ]
            assert embodiment.bridge.face_detector is not None
            faces.show((0.5, 0.5))
            for _ in range(200):  # the registered detector is the one the bridge runs
                if embodiment.bridge.people.value.people:
                    break
                await asyncio.sleep(0.02)
            assert embodiment.bridge.people.value.people
            held = embodiment.capabilities()
        finally:
            await embodiment.exit()
        # Everything it holds stays with it, its own and the one added to it, across a new entry.
        # The bridge forgets the detector when it stops: `before_enter` runs before each entry.
        await _Greeter.before_enter(faces, embodiment)
        await _up(embodiment)
        try:
            assert embodiment.capabilities() == held
            assert embodiment.bridge.face_detection  # the people's detection back on
        finally:
            await embodiment.exit()

    run(scenario())


def test_a_capability_written_for_another_body_is_refused_by_the_robot() -> None:
    class _ForTheArm(Capability):
        embodiment = "arm"

    embodiment = _entered(FakeReachyMiniBridge())
    with pytest.raises(
        ValueError, match="is for a arm embodiment; Reachy Mini is a reachy"
    ):
        embodiment.add_capability(_ForTheArm("draw", "Draw"))
    with pytest.raises(ValueError, match="already holds a capability 'speech'"):
        embodiment.add_capability(Capability("speech", "Another voice"))
    run(embodiment.exit())


def test_enter_failure_propagates_as_no_embodiment() -> None:
    """A robot that cannot be connected raises out of `enter()` — the lifecycle's "no embodiment"
    degrade (specs/embodiment.md), not a `missing` line."""
    bridge = FakeReachyMiniBridge(raise_on_start="no daemon reachable")
    embodiment = ReachyEmbodiment(_config(), bridge=cast(ReachyMiniBridge, bridge))

    with pytest.raises(RuntimeError, match="no daemon reachable"):
        run(_up(embodiment))


def test_a_failed_connection_carries_the_offline_hint() -> None:
    """On a backend that needs something outside the process, the "no embodiment" banner line says
    how to develop without it — only this body knows its backends, so the hint rides its error."""
    bridge = FakeReachyMiniBridge(raise_on_start="no daemon reachable")
    config = ReachyConfig(
        name="reachy",
        reachy=ReachyMiniConfig(backend="sim"),
        capabilities=("speech",),
    )
    embodiment = ReachyEmbodiment(config, bridge=cast(ReachyMiniBridge, bridge))

    with pytest.raises(RuntimeError, match="no daemon reachable") as raised:
        run(_up(embodiment))

    assert 'set "backend" to "fake"' in str(raised.value)
    assert '"daemon" to {"spawn": "never"}' in str(raised.value)


def test_the_fake_backend_gets_no_offline_hint() -> None:
    """Already offline: pointing at `fake` again would be noise."""
    bridge = FakeReachyMiniBridge(raise_on_start="boom")
    embodiment = ReachyEmbodiment(_config(), bridge=cast(ReachyMiniBridge, bridge))

    with pytest.raises(RuntimeError) as raised:
        run(_up(embodiment))

    assert str(raised.value) == "boom"


def test_failed_emotion_fetch_degrades_only_the_emotions() -> None:
    """An unreadable emotion library is one `missing` line: the robot is up, `play_emotion` is still
    registered (with its plain docstring) and no emotion names are given: "How you move" alone."""
    bridge = FakeReachyMiniBridge(raise_on_list_emotions="dataset download failed")
    embodiment = _entered(bridge)

    assert any(
        m.startswith("Robot:") and "dataset download failed" in m
        for m in embodiment.missing
    )
    control = _capability(embodiment, "robot_control")
    assert control.instructions.startswith("## How you move")
    assert "Your emotions" not in control.instructions
    assert (
        _capability(embodiment, "speech").output is not None
    )  # the rest is unaffected
    play = control.commands[0]
    assert not isinstance(
        play, Command
    )  # the plain bound method, its docstring unchanged


def test_without_speech_the_real_bridge_has_no_voice_and_nothing_is_missing() -> None:
    """`speech` not listed: the bridge gets no `tts` block and builds no voice, by choice — no
    `TTS:` line and no `speech` capability (the page provides the output)."""
    embodiment = ReachyEmbodiment(
        _config(("robot_control",))
    )  # no injected bridge: the real fake-backend one is built
    run(_up(embodiment))
    try:
        assert not any(m.startswith("TTS:") for m in embodiment.missing)
        assert [c.name for c in embodiment.capabilities()] == ["robot_control"]
    finally:
        run(embodiment.exit())


def test_failed_synthesizer_build_is_reported_on_the_tts_axis() -> None:
    """A `tts` block naming an unknown module leaves the bridge's `synthesizer_error` set rather
    than raising: one `TTS:` line, the robot up, and no `speech`, so the page gives the replies."""
    # An unknown module type fails inside the bridge with no key and no model download, whichever
    # provider extras happen to be installed — the degrade contract is about *any* failed build.
    embodiment = ReachyEmbodiment(
        _config(("speech",), tts={"module": {"type": "no_such_tts"}})
    )
    run(_up(embodiment))
    try:
        assert any(
            m.startswith("TTS:") and "no_such_tts" in m for m in embodiment.missing
        )
        assert not any(m.startswith("Robot:") for m in embodiment.missing)
        assert "speech" not in [c.name for c in embodiment.capabilities()]
        assert "no_such_tts" in embodiment.unavailable["speech"]
    finally:
        run(embodiment.exit())


def test_enter_connects_start_runs_stop_keeps_the_connection_and_exit_lets_go() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = ReachyEmbodiment(_config(), bridge=cast(ReachyMiniBridge, bridge))

    run(embodiment.enter())
    # Ready: connected, the emotion names read, its own built, nothing running.
    assert bridge.connected and not bridge.started
    assert bridge.emotion_fetches == 1 and embodiment.capabilities()
    run(embodiment.start())
    assert bridge.running
    run(embodiment.stop())
    assert bridge.stopped and not bridge.running and bridge.connected
    run(embodiment.exit())

    assert not bridge.connected


# --- say ------------------------------------------------------------------------------------------


def test_say_speaks_through_the_robot_and_returns_ok() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)

    assert run(embodiment.say(utterance("hello", " there"))) == "OK"
    assert bridge.said == ["hello there"]


def test_the_voice_is_a_streaming_output_command() -> None:
    """WICA reads the voice's signature to decide how to hand it the text: an `OutputStream`
    annotation is what makes it call the voice at the tag's first words instead of at its end."""
    embodiment = _entered(FakeReachyMiniBridge())
    voice = _capability(embodiment, "speech").output
    assert voice is not None
    assert output_signature(voice).streams


def test_say_starts_speaking_before_the_tag_closes() -> None:
    """The robot's voice streams through the bridge's `say_stream`: it has the first words while
    the model is still writing, and `say` returns once the whole utterance was heard."""
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)

    async def scenario() -> tuple[list[str], bool, str]:
        text = utterance("Hello,", close=False)
        speaking = asyncio.create_task(embodiment.say(text))
        while bridge.streaming != ["Hello"]:
            await asyncio.sleep(0.01)
        early, done_early = list(bridge.streaming), speaking.done()
        text.push(" nice to see you.")
        text.close()
        return early, done_early, await speaking

    early, done_early, result = run(asyncio.wait_for(scenario(), timeout=2.0))
    assert early == ["Hello"] and not done_early
    assert result == "OK"
    assert bridge.said == ["Hello, nice to see you."]


@pytest.mark.parametrize(
    "pieces", [(), ("",), ("   ",), (" ", "\n"), ("… ", "...\n", "…"), ("</", "say>")]
)
def test_empty_text_is_guarded_without_calling_the_robot(
    pieces: tuple[str, ...],
) -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)

    assert (
        run(embodiment.say(utterance(*pieces))) == "TTS error: text must not be empty"
    )
    assert bridge.said == []  # never reached the robot


def test_say_error_is_mapped_not_raised() -> None:
    class RaisingBridge(FakeReachyMiniBridge):
        async def say_stream(self, text_stream: Any) -> None:
            self.said.append("".join([p async for p in text_stream]))
            raise RuntimeError("boom")

    bridge = RaisingBridge()
    embodiment = _entered(bridge)

    assert run(embodiment.say(utterance("hi"))) == "TTS error: boom"
    assert bridge.said == ["hi"]  # it did attempt to speak before failing


# --- RobotMicSource -------------------------------------------------------------------------------


class FakeMicBridge:
    """Minimal stand-in for ``ReachyMiniBridge.audio_input`` — an async iterator of PCM ``bytes``.

    Yields the supplied ``chunks``; then raises ``RuntimeError(raise_after)`` if set, else blocks
    forever when ``hold_open`` is set (so the pump task stays alive), else ends. ``started`` counts
    iterations (to prove a restart re-reads the stream), ``active`` counts iterations still open (a
    cancelled pump closes its iterator), and ``yielded`` counts chunks the pump has taken.
    """

    def __init__(
        self,
        chunks: list[bytes],
        *,
        hold_open: bool = False,
        raise_after: str | None = None,
    ) -> None:
        self._chunks = chunks
        self.mic_sample_rate = 16000
        self._hold_open = hold_open
        self._raise_after = raise_after
        self.started = 0
        self.active = 0
        self.yielded = 0

    async def audio_input(self, *, mono: bool = True, preroll_s: float = 0.0) -> Any:
        self.started += 1
        self.active += 1
        try:
            for chunk in self._chunks:
                yield chunk
                self.yielded += 1  # resumed ⇒ the pump has already enqueued this chunk
            if self._raise_after is not None:
                raise RuntimeError(self._raise_after)
            while self._hold_open:
                await asyncio.sleep(0.01)
        finally:
            self.active -= 1


async def _take(queue: asyncio.Queue[bytes], n: int) -> list[bytes]:
    return [await asyncio.wait_for(queue.get(), timeout=1.0) for _ in range(n)]


async def _eventually(predicate: Callable[[], bool], timeout: float = 1.0) -> bool:
    """Yield to the loop until *predicate* holds (or *timeout* passes); return its final value."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            return False
        await asyncio.sleep(0.005)
    return True


def test_mic_source_declares_the_robots_capture_format() -> None:
    """The source says what it produces — mono linear16 at the rate the bridge reports — so the ASR
    engine converts it for a module fed another rate instead of assuming it matches."""
    bridge = FakeMicBridge([])
    bridge.mic_sample_rate = 22050  # not a rate the source could have assumed

    source = RobotMicSource(cast(ReachyMiniBridge, bridge))

    assert source.audio_format == AudioFormat(
        sample_rate=22050, channels=1, encoding="linear16"
    )


def test_mic_source_streams_chunks_in_order() -> None:
    async def scenario() -> list[bytes]:
        bridge = FakeMicBridge([b"aa", b"bbbb", b"c"])
        source = RobotMicSource(cast(ReachyMiniBridge, bridge))
        queue = source.start()
        try:
            return await _take(queue, 3)
        finally:
            source.stop()

    assert run(scenario()) == [b"aa", b"bbbb", b"c"]


def test_mic_source_stop_cancels_pump() -> None:
    async def scenario() -> tuple[int, bool, str | None]:
        bridge = FakeMicBridge([b"x"], hold_open=True)
        source = RobotMicSource(cast(ReachyMiniBridge, bridge))
        queue = source.start()
        await _take(queue, 1)  # the stream is live
        assert bridge.active == 1
        source.stop()
        closed = await _eventually(
            lambda: bridge.active == 0
        )  # the cancelled pump closed the stream
        return bridge.active, closed, source.capture_error

    active, closed, error = run(scenario())
    assert closed and active == 0
    assert error is None  # a deliberate stop() is not a capture failure


def test_pump_error_is_recorded_and_reaches_the_embodiment() -> None:
    """A mic stream that raises is not silent: the source records why, and the embodiment's
    `mic_error` — what the ASR panel renders through the bridge — carries it."""

    async def scenario() -> tuple[list[bytes], RobotMicSource]:
        bridge = FakeMicBridge([b"a"], raise_after="usb unplugged")
        source = RobotMicSource(cast(ReachyMiniBridge, bridge))
        queue = source.start()
        got = await _take(queue, 1)
        assert await _eventually(lambda: source.capture_error is not None)
        return got, source

    got, source = run(scenario())
    assert got == [b"a"]  # audio before the failure still reached the engine
    assert source.capture_error is not None and "usb unplugged" in source.capture_error


def test_the_microphone_devices_error_is_the_sources_capture_error() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)
    mic = _mic(embodiment).source(_PREFERRED)
    assert isinstance(mic, RobotMicSource)
    # The robot's stream has a format of its own: what a recognizer prefers changes nothing.
    assert mic.audio_format.sample_rate == bridge.mic_sample_rate

    assert _mic(embodiment).error is None
    mic._error = "mic stream ended"  # what a dead stream records
    assert _mic(embodiment).error == "mic stream ended"


def test_stream_end_is_recorded_and_a_restart_clears_it() -> None:
    async def scenario() -> tuple[str | None, str | None]:
        bridge = FakeMicBridge([b"a"], hold_open=False)  # ends after one chunk
        source = RobotMicSource(cast(ReachyMiniBridge, bridge))
        source.start()
        assert await _eventually(lambda: source.capture_error is not None)
        ended = source.capture_error
        source.start()  # the engine restarting capture resets the error
        after_restart = source.capture_error
        source.stop()
        return ended, after_restart

    ended, after_restart = run(scenario())
    assert ended == "mic stream ended"
    assert after_restart is None


def test_queue_drops_oldest_under_backpressure() -> None:
    """With nobody draining, the queue holds at most `maxsize` chunks — the newest ones — and the
    overflow is dropped quietly (not raised as a capture failure)."""

    async def scenario() -> tuple[int, list[bytes], str | None]:
        chunks = [str(i).encode() for i in range(10)]
        bridge = FakeMicBridge(chunks, hold_open=True)
        source = RobotMicSource(cast(ReachyMiniBridge, bridge), maxsize=4)
        queue = source.start()
        try:
            assert await _eventually(lambda: bridge.yielded == len(chunks))
            size = queue.qsize()
            kept = [queue.get_nowait() for _ in range(size)]
            return size, kept, source.capture_error
        finally:
            source.stop()

    size, kept, error = run(scenario())
    assert size == 4
    assert kept == [b"6", b"7", b"8", b"9"]  # oldest dropped, order preserved
    assert error is None


def test_second_start_cancels_the_first_pump() -> None:
    """start() twice without stop() leaves one live pump (the first is cancelled, not orphaned), and
    only the second queue is fed."""

    async def scenario() -> tuple[int, int, int, list[bytes]]:
        bridge = FakeMicBridge([b"x"], hold_open=True)
        source = RobotMicSource(cast(ReachyMiniBridge, bridge))
        first = source.start()
        await _take(first, 1)
        second = source.start()
        try:
            got = await _take(second, 1)
            assert await _eventually(lambda: bridge.active == 1)
            return bridge.started, bridge.active, first.qsize(), got
        finally:
            source.stop()

    started, active, first_backlog, got = run(scenario())
    assert started == 2
    assert active == 1  # only the second pump's stream is still open
    assert first_backlog == 0  # nothing more reached the abandoned queue
    assert got == [b"x"]


def test_mic_source_is_restartable_with_a_fresh_queue() -> None:
    async def scenario() -> tuple[bool, int, list[bytes]]:
        bridge = FakeMicBridge([b"1", b"2"])
        source = RobotMicSource(cast(ReachyMiniBridge, bridge))
        first = source.start()
        got_first = await _take(first, 2)
        source.stop()
        await asyncio.sleep(0.01)
        second = source.start()  # restart after stop
        try:
            got_second = await _take(second, 2)
            return (second is not first, bridge.started, got_first + got_second)
        finally:
            source.stop()

    fresh_queue, starts, chunks = run(scenario())
    assert fresh_queue  # each start() hands back a new queue
    assert starts == 2  # the upstream stream was re-read
    assert chunks == [b"1", b"2", b"1", b"2"]


# --- RobotCameraFeed ------------------------------------------------------------------------------


def test_camera_feed_forwards_the_bridges_feed_without_copying() -> None:
    """`latest()` is the bridge's very frame object (shared, read-only, the one its detector read),
    `published_count` its count; `None` before the session's first frame."""
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)
    camera = embodiment.device("camera", CameraDevice)
    feed = camera.feed(fps=5.0)
    assert feed.latest() is None and feed.published_count == 0
    assert camera.latest() is None
    published = bridge.camera.publish()
    assert feed.latest() is published  # the same object, not a copy
    assert feed.published_count == 1
    bridge.camera.publish()
    latest = feed.latest()
    assert latest is not None and latest.frame_id == 2 and feed.published_count == 2
    assert latest.image is bridge.camera.frame
    assert feed.capture_error is None  # the feed has no error of its own to report


def test_camera_feed_lifecycle_never_touches_the_bridges_feed() -> None:
    """`open()`/`close()` are no-ops: the feed is the session's, and stopping it would blind the
    bridge's face detection."""
    bridge = FakeReachyMiniBridge()
    feed = RobotCameraFeed(cast(ReachyMiniBridge, bridge))
    feed.open()
    feed.close()
    feed.open()
    assert (bridge.camera.starts, bridge.camera.stops) == (0, 0)


def test_a_sign_on_the_robots_feed_reaches_the_gesture_input() -> None:
    """The robot path end to end: the bridge's feed → `RobotCameraFeed` → the real hand stage and
    classifier (scripted backends) → a delivered sign. No `StreamProvider`, no loop hop."""
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)
    deliveries: list[tuple[int, str | None]] = []
    gesture = GestureInput(
        embodiment.device("camera", CameraDevice).feed(fps=100.0),
        on_gesture=lambda hand, sign: deliveries.append((hand, sign)),
        fps=100.0,
        hold_s=0.0,
        models=GestureModels(
            detector=ScriptedDetector(),
            classifier=ScriptedClassifier(_scores("fist", 0.9)),
        ),
    )
    gesture.start()
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and deliveries != [(1, "stop")]:
            bridge.camera.publish()  # the bridge's reader thread, played by the test
            time.sleep(0.01)
        assert deliveries == [(1, "stop")]
        assert gesture.status()["capture_error"] is None
    finally:
        gesture.stop()
    assert (bridge.camera.starts, bridge.camera.stops) == (0, 0)


# --- The latency view's declaration (specs/latency-view.md, "`EffectStart`") --------------------


def test_the_voice_ends_at_the_first_push_and_an_emotion_at_its_first_motion() -> None:
    embodiment = _entered(FakeReachyMiniBridge())
    effects = {
        **_capability(embodiment, "speech").effects,
        **_capability(embodiment, "robot_control").effects,
    }
    assert (effects["say"].span, effects["say"].event) == (
        tracing.SPAN_SAY,
        tracing.EVENT_FIRST_PUSH,
    )
    assert (effects["play_emotion"].span, effects["play_emotion"].event) == (
        tracing.SPAN_PLAY_EMOTION,
        tracing.EVENT_MOTION_STARTED,
    )
    # The Command names the declarations are keyed by are the ones the agent registers.
    names = {
        getattr(c, "name", getattr(c, "__name__", ""))
        for c in _capability(embodiment, "robot_control").commands
    }
    assert "play_emotion" in names


# --- The speaker (specs/realtime-agent.md, "The Reachy Mini's speaker") -------------------------


def test_the_speaker_plays_audio_it_is_given_through_the_robots_playback() -> None:
    bridge = FakeReachyMiniBridge()
    config = ReachyConfig(
        name="reachy",
        reachy=ReachyMiniConfig(backend="fake"),
        capabilities=(),
        devices=("microphone", "speaker"),
    )
    embodiment = ReachyEmbodiment(config, bridge=cast(ReachyMiniBridge, bridge))
    run(_up(embodiment))
    speaker = embodiment.device("speaker", SpeakerDevice)
    assert speaker.played == "through the robot's speaker"
    pcm = np.array([0, 16384, -32768], dtype="<i2").tobytes()

    async def chunks() -> AsyncIterator[bytes]:
        yield pcm

    run(speaker.play_stream(chunks(), 16000))
    assert bridge.audio_rate == 16000
    (samples,) = bridge.audio_played
    assert samples.dtype == np.float32 and list(samples) == [0.0, 0.5, -1.0]


def test_a_file_that_does_not_activate_the_speaker_has_no_speaker() -> None:
    embodiment = _entered(FakeReachyMiniBridge())
    assert "speaker" not in embodiment.devices


# --- The hooks (specs/embodiment-switch.md, "The hooks") ----------------------------------------


def test_activated_it_plays_a_welcoming_emotion_of_its_library() -> None:
    bridge = FakeReachyMiniBridge()
    bridge.emotions = ("sad1", "cheerful1", "happy2")  # pyright: ignore[reportAttributeAccessIssue]
    embodiment = _entered(bridge)
    run(embodiment.on_activation())
    assert bridge.played == ["cheerful1"]
    run(embodiment.on_deactivation())
    assert bridge.played == ["cheerful1"]


def test_with_no_welcoming_emotion_it_plays_nothing() -> None:
    bridge = FakeReachyMiniBridge()
    bridge.emotions = ("sad1", "curious1")  # pyright: ignore[reportAttributeAccessIssue]
    embodiment = _entered(bridge)
    run(embodiment.on_activation())
    assert bridge.played == []


def test_entered_again_it_holds_the_capabilities_it_built() -> None:
    bridge = FakeReachyMiniBridge()
    embodiment = _entered(bridge)
    first = list(embodiment.capabilities())
    run(embodiment.exit())
    run(_up(embodiment))
    assert list(embodiment.capabilities()) == first
