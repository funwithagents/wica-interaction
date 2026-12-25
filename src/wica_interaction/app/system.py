"""The app's wiring + lifecycle, written against an embodiment and its capabilities.

Stands up the WICA agent around whatever [Embodiment](../embodiment.py) the entry point hands it —
the computer it runs on, a Reachy Mini — and the [capabilities](../capability.py) the config
activates, on a [Session](../session.py), the library's assembly: each capability is data, added to the session in
the order ``activated`` gives (the body's first, then the app's, the page last), which wires it
without this module knowing what any of them is. The Gradio presentation layer (the page, the
presenters it owns, the live views) lives in [ui.py](ui.py). See specs/app.md,
specs/capability.md and specs/session.md.

The composition follows WICA's conversation demo — **build → UI → start → launch → close**:

- ``build_system(config, embodiment)`` — no Gradio: ``Session.from_config``, the library's build
  (the session and its loop, the embodiment *entered* on it, the capabilities built, the agent,
  each capability added — its entries, Commands, guards, prompt section, output and effects),
  then the page's capability.
- ``build_ui(system)`` — the Gradio page (in [ui.py](ui.py)).
- ``run_app(description, load)`` — parse ``--config``, ``load`` it, build, then ``_serve`` — UI,
  start and launch, all inside the one ``try`` whose ``finally`` runs ``_shutdown``.

Each build that can raise on an unset key is caught so the app opens even with credentials missing
and says what to set.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from wica import Wica

from wica_interaction.app.logs import ENV_VAR, configure_logging
from wica_interaction.app.ui import build_ui
from wica_interaction.capabilities.page.capability import PageCapability, TypedText
from wica_interaction.config import WicaInteractionConfig, read_config_file
from wica_interaction.embodiment import Embodiment
from wica_interaction.extends import resolve_extends
from wica_interaction.latency import LatencyCollector, install_tracing
from wica_interaction.log_context import in_component
from wica_interaction.session import Added, Session
from wica_interaction.setup import check_machine

if TYPE_CHECKING:
    # The types only: importing them would need the extras of capabilities this run may not have.
    from wica_interaction.capabilities.hand_signs.capability import HandSignsCapability
    from wica_interaction.capabilities.hand_signs.gesture_input import GestureInput
    from wica_interaction.capabilities.hearing.asr_bridge import AsrBridge
    from wica_interaction.capabilities.hearing.capability import HearingCapability

logger = logging.getLogger(__name__)
# What run_app says of the run as a whole (specs/app.md, "Startup logs").
app_logger = logging.getLogger("wica_interaction.app")


def _loaded(capability: str, name: str) -> Any:
    """The class *name* of the app's *capability*, ``None`` while its module is not imported: no
    session then holds one. Asked for this way because the page looks for it at every refresh,
    on installs without its extra too."""
    module = sys.modules.get(f"wica_interaction.capabilities.{capability}.capability")
    return getattr(module, name, None)


@dataclass(frozen=True)
class AppSystem:
    """The built system: the resolved components on one app-owned loop.

    Every field is final at construction; what a switch of body can change (``bridge``,
    ``gesture``, ``can_mute``, ``input_displays``, ``body_in_use``) is a property, read from the
    session. ``embodiment`` / ``wica`` are ``None`` when that
    component failed to build (its reason is captured in ``missing``); the UI still opens and the
    surviving paths still work — notably typed text, which reaches the agent whenever ``wica`` is
    running. ``build_system`` *enters* the embodiment and wires each capability as it adds it to the
    session, but *starts* neither the agent nor any producer (``_serve`` does), so a test can inspect
    a built-but-not-listening system. ``_shutdown`` is what tears it down."""

    loop: asyncio.AbstractEventLoop | None
    # The launched embodiment's `display_name` — kept even when its `enter()` raised, so the page
    # still says which body it was launched for; the name the file gives it when the check at
    # launch blocked it, its class never loaded; None only when the config never loaded.
    display_name: str | None
    # The body: None when `enter()` raised (its message is in `missing`).
    embodiment: Embodiment | None
    wica: Wica | None
    missing: list[str]
    # The capabilities added: the body's, then the app's, each in the order `activated` gives; the
    # page last.
    capabilities: tuple[Added, ...] = ()
    # The latency view's collector (specs/latency-view.md); None without an agent.
    latency: LatencyCollector | None = None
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
    def bridge(self) -> AsrBridge | None:
        """The recognizer in use: the `hearing` that is on now, else the first held."""
        session = self.session
        kind: type[HearingCapability] | None = _loaded("hearing", "HearingCapability")
        hearing = session.find(kind) if session is not None and kind else None
        return hearing.bridge if hearing is not None else None

    @property
    def gesture(self) -> GestureInput | None:
        """The hand signs in use: the `hand_signs` that is on now, else the first held."""
        session = self.session
        kind: type[HandSignsCapability] | None = _loaded(
            "hand_signs", "HandSignsCapability"
        )
        found = session.find(kind) if session is not None and kind else None
        return found.gesture if found is not None else None

    @property
    def input_displays(self) -> Mapping[str, Callable[[Any], str]]:
        """How the transcript labels the capabilities' entries: key → the entry's
        `display_fn`."""
        return self.session.entry_labels if self.session is not None else {}

    @property
    def can_mute(self) -> bool:
        """Whether the body in use has a microphone: when the mute button is shown."""
        return self.session is not None and self.session.can_mute

    @property
    def muted(self) -> bool:
        """Whether the person muted the microphone of the body in use."""
        return self.session is not None and self.session.muted and self.can_mute

    def set_muted(self, muted: bool) -> None:
        """Mute the microphone or unmute it, for the whole app (specs/app.md, "The mute
        button")."""
        if self.session is not None:
            self.session.mute(muted)

    @property
    def body_in_use(self) -> Embodiment | None:
        """The agent's body now: the session's activated one, which a switch changes
        (specs/embodiment-switch.md, "The page"); ``embodiment`` stays the one it was launched
        with."""
        if self.session is not None and self.session.embodiment is not None:
            return self.session.embodiment
        return self.embodiment

    @property
    def body_name(self) -> str | None:
        """The display name of the agent's body now; ``display_name`` stays the launched one's."""
        body = self.body_in_use
        return body.display_name if body is not None else self.display_name

    @property
    def output(self) -> Any:
        """The output Command: the first capability's that carries one."""
        return self.session.output if self.session is not None else None


def build_system(
    config: WicaInteractionConfig,
    embodiment: Embodiment,
    *,
    blocked: Mapping[str, str] | None = None,
) -> AppSystem:
    """Stand up the whole system from *config* and *embodiment* on a ``Session`` — the build step
    of ``run_app``, minus the UI and starting.

    The build itself is the library's, ``Session.from_config`` (specs/session.md, "A session from
    a config"): the session owns a fresh event loop, each activated definition is prepared, the
    embodiment is **entered on the loop** (any exception degrades to *no embodiment*), the
    capabilities are built in the order ``activated`` gives, the agent is built and each
    capability is added, which wires it. What the app adds is its own: the latency view's
    collection, and the page's capability, last.
    """
    latency = LatencyCollector()
    # The latency view's collection, installed before the agent exists so its first spans are
    # seen.
    tracing = install_tracing(latency)
    # *blocked*: the parts the check at launch found cannot run (specs/setup.md).
    session = Session.from_config(
        config, embodiment=embodiment, latency=latency, blocked=blocked
    )
    session.missing.extend(tracing)
    # Its text-only output Command is the fallback while nothing else has a voice.
    page = PageCapability()
    session.add(page, section="page")

    wica = session.wica
    return AppSystem(
        loop=session.loop,
        display_name=embodiment.display_name
        if config.start_blocked is None
        else config.start_blocked[0],
        embodiment=session.embodiment,
        wica=wica,
        missing=session.missing,
        capabilities=session.capabilities,
        latency=latency if wica is not None else None,
        # Never started when the session refused it, so a line typed then is dropped.
        typed=page.typed,
        session=session,
    )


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


def run_machine_check(path: str, activated: str | None = None) -> dict[str, str]:
    """The check at launch (specs/setup.md): the file at *path* read and its ``extends``
    resolved, then every part through its type's setup, before any class is loaded and before any
    slow step. Each blocker is logged at ERROR and each warning at WARNING, under its part; returns
    the blocked parts, with why. A file that cannot be read checks nothing (the load says why), and
    a check that fails blocks nothing: the build finds what it finds."""
    began = time.monotonic()
    try:
        data = read_config_file(path)
        if activated is not None:
            data = {**data, "activated": read_config_file(activated)}
        base_dir = os.path.dirname(path)
        resolved = resolve_extends(data, base_dir=base_dir)
    except ValueError:
        return {}
    try:
        machine = check_machine(resolved.data, base_dir=base_dir, source=path)
    except Exception:
        app_logger.exception("The machine check failed; starting without it")
        return {}
    for part in machine.components:
        with in_component(part.component):
            if part.blocker is not None:
                app_logger.error("%s cannot start: %s", part.component, part.blocker)
            for warning in part.warnings:
                app_logger.warning("%s", warning)
    blocked = machine.blocked
    warnings = sum(len(part.warnings) for part in machine.components)
    app_logger.info(
        "Machine checked in %.1f s: %d %s blocked, %d %s",
        time.monotonic() - began,
        len(blocked),
        "part" if len(blocked) == 1 else "parts",
        warnings,
        "warning" if warnings == 1 else "warnings",
    )
    return blocked


def loaded_line(path: str, config: WicaInteractionConfig) -> str:
    """What ``run_app`` logs of a file it loaded: the starting body and how many capabilities are
    activated and held ready."""
    body = config.body
    name = body.name
    kind = config.body_type.type_name if config.body_type is not None else "computer"
    if config.start_blocked is not None:
        name, kind = config.start_blocked
    named = name if kind == name else f"{name} ({kind})"
    if config.start_blocked is not None:
        named += ", which cannot start"
    activated = len(body.capabilities) + len(config.capabilities)
    return (
        f"Loaded {path}: body {named}, "
        f"{activated} {'capability' if activated == 1 else 'capabilities'} activated, "
        f"{len(config.ready)} ready"
    )


def run_app(
    *,
    description: str,
    load: Callable[..., tuple[WicaInteractionConfig, Embodiment]],
) -> None:
    """The whole app, from the command line: the entry point's ``main()`` is one call to this.

    *description* is the argparse description; *load* reads a config path into the shared
    ``WicaInteractionConfig`` plus the embodiment the file describes, built from that body's own sections
    (no I/O in its constructor — ``build_system`` enters it). A ``ValueError`` from *load* — a
    missing, malformed, or wrongly-sectioned file — opens the UI with the message in the banner
    rather than a traceback.
    """
    parser = argparse.ArgumentParser(description=description)
    # Required, with no default: the committed example configs are templates to copy and adapt, not
    # configs anyone should run unmodified — argparse exits with usage guidance instead of silently
    # loading one.
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the composed app config JSON (copy the example config to start).",
    )
    parser.add_argument(
        "--activated",
        help="An activation file, in place of the config's 'activated' block.",
    )
    parser.add_argument(
        "--log-level",
        help="What the terminal shows: a level (DEBUG, INFO, WARNING, ERROR, CRITICAL) for the app and "
        "the libraries it drives, and <logger>=<level> items, comma-separated. Default: "
        f"the {ENV_VAR} variable, else the app's defaults.",
    )
    args = parser.parse_args()
    started = datetime.now().astimezone()
    # The option wins over the variable; a bad value is refused under the name it was given by.
    source, log_level = (
        ("--log-level", args.log_level)
        if args.log_level
        else (ENV_VAR, os.environ.get(ENV_VAR))
    )
    try:
        configure_logging(log_level)
    except ValueError as exc:
        parser.error(f"{source}: {exc}")

    # Every part through its type's setup before the file's classes are loaded: a part this
    # machine cannot run is taken out of the load, and never started (specs/setup.md).
    blocked = run_machine_check(args.config, args.activated)
    try:
        if blocked:
            app_config, embodiment = load(args.config, args.activated, blocked=blocked)
        else:
            app_config, embodiment = (
                load(args.config)
                if args.activated is None
                else load(args.config, args.activated)
            )
    except ValueError as exc:
        # A malformed/missing config still opens the UI with an explanation rather than a traceback.
        app_logger.error("%s", exc)
        system = _degraded_system(str(exc))
    else:
        # Again with the file's own settings: where each component's lines go
        # (specs/logging.md).
        folder = configure_logging(log_level, app_config.logging, started=started)
        if folder is not None:
            app_logger.info("Logging to %s", folder)
        app_logger.info("%s", loaded_line(args.config, app_config))
        for place, chain in app_config.extends.items():
            app_logger.info("%s extends %s", place, ", then ".join(chain))
        began = time.monotonic()
        system = build_system(app_config, embodiment, blocked=blocked)
        app_logger.info("Built in %.1f s", time.monotonic() - began)
    # build → UI → wire → start → launch → close; everything after the build is `_serve`'s, under
    # the one `finally` that tears the entered body down.
    _serve(system)
