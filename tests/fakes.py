"""Doubles more than one test module needs (specs/testing.md, "Fakes are shared, not duplicated").

Nothing here imports a robot SDK or an audio engine: the lifecycle is tested once over
``FakeEmbodiment``, and each embodiment's own fakes live under its ``tests/<embodiment>/`` folder.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import wica.agent as wica_agent
from asr_engine.audio import AudioFormat, AudioSource
from asr_engine.config import ASREngineConfig
from asr_engine.vad.gate import VadState
from tts_engine.config import TTSEngineConfig
from tts_engine.modules.base import TTSError
from vision_modules import Frame
from wica import AgentConfig, Command, Content, OutputStream, TextPart, Wica, WicaConfig

from wica_interaction.capabilities.hand_signs.capability import (
    HandSignsCapability,
    HandSignsConfig,
)
from wica_interaction.capabilities.hand_signs.gesture_input import GestureModels
from wica_interaction.capabilities.hearing.capability import HearingCapability
from wica_interaction.capabilities.speech.capability import SpeechCapability
from wica_interaction.capability import Capability
from wica_interaction.config import (
    AgentDefinition,
    CapabilityDefinition,
    WicaInteractionConfig,
)
from wica_interaction.device import (
    CameraDevice,
    CameraFeed,
    Device,
    MicrophoneDevice,
    SpeakerDevice,
)
from wica_interaction.embodiment import Deliver, Embodiment, EmbodimentView, InputEntry
from wica_interaction.external_agent import ExternalAgent, ExternalAgentContext
from wica_interaction.latency import EffectStart


def scripted_wica_config(script: list[dict]) -> WicaConfig:
    """A WICA config running the `fake` provider over *script* — no key, no network, no delay."""
    return WicaConfig.from_dict(
        {
            "agent": {
                "provider": "fake",
                "model": "scripted",
                "model_kwargs": {"delay_s": 0, "script": script},
            }
        }
    )


def persona_file(text: str) -> str:
    """A persona file holding *text*, in a temporary directory: what `persona_file` names."""
    handle, path = tempfile.mkstemp(suffix=".md", prefix="persona-")
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)
    return path


class FakeASREngine:
    """The slice of `ASREngine` that `AsrBridge` and `build_system` touch — construction needs no key.

    `AsrBridge.__init__` assigns `on_speech_segment`; `start`/`stop` and the `status()`/`dictating`/
    `segmentation_mode` accessors back the bridge's own surface. `audio_source` is recorded (the
    engine is normally built over the embodiment's mic). Pass `log` (shared with `FakeEmbodiment`)
    to record teardown steps in order. `raise_on_start` / `raise_on_stop` make the corresponding call
    raise; `hang_on_stop` makes `stop` never return (a wedged provider).
    """

    def __init__(
        self,
        *,
        audio_source: AudioSource | None = None,
        log: list[str] | None = None,
        raise_on_start: str | None = None,
        raise_on_stop: str | None = None,
        hang_on_stop: bool = False,
    ) -> None:
        self.on_speech_segment: Any = None
        self.audio_source = audio_source
        self.dictating = False
        self.segmentation_mode = "utterance"
        self.started = False
        self._log = log
        self._raise_on_start = raise_on_start
        self._raise_on_stop = raise_on_stop
        self._hang_on_stop = hang_on_stop
        self.vad_state: VadState | None = None  # no VAD configured; a test sets one

    async def start(self) -> None:
        if self._raise_on_start is not None:
            raise RuntimeError(self._raise_on_start)
        self.started = True

    async def stop(self) -> None:
        if self._log is not None:
            self._log.append("asr.stop")
        if self._raise_on_stop is not None:
            raise RuntimeError(self._raise_on_stop)
        if self._hang_on_stop:
            await asyncio.Event().wait()
        self.started = False

    def status(self) -> dict[str, Any]:
        return {"running": self.started}


class FakeAudioSource:
    """An asr-engine ``AudioSource`` a test feeds chunk by chunk: ``feed`` puts a chunk on the queue
    ``start()`` returned. ``audio_format`` is what it declares (``None``: nothing); ``starts`` and
    ``stops`` count the lifecycle calls."""

    def __init__(self, audio_format: AudioFormat | None = None) -> None:
        if audio_format is not None:
            self.audio_format = audio_format
        self.queue: asyncio.Queue[bytes] | None = None
        self.starts = 0
        self.stops = 0

    def start(self) -> asyncio.Queue[bytes]:
        self.starts += 1
        self.queue = asyncio.Queue()
        return self.queue

    def stop(self) -> None:
        self.stops += 1
        self.queue = None

    def feed(self, chunk: bytes) -> None:
        assert self.queue is not None, "feed() before start()"
        self.queue.put_nowait(chunk)


def asr_factory(
    engine: FakeASREngine, calls: list[AudioSource | None] | None = None
) -> Callable[[Any, AudioSource | None], Any]:
    """An `engine_factory` for `HearingCapability`, handing back *engine*.

    It records the source the capability built the engine over — on `engine.audio_source`, and in
    *calls* when given (so a test can also assert the factory was never called)."""

    def factory(_config: Any, audio_source: AudioSource | None) -> Any:
        engine.audio_source = audio_source
        if calls is not None:
            calls.append(audio_source)
        return engine

    return factory


def fake_hearing(
    engine: FakeASREngine | None = None,
    calls: list[AudioSource | None] | None = None,
) -> type[HearingCapability]:
    """The `hearing` type with *engine* (a fresh `FakeASREngine` when `None`) behind it: a subclass
    whose constructor hands `asr_factory(engine, calls)` to the real one, so the real `parse` and
    `from_definition` run and only the recognizer is faked."""
    built = engine if engine is not None else FakeASREngine()

    class FakeHearing(HearingCapability):
        def __init__(self, engine_config: ASREngineConfig, **kwargs: Any) -> None:
            super().__init__(
                engine_config, engine_factory=asr_factory(built, calls), **kwargs
            )

    return FakeHearing


class FakeTTSEngine:
    """The slice of `TTSEngine` the `speech` capability touches.

    Records each spoken text in `said` (a streamed utterance once it ended), the pieces of the
    utterance being streamed in `streaming` as they arrive, and the `sink` it was built with;
    `sample_rate` is what the speaker's `bind_rate` is expected to receive. Set `raise_message` to make
    speaking raise `TTSError` and exercise the voice's non-raising contract.
    """

    sample_rate = 44100

    def __init__(self, *, sink: Any = None, raise_message: str | None = None) -> None:
        self.said: list[str] = []
        self.streaming: list[str] = []
        self.sink = sink
        self._raise_message = raise_message

    async def say(self, text: str) -> None:
        self.said.append(text)
        if self._raise_message is not None:
            raise TTSError(self._raise_message)

    async def say_stream(self, text_stream: Any) -> None:
        self.streaming = []
        async for piece in text_stream:
            self.streaming.append(piece)
        self.said.append("".join(self.streaming))
        if self._raise_message is not None:
            raise TTSError(self._raise_message)


def fake_speech(
    engine: FakeTTSEngine | None = None,
    built: list[tuple[TTSEngineConfig, Any]] | None = None,
) -> type[SpeechCapability]:
    """The `speech` type with *engine* (a fresh `FakeTTSEngine` when `None`) behind it: a subclass
    whose constructor hands the real one a factory returning it, so the real `parse` and
    `from_definition` run and only the TTS engine is faked. The engine records the sink it was
    built with, and *built* each (config, sink) the factory received."""
    voice = engine if engine is not None else FakeTTSEngine()

    def factory(config: TTSEngineConfig, sink: Any) -> Any:
        voice.sink = sink
        if built is not None:
            built.append((config, sink))
        return voice

    class FakeSpeech(SpeechCapability):
        def __init__(self, engine_config: TTSEngineConfig, **kwargs: Any) -> None:
            super().__init__(engine_config, engine_factory=factory, **kwargs)

    return FakeSpeech


def fake_hand_signs(models: GestureModels | None = None) -> type[HandSignsCapability]:
    """The `hand_signs` type over *models* (scripted stages), preparing nothing: a subclass whose
    constructor hands *models* to the real one, so the real `parse` and `from_definition` run and
    no shipped model is imported."""

    class FakeHandSigns(HandSignsCapability):
        @classmethod
        def prepare(cls, settings: HandSignsConfig | None = None) -> None:
            pass

        def __init__(self, camera: CameraDevice, *args: Any, **kwargs: Any) -> None:
            super().__init__(camera, *args, models=models, **kwargs)

    return FakeHandSigns


class ScriptedCameraFeed:
    """A `CameraFeed` over one settable frame — the camera every vision test runs on.

    The shape the gesture input samples (specs/gesture-input.md, "Frames come from the
    embodiment"): `open()` starts a thread republishing `frame` under a fresh `frame_id` every
    `1/fps` (a `None` frame publishes nothing, so a test can starve the feed), `close()` stops it,
    `latest()` / `published_count` are what it published; `frame` and `capture_error` are plain
    attributes a test sets mid-run, `opens` / `closes` count the lifecycle calls, `fps` is the rate
    the body was asked for.
    """

    def __init__(self, frame: np.ndarray | None = None, *, fps: float = 100.0) -> None:
        if fps <= 0:
            raise ValueError("fps must be > 0")
        self.frame = frame
        self.fps = fps
        self.capture_error: str | None = None
        self.opens = 0
        self.closes = 0
        self._interval = 1.0 / fps
        self._lock = threading.Lock()
        self._latest: Frame | None = None
        self._count = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def open(self) -> None:
        self.opens += 1
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self.closes += 1
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join()
        self._thread = None

    def latest(self) -> Frame | None:
        with self._lock:
            return self._latest

    @property
    def published_count(self) -> int:
        with self._lock:
            return self._count

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            frame = self.frame
            if frame is None:
                continue
            with self._lock:
                self._count += 1
                self._latest = Frame(self._count, time.monotonic(), frame)


class ScriptedCameraSource:
    """A `CameraSource` over one settable frame — what the `StreamFeed` tests wrap.

    Obeys the three rules such a source does (specs/gesture-input.md, "`StreamFeed`"): it paces
    itself to `fps`, a `None` frame is *not* the end of the stream (it waits an interval and tries
    again), and only `close()` makes `read()` return `None`. `frame` and `capture_error` are plain
    attributes a test sets mid-run.
    """

    def __init__(self, frame: np.ndarray | None = None, *, fps: float = 100.0) -> None:
        if fps <= 0:
            raise ValueError("fps must be > 0")
        self.frame = frame
        self.capture_error: str | None = None
        self.opens = 0
        self.closes = 0
        self.reads = 0
        self._interval = 1.0 / fps
        self._closed = threading.Event()
        self._closed.set()  # not readable until the provider opens it

    def open(self) -> None:
        self.opens += 1
        self._closed.clear()

    def read(self) -> np.ndarray | None:
        while not self._closed.is_set():
            self._closed.wait(self._interval)
            if self._closed.is_set():
                break
            self.reads += 1
            frame = self.frame
            if frame is not None:
                return frame
        return None

    def close(self) -> None:
        self.closes += 1
        self._closed.set()

    def fps(self) -> float:
        return 1.0 / self._interval


def _rendered(value: Any, previous: Any) -> Content:
    """A scripted entry's prompt line: what it holds, prefixed so a test finds it; nothing for None."""
    return [] if value is None else [TextPart(f"Seen: {value}")]


class ScriptedInput:
    """A capability's entries and producer, which a test drives by hand (specs/embodiment.md,
    "Testing"); `FakeEmbodiment` provides each as a capability of its own.

    It declares *entries* (by default `seen`, a triggering one-shot string labelled `👀 <value>` in
    the transcript, and `around`, a standing one that never triggers), records `start` / `stop` in
    `log` (shared with the other fakes, to pin the order) and keeps the `deliver` the lifecycle
    handed it, so the test plays the producer: `deliver("seen", "a cat")`. `raise_on_start` makes
    `start` raise. `instructions` are its capability's prompt section.
    """

    def __init__(
        self,
        entries: Sequence[InputEntry] | None = None,
        *,
        log: list[str] | None = None,
        raise_on_start: str | None = None,
        instructions: str = "",
    ) -> None:
        self.instructions = instructions
        self._entries = (
            tuple(entries)
            if entries is not None
            else (
                InputEntry(
                    "seen",
                    str,
                    serialize_fn=_rendered,
                    triggers_llm_call=True,
                    display_fn=lambda value: f"👀 {value}",
                ),
                InputEntry("around", str, serialize_fn=_rendered),
            )
        )
        self.deliver: Deliver | None = None
        self.started = 0
        self.stopped = 0
        self.loop: asyncio.AbstractEventLoop | None = None
        self._log = log
        self._raise_on_start = raise_on_start

    @property
    def entries(self) -> Sequence[InputEntry]:
        return self._entries

    async def start(self, deliver: Deliver) -> None:
        self.started += 1
        if self._raise_on_start is not None:
            raise RuntimeError(self._raise_on_start)
        self.loop = asyncio.get_running_loop()
        self.deliver = deliver

    async def stop(self) -> None:
        self.stopped += 1
        if self._log is not None:
            self._log.append("input.stop")


class FakeMicrophoneDevice(MicrophoneDevice):
    """A microphone device over a source a test feeds (a fresh `FakeAudioSource` by default).
    `asked` records the format each caller preferred; `fault` is what `error` reports (settable)."""

    def __init__(
        self, source: AudioSource | None = None, *, error: str | None = None
    ) -> None:
        self.inner: AudioSource = source if source is not None else FakeAudioSource()
        self.fault = error
        self.asked: list[AudioFormat] = []

    def source(self, preferred: AudioFormat) -> AudioSource:
        self.asked.append(preferred)
        return self.inner

    @property
    def error(self) -> str | None:
        return self.fault


class FakeCameraDevice(CameraDevice):
    """A camera device handing out scripted feeds of *frames*; `feeds` keeps each one built."""

    def __init__(self, frames: np.ndarray | None = None) -> None:
        self._frames = frames
        self.feeds: list[ScriptedCameraFeed] = []

    def feed(self, *, fps: float) -> CameraFeed:
        feed = ScriptedCameraFeed(self._frames, fps=fps)
        self.feeds.append(feed)
        return feed

    def latest(self) -> np.ndarray | None:
        frame = self.feeds[-1].latest() if self.feeds else None
        return frame.image if frame is not None else None


class FakeSpeakerDevice(SpeakerDevice):
    """A speaker device: a *sink* a voice plays through, or none (the voice's own player on
    *output_device*). `bound` records each rate the sink was bound to."""

    played = "through the fake speaker"

    def __init__(
        self,
        *,
        sink: Any = None,
        output_device: int | str | None = None,
        output_latency: float | None = None,
    ) -> None:
        self._sink = sink
        self.output_device = output_device
        self._output_latency = output_latency
        self.bound: list[int] = []

    @property
    def sink(self) -> Any:
        return self._sink

    def bind_rate(self, sample_rate: int) -> None:
        self.bound.append(sample_rate)

    @property
    def output_latency(self) -> float | None:
        return self._output_latency


class FakeEmbodiment(Embodiment):
    """A body that records what the lifecycle asked of it.

    Stands in for any body in the lifecycle tests (specs/embodiment.md, "Testing"): it imports no
    robot SDK and no audio engine, so the lifecycle is tested once, over a body that only records.
    Its slots hold fake devices: a `microphone` over *mic* (reporting *mic_error*), a `camera` of
    scripted feeds over *frames* (each kept in `cameras`) and a `speaker`; *devices* names the
    slots to fill (all three by default). It provides capabilities built from its arguments
    (``capability_names`` lists them, in the order `app_config` activates them): `speech`
    (``voice``: a voice of its own, its `say` recording what it `said`, with *effects*), `actions`
    (its *commands* — by default `wave` — and *prompt_addendum* as instructions) and one
    `senses_<n>` per *inputs* item (a `ScriptedInput`, played by the test). `raise_on_enter` makes
    `enter()` raise (the "no embodiment" degrade); `missing` are the per-component degrade lines a
    real `enter()` would have gathered; `log` (shared with `FakeASREngine`) records teardown steps
    in order.
    """

    def __init__(
        self,
        *,
        voice: bool = True,
        mic: AudioSource | None = None,
        mic_error: str | None = None,
        frames: np.ndarray | None = None,
        commands: Sequence[Command | Callable[..., Any]] | None = None,
        inputs: Sequence[ScriptedInput] = (),
        prompt_addendum: str = "",
        missing: Sequence[str] = (),
        raise_on_enter: str | None = None,
        log: list[str] | None = None,
        view: EmbodimentView | None = None,
        effects: dict[str, EffectStart] | None = None,
        provides: Sequence[str] | None = None,
        display_name: str = "fake body",
        devices: Sequence[str] = ("microphone", "camera", "speaker"),
    ) -> None:
        super().__init__(display_name)
        self.said: list[str] = []
        self._effects = dict(effects or {})
        self.waved = 0
        self.entered = False
        self.exited = False
        self.loop: asyncio.AbstractEventLoop | None = None
        self._voice = voice
        self.microphone = FakeMicrophoneDevice(mic, error=mic_error)
        self.webcam = FakeCameraDevice(frames)
        self.speaker = FakeSpeakerDevice()
        for slot, device in (
            ("microphone", self.microphone),
            ("camera", self.webcam),
            ("speaker", self.speaker),
        ):
            if slot in devices:
                self.add_device(slot, device)
        # None ⇒ this body's one action Command, `wave` (registered like any other; tests that want
        # a body with nothing to act with pass `commands=()`).
        self._commands: Sequence[Command | Callable[..., Any]] = (
            commands if commands is not None else (self.wave,)
        )
        self._inputs = tuple(inputs)
        # How many times it built its capabilities: in `connect()`, as a real body does.
        self.capabilities_built = 0
        self._prompt_addendum = prompt_addendum
        self._missing = tuple(missing)
        self._raise_on_enter = raise_on_enter
        self._log = log
        # Which of its capabilities it returns once entered (None: all) — a degraded body leaves
        # one out.
        self._provides = provides
        # What the page is shown of this body; settable mid-test (the camera publishing a frame).
        self.shown = view if view is not None else EmbodimentView()
        self._built = False
        # Its hooks as the session ran them, how many times it connected, and what its hooks do
        # besides recording: raise, or hang past their bound.
        self.hooks: list[str] = []
        self.connects = 0
        self.hook_fault: str | None = None
        self.hook_hang = False
        # What its start does besides recording: raise, or hang past its bound.
        self.start_fault: str | None = None
        self.start_hang = False
        self.running = False
        # Whether its connect never ends, as a simulator still coming up.
        self.connect_hang = False

    @property
    def cameras(self) -> list[ScriptedCameraFeed]:
        """The feeds its camera device handed out, in order."""
        return self.webcam.feeds

    @property
    def capability_names(self) -> tuple[str, ...]:
        names: list[str] = []
        if self._voice:
            names.append("speech")
        if self._commands or self._prompt_addendum:
            names.append("actions")
        names.extend(f"senses_{i}" for i in range(1, len(self._inputs) + 1))
        return tuple(names)

    async def connect(self) -> None:
        if self.connect_hang:  # a robot or a simulator slow to come up
            await asyncio.sleep(3600)
        if self._raise_on_enter is not None:
            raise RuntimeError(self._raise_on_enter)
        self.loop = asyncio.get_running_loop()
        self.entered = True
        self.exited = False
        self.connects += 1
        self.missing.extend(self._missing)
        # Its own, added with the call anyone else's is added with.
        if not self._built:  # built once, held for the body's lifetime
            for capability in self._build_capabilities():
                self.add_capability(capability)
            self._built = True

    async def disconnect(self) -> None:
        if self._log is not None:
            self._log.append("embodiment.exit")
        self.hooks.append("exit")
        self.exited = True
        self.entered = False

    async def _hook(self, name: str) -> None:
        self.hooks.append(name)
        if self.hook_hang:
            await asyncio.sleep(3600)
        if self.hook_fault is not None:
            raise RuntimeError(self.hook_fault)

    async def start(self) -> None:
        self.hooks.append("start")
        if self.start_hang:
            await asyncio.sleep(3600)
        if self.start_fault is not None:
            raise RuntimeError(self.start_fault)
        self.running = True

    async def stop(self) -> None:
        if self._log is not None:
            self._log.append("embodiment.stop")
        self.hooks.append("stop")
        self.running = False

    async def on_activation(self) -> None:
        await self._hook("on_activation")

    async def on_deactivation(self) -> None:
        await self._hook("on_deactivation")

    def _build_capabilities(self) -> list[Capability]:
        self.capabilities_built += 1
        built: list[Capability] = []
        if self._voice:
            built.append(
                Capability("speech", "Speak", output=self.say, effects=self._effects)
            )
        if self._commands or self._prompt_addendum:
            built.append(
                Capability(
                    "actions",
                    "Act",
                    commands=self._commands,
                    instructions=self._prompt_addendum,
                )
            )
        for i, body_input in enumerate(self._inputs, start=1):
            built.append(
                Capability(
                    f"senses_{i}",
                    "Perceive",
                    entries=body_input.entries,
                    producer=body_input,
                    instructions=body_input.instructions,
                )
            )
        if self._provides is not None:
            built = [c for c in built if c.name in self._provides]
        return built

    async def say(self, text: OutputStream) -> str:
        """Speak aloud to the person."""
        self.said.append(await text.read())
        return "OK"

    async def wave(self) -> str:
        """Wave at the person."""
        self.waved += 1
        return "OK — waved."

    def view(self) -> EmbodimentView:
        return self.shown


def _all_slots() -> dict[str, type[Device]]:
    return {
        "microphone": MicrophoneDevice,
        "camera": CameraDevice,
        "speaker": SpeakerDevice,
    }


@dataclass(frozen=True)
class FakeBodyConfig:
    """The body config `WicaInteractionConfig.body` holds in the lifecycle tests: a name, the
    activated capabilities of its catalogue, and the slots the body fills."""

    name: str = "fake"
    capabilities: tuple[str, ...] = ()
    slots: Mapping[str, type[Device]] = field(default_factory=_all_slots)
    unavailable: Mapping[str, str] = field(default_factory=dict)


def app_config(
    wica: WicaConfig,
    *,
    body: FakeEmbodiment | None = None,
    hearing: ASREngineConfig | None = None,
    hand_signs: HandSignsConfig | None = None,
    asr: FakeASREngine | None = None,
    asr_calls: list[AudioSource | None] | None = None,
    models: GestureModels | None = None,
    speech: TTSEngineConfig | None = None,
    tts: FakeTTSEngine | None = None,
    slots: Mapping[str, type[Device]] | None = None,
    extra: Sequence[tuple[str, type[Capability], Any]] = (),
    ready: Sequence[tuple[str, type[Capability], Any]] = (),
    persona: str | None = "You are a test double.",
    persona_path: str | None = None,
    agent: AgentDefinition | None = None,
) -> WicaInteractionConfig:
    """The `WicaInteractionConfig` a lifecycle test builds the system from: *wica*; *body*'s capabilities
    activated, in its order; then the app's, in order `speech` (when given, over *tts*, a fresh
    `FakeTTSEngine` when `None`), `hearing` (when given), `hand_signs` (when given), and any
    *extra* definition as (name, type, settings); *ready* the definitions held ready, not
    activated, in the same form. `hearing` runs over *asr* (a
    fresh `FakeASREngine` when `None`, *asr_calls* recording each build) and `hand_signs` over
    *models* (`fake_hearing`, `fake_hand_signs`). The persona is *persona_path*, else a file
    holding *persona* (none with ``None``)."""
    definitions: list[CapabilityDefinition] = []
    if speech is not None:
        definitions.append(CapabilityDefinition("speech", fake_speech(tts), speech))
    if hearing is not None:
        definitions.append(
            CapabilityDefinition("hearing", fake_hearing(asr, asr_calls), hearing)
        )
    if hand_signs is not None:
        definitions.append(
            CapabilityDefinition("hand_signs", fake_hand_signs(models), hand_signs)
        )
    for name, kind, settings in extra:
        definitions.append(CapabilityDefinition(name, kind, settings))
    activated = tuple(body.capability_names) if body is not None else ()
    return WicaInteractionConfig(
        wica=wica,
        # A stand-in for a body's config.
        body=(
            FakeBodyConfig(capabilities=activated, slots=slots)
            if slots is not None
            else FakeBodyConfig(capabilities=activated)
        ),
        capabilities=tuple(definitions),
        ready=tuple(CapabilityDefinition(n, k, v) for n, k, v in ready),
        base_dir=".",
        persona_file=persona_path
        if persona_path is not None
        else (persona_file(persona) if persona is not None else None),
        agent=agent,
    )


def utterance(*pieces: str, close: bool = True) -> OutputStream:
    """A `<say>` tag's body as WICA hands it to a voice: *pieces* already written, the tag closed
    unless *close* is false (the model still writing — push more, then `close()`)."""
    stream = OutputStream()
    for piece in pieces:
        stream.push(piece)
    if close:
        stream.close()
    return stream


def allow_late_commands(wica: Wica) -> None:
    """Let WICA's scripted model call a Command bound after its first call: it checks its script
    against the tools bound then, and a capability activated later binds its Commands after."""
    agent_of(wica).model._validated = True  # type: ignore[attr-defined]


def agent_of(wica: Wica) -> wica_agent.Agent:
    """The agent of a `Wica` built with one: narrowed, since a `Wica` may have none
    (specs/external-agent.md)."""
    assert wica.agent is not None, "this Wica was built without an agent"
    return wica.agent


def agent_config_of(config: WicaConfig) -> AgentConfig:
    """The `agent` block of a WICA config that has one: narrowed, since the block is optional."""
    assert config.agent is not None, "this WICA config has no agent block"
    return config.agent


# --- An external agent (specs/external-agent.md, "Testing") ---------------------------------------

_KINDS: dict[str, type[Device]] = {
    "microphone": MicrophoneDevice,
    "camera": CameraDevice,
    "speaker": SpeakerDevice,
}
FAKE_AGENT_SETTINGS = frozenset({"needs", "stands_for", "fail_start", "fail_build"})


@dataclass(frozen=True)
class FakeAgentSettings:
    """What `FakeExternalAgent.parse` returns: the slots it needs, the capability types it does the
    job of, and whether building or starting it fails."""

    needs: tuple[str, ...] = ()
    stands_for: tuple[str, ...] = ()
    fail_start: bool = False
    fail_build: bool = False


class FakeExternalAgent(ExternalAgent):
    """An external agent that records what the session gives it: its Commands, persona, prompt
    sections and output Command, its devices, and `start`/`stop` in `log`. It has no response
    guards, so the base class refuses one. It brings one capability, `heard`, holding the
    `agent_heard` entry."""

    type_name = "fake_agent"

    def __init__(
        self, settings: FakeAgentSettings, context: ExternalAgentContext
    ) -> None:
        self.settings = settings
        self.wica = context.wica
        self.devices = {
            slot: context.device(slot, _KINDS[slot]) for slot in settings.needs
        }
        self.commands: dict[str, Any] = {}
        self.persona = ""
        self.sections: dict[str, str] = {}
        self.output: Any = None
        self.log: list[str] = []
        # The calls it refuses once started, by method name; the call ids it was asked to cancel.
        self.refuse_once_started: set[str] = set()
        self.cancelled: list[str] = []
        self._running = False
        # A switch: the bodies it refuses, by display name, with why; each body it changed to,
        # with whether a voice was coming; what it stands for now (None: as at start).
        self.refused_bodies: dict[str, str] = {}
        self.moved: list[tuple[str, bool]] = []
        self.now: tuple[str, ...] | None = None

    def _refuse(self, call: str) -> None:
        if self._running and call in self.refuse_once_started:
            raise ValueError(f"the fake agent takes no {call} once started")

    @classmethod
    def parse(cls, settings: Mapping[str, Any], context: Any) -> FakeAgentSettings:
        unknown = sorted(set(settings) - FAKE_AGENT_SETTINGS)
        if unknown:
            raise ValueError(f"unknown key(s): {', '.join(unknown)}")
        return FakeAgentSettings(
            needs=tuple(settings.get("needs", ())),
            stands_for=tuple(settings.get("stands_for", ())),
            fail_start=bool(settings.get("fail_start", False)),
            fail_build=bool(settings.get("fail_build", False)),
        )

    @classmethod
    def needs(cls, settings: FakeAgentSettings) -> Mapping[str, type[Device]]:
        return {slot: _KINDS[slot] for slot in settings.needs}

    @classmethod
    def stands_for(cls, settings: FakeAgentSettings) -> tuple[str, ...]:
        return settings.stands_for

    @classmethod
    def from_definition(
        cls, settings: FakeAgentSettings, context: ExternalAgentContext
    ) -> FakeExternalAgent:
        if settings.fail_build:
            raise RuntimeError("no server to reach")
        return cls(settings, context)

    def register_command(self, fn: Callable[..., Any] | Command) -> None:
        self._refuse("register_command")
        name = fn.name if isinstance(fn, Command) else fn.__name__
        if name in self.commands:
            raise ValueError(f"a Command named {name!r} is already registered")
        self.commands[name] = fn

    def unregister_command(self, name: str) -> None:
        if self.commands.pop(name, None) is None:
            raise ValueError(f"no Command named {name!r}")

    def set_persona_prompt(self, text: str) -> None:
        self.persona = text

    def add_prompt_section(self, name: str, text: str) -> None:
        if name in self.sections:
            raise ValueError(f"a prompt section named {name!r} is already there")
        self.sections[name] = text

    def update_prompt_section(self, name: str, text: str) -> None:
        self.sections[name] = text

    def remove_prompt_section(self, name: str) -> None:
        del self.sections[name]

    def set_output_command(self, fn: Callable[..., Any] | Command | None) -> None:
        self._refuse("set_output_command")
        self.output = fn

    def cancel_command(self, call_id: str) -> None:
        self.cancelled.append(call_id)

    @property
    def output_command_name(self) -> str | None:
        if self.output is None:
            return None
        return (
            self.output.name
            if isinstance(self.output, Command)
            else self.output.__name__
        )

    def refuses_embodiment(self, embodiment: Embodiment) -> str | None:
        return self.refused_bodies.get(embodiment.display_name)

    async def change_embodiment(self, context: ExternalAgentContext) -> None:
        self.devices = {
            slot: context.device(slot, _KINDS[slot]) for slot in self.settings.needs
        }
        self.moved.append((context.embodiment.display_name, context.voice))

    def stands_for_now(self) -> tuple[str, ...] | None:
        return self.now

    def capabilities(self) -> Sequence[Capability]:
        return [
            Capability(
                "heard",
                "What the fake agent heard",
                entries=[InputEntry("agent_heard", str, _rendered)],
            )
        ]

    async def start(self) -> None:
        if self.settings.fail_start:
            raise RuntimeError("the server refused the session")
        self.log.append("start")
        self._running = True

    async def stop(self) -> None:
        self.log.append("stop")
        self._running = False


def fake_agent(**settings: Any) -> AgentDefinition:
    """The config's agent definition for a `FakeExternalAgent` with *settings*."""
    return AgentDefinition(
        "fake_agent", FakeExternalAgent, FakeExternalAgent.parse(settings, None)
    )
