"""The agent embodied in a NAOqi robot (a Nao or a Pepper): one ``NaoqiBridge`` behind its devices and its capabilities.

Everything robot-specific sits behind the [Embodiment](../../embodiment.py) the session is written
against. Two devices: its microphone (``RobotMicSource``, one subscriber of the bridge's mic feed,
silent while the robot speaks) and its top camera (``RobotCameraFeed``). Five capabilities:
``speech``, a voice of its own (``say`` through the robot's text-to-speech, sentence by sentence);
``robot_control`` and ``tracking``, the action Commands of [robot_control.py](robot_control.py);
``people``, the people NAOqi sees ([people.py](people.py)); and ``touch``, a hand on its head
([touch.py](touch.py)). All of it rides the same bridge instance, started in ``connect()`` on the
app loop and stopped in ``disconnect()``.

Two things set this body apart from the others. Its voice is the robot's, not a ``tts-engine``
synthesizer: NAOqi speaks whole texts, so a reply reaches it one or more sentences at a time. And
nothing cancels its echo: its microphones hear its loudspeakers, so the recognizer is fed silence
while it speaks (``SpeechGate``). See specs/naoqi-embodiment.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt
from asr_engine.audio import AudioFormat, AudioSource
from naoqi_bridge import BusyError, CameraFrame, NaoqiBridge
from wica import OutputStream

from wica_interaction.capability import Capability
from wica_interaction.device import (
    CameraDevice,
    CameraFeed,
    Device,
    MicrophoneDevice,
)
from wica_interaction.embodiment import (
    EMPTY_UTTERANCE,
    Embodiment,
    EmbodimentView,
)
from wica_interaction.embodiments.naoqi.config import (
    DEVICES,
    NaoqiConfig,
    from_definition,
)
from wica_interaction.embodiments.naoqi.people import PeopleCapability, PeopleInput
from wica_interaction.embodiments.naoqi.robot_control import (
    RobotControl,
    RobotControlCapability,
    TrackingCapability,
    busy_reason,
)
from wica_interaction.embodiments.naoqi.touch import TouchCapability, TouchInput
from wica_interaction.embodiments.naoqi.view import robot_view
from wica_interaction.voice import Voice, speakable, speaking_prompt_section

logger = logging.getLogger(__name__)

# Upper bound on buffered mic chunks: NAOqi pushes 85 ms buffers, so 60 chunks is about 5 s of
# backlog. When the engine falls behind, the oldest audio is dropped: stale speech is useless.
_MIC_QUEUE_MAXSIZE = 60

# capture_error when the robot's mic iterator finishes on its own (the session closed under us).
_STREAM_ENDED = "mic stream ended"

# Appended to a failed connection's message (the "no embodiment" banner line) on a backend that
# needs something outside this process: a robot, or Docker and the simulator's images.
_OFFLINE_HINT = (
    '(to develop with no robot, set bridge.backend to "fake" in the body\'s config, or to '
    '"sim" for the simulator)'
)

# Where a sentence ends inside a text still being written: closing punctuation, then whitespace.
_SENTENCE_END = re.compile(r"[.!?…][\"')\]]*\s+")


class SpeechGate:
    """Whether the recognizer may hear the microphone: not while the robot speaks, nor for
    ``resume_after_s`` after its last word (the loudspeakers' tail, and the audio still on its way
    from the robot). Opened and closed by ``say``, read by the mic source once per chunk."""

    def __init__(
        self,
        resume_after_s: float,
        *,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resume_after_s = resume_after_s
        self._enabled = enabled
        self._clock = clock
        self._speaking = 0
        self._closed_until = 0.0

    @contextlib.contextmanager
    def speaking(self) -> Any:
        """The robot speaks for the duration of the block."""
        self._speaking += 1
        try:
            yield
        finally:
            self._speaking -= 1
            self._closed_until = self._clock() + self._resume_after_s

    @property
    def closed(self) -> bool:
        if not self._enabled:
            return False
        return self._speaking > 0 or self._clock() < self._closed_until


class RobotMicSource:
    """Feeds the ``ASREngine`` the robot's microphone instead of a local device.

    The ASR engine's synchronous ``AudioSource`` protocol (``start() -> Queue``, ``stop()``):
    ``bridge.audio_input()`` is one subscriber of the bridge's mic feed, every chunk in order, as
    int16 LE mono PCM at ``bridge.mic.sample_rate`` (16 kHz), which the source declares as its
    ``audio_format``. The pump enqueues each chunk — as silence of the same length while *gate* is
    closed, so the recognizer keeps a continuous stream and never hears the robot's own voice. The
    queue is bounded and drops its oldest chunk when full. A stream that raises or ends on its own
    is logged and kept as ``capture_error``.
    """

    def __init__(
        self,
        bridge: NaoqiBridge,
        gate: SpeechGate,
        *,
        maxsize: int = _MIC_QUEUE_MAXSIZE,
    ) -> None:
        self._bridge = bridge
        self._gate = gate
        self._maxsize = maxsize
        self.audio_format = AudioFormat(
            sample_rate=bridge.mic.sample_rate, channels=1, encoding="linear16"
        )
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task[None] | None = None
        self._error: str | None = None

    def start(self) -> asyncio.Queue[bytes]:
        """Spawn the pump on the running loop and return the queue the engine drains. Restartable:
        a pump still live from a ``start()`` with no ``stop()`` is cancelled first."""
        loop = asyncio.get_running_loop()
        self.stop()
        self._error = None
        self._queue = asyncio.Queue(maxsize=self._maxsize)
        self._task = loop.create_task(self._pump(self._queue))
        return self._queue

    def stop(self) -> None:
        """Cancel the pump task; leaves the source restartable."""
        if self._task is not None:
            self._task.cancel()
            self._task = None

    @property
    def capture_error(self) -> str | None:
        """Why capture stopped on its own (the stream raised or ended); ``None`` while healthy."""
        return self._error

    async def _pump(self, queue: asyncio.Queue[bytes]) -> None:
        try:
            async for chunk in self._bridge.audio_input():
                if self._gate.closed:
                    # Silence of the same length: int16 PCM, so zero bytes.
                    chunk = bytes(len(chunk))
                if queue.full():
                    queue.get_nowait()  # the engine fell behind: drop the stalest chunk
                queue.put_nowait(chunk)
        except Exception as exc:  # any stream failure is surfaced, not lost
            logger.exception("robot mic stream failed")
            self._error = f"mic stream failed: {exc}"
            return
        logger.warning("robot mic stream ended; ASR is receiving no audio")
        self._error = _STREAM_ENDED


class RobotCameraFeed:
    """The robot's top camera as a ``CameraFeed``: a thin adapter over ``bridge.cameras["top"]``.

    The bridge pulls the camera in one task and publishes the newest ``CameraFrame`` (``frame_id``,
    ``ts``, the BGR ``image``) for any number of consumers; ``latest()`` and ``published_count``
    forward to it, an instant, thread-safe read from the hand stage's own thread. ``open()`` and
    ``close()`` are no-ops: the feed's lifecycle is the session's. ``capture_error`` is always
    ``None``: a camera that goes quiet shows through the gesture input's stall line.
    """

    def __init__(self, bridge: NaoqiBridge) -> None:
        self._feed = bridge.cameras["top"]

    def open(self) -> None:
        """Nothing: the feed is the session's, started at enter."""

    def close(self) -> None:
        """Nothing: never stops the bridge's feed."""

    def latest(self) -> CameraFrame | None:
        return self._feed.latest()

    @property
    def published_count(self) -> int:
        return self._feed.published_count

    @property
    def capture_error(self) -> str | None:
        return None


