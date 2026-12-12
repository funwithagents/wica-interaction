"""The app's wiring + lifecycle, written against an embodiment and its capabilities.

Stands up the WICA agent around whatever [Embodiment](embodiment.py) the entry point hands it — the
computer it runs on, a Reachy Mini — and the [capabilities](capability.py) the config activates, on
one app-owned event loop. Each capability is data: its World entries, Commands, output, instructions,
guards, effects and producer are registered here, in the order ``activated`` gives (the body's
first, then the app's), without
this module knowing what any of them is. The Gradio presentation layer (the page, the presenters it
owns, the live views) lives in [app_ui.py](app_ui.py). See specs/app.md and specs/capability.md.

The composition follows WICA's conversation demo — **build → UI → wire → start → launch → close**:

- ``build_system(config, embodiment)`` — pure build, no Gradio, no wiring: owns the loop, *enters*
  the embodiment on it, builds the capabilities (the body's, then each top-level one through its
  type, then the page), ``Wica.init``s the agent, registers every capability's entries, each with
  a guarded ``deliver``, and adds its instructions as a prompt section of its own.
- ``build_ui(system)`` — the Gradio page (in [app_ui.py](app_ui.py)).
- ``wire(system)`` — Gradio-free: sets the one output Command, registers every capability's
  Commands and guards, and hands their effects to the latency view.
- ``run_app(description, load)`` — parse ``--config``, ``load`` it, build, then ``_serve`` — UI,
  wire, start and launch, all inside the one ``try`` whose ``finally`` runs ``_shutdown``.

WICA exposes no accessor for the loop it runs on, so the app *owns* the loop and injects it into
``Wica.init(loop=…)``. Each build that can raise on an unset key is caught so the app opens even with
credentials missing and says what to set.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import threading
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from wica import Wica
from wica.config import (
    ConfigError,
    MissingSecretError,
)

from wica_interaction.app_ui import build_ui
from wica_interaction.capability import (
    BuildContext,
    Capability,
    CapabilityType,
    Deliver,
)
from wica_interaction.config import AppConfig
from wica_interaction.embodiment import Embodiment
from wica_interaction.gesture_input import (
    GestureInput,
    GestureModels,
    preload_mediapipe,
    preload_transformers,
)
from wica_interaction.hearing import AsrEngineFactory, HearingState, build_asr_engine
from wica_interaction.latency import LatencyCollector, install_tracing
from wica_interaction.page import TypedText, build_page

if TYPE_CHECKING:
    from wica_interaction.asr_bridge import AsrBridge
    from wica_interaction.mic import MutableMic

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Built:
    """One capability the system holds: the record, and the ``deliver`` its producer writes
    through (``None`` without an agent: nothing to deliver to)."""

    capability: Capability
    deliver: Deliver | None


@dataclass(frozen=True)
class AppSystem:
    """A frozen snapshot of the built system: the resolved components on one app-owned loop.

    Every field is final at construction. ``embodiment`` / ``wica`` are ``None`` when that
    component failed to build (its reason is captured in ``missing``); the UI still opens and the
    surviving paths still work — notably typed text, which reaches the agent whenever ``wica`` is
    running. ``build_system`` *enters* the embodiment, but neither wires the output (``wire`` does)
    nor *starts* the agent or any producer (``_serve`` does), so a test can inspect a
    built-but-not-listening system. ``_shutdown`` is what tears it down."""

    loop: asyncio.AbstractEventLoop | None
    # The launched embodiment's `display_name` — kept even when its `enter()` raised, so the page
    # still says which body it was launched for; None only when the config never loaded.
    display_name: str | None
    # The body: None when `enter()` raised (its message is in `missing`).
    embodiment: Embodiment | None
    wica: Wica | None
    missing: list[str]
    # The built capabilities: the body's, then the app's, each in the order `activated` gives;
    # the page last.
    capabilities: tuple[Built, ...] = ()
    # How the transcript labels the capabilities' entries: key → the entry's `display_fn`.
    input_displays: Mapping[str, Callable[[Any], str]] = field(default_factory=dict)
    # The latency view's collector (specs/latency-view.md); None without an agent.
    latency: LatencyCollector | None = None
    # What the page reads of the app's own capabilities: the `hearing` bridge and the mic the
    # person can mute (None without `hearing`, the mic also when the engine reads a file), and the
    # `hand_signs` gesture input.
    bridge: AsrBridge | None = None
    mic: MutableMic | None = None
    gesture: GestureInput | None = None
    # The typed-text box's producer (the `page` capability's state).
    typed: TypedText | None = None

    def submit_text(self, text: str) -> None:
        """The typed-text hatch: writes ``typed_input``, stripped; an empty line is ignored, and a
        line is dropped while the agent is not running."""
        if self.typed is not None:
            self.typed.submit(text)

    @property
    def output(self) -> Any:
        """The output Command: the first capability's that carries one."""
        return next(
            (b.capability.output for b in self.capabilities if b.capability.output),
            None,
        )


