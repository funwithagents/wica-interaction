"""The agent embodied in a Reachy Mini: one ``ReachyMiniBridge`` behind the voice, the mic and the camera.

This embodiment gathers everything robot-specific behind the [Embodiment](../embodiment.py)
protocol the shared lifecycle is written against: ``say`` out of the robot's speaker,
``RobotMicSource`` over its echo-cancelled mic (one subscriber of ``bridge.mic``, the bridge's one
reader of the microphone), ``RobotCameraFeed`` over its camera feed
(``bridge.camera``, the bridge's one reader of the camera), and the action Commands of
[robot_control.py](robot_control.py) — following a person with its head among them, when it sees
people: with a face detector configured, ``PeopleInput`` ([people.py](people.py)) tells the agent who
arrives and leaves, who is present, who is in its personal space and whom it follows, through
``inputs()``. All of it rides the *same*
bridge instance — one robot connection,
one media session, one mic feed, one camera feed — built and started in ``enter()`` on the app loop: the
bridge's session is its ``start()`` / ``stop()`` pair, which is what a host with lifecycle hooks of
its own (this protocol's ``enter`` / ``exit``) drives, instead of the ``async with`` sugar over it.

Audio on Reachy Mini is a daemon-owned pipeline with an XMOS XVF3800 doing echo cancellation in
firmware, which works only if playback goes *through* it: that is why speech is played through the
robot and the mic read from it, and why this embodiment needs none of the computer's audio
processing. See specs/reachy-embodiment.md.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterable, AsyncIterator, Callable, Mapping
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt
from reachy_mini_bridge import CameraFrame, ReachyMiniBridge
from reachy_mini_bridge.tracing import (
    EVENT_FIRST_PUSH,
    SPAN_SAY,
)
from wica import OutputStream

from wica_interaction.camera_device import CameraDevice, CameraFeed
from wica_interaction.capability import Capability
from wica_interaction.device import Device
from wica_interaction.embodiment import (
    EMPTY_UTTERANCE,
    Embodiment,
    EmbodimentView,
)
from wica_interaction.embodiments.reachy.config import (
    DEVICES,
    ReachyConfig,
    from_definition,
)
from wica_interaction.embodiments.reachy.people import PeopleCapability, PeopleInput
from wica_interaction.embodiments.reachy.robot_control import (
    RobotControl,
    RobotControlCapability,
    TrackingCapability,
)
from wica_interaction.embodiments.reachy.view import robot_view
from wica_interaction.latency import EffectStart
from wica_interaction.microphone_device import (
    AudioFormat,
    AudioSource,
    MicrophoneDevice,
)
from wica_interaction.speaker_device import SpeakerDevice
from wica_interaction.voice import Voice, speakable, speaking_prompt_section

logger = logging.getLogger(__name__)

# Upper bound on buffered mic chunks. The engine drains in real time; if it stalls, the oldest audio
# is dropped (stale speech is useless) instead of PCM piling up at ~32 KB/s (16 kHz mono int16). A
# chunk is one robot capture block — 10 ms (160 frames) on the bridge's fake backend — so 200 chunks
# is ~2 s of backlog; a backend with larger blocks only makes that window longer.
_MIC_QUEUE_MAXSIZE = 200

# capture_error when the robot's mic iterator finishes on its own (the media session closed under us).
_STREAM_ENDED = "mic stream ended"

# Appended to a failed connection's message (the "no embodiment" banner line) on a backend that
# needs something outside this process — a robot, a daemon, a simulator.
_OFFLINE_HINT = (
    '(to develop with no robot, set "backend" to "fake" and "daemon" to '
    '{"spawn": "never"} in the body\'s config, or "backend" to "sim" for the simulator)'
)


class RobotMicSource:
    """Feeds the ``ASREngine`` the robot's echo-cancelled mic instead of a local device.

    Implements the core's ``AudioSource`` (``start() -> Queue``, ``stop()``
    — see asr-engine specs/audio-source.md): the engine calls ``start()`` (not awaited) from inside its
    start coroutine to obtain the queue it drains, and ``stop()`` on teardown. ``bridge.audio_input()`` is
    one subscriber of the bridge's mic feed — every chunk, in order, never split with another consumer
    — and already yields int16 LE mono PCM at ``bridge.mic_sample_rate`` (16 kHz), which the source
    declares as its ``audio_format``: the engine converts it when the selected ASR module is fed
    another rate. So the pump just iterates and enqueues each chunk; no resampling or reformatting. The queue is
    bounded and drops its oldest chunk when full (see ``_MIC_QUEUE_MAXSIZE``). If the stream raises or
    ends on its own, the pump logs it and records why in ``capture_error`` — so a dead mic is visible in
    the ASR status rather than passing for silence. The source shares the one ``ReachyMiniBridge`` the
    embodiment builds (same connection/media session as ``say``).
    """

    def __init__(
        self, bridge: ReachyMiniBridge, *, maxsize: int = _MIC_QUEUE_MAXSIZE
    ) -> None:
        self._bridge = bridge
        self._maxsize = maxsize
        # What `audio_input()` yields, read by the engine at its construction (the source is built
        # once the bridge runs, so the media session's rate is known).
        self.audio_format = AudioFormat(
            sample_rate=bridge.mic_sample_rate, channels=1, encoding="linear16"
        )
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task[None] | None = None
        self._error: str | None = None

    def start(self) -> asyncio.Queue[bytes]:
        """Spawn the pump task on the running loop and return the queue the engine drains.

        Called synchronously by the engine from within its start coroutine, so a running loop exists.
        Resets the queue, task, and ``capture_error`` each call so the source is restartable (the
        engine may ``start()`` again after a ``stop()``); a still-live pump from a ``start()`` with no
        intervening ``stop()`` is cancelled first rather than orphaned.
        """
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
        """Drain the robot mic stream into *queue* until cancelled, dropping the oldest chunk when the
        queue is full. A raise or a normal end of the stream is logged and kept as ``capture_error``
        (cancellation by ``stop()`` is neither — it propagates untouched)."""
        try:
            async for chunk in self._bridge.audio_input():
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
    """The robot camera as a ``CameraFeed``: a thin adapter over the bridge's ``bridge.camera``.

    The bridge reads its camera in exactly one place — ``bridge.camera``, a feed thread the session
    owns, publishing the newest ``CameraFrame`` (``frame_id``, ``ts``, the BGR image, ``head_pose``)
    for any number of consumers to sample without stealing frames from one another (upstream's
    one-shot ``get_frame()`` hands each frame out once). The bridge's own face detection samples that
    feed; so does this app's hand stage, through this adapter: ``latest()`` and ``published_count``
    forward to it, nothing is copied, paced or re-numbered, and reading is an instant, thread-safe
    call from the hand stage's own thread — no hop to the app loop, nothing async.

    ``open()``/``close()`` are no-ops: the feed's lifecycle is the session's (started by the
    bridge's ``start()``, stopped and reset to ``None`` by its ``stop()``), and stopping it here would blind
    the bridge's face detection and head tracking. ``capture_error`` is always ``None`` — the feed
    has no failure of its own to report (a failing read is logged by the bridge and the last frame
    stays published); a camera that goes quiet shows through the gesture input's stall line instead.
    See specs/reachy-embodiment.md, "``RobotCameraFeed``".
    """

    def __init__(self, bridge: ReachyMiniBridge) -> None:
        self._bridge = bridge

    def open(self) -> None:
        """Nothing: the feed is the session's, started at enter."""

    def close(self) -> None:
        """Nothing: never stops the bridge's feed."""

    def latest(self) -> CameraFrame | None:
        return self._bridge.camera.latest()

    @property
    def published_count(self) -> int:
        return self._bridge.camera.published_count

    @property
    def capture_error(self) -> str | None:
        return None


class RobotSpeechCapability(Capability):
    """The robot's own voice: its bridge's ``say`` as the output Command, taught by "How you
    speak". The robot keeps a voice of its own because its bridge speaks through its own
    synthesizer (specs/device.md, "``speech``"). ``voice`` is kept for a UI or a test."""

    embodiment = "reachy"
    description = "Speak aloud, out of the robot's speaker"

    def __init__(
        self, voice: Voice, *, effects: Mapping[str, EffectStart], name: str = "speech"
    ) -> None:
        self.voice = voice
        super().__init__(
            name,
            output=voice,
            instructions=speaking_prompt_section("out of the robot's speaker"),
            effects=effects,
        )


class RobotMicrophoneDevice(MicrophoneDevice):
    """The robot's microphone, in the ``microphone`` slot: the ``RobotMicSource`` over the bridge,
    built once the bridge runs (it reads the bridge's rate). The format a recognizer prefers is
    ignored: the robot's stream has its own, which the source declares."""

    def __init__(self, bridge: Callable[[], ReachyMiniBridge | None]) -> None:
        self._bridge = bridge
        self._source: RobotMicSource | None = None

    async def open(self) -> None:
        bridge = self._bridge()
        if bridge is None:
            raise RuntimeError("the robot is not connected")
        self._source = RobotMicSource(bridge)

    def capture(self, preferred: AudioFormat) -> AudioSource:
        if self._source is None:
            raise RuntimeError("the robot's microphone is not open")
        return self._source

    @property
    def error(self) -> str | None:
        return self._source.capture_error if self._source is not None else None


class RobotSpeakerDevice(SpeakerDevice):
    """The robot's speaker, in the ``speaker`` slot: audio already made (the realtime agent's
    voice) played through the bridge's ``play_audio_stream``, which goes through the robot's own
    echo cancellation and sways its head as speech does. The robot's own voice does not use it:
    it speaks through the bridge's synthesizer."""

    played = "through the robot's speaker"

    def __init__(self, bridge: Callable[[], ReachyMiniBridge | None]) -> None:
        self._bridge = bridge

    async def play_stream(self, chunks: AsyncIterable[bytes], rate: int) -> None:
        bridge = self._bridge()
        if bridge is None:
            raise RuntimeError("the robot is not connected")

        async def samples() -> AsyncIterator[npt.NDArray[np.float32]]:
            # 16-bit PCM as the float32 samples in [-1, 1] the bridge plays.
            async for chunk in chunks:
                if chunk:
                    yield np.frombuffer(chunk, dtype="<i2").astype(np.float32) / 32768.0

        await bridge.play_audio_stream(samples(), rate)


class RobotCameraDevice(CameraDevice):
    """The robot's camera, in the ``camera`` slot: the bridge's feed behind ``RobotCameraFeed``.
    The rate asked is ignored (the feed runs at the daemon's, the gesture stages pace
    themselves), and it has no failure of its own to report."""

    def __init__(self, bridge: Callable[[], ReachyMiniBridge | None]) -> None:
        self._bridge = bridge

    def feed(self, *, fps: float) -> CameraFeed:
        bridge = self._bridge()
        if bridge is None:
            raise RuntimeError("the robot is not connected")
        return RobotCameraFeed(bridge)

    def latest(self) -> npt.NDArray[np.uint8] | None:
        bridge = self._bridge()
        frame = bridge.camera.latest() if bridge is not None else None
        return frame.image if frame is not None else None


# The emotions that greet, best first: the first one the library holds is played when the robot
# becomes the agent's body.
_WELCOMING = ("welcoming", "cheerful", "enthusiastic", "happy", "hello")


def welcoming_emotion(names: tuple[str, ...]) -> str | None:
    """The first of *names* that greets, by the words of ``_WELCOMING``; ``None`` without one."""
    for word in _WELCOMING:
        for name in names:
            if word in name.lower():
                return name
    return None


class ReachyEmbodiment(Embodiment):
    """The agent embodied in a Reachy Mini (specs/reachy-embodiment.md).

    Construction keeps the config (and the injected fake bridge, if any), fills the ``microphone``,
    ``camera`` and ``speaker`` slots activated with devices not yet opened, and does no I/O; everything comes up in
    ``connect()``, on the app loop, and the devices are opened after it. Degradation is per
    component: ``connect`` raises only when the robot itself cannot be connected — a voice that
    failed to build or an unreadable emotion library is one line in ``missing`` and the rest of
    the body stays up.
    """

    type_name = "reachy"
    loggers: ClassVar[Mapping[str, int]] = {
        "reachy_mini_bridge": logging.INFO,
        "reachy_mini": logging.INFO,
    }
    description: ClassVar[str] = "A Reachy Mini, a small desktop robot"
    fills: ClassVar[Mapping[str, type[Device]]] = DEVICES
    catalogue: ClassVar[Mapping[str, type[Capability]]] = {
        "speech": RobotSpeechCapability,
        "robot_control": RobotControlCapability,
        "people": PeopleCapability,
        "tracking": TrackingCapability,
    }

    def __init__(
        self, config: ReachyConfig, *, bridge: ReachyMiniBridge | None = None
    ) -> None:
        super().__init__("Reachy Mini")
        self._config = config
        # What its config cannot serve is never built (specs/activation.md, "The body's catalogue").
        self.unavailable.update(config.unavailable)
        self._bridge: ReachyMiniBridge | None = bridge
        self._injected = bridge is not None
        # Connected: the daemon, the robot and the media session up (`connect()`); running: the
        # bridge's session started (`start()`), its feeds and its motion loop live.
        self._connected = False
        self._running = False
        self._emotions: tuple[str, ...] | None = None
        self._people: PeopleInput | None = None
        # Whether its own capabilities were built: once, on the first `connect()`, then held for
        # the body's lifetime (specs/capability.md, "Capabilities bound to a body").
        self._built = False
        built: dict[str, Device] = {
            "microphone": RobotMicrophoneDevice(self._reachable),
            "camera": RobotCameraDevice(self._reachable),
            "speaker": RobotSpeakerDevice(self._reachable),
        }
        # Only the devices the file activates fill their slot.
        for slot in config.devices:
            self.add_device(slot, built[slot])

    @property
    def config(self) -> ReachyConfig:
        """The body's parsed config; its ``reachy`` is the bridge's."""
        return self._config

    @property
    def bridge(self) -> ReachyMiniBridge:
        """The one ``ReachyMiniBridge`` behind the voice, the microphone, the camera and every
        Command: the body's public surface, what a capability written for the robot reads
        (specs/reachy-embodiment.md, "``ReachyEmbodiment``"). Built on first read, unless one was
        injected, so it is readable before the body is entered: what the bridge takes only before it
        starts (a face detector of one's own) is given to it then."""
        if self._bridge is None:
            self._bridge = ReachyMiniBridge(self._config.reachy)
        return self._bridge

    def _reachable(self) -> ReachyMiniBridge | None:
        """The bridge once it is connected, for the devices: ``None`` before ``connect()``."""
        return self._bridge if self._connected else None

    async def connect(self) -> None:
        """Get the robot ready, running nothing: the bridge connected (daemon, connection, media
        session, the emotions library), the voice's health, the emotion names, its capabilities.
        Any exception from the bridge's ``connect()`` propagates — that is the "no embodiment"
        degrade the lifecycle catches."""
        bridge = self.bridge
        # Construction never connects; connect() does, so any raise here (an upstream reachy_mini
        # error, the bridge's DaemonError/BridgeError) means "no embodiment". The offline hint rides
        # the message, since the banner shows it verbatim and only this body knows its backends.
        # A failed connect() has already unwound whatever it brought up.
        try:
            await bridge.connect()
        except Exception as exc:
            if self._config.reachy.backend == "fake":
                raise
            raise RuntimeError(f"{exc} {_OFFLINE_HINT}") from exc
        self._connected = True
        if self._built:
            # Entered again: it holds its own already, over the same bridge.
            return
        # Its whole catalogue its config can serve, activated or not: the session holds what the
        # file does not activate ready (specs/activation.md, "The body's catalogue").
        listed = self._servable()
        # The voice degrades independently of the rest of the robot: the bridge records a failed
        # synthesizer build rather than raising. Skipped for an injected fake (it carries its own
        # `say`, with nothing to report here).
        if (
            "speech" in listed
            and not self._injected
            and bridge.synthesizer_error is not None
        ):
            # No voice, so no `speech`: the replies show on the page, as without one.
            self.missing.append(f"TTS: {bridge.synthesizer_error}")
            self.unavailable["speech"] = str(bridge.synthesizer_error)
            listed = self._servable()
        if "robot_control" in listed:
            # One fetch per session, so the model knows the names before its first turn. A failed
            # library load (on the real backend, a HuggingFace dataset read) degrades to a banner
            # line and no names: no emotion section, and play_emotion keeps its plain docstring.
            try:
                self._emotions = tuple(await bridge.list_emotions())
            except Exception as exc:  # noqa: BLE001 - a library load failure degrades, never crashes
                self.missing.append(f"Robot: emotions unavailable: {exc}")
        if "people" in listed:
            await self._see_people(bridge)
        # Its own, added with the call anyone else's is added with (specs/capability.md,
        # "Capabilities bound to a body").
        for capability in self._build_capabilities(bridge):
            self.add_capability(capability)
        self._built = True

    def _servable(self) -> tuple[str, ...]:
        """Its catalogue, minus what its config cannot serve."""
        return tuple(n for n in self.catalogue if n not in self.unavailable)

    def _build_capabilities(self, bridge: ReachyMiniBridge) -> tuple[Capability, ...]:
        """Each capability of its catalogue that came up (specs/reachy-embodiment.md, "The
        members")."""
        listed = self._servable()
        built: list[Capability] = []
        control = RobotControl(
            bridge, emotions=self._emotions, tracking=self._people is not None
        )
        if "speech" in listed:
            built.append(
                RobotSpeechCapability(
                    self.say,
                    effects={
                        "say": EffectStart(
                            SPAN_SAY,
                            EVENT_FIRST_PUSH,
                            label="the first audio sent to the robot",
                            note="the delay from there to the sound is not measured",
                        )
                    },
                )
            )
        if "robot_control" in listed:
            built.append(RobotControlCapability(control, emotions=self._emotions))
        people = self._people
        if "people" in listed and people is not None:
            built.append(PeopleCapability(people))
            if "tracking" in listed:
                built.append(TrackingCapability(control))
        return tuple(built)

    async def _see_people(self, bridge: ReachyMiniBridge) -> None:
        """With ``people`` activated: the people input built (the lifecycle starts it once the agent
        runs). Detection runs whenever the bridge does, since ``people`` enabled it in the bridge's
        config: the people the agent is told about exist only while it runs. A failure costs the
        people (and so ``tracking``), never the rest of the robot."""
        try:
            self._people = PeopleInput(bridge)
        except Exception as exc:  # noqa: BLE001 - the people degrade alone, never the robot
            self.missing.append(f"People: {exc}")
            self.unavailable["people"] = str(exc)
            self.unavailable["tracking"] = "needs people, which is not available"

    async def start(self) -> None:
        """The robot is the agent's body: the bridge's session started — the mic and camera feeds,
        wobbling, the detection loop, the motion loop. A raise propagates: the robot cannot be the
        agent's body."""
        bridge = self.bridge
        await bridge.start()
        self._running = True
        if self._people is not None and not self._config.reachy.face_detection.enabled:
            # Only an injected bridge built from another config gets here. The bridge resets the
            # detection switch when it stops, so it is set at each start.
            try:
                await bridge.set_face_detection(True)
            except Exception:
                logger.exception("turning the robot's face detection on failed")

    async def stop(self) -> None:
        """The bridge's session stopped, the connection kept: the next start is quick."""
        self._running = False
        if self._bridge is not None:
            await self._bridge.stop()

    async def disconnect(self) -> None:
        """Let go of the robot: the session stopped if it still runs, then the media session, the
        robot connection and the managed daemon (a no-op on a bridge that never connected)."""
        self._running = False
        self._connected = False
        if self._bridge is not None:
            await self._bridge.disconnect()

    async def on_activation(self) -> None:
        """The robot is the agent's body now: it plays one short welcoming emotion of its library,
        when its library has one (specs/embodiment-switch.md, "The hooks"). It goes to sleep
        when the bridge disconnects, so it does nothing when deactivated."""
        if not self._running or self._bridge is None or not self._emotions:
            return
        name = welcoming_emotion(self._emotions)
        if name is not None:
            await self._bridge.play_emotion(name)

    async def say(self, text: OutputStream) -> str:
        """Your voice: spoken aloud to the person, out of the robot's speaker."""
        assert self._bridge is not None
        # Guard before touching the robot: an empty utterance is nothing to say. Mirrors the
        # non-raising Command contract — the agent always gets a readable string, never an error.
        words = await speakable(text)
        if words is None:
            return EMPTY_UTTERANCE
        try:
            # The bridge speaks from the first words and returns once the utterance was heard.
            await self._bridge.say_stream(words)
        except Exception as exc:  # noqa: BLE001 - any synth/media/bridge failure becomes a readable reply
            return f"TTS error: {exc}"
        return "OK"

    def view(self) -> EmbodimentView:
        """The robot on the page: its camera with the detected faces and their numbers, and — when
        it sees people — whom the head follows and the people present (``reachy/view.py``). Nothing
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
    ) -> ReachyConfig:
        """Its definition's *config*, the bridge's, checked when the file loads
        (``reachy/config.py``)."""
        return from_definition(
            name, config, devices=devices, capabilities=capabilities, path=path
        )

    @classmethod
    def from_config(cls, config: ReachyConfig) -> ReachyEmbodiment:
        return cls(config)
