"""The app's wiring + lifecycle, written against an embodiment rather than a body.

Stands up the WICA agent, the ASR engine and the vision pipeline around whatever
[Embodiment](embodiment.py) the entry point hands it — the computer it runs on, a Reachy Mini — on
one app-owned event loop: [AsrBridge](asr_bridge.py) in (over the embodiment's mic),
[GestureInput](gesture_input.py) in (over its camera), the WICA Agent in the middle, the
embodiment's ``voice`` and action Commands out. Nothing here knows what kind of body it has; the
Gradio presentation layer (the page, the presenters it owns, the live views) lives in
[app_ui.py](app_ui.py). See specs/app.md.

The composition follows WICA's conversation demo — **build → UI → wire → start → launch → close** —
which is the order the framework's output-wiring setters exist for (``Wica.init`` takes no
application callables; the sink and the output Command are set afterwards):

- ``build_system(config, embodiment)`` — pure build, no Gradio, no wiring: owns the loop, *enters*
  the embodiment on it, folds the embodiment's ``prompt_addendum`` (and, with vision on, the
  hand-signs section) into the persona (an inline-prompt variant of the WICA config — see
  ``_seeded_wica_config``), ``Wica.init``s the agent and registers the ``speech_input`` entry,
  registers the embodiment's own inputs (``embodiment.inputs()``, each with a guarded ``deliver``),
  builds the ASR bridge over ``embodiment.mic`` and the gesture input over ``embodiment.camera``.
  Its ``asr_engine_factory=`` / ``gesture_models=`` kwargs are test seams for injecting fakes.
- ``build_ui(system)`` — the Gradio page (in [app_ui.py](app_ui.py)); it owns the contrib presenters
  (``TranscriptLog`` / ``ReactionLog``, subscribed to the agent's Events in their constructors, so
  built before ``start()``) and returns the page.
- ``wire(system)`` — Gradio-free: sets the embodiment's ``voice`` as the output Command on the
  agent (the model speaks it as a ``<say>`` tag in its text), registers the dictation Commands and
  each of ``embodiment.commands()``.
- ``run_app(description, load)`` — the entry point's ``main()`` is this call: parse ``--config``,
  ``load`` it into ``(AppConfig, Embodiment)``, build, then ``_serve`` — UI, wire, start and launch,
  all inside the one ``try`` whose ``finally`` runs ``_shutdown`` (isolated, time-bounded steps; the
  bridge and the vision are stopped before the embodiment exits), since the body is already
  entered by then.

``AppSystem`` is a frozen snapshot of the resolved components (loop, embodiment, wica, bridge,
gesture) and the typed-text ``submit_speech`` hatch — fully formed at construction, nothing
back-patched. The build order — embodiment → **wica → bridge → vision** — is deliberate: the
bridge's ``on_final_segment`` and the gesture callback need WICA, so building WICA *before* them
lets every reference resolve forward with no placeholder.

WICA exposes no accessor for the loop it runs on, so the app *owns* the loop and injects it into
``Wica.init(loop=…)`` — the only way to schedule the ASR engine and the embodiment's async verbs
onto the same loop the Agent runs on. Each build that can raise on an unset key is caught so the app
opens even with credentials missing and says what to set.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import threading
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from asr_engine.audio import AudioCapture, AudioFormat, AudioSource
from asr_engine.config import ASREngineConfig, AudioSourceConfig
from asr_engine.engine import ASREngine
from wica import Content, TextPart, Wica
from wica.config import (
    ConfigError,
    MissingSecretError,
    WicaConfig,
    resolve_system_prompt,
)

from wica_interaction.app_ui import build_ui
from wica_interaction.asr_bridge import AsrBridge, DictatedPassage
from wica_interaction.config import AppConfig
from wica_interaction.embodiment import Deliver, Embodiment, Input
from wica_interaction.gesture_input import (
    GestureInput,
    GestureModels,
    hand_signs_prompt_section,
    preload_mediapipe,
    preload_transformers,
    sign_shown,
)
from wica_interaction.latency import LatencyCollector, install_tracing
from wica_interaction.mic import MutableMic

logger = logging.getLogger(__name__)

# Builds the ASR engine over the mutable mic wrapping the embodiment's mic (specs/asr-bridge.md,
# "Muting the microphone"). A seam so the lifecycle tests can hand in a fake *and* see which source
# it was given — the hand-off that decides whether the robot listens through its own
# echo-cancelled mic.
AsrEngineFactory = Callable[[ASREngineConfig, MutableMic], ASREngine]


def listens_through(config: ASREngineConfig, mic: MutableMic) -> bool:
    """Whether the engine reads *mic*: it wraps the body's mic, or the config names an input
    device, which the mic then opens itself. Otherwise (a file, with no body mic) the engine reads
    its source itself and there is nothing to mute."""
    return mic.wraps_a_source or config.audio_source.type == "input-device"


def _build_asr_engine(config: ASREngineConfig, mic: MutableMic) -> ASREngine:
    """The engine over *mic* (specs/asr-bridge.md, "Muting the microphone").

    With no body mic, *mic* opens the configured input device at each start, in the format the
    engine would have opened it at: each field of ``audio_source.audio_format`` the config sets,
    else the module's. That format is known only once the module is built, so when the config sets
    one that differs, the engine is built again over a mic declaring it, and converts as before.
    """
    if not listens_through(config, mic):
        return ASREngine(config)
    engine = ASREngine(asr_config_for(config, mic), audio_source=mic)
    if not mic.wraps_a_source:
        module = engine.module_audio_format
        asked = config.audio_source.audio_format
        device_format = AudioFormat(
            sample_rate=asked.sample_rate or module.sample_rate,
            channels=asked.channels or module.channels,
            encoding=asked.encoding or module.encoding,
        )
        device = config.audio_source.device
        mic.use(
            lambda: AudioCapture(device, asyncio.get_running_loop(), device_format),
            device_format,
        )
        if device_format != engine.audio_format:
            engine = ASREngine(asr_config_for(config, mic), audio_source=mic)
    mic.encoding = engine.audio_format.encoding
    return engine


def asr_config_for(
    config: ASREngineConfig, audio_source: AudioSource | None
) -> ASREngineConfig:
    """The engine config for the mic the body supplies (specs/asr-bridge.md, "The mic is the embodiment's").

    The engine checks ``audio_source.type`` against how it is built: a source handed to it needs
    ``"custom"``. An ``"input-device"`` block names a device, and whether the engine opens it
    itself or the body opens it and hands over what it made of it (the computer's echo canceller)
    is the body's decision, taken at ``enter()`` — so with a mic supplied, that block becomes
    ``"custom"`` here. Any other type is left as written: ``"custom"`` already fits, and a
    ``"file"`` next to a supplied mic is the engine's own error, not silently overridden.
    """
    if audio_source is None or config.audio_source.type != "input-device":
        return config
    return replace(config, audio_source=AudioSourceConfig(type="custom"))


# The inputs are transient (specs/app.md, "Inputs are transient"): each perception is a one-shot
# event the step it triggers observes, then the World clears it (a TTL reset — no trigger, a new
# id) and it is gone from every later prompt. The values are set so the coalescing window (~200 ms)
# always observes the input, and little else does: a step woken by something else — a command
# completing, a sign, the model's own `<next>` note after it spoke — never re-reads an utterance from earlier as if it were
# current, and a held sign is what the person *did*, not ambient state.
SPEECH_INPUT_TTL = timedelta(seconds=2)
HAND_GESTURE_TTL = timedelta(seconds=1)


def _speech_input(value: Any, previous: Any) -> Content:
    """Render the triggering `speech_input` entry into the prompt.

    It says what was *heard*, not who said it: the mic cannot tell the person in front of the app
    from anyone else in the room. A ``DictatedPassage`` says the dictation is over and the passage
    whole, so the model reads it as the note it asked for, not one more sentence of it. An empty
    string — an ASR final that closed on silence, delivered verbatim — is a real value, rendered as
    ``""``. ``None`` — nothing said yet, or the last utterance expired
    (`SPEECH_INPUT_TTL`) — renders **nothing**: WICA omits an entry whose serializer returns an empty
    `Content`, envelope included, so the prompt carries no `speech_input` block at all rather than
    a stale or empty one. Its person-facing counterpart (how the same entry reads in the transcript)
    is ``display_entry`` in [app_ui.py](app_ui.py)."""
    if value is None:
        return []
    if isinstance(value, DictatedPassage):
        return [
            TextPart(
                f'Dictation is over. You heard this complete dictated passage: "{value}"'
            )
        ]
    return [TextPart(f'You hear someone say: "{value}"')]


def _hand_gesture(hand: int) -> Callable[[Any, Any], Content]:
    """The `serialize_fn` of hand *hand*'s entry — present in a prompt only while the entry holds a
    sign (specs/gesture-input.md, "In the prompt"). Only a sign being *shown* triggers a step
    (`sign_shown`); ``None`` — no sign delivered yet, the hand dropped, or the sign expired
    (`HAND_GESTURE_TTL`) — renders nothing, so the entry is omitted rather than saying "no sign".
    What a sign *means* is deliberately not said here, nor in the persona (except `stop`): the agent
    reads it from the interaction. It says a gesture was *detected*, not that the person made it: the
    camera cannot tell whose hand it is."""

    def serialize(value: Any, previous: Any) -> Content:
        if value is None:
            return []
        return [TextPart(f'Hand gesture detected on hand {hand}: "{value}".')]

    return serialize


@dataclass(frozen=True)
class AppSystem:
    """A frozen snapshot of the built system: the resolved components on one app-owned loop and the
    typed-text ``submit_speech`` hatch.

    Every field is final at construction. ``embodiment`` / ``wica`` / ``bridge`` / ``gesture`` are
    ``None`` when that component failed to build (its reason is captured in ``missing``); the UI
    still opens and the surviving paths still work — notably typed text, which reaches the agent
    whenever ``wica`` is running, needing neither ASR nor a body. ``build_system`` *enters* the
    embodiment (so its voice and mic are live), but neither wires the output channel (``wire``
    does, once the UI's transcript exists) nor *starts* the agent or ASR capture (``_serve`` does),
    so a test can inspect a built-but-not-listening system. ``_shutdown`` is what tears it down
    (agent, then vision, then ASR bridge, then ``embodiment.exit()``, then the loop).
    """

    loop: asyncio.AbstractEventLoop | None
    # The launched embodiment's `display_name` — kept even when its `enter()` raised, so the page
    # still says which body it was launched for; None only when the config never loaded.
    display_name: str | None
    # The body: None when `enter()` raised (its message is in `missing`) — the agent then reasons
    # on typed text with nothing to speak, act or see through. See specs/embodiment.md.
    embodiment: Embodiment | None
    wica: Wica | None
    bridge: AsrBridge | None
    # Vision-in: the hand-sign input over the embodiment's camera; None without a `vision` config
    # section or without an embodiment. See specs/gesture-input.md.
    gesture: GestureInput | None
    missing: list[str]
    # The typed-text hatch: writes the same `speech_input` World update a closed ASR segment makes (so
    # both flow through the identical reason → say → sink path), but ignores empty/whitespace input —
    # a guard ASR finals deliberately bypass. Built in build_system.
    submit_speech: Callable[[str], None]
    # The body's own perceptions (`embodiment.inputs()`), each with the guarded `deliver` built for
    # it: registered at build, started by `_start` once the agent runs, stopped by `_shutdown` right
    # after it. Empty without a body or an agent. See specs/embodiment.md, "`inputs()` is the mirror
    # of `commands()`".
    inputs: tuple[tuple[Input, Deliver], ...] = ()
    # How the transcript labels the body's entries: key → the entry's `display_fn` (app_ui's
    # `entry_display` tries these before the app's own `display_entry`).
    input_displays: Mapping[str, Callable[[Any], str]] = field(default_factory=dict)
    # The latency view's collector (specs/latency-view.md): the spans of this run and the agent's
    # records, joined per reaction. None without an agent: there is no reaction to measure.
    latency: LatencyCollector | None = None
    # The mic the ASR engine reads, the page's handle on the mute (specs/asr-bridge.md, "Muting
    # the microphone"). None without speech-in, or when the engine reads a file.
    mic: MutableMic | None = None


def build_system(
    config: AppConfig,
    embodiment: Embodiment,
    *,
    asr_engine_factory: AsrEngineFactory = _build_asr_engine,
    gesture_models: GestureModels | None = None,
) -> AppSystem:
    """Stand up the whole system from *config* and *embodiment* — the build step of ``run_app``,
    minus the UI, the output wiring, and starting/launching.

    Owns a fresh event loop (run in a daemon thread) and injects it into ``Wica.init`` so the ASR
    engine and the embodiment's async verbs share the loop the Agent runs on. Builds in dependency
    order — embodiment → persona → wica → bridge → vision — so every component is fully formed when
    the frozen ``AppSystem`` is assembled at the end.

    The embodiment is **entered on the loop** here (the robot's daemon/connection/media session, the
    computer's audio processing and TTS engine). **Any** exception degrades to *no embodiment*: the
    banner gets ``<display_name>: <exc>`` and nothing that needs a body is built. After a successful
    enter, the per-component degrade lines the embodiment gathered (``embodiment.missing`` — a voice
    key unset, an optional dependency absent, an unreadable emotion library) join ``missing`` and the
    corresponding member degrades on its own. The persona is resolved *here*, not inside
    ``Wica.init``, so the embodiment's ``prompt_addendum`` and the hand-signs section can be appended
    to it (see ``_seeded_wica_config``). Each remaining build that can raise on an unset key
    (``Wica.init`` → ``MissingSecretError``, any other ``ConfigError`` such as an unreadable
    ``system_prompt_file``, or ``ImportError`` for a missing provider extra; ``ASREngine`` →
    ``ValueError``) is likewise caught into ``missing`` rather than crashing, so the returned system
    opens even with credentials or a body absent. ``asr_engine_factory`` / ``gesture_models`` inject
    fakes for tests; the factory is called exactly as the real build is — only with a body, over its
    ``mic``, wrapped in the mutable mic — so a test sees the source the engine was given.
    """
    loop = asyncio.new_event_loop()
    threading.Thread(
        target=loop.run_forever, name="wica-interaction-loop", daemon=True
    ).start()

    missing: list[str] = []

    # MediaPipe before the body: imported once the robot's media runs, it aborts the process on
    # Linux (see `preload_mediapipe`). Only for the shipped detector — an injected one needs none.
    vision_on = config.vision is not None and config.vision.enabled
    if vision_on and (gesture_models is None or gesture_models.detector is None):
        preload_mediapipe()
    # Transformers before any worker thread: imported on two at once (the classifier's stage and
    # the mlx-audio ASR's model load), it fails (see `preload_transformers`). Only for the shipped
    # classifier — an injected one needs none.
    if vision_on and (gesture_models is None or gesture_models.classifier is None):
        preload_transformers()

    # --- The body: entered on the app loop. Any failure is "no embodiment" — the agent still
    # builds and typed text still drives it, but nothing that needs a body is wired. The
    # per-component degrade lines the embodiment gathered inside come back in `missing` too, each
    # degrading only its own member (specs/embodiment.md, "Degradation is per component"). -------
    body: Embodiment | None = embodiment
    try:
        asyncio.run_coroutine_threadsafe(body.enter(), loop).result()
    except Exception as exc:  # noqa: BLE001 - any enter failure degrades, it never crashes
        missing.append(f"{body.display_name}: {exc}")
        body = None
    else:
        missing.extend(body.missing)

    # --- The agent, on the app-owned loop. No callables here: the output Command is set in `wire`,
    # after the UI's presenters have subscribed (build, then UI, then wire, then start). The persona is
    # resolved *here* (not inside Wica.init) so the startup sections can be appended to it: the
    # embodiment's own addendum (the robot's emotion names) and, when vision is on, the hand-signs
    # vocabulary — so a persona never describes hands it cannot see or emotions it cannot play. ---
    addenda = [body.prompt_addendum if body is not None else ""]
    vision = config.vision
    if vision is not None and vision.enabled and body is not None:
        addenda.append(hand_signs_prompt_section())

    # --- The latency view's collection, before the agent so its first spans are seen: the SDK is
    # installed once per process, and this run's collector takes the forwarding over. An exporter
    # the environment asks for and cannot be had is a banner line, never a failure. -------------
    latency = LatencyCollector()
    missing.extend(install_tracing(latency))

    wica: Wica | None = None
    try:
        wica = Wica.init(_seeded_wica_config(config.wica, addenda), loop=loop)
    except MissingSecretError as exc:
        missing.append(f"Agent: environment variable {exc.variable!r} is not set")
    except ConfigError as exc:
        # After MissingSecretError (its subclass). resolve_system_prompt (in _seeded_wica_config) reads
        # `system_prompt_file` and raises this when the file is missing/unreadable — a config typo
        # degrades to the banner, not a traceback.
        missing.append(f"Agent: {exc}")
    except ImportError as exc:
        # The configured provider's extra isn't installed (a setup gap, not a missing key). Surface
        # it in the banner rather than crashing, so the app still opens and says what to install.
        missing.append(f"Agent: {exc}")

    if wica is not None:
        latency.attach(wica)
        # A World-schema operation, so it belongs to the build (like the demo's register_world).
        # The TTL makes each utterance a one-shot observation (see SPEECH_INPUT_TTL).
        wica.world.register(
            "speech_input",
            str,
            serialize_fn=_speech_input,
            triggers_llm_call=True,
            ttl=SPEECH_INPUT_TTL,
        )

    # The two input paths into `speech_input`. `wica` is already final here (built above), so plain
    # closures capture it. world.update is guarded on a running agent (it raises while stopped, and
    # input arriving before the agent is up — or after teardown — is dropped).
    def _deliver_speech(text: str) -> None:
        # The ASR-final path: every closed segment reaches the agent verbatim, including an
        # empty/whitespace one (a passage that closed on silence), so the agent can react to the user
        # saying nothing — the react-to-silence contract in specs/asr-bridge.md.
        if wica is not None and wica.is_running:
            wica.world.update("speech_input", text)

    def submit_speech(text: str) -> None:
        # The typed-text path: an empty typed line has nothing to reply to, so it is inert. This guard
        # is the typed hatch's alone — it must not gate ASR finals.
        text = text.strip()
        if text:
            _deliver_speech(text)

    # --- The body's own inputs (specs/embodiment.md, "`inputs()` is the mirror of `commands()`"):
    # each input's entries registered as it declares them, and a `deliver` of its own that writes
    # only those keys, guarded on a running agent like the funnel above. Only with a body and an
    # agent; nothing is started here (`_start` does, once the agent runs). ----------------------
    inputs: list[tuple[Input, Deliver]] = []
    input_displays: dict[str, Callable[[Any], str]] = {}
    if body is not None and wica is not None:
        for body_input in body.inputs():
            registered = _register_input(wica, body_input)
            if isinstance(registered, str):
                missing.append(f"{body.display_name}: {registered}")
                continue
            inputs.append((body_input, registered))
            for entry in body_input.entries:
                if entry.display_fn is not None:
                    input_displays[entry.key] = entry.display_fn

    # --- Speech in: the ASR bridge, or None with a captured reason. Built after the agent, so its
    # on_final_segment callback (_deliver_speech) resolves forward with no placeholder. The engine
    # reads the embodiment's mic through the one the person can mute (which opens the configured
    # device itself when the body supplies none), so speech-in needs a body: with none, the bridge
    # stays None and typed text still drives the agent. The same without an `asr` section: no
    # recognizer was asked for, so there is no bridge and no banner line. -----------------------
    bridge: AsrBridge | None = None
    mic: MutableMic | None = None
    asr_config = config.asr_engine
    if body is not None and asr_config is not None:
        embodied = body  # bound for the closure below: `body` is not reassigned after this point
        try:
            wrapper = MutableMic(body.mic)
            asr = asr_engine_factory(asr_config, wrapper)
            bridge = AsrBridge(
                asr,
                on_final_segment=_deliver_speech,
                mic_error=lambda: embodied.mic_error,
                # The engine keeps its trigger words private; `start_dictation`'s reply names them.
                trigger_words=asr_config.segmentation.trigger_words,
                # The person speaking, for the latency timeline's You row.
                on_speech=latency.speech if wica is not None else None,
            )
            if listens_through(asr_config, wrapper):
                mic = wrapper
        except (ValueError, ImportError) as exc:
            missing.append(f"ASR: {exc}")

    # --- Vision in: the hand-sign input over the embodiment's camera, only with `vision.enabled`
    # and a body (no embodiment ⇒ no camera) and an agent (there is nothing else to deliver to). The
    # World entries are registered only then, so a vision-less run never tells the model about hands
    # it cannot see. Construction loads no model and opens no camera (both happen on start()), so a
    # failure here is a programming/config error — still a banner line, never a crash. -----------
    gesture: GestureInput | None = None
    if vision is not None and vision.enabled and body is not None and wica is not None:
        world = wica.world

        def _deliver_gesture(hand: int, value: str | None) -> None:
            # Per-hand change-only deliveries from the watcher thread; the entries' trigger predicate
            # keeps only a sign being shown waking the agent. Dropped while the agent is not running.
            if wica is not None and wica.is_running:
                world.update(f"hand_gesture_{hand}", value)

        try:
            # One entry per hand the pipeline can publish, so two hands are two states the agent
            # reads side by side rather than one merged signal. Coalescing is *not* bypassed: two
            # hands changing on the same frame then make one reasoning step, not two. The TTL makes
            # a sign a one-shot observation too (see HAND_GESTURE_TTL); a sign the hand keeps
            # holding is not re-delivered (GestureInput delivers changes only), so it is gone from
            # the prompt until the hand changes.
            for hand in range(1, vision.max_hands + 1):
                world.register(
                    f"hand_gesture_{hand}",
                    str,
                    serialize_fn=_hand_gesture(hand),
                    triggers_llm_call=True,
                    trigger_condition_fn=sign_shown,
                    ttl=HAND_GESTURE_TTL,
                )
            gesture = GestureInput(
                body.camera(fps=vision.fps),
                on_gesture=_deliver_gesture,
                threshold=vision.threshold,
                fps=vision.fps,
                max_hands=vision.max_hands,
                hold_s=vision.hold_s,
                release_hold_s=vision.release_hold_s,
                device=vision.device,
                models=gesture_models,
            )
        except Exception as exc:  # noqa: BLE001 - vision degrades to a banner line, never a crash
            missing.append(f"Vision: {exc}")
            gesture = None

    return AppSystem(
        loop=loop,
        display_name=embodiment.display_name,
        embodiment=body,
        wica=wica,
        bridge=bridge,
        gesture=gesture,
        missing=missing,
        submit_speech=submit_speech,
        inputs=tuple(inputs),
        input_displays=input_displays,
        latency=latency if wica is not None else None,
        mic=mic,
    )


def _register_input(wica: Wica, body_input: Input) -> Deliver | str:
    """Register *body_input*'s entries in *wica*'s World and build its ``deliver``; or, when the
    World refuses one of them (a key already held, an invalid key), unregister the ones this input
    already registered and return why, for the banner — the input is then dropped, the rest of the
    app up.

    ``deliver(key, value)`` writes ``world.update(key, value)`` for the input's own keys only (any
    other is logged and dropped: an input writes what it declared) and only while the agent runs
    (``world.update`` raises while stopped; a perception before start or after teardown is
    dropped, as speech and signs are)."""
    world = wica.world
    entries = tuple(body_input.entries)
    done: list[str] = []
    try:
        for entry in entries:
            world.register(
                entry.key,
                entry.type,
                serialize_fn=entry.serialize_fn,
                triggers_llm_call=entry.triggers_llm_call,
                trigger_condition_fn=entry.trigger_condition_fn,
                ttl=entry.ttl,
            )
            done.append(entry.key)
    except ValueError as exc:
        for key in done:
            world.unregister(key)
        return str(exc)
    keys = frozenset(done)

    def deliver(key: str, value: Any) -> None:
        if key not in keys:
            logger.warning(
                "an input delivered %r, which it did not declare; dropped", key
            )
            return
        if wica.is_running:
            world.update(key, value)

    return deliver


def _seeded_wica_config(config: WicaConfig, addenda: Sequence[str]) -> WicaConfig:
    """The WICA config `Wica.init` gets: *config* with its persona resolved here and the non-empty
    *addenda* appended — as an inline `system_prompt` (the `system_prompt_file` cleared, since the
    two are exclusive). WICA's `resolve_system_prompt` prefers the inline form, so the seeded text is
    what its prompt composition sees, verbatim. The prompt-file read happens here, so an unreadable
    file raises `ConfigError` from this call (the caller degrades it the same way it always did).
    See specs/app.md, build step 3."""
    persona = resolve_system_prompt(config.agent) + "".join(a for a in addenda if a)
    return replace(
        config,
        agent=replace(config.agent, system_prompt=persona, system_prompt_file=None),
    )


def wire(system: AppSystem) -> None:
    """Wire the output channel and the Commands onto the agent — before ``start()``. Gradio-free.

    The embodiment's ``voice`` becomes the output Command: the model speaks by writing a ``<say>``
    tag in its text, and setting it recomposes the system prompt to teach that tag, which is why it
    precedes ``start()``. The model's text outside the tag is private: the transcript shows it (💭)
    from the agent's Events, with nothing wired here. The dictation Commands and each of the
    embodiment's action Commands are registered. Each is wired only when its component was built. A
    no-op without an agent — there is nothing to wire into, and the banner already says why."""
    wica = system.wica
    if wica is None:
        return
    embodiment = system.embodiment
    if embodiment is not None and embodiment.voice is not None:
        wica.set_output_command(embodiment.voice)
    if system.bridge is not None:
        wica.register_command(system.bridge.start_dictation)
        wica.register_command(system.bridge.stop_dictation)
    # The body's own action Commands (the robot's emotion + motors; none on the computer), over
    # whatever the embodiment acts through. Only with a body — the agent still speaks and reasons
    # without one.
    if embodiment is not None:
        for command in embodiment.commands():
            wica.register_command(command)
    # What the latency view takes as each Command's effect start: the body's declarations, and the
    # output Command's name (its tail is the Voice lane). After the Commands, so every name exists.
    if system.latency is not None:
        system.latency.set_effects(
            embodiment.effects() if embodiment is not None else {},
            output_command=wica.agent.output_command_name,
        )


def _start(system: AppSystem) -> None:
    """Start the agent (if built), then — only with it, there being nothing else to consume them —
    the ASR bridge, the gesture input and the body's own inputs."""
    if system.wica is not None:
        system.wica.start()
        if system.bridge is not None and system.loop is not None:
            asyncio.run_coroutine_threadsafe(
                system.bridge.start(), system.loop
            ).result()
        if system.gesture is not None:
            # Threads, not a coroutine: the camera source hops to the loop itself per poll.
            system.gesture.start()
        if system.loop is not None:
            for body_input, deliver in system.inputs:
                # After the agent: a producer may deliver at once (what it already perceives). One
                # that fails to start is logged and stays silent; the app, and the next input, go on.
                try:
                    asyncio.run_coroutine_threadsafe(
                        body_input.start(deliver), system.loop
                    ).result()
                except Exception:
                    logger.exception("an embodiment input failed to start")


def _degraded_system(message: str) -> AppSystem:
    """A do-nothing system that only carries a banner message (e.g. a config that failed to load)."""
    return AppSystem(
        loop=None,
        display_name=None,
        embodiment=None,
        wica=None,
        bridge=None,
        gesture=None,
        missing=[message],
        submit_speech=lambda _text: None,
    )


# Per-step bound on each teardown coroutine, so a hung provider connection or media session cannot
# wedge exit.
_SHUTDOWN_TIMEOUT_S = 5.0


def _run_on_loop(
    loop: asyncio.AbstractEventLoop, coro: Coroutine[Any, Any, Any], *, step: str
) -> None:
    """Run one teardown coroutine on *loop*, bounded by ``_SHUTDOWN_TIMEOUT_S``; log and swallow any
    failure (or timeout — the coroutine is then cancelled) so the next teardown step still runs."""
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
        future.result(_SHUTDOWN_TIMEOUT_S)
    except (
        Exception
    ):  # one teardown step must not abort the rest (a timeout lands here too)
        future.cancel()
        logger.exception("teardown step %r failed", step)


def _shutdown(system: AppSystem) -> None:
    """Tear the system down in dependency order: the agent, then the body's inputs, then vision, then
    ASR capture, then the embodiment, then the loop. Vision and the bridge are stopped *before* the embodiment exits so the
    camera poll is joined and the mic pump cancelled while the body is still live, rather than
    polling a closed session.

    Runs on the Gradio thread once ``launch()`` returns (never from a sink, Command, or Event
    subscriber — those run on the loop). Each step is isolated (and each loop hop time-bounded): a
    step that raises or hangs is logged and the rest still run, so one failure cannot strand the
    body's session or the loop thread."""
    loop = system.loop
    if system.wica is not None:
        try:
            system.wica.close()
        except Exception:  # one teardown step must not abort the rest
            logger.exception("teardown step 'wica.close' failed")
    # The body's inputs right after the agent, before anything the body owns stops: a producer reads
    # from the body (the people the robot sees and its head tracking), which its exit resets.
    if loop is not None:
        for body_input, _deliver in system.inputs:
            _run_on_loop(loop, body_input.stop(), step="input.stop")
    # Vision before the embodiment exits: its camera source may poll the body on the loop, so it
    # must be joined while that session is still open (the same reason the bridge precedes it).
    # A synchronous join, not a loop hop — the pipeline is threads.
    if system.gesture is not None:
        try:
            system.gesture.stop()
        except Exception:  # one teardown step must not abort the rest
            logger.exception("teardown step 'gesture.stop' failed")
    # Only a running bridge is stopped — one can be built but never started (no agent ⇒ _start
    # skipped it), and this keeps teardown off ASREngine.stop()'s behavior on a never-started engine.
    bridge = system.bridge
    if bridge is not None and loop is not None and bridge.status()["running"]:
        _run_on_loop(loop, bridge.stop(), step="asr.stop")
    if system.embodiment is not None and loop is not None:
        # Release the body (a media session, a robot connection, …) on the loop before it stops.
        _run_on_loop(loop, system.embodiment.exit(), step="embodiment.exit")
    if loop is not None:
        loop.call_soon_threadsafe(loop.stop)


def _serve(system: AppSystem) -> None:
    """Everything after the build — UI → wire → start → launch — tearing down whatever happens.

    All four sit *inside* the ``try``: ``build_system`` has already entered the embodiment (a robot
    session, a daemon the bridge spawned), so a raise anywhere from here on — the page failing to
    build, ``wire`` rejecting a Command name, ``wica.start()`` / ``asr_bridge.start()`` — must still
    exit it and stop the loop. The UI owns the presenters, which subscribe to the agent's Events
    as they are built, so it comes before start; everything is wired before start."""
    try:
        page = build_ui(system)
        wire(system)
        _start(system)
        page.launch()
    finally:
        _shutdown(system)


def run_app(
    *, description: str, load: Callable[[str], tuple[AppConfig, Embodiment]]
) -> None:
    """The whole app, from the command line: the entry point's ``main()`` is one call to this.

    *description* is the argparse description; *load* reads a config path into the shared
    ``AppConfig`` plus the embodiment the file describes, built from that body's own sections
    (no I/O in its constructor — ``build_system`` enters it). A ``ValueError`` from *load* — a
    missing, malformed, or wrongly-sectioned file — opens the UI with the message in the banner
    rather than a traceback.
    """
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("wica").setLevel(logging.INFO)

    parser = argparse.ArgumentParser(description=description)
    # Required, with no default: the committed example configs are templates to copy and adapt, not
    # configs anyone should run unmodified — argparse exits with usage guidance instead of silently
    # loading one.
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the composed app config JSON (copy the example config to start).",
    )
    args = parser.parse_args()

    try:
        app_config, embodiment = load(args.config)
    except ValueError as exc:
        # A malformed/missing config still opens the UI with an explanation rather than a traceback.
        system = _degraded_system(str(exc))
    else:
        system = build_system(app_config, embodiment)
    # build → UI → wire → start → launch → close; everything after the build is `_serve`'s, under
    # the one `finally` that tears the entered body down.
    _serve(system)