def build_system(
    config: AppConfig,
    embodiment: Embodiment,
    *,
    asr_engine_factory: AsrEngineFactory = build_asr_engine,
    gesture_models: GestureModels | None = None,
) -> AppSystem:
    """Stand up the whole system from *config* and *embodiment* — the build step of ``run_app``,
    minus the UI, the output wiring, and starting.

    Owns a fresh event loop (run in a daemon thread) and injects it into ``Wica.init``. The
    embodiment is **entered on the loop** here; **any** exception degrades to *no embodiment* (the
    banner gets ``<display_name>: <exc>``, and nothing that needs a body is built). Then the
    capabilities, in the order ``activated`` gives (specs/capability.md, "Lifecycle"): the
    body's from ``embodiment.capabilities()``, then each definition through its type's ``build`` —
    a raise is a ``<name>: …`` banner line — then the page. Each one's entries are registered after
    ``Wica.init``, then its instructions added as a prompt section of its own.
    ``asr_engine_factory`` / ``gesture_models`` are test seams for the app's own two types.
    """
    loop = asyncio.new_event_loop()
    threading.Thread(
        target=loop.run_forever, name="wica-interaction-loop", daemon=True
    ).start()

    missing: list[str] = []

    # MediaPipe before the body, Transformers before any worker thread (specs/gesture-input.md,
    # "The `hand_signs` capability"). Only for the shipped models — injected ones need none.
    hand_signs_on = any(d.type.type_name == "hand_signs" for d in config.capabilities)
    if hand_signs_on and (gesture_models is None or gesture_models.detector is None):
        preload_mediapipe()
    if hand_signs_on and (gesture_models is None or gesture_models.classifier is None):
        preload_transformers()

    # --- The body: entered on the app loop. Any failure is "no embodiment". -----------------
    body: Embodiment | None = embodiment
    try:
        asyncio.run_coroutine_threadsafe(body.enter(), loop).result()
    except Exception as exc:  # noqa: BLE001 - any enter failure degrades, it never crashes
        missing.append(f"{body.display_name}: {exc}")
        body = None
    else:
        missing.extend(body.missing)

    # --- The latency view's collection, before the agent so its first spans are seen. --------
    latency = LatencyCollector()
    missing.extend(install_tracing(latency))

    # --- The capabilities: the body's, then the app's, then the page. -----------------------
    capabilities = _build_capabilities(
        config,
        body,
        loop=loop,
        latency=latency,
        asr_engine_factory=asr_engine_factory,
        gesture_models=gesture_models,
        missing=missing,
    )

    # --- The agent: its persona, read here; the capabilities' sections added below. ---------
    wica: Wica | None = None
    try:
        persona = _read_persona(config.persona_file)
        wica = Wica.init(config.wica, loop=loop)
        wica.set_persona_prompt(persona)
    except MissingSecretError as exc:
        missing.append(f"Agent: environment variable {exc.variable!r} is not set")
    except ConfigError as exc:
        # After MissingSecretError (its subclass); an unreadable persona file lands here too.
        missing.append(f"Agent: {exc}")
    except ImportError as exc:
        # The configured provider's extra isn't installed: say what to install.
        missing.append(f"Agent: {exc}")

    built: list[Built] = []
    displays: dict[str, Callable[[Any], str]] = {}
    if wica is not None:
        latency.attach(wica)
        for section, capability in capabilities:
            registered = _register_entries(wica, capability)
            if isinstance(registered, str):
                missing.append(f"{capability.name}: {registered}")
                continue
            built.append(Built(capability, registered))
            # Its instructions are a prompt section of its own, added only once it is in: a
            # capability the World refused teaches the model nothing.
            if capability.instructions.strip():
                wica.add_prompt_section(section, capability.instructions)
            for entry in capability.entries:
                if entry.display_fn is not None:
                    displays[entry.key] = entry.display_fn
    else:
        built = [Built(capability, None) for _, capability in capabilities]

    def state_of(kind: type) -> Any:
        return next(
            (b.capability.state for b in built if isinstance(b.capability.state, kind)),
            None,
        )

    hearing: HearingState | None = state_of(HearingState)
    return AppSystem(
        loop=loop,
        display_name=embodiment.display_name,
        embodiment=body,
        wica=wica,
        missing=missing,
        capabilities=tuple(built),
        input_displays=displays,
        latency=latency if wica is not None else None,
        bridge=hearing.bridge if hearing is not None else None,
        mic=hearing.mic if hearing is not None else None,
        gesture=state_of(GestureInput),
        typed=state_of(TypedText),
    )


