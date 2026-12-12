"""The app's wiring + lifecycle, written against an embodiment and its capabilities.

Stands up the WICA agent around whatever [Embodiment](embodiment.py) the entry point hands it — the
computer it runs on, a Reachy Mini — and the [capabilities](capability.py) the config activates, on
a [Session](session.py), the library's assembly: each capability is data, added to the session in
the order ``activated`` gives (the body's first, then the app's, the page last), which wires it
without this module knowing what any of them is. The Gradio presentation layer (the page, the
presenters it owns, the live views) lives in [app_ui.py](app_ui.py). See specs/app.md,
specs/capability.md and specs/session.md.

The composition follows WICA's conversation demo — **build → UI → start → launch → close**:

- ``build_system(config, embodiment)`` — no Gradio: creates the session (its loop), *enters* the
  embodiment on it, builds the capabilities (the body's, then each top-level one through its type),
  builds the agent, then adds each capability to the session — its entries, Commands, guards,
  prompt section, output and effects — and the page.
- ``build_ui(system)`` — the Gradio page (in [app_ui.py](app_ui.py)).
- ``run_app(description, load)`` — parse ``--config``, ``load`` it, build, then ``_serve`` — UI,
  start and launch, all inside the one ``try`` whose ``finally`` runs ``_shutdown``.

Each build that can raise on an unset key is caught so the app opens even with credentials missing
and says what to set.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from wica import Wica
from wica.config import ConfigError

from wica_interaction.app_ui import build_ui
from wica_interaction.capabilities.hand_signs import HandSignsCapability
from wica_interaction.capabilities.hearing import (
    AsrEngineFactory,
    HearingCapability,
    build_asr_engine,
)
from wica_interaction.capabilities.page import PageCapability, TypedText
from wica_interaction.capability import BuildContext, Capability
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiment import Embodiment
from wica_interaction.gesture_input import (
    GestureInput,
    GestureModels,
    preload_mediapipe,
    preload_transformers,
)
from wica_interaction.latency import LatencyCollector, install_tracing
from wica_interaction.session import Added, Session

if TYPE_CHECKING:
    from wica_interaction.asr_bridge import AsrBridge
    from wica_interaction.mic import MutableMic

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppSystem:
    """A frozen snapshot of the built system: the resolved components on one app-owned loop.

    Every field is final at construction. ``embodiment`` / ``wica`` are ``None`` when that
    component failed to build (its reason is captured in ``missing``); the UI still opens and the
    surviving paths still work — notably typed text, which reaches the agent whenever ``wica`` is
    running. ``build_system`` *enters* the embodiment and wires each capability as it adds it to the
    session, but *starts* neither the agent nor any producer (``_serve`` does), so a test can inspect
    a built-but-not-listening system. ``_shutdown`` is what tears it down."""

    loop: asyncio.AbstractEventLoop | None
    # The launched embodiment's `display_name` — kept even when its `enter()` raised, so the page
    # still says which body it was launched for; None only when the config never loaded.
    display_name: str | None
    # The body: None when `enter()` raised (its message is in `missing`).
    embodiment: Embodiment | None
    wica: Wica | None
    missing: list[str]
    # The capabilities added: the body's, then the app's, each in the order `activated` gives; the
    # page last.
    capabilities: tuple[Added, ...] = ()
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
    # The session the system runs on (specs/session.md); None only for a degraded system.
    session: Session | None = None

    def submit_text(self, text: str) -> None:
        """The typed-text hatch: writes ``typed_input``, stripped; an empty line is ignored, and a
        line is dropped while the agent is not running."""
        if self.typed is not None:
            self.typed.submit(text)

    @property
    def output(self) -> Any:
        """The output Command: the first capability's that carries one."""
        return self.session.output if self.session is not None else None