class Sentences:
    """What of a text still being written can be said now: whole sentences. ``feed`` each piece,
    ``take`` what is ready — every complete sentence so far, or with *final* whatever is left."""

    def __init__(self) -> None:
        self._text = ""

    def feed(self, piece: str) -> None:
        self._text += piece

    def take(self, *, final: bool = False) -> str:
        if final:
            ready, self._text = self._text, ""
            return ready.strip()
        end = 0
        for match in _SENTENCE_END.finditer(self._text):
            end = match.end()
        ready, self._text = self._text[:end], self._text[end:]
        return ready.strip()


async def speak_in_sentences(
    words: AsyncIterator[str], say: Callable[[str], Awaitable[None]]
) -> None:
    """Say *words* as they are written, through a *say* that takes whole texts: the first sentence
    as soon as it is complete, then, each time the robot finishes, every sentence written
    meanwhile, in one call. Raises what *say* or the stream raises; cancelling it cancels the
    *say* in flight."""
    sentences = Sentences()
    written = asyncio.Event()
    ended = False
    failure: BaseException | None = None

    async def read() -> None:
        nonlocal ended, failure
        try:
            async for piece in words:
                sentences.feed(piece)
                written.set()
        except Exception as exc:  # noqa: BLE001 - re-raised by the speaker below
            failure = exc
        finally:
            ended = True
            written.set()

    reader = asyncio.get_running_loop().create_task(read())
    try:
        while True:
            final = ended
            if text := sentences.take(final=final):
                await say(text)
                continue
            if final:
                break
            await written.wait()
            written.clear()
        if failure is not None:
            raise failure
    finally:
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader


_UNKNOWN_ROBOT = "NAOqi robot"
_MODEL_NAMES = {"nao": "Nao", "pepper": "Pepper"}

_PLAYED = "in the robot's own voice"


def speech_prompt_section(*, deaf_while_speaking: bool) -> str:
    """``speech``'s instructions: how to speak to be heard, then what is this body's own — its
    arms move as it speaks, and, with *deaf_while_speaking*, it hears nothing meanwhile."""
    section = (
        speaking_prompt_section(_PLAYED)
        + " Your arms and head move a little on their own while you speak; there is nothing "
        "for you to do about it."
    )
    if deaf_while_speaking:
        section += (
            "\n\n**While you speak, you hear nothing.** Your ears pick up your own voice, so "
            "they are closed from your first word until a moment after your last: whatever the "
            "person says meanwhile is lost. So keep each reply short, and leave room for the "
            "person to answer. They can still interrupt you by showing a hand sign, when you "
            "can see hands, or by touching your head, when you feel it."
        )
    return section


class RobotSpeechCapability(Capability):
    """The robot's own voice: NAOqi's text-to-speech as the output Command, taught by "How you
    speak". The robot keeps a voice of its own because it speaks through its own synthesizer
    (specs/device.md, "``speech``"). ``voice`` is kept for a UI or a test. No effect declared: the
    bridge publishes no stamp of the first sound."""

    embodiment = "naoqi"
    description = "Speak aloud, in the robot's own voice"

    def __init__(
        self, voice: Voice, *, deaf_while_speaking: bool, name: str = "speech"
    ) -> None:
        self.voice = voice
        super().__init__(
            name,
            output=voice,
            instructions=speech_prompt_section(deaf_while_speaking=deaf_while_speaking),
        )


class RobotMicrophoneDevice(MicrophoneDevice):
    """The robot's microphone, in the ``microphone`` slot: the ``RobotMicSource`` over the bridge,
    built once the bridge runs (it reads the bridge's rate), behind the body's speech gate. The
    format a recognizer prefers is ignored: the robot's stream has its own, which the source
    declares."""

    def __init__(
        self, bridge: Callable[[], NaoqiBridge | None], gate: SpeechGate
    ) -> None:
        self._bridge = bridge
        self._gate = gate
        self._source: RobotMicSource | None = None

    async def open(self) -> None:
        bridge = self._bridge()
        if bridge is None:
            raise RuntimeError("the robot is not connected")
        self._source = RobotMicSource(bridge, self._gate)

    def source(self, preferred: AudioFormat) -> AudioSource:
        if self._source is None:
            raise RuntimeError("the robot's microphone is not open")
        return self._source

    @property
    def error(self) -> str | None:
        return self._source.capture_error if self._source is not None else None


class RobotCameraDevice(CameraDevice):
    """The robot's top camera, in the ``camera`` slot: the bridge's feed behind
    ``RobotCameraFeed``. The rate asked is ignored (the feed runs at the bridge's
    ``streams.cameras.top.fps``, the gesture stages pace themselves), and it has no failure of
    its own to report."""

    def __init__(self, bridge: Callable[[], NaoqiBridge | None]) -> None:
        self._bridge = bridge

    def feed(self, *, fps: float) -> CameraFeed:
        bridge = self._bridge()
        if bridge is None:
            raise RuntimeError("the robot is not connected")
        return RobotCameraFeed(bridge)

    def latest(self) -> npt.NDArray[np.uint8] | None:
        bridge = self._bridge()
        frame = bridge.cameras["top"].latest() if bridge is not None else None
        return frame.image if frame is not None else None