def _build_capabilities(
    config: AppConfig,
    body: Embodiment | None,
    *,
    loop: asyncio.AbstractEventLoop,
    latency: LatencyCollector,
    asr_engine_factory: AsrEngineFactory,
    gesture_models: GestureModels | None,
    missing: list[str],
) -> list[tuple[str, Capability]]:
    """The activated capabilities, in order, each with the name of its prompt section: the body's
    (``config.body.capabilities``, taken from what it provides, their sections named after the
    body, since a definition may share a capability's name), then each activated definition built
    through its type; then the ``requires`` check, the one output, and the page
    (specs/capability.md, "Lifecycle")."""
    provided = {c.name: c for c in body.capabilities()} if body is not None else {}
    # A body capability the body did not provide degraded inside it: its line is in `missing`.
    built: list[tuple[str, Capability]] = [
        (f"{config.body.name}.{name}", provided[name])
        for name in config.body.capabilities
        if name in provided
    ]
    # Without a body, nothing is built over it (its line is in `missing` already).
    for definition in config.capabilities:
        if body is None:
            break
        name = definition.name
        capability_type: CapabilityType = definition.type
        context = BuildContext(
            embodiment=body,
            loop=loop,
            latency=latency,
            base_dir=config.base_dir,
            asr_engine_factory=asr_engine_factory,
            gesture_models=gesture_models,
        )
        try:
            built.append(
                (name, capability_type.build(name, definition.settings, context))
            )
        except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
            missing.append(f"{name}: {exc}")
    names = {c.name for _, c in built}
    kept: list[tuple[str, Capability]] = []
    for section, capability in built:
        absent = [r for r in capability.requires if r not in names]
        if absent:
            missing.append(f"{capability.name}: needs {', '.join(absent)}")
            continue
        kept.append((section, capability))
    outputs = [i for i, (_, c) in enumerate(kept) if c.output is not None]
    for index in outputs[1:]:
        section, extra = kept[index]
        first = kept[outputs[0]][1].name
        missing.append(
            f"{extra.name}: a second output; {first!r} is the voice, "
            f"{extra.name!r}'s output is not used"
        )
        kept[index] = (section, replace(extra, output=None))
    kept.append(("page", build_page(has_output=bool(outputs))))
    return kept


