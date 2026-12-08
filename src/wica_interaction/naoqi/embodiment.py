"""The agent embodied in a NAOqi robot (a Nao or a Pepper): one ``NaoqiBridge`` behind the voice, the mic and the camera.

Everything robot-specific sits behind the [Embodiment](../embodiment.py) protocol the shared
lifecycle is written against: ``say`` through the robot's own text-to-speech, sentence by sentence;
``RobotMicSource`` over its microphone (one subscriber of the bridge's mic feed), silent while the
robot speaks; ``RobotCameraFeed`` over its top camera; the action Commands of
[robot_control.py](robot_control.py); and its own perceptions as inputs — the people NAOqi sees
([people.py](people.py)) and a touch on its head ([touch.py](touch.py)). All of it rides the same
bridge instance, started in ``enter()`` on the app loop and stopped in ``exit()``.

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
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from typing import Any

from asr_engine.audio import AudioFormat, AudioSource
from naoqi_bridge import CameraFrame, NaoqiBridge
from wica import Command, OutputStream

from wica_interaction.embodiment import (
    EMPTY_UTTERANCE,
    EmbodimentView,
    Input,
    Voice,
)
from wica_interaction.gesture_input import CameraFeed
from wica_interaction.latency import EffectStart
from wica_interaction.mic import silence_like
from wica_interaction.naoqi.config import NaoqiConfig
from wica_interaction.naoqi.people import PeopleInput, people_prompt_section
from wica_interaction.naoqi.robot_control import (
    RobotControl,
    body_prompt_section,
    moves_prompt_section,
)
from wica_interaction.naoqi.touch import TouchInput, touch_prompt_section
from wica_interaction.naoqi.view import robot_view
from wica_interaction.sayable import speakable

logger = logging.getLogger(__name__)

# Upper bound on buffered mic chunks: NAOqi pushes 85 ms buffers, so 60 chunks is about 5 s of
# backlog. When the engine falls behind, the oldest audio is dropped: stale speech is useless.
_MIC_QUEUE_MAXSIZE = 60

# capture_error when the robot's mic iterator finishes on its own (the session closed under us).
_STREAM_ENDED = "mic stream ended"

# Appended to a failed connection's message (the "no embodiment" banner line) on a backend that
# needs something outside this process: a robot, or Docker and the simulator's images.
_OFFLINE_HINT = (
    '(to develop with no robot, set naoqi.bridge.backend to "fake", or to "sim" for the '
    "simulator)"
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
                    chunk = silence_like(chunk, "linear16")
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


class NaoqiEmbodiment:
    """The agent embodied in a NAOqi robot (specs/naoqi-embodiment.md).

    Construction keeps the config (and the injected bridge, if any) and does no I/O; everything
    comes up in ``enter()``, on the app loop. Every other member is called only after a successful
    ``enter`` (specs/embodiment.md, "Member by member"). Degradation is per component: ``enter``
    raises only when the robot itself cannot be reached.
    """

    def __init__(
        self, config: NaoqiConfig, *, bridge: NaoqiBridge | None = None
    ) -> None:
        self._config = config
        self._bridge: NaoqiBridge | None = bridge
        self._gate = SpeechGate(
            config.hearing.resume_after_s, enabled=not config.hearing.while_speaking
        )
        self._mic: RobotMicSource | None = None
        self._control: RobotControl | None = None
        self._people: PeopleInput | None = None
        self._touch: TouchInput | None = None
        self.missing: list[str] = []
        # The robot's name once the session has read which one it is ("Nao", "Pepper"); until
        # then, and for a robot that does not say, the family's.
        self.display_name = _UNKNOWN_ROBOT

    async def enter(self) -> None:
        """Bring the robot up: the bridge's session (on ``sim``, the simulator first), the voice's
        language, the catalog of what it can play, the mic source, its inputs. Any exception from
        ``start()`` propagates: that is the "no embodiment" degrade the lifecycle catches."""
        bridge = (
            self._bridge
            if self._bridge is not None
            else NaoqiBridge(self._config.bridge)
        )
        try:
            await bridge.start()
        except Exception as exc:
            if bridge.backend == "fake":
                raise
            raise RuntimeError(f"{exc} {_OFFLINE_HINT}") from exc
        self._bridge = bridge
        language = self._config.voice.language
        if language is not None:
            try:
                await bridge.set_tts_language(language)
            except Exception as exc:  # noqa: BLE001 - the voice keeps the robot's own language
                self.missing.append(f"TTS: language {language!r} unavailable: {exc}")
        # Which robot this is, as it reported it at the session's start.
        robot = bridge.robot_info
        self.display_name = _MODEL_NAMES.get(robot.model or "", _UNKNOWN_ROBOT)
        self._mic = RobotMicSource(bridge, self._gate)
        people = bridge.config.perception.people.enabled
        # The catalog is read at the session's start: what this robot has installed.
        self._control = RobotControl(
            bridge,
            reactions=bridge.get_expressive_reaction_types(),
            dances=[d.id for d in bridge.get_dance_behaviors()],
            body_actions=[a.id for a in bridge.get_body_action_behaviors()],
            tracking=people,
            awareness=bridge.config.awareness,
            robot=robot,
        )
        if people:
            self._people = PeopleInput(bridge)
        self._touch = TouchInput(bridge)

    async def exit(self) -> None:
        """Stop the bridge's session: its streams, the robot connection, and the simulator when
        the bridge started it (a no-op on a bridge that never started)."""
        if self._bridge is not None:
            await self._bridge.stop()

    @property
    def voice(self) -> Voice | None:
        return self.say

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
        except Exception as exc:  # noqa: BLE001 - any bridge failure becomes a readable reply
            return f"TTS error: {exc}"
        return "OK"

    @property
    def mic(self) -> AudioSource | None:
        return self._mic

    @property
    def mic_error(self) -> str | None:
        return self._mic.capture_error if self._mic is not None else None

    def camera(self, *, fps: float) -> CameraFeed:
        """The bridge's top-camera feed behind ``RobotCameraFeed``. ``fps`` is ignored: the feed
        runs at ``naoqi.bridge.streams.cameras.top.fps``, the gesture stages pace themselves."""
        assert self._bridge is not None
        return RobotCameraFeed(self._bridge)

    def commands(self) -> Sequence[Command | Callable[..., Any]]:
        assert self._control is not None
        return self._control.commands()

    def inputs(self) -> Sequence[Input]:
        """The people in view, when people perception is on, and a touch on the head."""
        inputs: list[Input] = []
        if self._people is not None:
            inputs.append(self._people)
        if self._touch is not None:
            inputs.append(self._touch)
        return inputs

    def effects(self) -> Mapping[str, EffectStart]:
        """Nothing declared: the bridge publishes no stamp of the robot's first sound or motion, so
        each Command's effect is taken to start when the Command does."""
        return {}

    def view(self) -> EmbodimentView:
        if self._bridge is None:
            return EmbodimentView()
        return robot_view(self._bridge, people=self._people is not None)

    @property
    def prompt_addendum(self) -> str:
        """Which body this is, what it can play, then the people section when it sees people, then
        touch."""
        if self._control is None:
            return ""
        sections = [
            body_prompt_section(self._control.robot),
            moves_prompt_section(self._control),
        ]
        if self._people is not None:
            sections.append(people_prompt_section())
        sections.append(touch_prompt_section())
        return "".join(sections)