class NaoqiEmbodiment(Embodiment):
    """The agent embodied in a NAOqi robot (specs/naoqi-embodiment.md).

    Construction keeps the config (and the injected bridge, if any), fills the ``microphone`` and
    ``camera`` slots with devices not yet opened, and does no I/O; everything comes up in
    ``connect()``, on the app loop, and the devices are opened after it. Degradation is per
    component: ``connect`` raises only when the robot itself cannot be reached.
    """

    type_name = "naoqi"
    fills: ClassVar[Mapping[str, type[Device]]] = DEVICES
    description: ClassVar[str] = "A humanoid robot, a Nao or a Pepper"
    catalogue: ClassVar[Mapping[str, type[Capability]]] = {
        "speech": RobotSpeechCapability,
        "robot_control": RobotControlCapability,
        "people": PeopleCapability,
        "tracking": TrackingCapability,
        "touch": TouchCapability,
    }

    def __init__(
        self, config: NaoqiConfig, *, bridge: NaoqiBridge | None = None
    ) -> None:
        # The robot's name once the session has read which one it is ("Nao", "Pepper"); until
        # then, and for a robot that does not say, the family's.
        super().__init__(_UNKNOWN_ROBOT)
        self._config = config
        # What its config cannot serve is never built (specs/activation.md, "The body's catalogue").
        self.unavailable.update(config.unavailable)
        self._bridge: NaoqiBridge | None = bridge
        self._running = False
        # The wake `on_activation` started, while it runs (specs/naoqi-embodiment.md, "Waking on
        # activation").
        self._waking: asyncio.Task[None] | None = None
        self._gate = SpeechGate(
            config.microphone.resume_after_s,
            enabled=not config.microphone.while_speaking,
        )
        self._people: PeopleInput | None = None
        # Whether its own capabilities were built: once, on the first `connect()`, then held for
        # the body's lifetime (specs/capability.md, "Capabilities bound to a body").
        self._built = False
        built: dict[str, Device] = {
            "microphone": RobotMicrophoneDevice(self._connected, self._gate),
            "camera": RobotCameraDevice(self._connected),
        }
        # Only the devices the file activates fill their slot.
        for slot in config.devices:
            self.add_device(slot, built[slot])

    @property
    def config(self) -> NaoqiConfig:
        """The body's parsed config; its ``bridge`` is the bridge's."""
        return self._config

    @property
    def bridge(self) -> NaoqiBridge:
        """The one ``NaoqiBridge`` behind the voice, the microphone, the camera and every
        Command: the body's public surface, what a capability written for the robot reads
        (specs/naoqi-embodiment.md, "``NaoqiEmbodiment``"). Built on first read, unless one was
        injected, so it is readable before the body is entered."""
        if self._bridge is None:
            self._bridge = NaoqiBridge(self._config.bridge)
        return self._bridge

    def _connected(self) -> NaoqiBridge | None:
        """The bridge once it runs, for the devices: ``None`` before ``connect()``."""
        return self._bridge if self._running else None

    async def connect(self) -> None:
        """Bring the robot up: the bridge's session (on ``sim``, the simulator first), the voice's
        language, which robot it is, the catalog of what it can play, its capabilities. Any
        exception from ``start()`` propagates: that is the "no embodiment" degrade the lifecycle
        catches."""
        bridge = self.bridge
        try:
            await bridge.start()
        except Exception as exc:
            if bridge.backend == "fake":
                raise
            raise RuntimeError(f"{exc} {_OFFLINE_HINT}") from exc
        self._running = True
        # Its whole catalogue its config can serve, activated or not (specs/activation.md, "The
        # body's catalogue").
        listed = self._servable()
        language = self._config.voice.language
        if "speech" in listed and language is not None:
            try:
                await bridge.set_tts_language(language)
            except Exception as exc:  # noqa: BLE001 - the voice keeps the robot's own language
                self.missing.append(f"TTS: language {language!r} unavailable: {exc}")
        # Which robot this is, as it reported it at the session's start.
        self.display_name = _MODEL_NAMES.get(
            bridge.robot_info.model or "", _UNKNOWN_ROBOT
        )
        if self._built:
            # Entered again: it holds its own already, over the same bridge. Perception set on at
            # the first entry by hand (an injected bridge's) is set on again.
            if self._people is not None and not bridge.config.perception.people.enabled:
                await bridge.set_people_perception(True)
            return
        if "people" in listed:
            await self._see_people(bridge)
        # Its own, added with the call anyone else's is added with (specs/capability.md,
        # "Capabilities bound to a body").
        for capability in self._build_capabilities(bridge):
            self.add_capability(capability)
        self._built = True

    async def _see_people(self, bridge: NaoqiBridge) -> None:
        """With ``people`` activated: the people input built (the session starts it once the agent
        runs). Perception is already on, since ``people`` switched it on in the bridge's config;
        only an injected bridge built from another config needs it switched on here. A failure
        costs the people (and so ``tracking``), never the rest of the robot."""
        try:
            if not bridge.config.perception.people.enabled:
                await bridge.set_people_perception(True)
            self._people = PeopleInput(bridge)
        except Exception as exc:  # noqa: BLE001 - the people degrade alone, never the robot
            self.missing.append(f"People: {exc}")
            self.unavailable["people"] = str(exc)
            self.unavailable["tracking"] = "needs people, which is not available"

    def _servable(self) -> tuple[str, ...]:
        """Its catalogue, minus what its config cannot serve."""
        return tuple(n for n in self.catalogue if n not in self.unavailable)

    def _build_capabilities(self, bridge: NaoqiBridge) -> tuple[Capability, ...]:
        """Each capability of its catalogue that came up (specs/naoqi-embodiment.md, "The
        members")."""
        listed = self._servable()
        built: list[Capability] = []
        # The catalog is read at the session's start: what this robot has installed.
        control = RobotControl(
            bridge,
            reactions=bridge.get_expressive_reaction_types(),
            dances=[d.id for d in bridge.get_dance_behaviors()],
            body_actions=[a.id for a in bridge.get_body_action_behaviors()],
            apps=[a.id for a in bridge.get_app_behaviors()],
            awareness=bridge.config.state.awareness,
            robot=bridge.robot_info,
            gate=self._gate,
        )
        if "speech" in listed:
            # It hears nothing while it speaks only when its own microphone is what is heard.
            deaf = "microphone" in self._config.devices and not (
                self._config.microphone.while_speaking
            )
            built.append(RobotSpeechCapability(self.say, deaf_while_speaking=deaf))
        if "robot_control" in listed:
            built.append(
                RobotControlCapability(
                    control, wakes_itself=self._config.wake_on_activation
                )
            )
        people = self._people
        if "people" in listed and people is not None:
            built.append(PeopleCapability(people))
            if "tracking" in listed:
                built.append(TrackingCapability(control))
        if "touch" in listed:
            built.append(TouchCapability(TouchInput(bridge)))
        return tuple(built)

    async def disconnect(self) -> None:
        """Stop the bridge's session: its streams, the robot connection, and the simulator when
        the bridge started it (a no-op on a bridge that never started)."""
        await self._cancel_wake()
        self._running = False
        if self._bridge is not None:
            await self._bridge.stop()

    async def on_activation(self) -> None:
        """The robot is the agent's body now. With ``wake_on_activation`` it is woken, in the
        background, since a Pepper takes longer to get up than a hook is given; without, nothing
        moves it (specs/naoqi-embodiment.md, "Waking on activation")."""
        bridge = self._bridge
        if not self._config.wake_on_activation or not self._running or bridge is None:
            return
        await self._cancel_wake()

        async def wake() -> None:
            try:
                await bridge.wake_up()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("waking the robot on activation failed")

        self._waking = asyncio.get_running_loop().create_task(wake())

    async def on_deactivation(self) -> None:
        """The agent's body is another one now: a wake still in progress is cancelled, and the
        robot goes to rest, a safe crouch with its motors off (specs/embodiment-switch.md, "The
        hooks")."""
        await self._cancel_wake()
        if self._running and self._bridge is not None:
            await self._bridge.rest()

    async def _cancel_wake(self) -> None:
        """Cancel the wake ``on_activation`` started, when it still runs, and wait for it."""
        task, self._waking = self._waking, None
        if task is None or task.done():
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def say(self, text: OutputStream) -> str:
        """Your voice: spoken aloud to the person, in the robot's own voice."""
        assert self._bridge is not None
        words = await speakable(text)
        if words is None:
            return EMPTY_UTTERANCE
        try:
            # The recognizer hears silence from the first word to a moment after the last: the
            # robot's microphones hear its loudspeakers.
            with self._gate.speaking():
                await speak_in_sentences(words, self._bridge.say)
        except BusyError as exc:
            # Something plays alone: nothing was said (specs/naoqi-embodiment.md, "Exclusive
            # behaviors").
            return (
                f"Not said: {busy_reason(exc)}. Cancel it with cancel_command, or wait for it "
                "to end."
            )
        except Exception as exc:  # noqa: BLE001 - any bridge failure becomes a readable reply
            return f"TTS error: {exc}"
        return "OK"

    def view(self) -> EmbodimentView:
        """The robot on the page: its top camera, which robot it is, its posture and, when it
        sees people, whom the head follows and the people present (``naoqi/view.py``). Nothing
        before the robot came up."""
        if self._bridge is None:
            return EmbodimentView()
        return robot_view(self._bridge, people=self._people is not None)

    @classmethod
    def parse(
        cls,
        name: str,
        config: Mapping[str, Any],
        *,
        devices: tuple[str, ...],
        capabilities: tuple[str, ...],
        path: str,
    ) -> NaoqiConfig:
        """Its definition's *config*, checked when the file loads (``naoqi/config.py``)."""
        return from_definition(
            name, config, devices=devices, capabilities=capabilities, path=path
        )

    @classmethod
    def from_config(cls, config: NaoqiConfig) -> NaoqiEmbodiment:
        return cls(config)