def _read_persona(path: str | None) -> str:
    """The persona file's text, ``""`` without one; an unreadable file is a ``ConfigError``
    naming it, the agent's degrade (specs/app.md, "Wiring and lifecycle")."""
    if path is None:
        return ""
    try:
        with open(path, encoding="utf-8") as file:
            return file.read()
    except OSError as exc:
        raise ConfigError(f"could not read persona file {path}: {exc}") from exc


def _register_entries(wica: Wica, capability: Capability) -> Deliver | str:
    """Register *capability*'s entries in *wica*'s World and build its ``deliver``; or, when the
    World refuses one of them (a key already held, an invalid key), unregister the ones already
    registered and return why, for the banner — the capability is then dropped, the rest of the app
    up.

    ``deliver(key, value)`` writes ``world.update(key, value)`` for the capability's own keys only
    (any other is logged and dropped) and only while the agent runs (``world.update`` raises while
    stopped; a perception before start or after teardown is dropped)."""
    world = wica.world
    done: list[str] = []
    try:
        for entry in capability.entries:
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
                "capability %r delivered %r, which it did not declare; dropped",
                capability.name,
                key,
            )
            return
        if wica.is_running:
            world.update(key, value)

    return deliver


def wire(system: AppSystem) -> None:
    """Wire the output and the Commands onto the agent — before ``start()``. Gradio-free.

    The one output Command (the body's voice, or the page's text-only ``say``) is set: the model
    speaks by writing its tag, and setting it recomposes the system prompt, which is why it
    precedes ``start()``. Then every capability's Commands and guards, in order, and their effects
    for the latency view. A no-op without an agent."""
    wica = system.wica
    if wica is None:
        return
    output = system.output
    if output is not None:
        wica.set_output_command(output)
    effects: dict[str, Any] = {}
    for item in system.capabilities:
        capability = item.capability
        for command in capability.commands:
            wica.register_command(command)
        for i, guard in enumerate(capability.guards):
            wica.add_response_guard(guard, name=f"{capability.name}:{i}")
        effects.update(capability.effects)
    if system.latency is not None:
        system.latency.set_effects(
            effects, output_command=wica.agent.output_command_name
        )


def _start(system: AppSystem) -> None:
    """Start the agent (if built), then — only with it, there being nothing else to consume what
    they deliver — each capability's producer, in order. One that fails to start is logged and stays
    silent; the app, and the next producer, go on."""
    if system.wica is None or system.loop is None:
        return
    system.wica.start()
    for item in system.capabilities:
        producer = item.capability.producer
        if producer is None or item.deliver is None:
            continue
        try:
            asyncio.run_coroutine_threadsafe(
                producer.start(item.deliver), system.loop
            ).result()
        except Exception:
            logger.exception("capability %r failed to start", item.capability.name)


def _degraded_system(message: str) -> AppSystem:
    """A do-nothing system that only carries a banner message (e.g. a config that failed to load)."""
    return AppSystem(
        loop=None,
        display_name=None,
        embodiment=None,
        wica=None,
        missing=[message],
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
    """Tear the system down in dependency order: the agent, then each capability's producer in
    reverse order, then the embodiment, then the loop. The producers stop *before* the embodiment
    exits, so the camera stages are joined and the mic pump cancelled while the body is still live.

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
    if loop is not None:
        for item in reversed(system.capabilities):
            producer = item.capability.producer
            if producer is not None and item.deliver is not None:
                _run_on_loop(loop, producer.stop(), step=f"{item.capability.name}.stop")
    if system.embodiment is not None and loop is not None:
        # Release the body (a media session, a robot connection, …) on the loop before it stops.
        _run_on_loop(loop, system.embodiment.exit(), step="embodiment.exit")
    if loop is not None:
        loop.call_soon_threadsafe(loop.stop)


def _serve(system: AppSystem) -> None:
    """Everything after the build — UI → wire → start → launch — tearing down whatever happens.

    All four sit *inside* the ``try``: ``build_system`` has already entered the embodiment (a robot
    session, a daemon the bridge spawned), so a raise anywhere from here on — the page failing to
    build, ``wire`` rejecting a Command name, ``wica.start()`` / a producer's start — must still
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