def build_system(
    config: WicaInteractionConfig,
    embodiment: Embodiment,
    *,
    asr_engine_factory: AsrEngineFactory = build_asr_engine,
    gesture_models: GestureModels | None = None,
) -> AppSystem:
    """Stand up the whole system from *config* and *embodiment* on a ``Session`` — the build step
    of ``run_app``, minus the UI and starting.

    The session owns a fresh event loop (run in a daemon thread) and injects it into ``Wica.init``.
    The embodiment is **entered on the loop** here; **any** exception degrades to *no embodiment*
    (the banner gets ``<display_name>: <exc>``, and nothing that needs a body is built). Then the
    capabilities, in the order ``activated`` gives (specs/capability.md, "Lifecycle"): the body's
    from ``embodiment.capabilities()``, then each definition through its class's
    ``from_definition`` — a raise
    is a ``<name>: …`` banner line. Once the agent is built, each is added to the session, which
    wires it (specs/session.md); then the page.
    ``asr_engine_factory`` / ``gesture_models`` are test seams for the app's own two types.
    """
    latency = LatencyCollector()
    session = Session(latency=latency)

    # MediaPipe before the body, Transformers before any worker thread (specs/gesture-input.md,
    # "The `hand_signs` capability"). Only for the shipped models — injected ones need none.
    hand_signs_on = any(d.type.type_name == "hand_signs" for d in config.capabilities)
    if hand_signs_on and (gesture_models is None or gesture_models.detector is None):
        preload_mediapipe()
    if hand_signs_on and (gesture_models is None or gesture_models.classifier is None):
        preload_transformers()

    # --- The body: entered on the app loop. Any failure is "no embodiment". -----------------
    session.enter(embodiment)

    # --- The latency view's collection, before the agent so its first spans are seen. --------
    session.missing.extend(install_tracing(latency))

    # --- The capabilities: the body's, then the app's. ---------------------------------------
    capabilities = _build_capabilities(
        config,
        session,
        asr_engine_factory=asr_engine_factory,
        gesture_models=gesture_models,
    )

    # --- The agent: its persona, read here; then each capability added, which wires it. -----
    try:
        persona = _read_persona(config.persona_file)
    except ConfigError as exc:
        session.missing.append(f"Agent: {exc}")
    else:
        session.init_agent(config.wica, persona=persona)
    for section, capability in capabilities:
        session.add(capability, section=section)
    page = PageCapability(has_output=session.output is not None)
    session.add(page, section="page")

    hearing = session.find(HearingCapability)
    hand_signs = session.find(HandSignsCapability)
    wica = session.wica
    return AppSystem(
        loop=session.loop,
        display_name=embodiment.display_name,
        embodiment=session.embodiment,
        wica=wica,
        missing=session.missing,
        capabilities=session.capabilities,
        input_displays=session.entry_labels,
        latency=latency if wica is not None else None,
        bridge=hearing.bridge if hearing is not None else None,
        mic=hearing.mic if hearing is not None else None,
        gesture=hand_signs.gesture if hand_signs is not None else None,
        # Never started when the session refused it, so a line typed then is dropped.
        typed=page.typed,
        session=session,
    )


def _build_capabilities(
    config: WicaInteractionConfig,
    session: Session,
    *,
    asr_engine_factory: AsrEngineFactory,
    gesture_models: GestureModels | None,
) -> list[tuple[str, Capability]]:
    """The activated capabilities, in order, each with the name of its prompt section: the body's
    (``config.body.capabilities``, taken from what it provides, their sections named after the
    body, since a definition may share a capability's name), then each activated definition built
    through its class's ``from_definition``. The ``requires`` check and the one output are the session's, as each is
    added (specs/session.md)."""
    body = session.embodiment
    if body is None:
        # Without a body, nothing is built over it (its line is in `missing` already).
        return []
    provided = {c.name: c for c in body.capabilities()}
    # A body capability the body did not provide degraded inside it: its line is in `missing`.
    built: list[tuple[str, Capability]] = [
        (f"{config.body.name}.{name}", provided[name])
        for name in config.body.capabilities
        if name in provided
    ]
    for definition in config.capabilities:
        name = definition.name
        context = BuildContext(
            embodiment=body,
            loop=session.loop,
            latency=session.latency,
            base_dir=config.base_dir,
            asr_engine_factory=asr_engine_factory,
            gesture_models=gesture_models,
        )
        try:
            built.append(
                (
                    name,
                    definition.type.from_definition(name, definition.settings, context),
                )
            )
        except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
            session.missing.append(f"{name}: {exc}")
    return built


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


def _start(system: AppSystem) -> None:
    """Start the agent (if built), then each capability's producer, in order: the session's
    ``start``."""
    if system.session is not None:
        system.session.start()


def _degraded_system(message: str) -> AppSystem:
    """A do-nothing system that only carries a banner message (e.g. a config that failed to load)."""
    return AppSystem(
        loop=None,
        display_name=None,
        embodiment=None,
        wica=None,
        missing=[message],
    )


def _shutdown(system: AppSystem) -> None:
    """Tear the system down: the session's ``close`` — the agent, each producer in reverse order,
    the body, then the loop, each step isolated and bounded (specs/session.md). Runs on the Gradio
    thread once ``launch()`` returns, never from the loop."""
    if system.session is not None:
        system.session.close()


def _serve(system: AppSystem) -> None:
    """Everything after the build — UI → wire → start → launch — tearing down whatever happens.

    All four sit *inside* the ``try``: ``build_system`` has already entered the embodiment (a robot
    session, a daemon the bridge spawned), so a raise anywhere from here on — the page failing to
    build, ``wire`` rejecting a Command name, ``wica.start()`` / a producer's start — must still
    exit it and stop the loop. The UI owns the presenters, which subscribe to the agent's Events
    as they are built, so it comes before start; everything is wired before start."""
    try:
        page = build_ui(system)
        _start(system)
        page.launch()
    finally:
        _shutdown(system)


def run_app(
    *, description: str, load: Callable[[str], tuple[WicaInteractionConfig, Embodiment]]
) -> None:
    """The whole app, from the command line: the entry point's ``main()`` is one call to this.

    *description* is the argparse description; *load* reads a config path into the shared
    ``WicaInteractionConfig`` plus the embodiment the file describes, built from that body's own sections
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
