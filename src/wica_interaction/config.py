"""The one config file the app is stood up from (specs/configuration.md).

A JSON object with one key per section. Each section holds exactly the document its owner's loader
expects and is handed to that loader's ``from_dict``, so field-level validation and defaults are
the owner's; ``vision`` is the one shared schema the app owns itself (`vision-modules` has no
config document). This module owns what spans sections: which may appear, which **body** they
describe (``body_of``: a robot's section selects that robot, a file with none is the computer),
the rules across them (``config_problems``), and the shared part every body is built around, the
``AppConfig`` the lifecycle (system.py) takes. ``load_config`` then hands the body's own sections
to that body's package, imported only then: a config for one body needs only that body's extra.
"""

from __future__ import annotations

import importlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from asr_engine.config import ASREngineConfig
from wica.config import WicaConfig

if TYPE_CHECKING:
    from wica_interaction.computer.config import ComputerConfig
    from wica_interaction.reachy.config import ReachyConfig

# The top-level keys a config may carry whatever its body.
SHARED_SECTIONS = frozenset({"wica", "asr", "vision"})

_REQUIRED_SECTIONS = ("wica",)


@dataclass(frozen=True)
class Body:
    """One body the app can run in: what a config says to select it and what it takes to build.

    ``section`` is the top-level key whose presence selects the body (``None``: the body of a file
    naming no robot); ``sections`` are the keys only this body reads; ``extra`` is the extra of this
    project that installs its package; ``config_module`` exposes ``from_data(data, app, *, path)``,
    which turns the body's own sections into its config object."""

    name: str
    section: str | None
    sections: frozenset[str]
    extra: str
    config_module: str
    reason: str  # why another body's sections do not apply here, for the error


COMPUTER = Body(
    name="computer",
    section=None,
    sections=frozenset({"tts", "audio_processing", "camera"}),
    extra="computer",
    config_module="wica_interaction.computer.config",
    reason="",
)
# The robots, each selected by its own section. A file holds at most one.
ROBOTS: tuple[Body, ...] = (
    Body(
        name="reachy",
        section="reachy",
        sections=frozenset({"reachy"}),
        extra="reachy",
        config_module="wica_interaction.reachy.config",
        reason="the robot has its own voice, microphone and camera, set in its section",
    ),
)
BODIES: tuple[Body, ...] = (COMPUTER, *ROBOTS)

# Every top-level key a config file may carry. Absent and ``null`` both mean off.
SECTIONS = SHARED_SECTIONS.union(*(body.sections for body in BODIES))

_VISION_KEYS = frozenset(
    {"enabled", "threshold", "fps", "max_hands", "hold_s", "release_hold_s", "device"}
)


@dataclass(frozen=True)
class VisionConfig:
    """The optional `vision` section: the hand-sign input over the embodiment's camera (see
    specs/gesture-input.md). `vision-modules` has no config loader of its own, so this is the app's
    own small schema — its defaults are the library's (threshold 0.55, two hands) and the app's
    (10 fps for the camera poll, hand stage, and classifier alike; a 0.3 s hold before a sign
    counts and a 0.5 s one before it counts as gone; `device` None lets the classifier pick mps → cuda → cpu). `enabled` is the switch, off by default: the section can stay in the file
    (tuned) with vision off, and flipping it on is a one-key edit."""

    enabled: bool = False
    threshold: float = 0.55
    fps: float = 10.0
    max_hands: int = 2
    hold_s: float = 0.3
    release_hold_s: float = 0.5
    device: str | None = None

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> VisionConfig:
        if not isinstance(data, dict):
            # ValueError (not TypeError) keeps one uniform error surface for a malformed file.
            message = f"config file {path!r}: section 'vision' must be an object"
            raise ValueError(message)  # noqa: TRY004
        unknown = sorted(set(data) - _VISION_KEYS)
        if unknown:
            raise ValueError(
                f"config file {path!r}: section 'vision' has unknown key(s): "
                f"{', '.join(repr(k) for k in unknown)}"
            )
        enabled = data.get("enabled", cls.enabled)
        threshold = data.get("threshold", cls.threshold)
        fps = data.get("fps", cls.fps)
        max_hands = data.get("max_hands", cls.max_hands)
        hold_s = data.get("hold_s", cls.hold_s)
        release_hold_s = data.get("release_hold_s", cls.release_hold_s)
        device = data.get("device", cls.device)
        if not isinstance(enabled, bool):
            message = f"config file {path!r}: vision.enabled must be a boolean"
            raise ValueError(message)  # noqa: TRY004
        if not _is_number(threshold) or not 0.0 <= threshold <= 1.0:
            raise ValueError(
                f"config file {path!r}: vision.threshold must be a number in [0, 1]"
            )
        if not _is_number(fps) or fps <= 0:
            raise ValueError(f"config file {path!r}: vision.fps must be a number > 0")
        if not _is_number(max_hands) or isinstance(max_hands, float) or max_hands < 1:
            raise ValueError(
                f"config file {path!r}: vision.max_hands must be an integer >= 1"
            )
        if not _is_number(hold_s) or hold_s < 0:
            raise ValueError(
                f"config file {path!r}: vision.hold_s must be a number >= 0"
            )
        if not _is_number(release_hold_s) or release_hold_s < 0:
            raise ValueError(
                f"config file {path!r}: vision.release_hold_s must be a number >= 0"
            )
        if device is not None and not isinstance(device, str):
            raise ValueError(
                f"config file {path!r}: vision.device must be a string or null"
            )
        return cls(
            enabled=enabled,
            threshold=float(threshold),
            fps=float(fps),
            max_hands=max_hands,
            hold_s=float(hold_s),
            release_hold_s=float(release_hold_s),
            device=device,
        )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass
class AppConfig:
    """The shared sections — what the lifecycle (system.py) is built from, whatever the embodiment.

    One live engine config per section. ``asr_engine`` is ``None`` without an `asr` section: no
    speech recognition, the person types. ``vision`` is ``None`` (or `enabled` false) without the
    hand-sign input. Each body's own config object holds this as its ``app`` field and adds its own
    sections next to it (specs/configuration.md).
    """

    wica: WicaConfig
    asr_engine: ASREngineConfig | None = None
    vision: VisionConfig | None = None


def read_config_file(path: str) -> dict[str, Any]:
    """Read and JSON-parse the config file at *path* into the raw object its loader validates.

    The first step of ``load_config``, public for a host that composes its own file from the same
    sections. Raises ``ValueError`` if it is missing, unreadable, not valid
    JSON, or not a JSON object — the one error type ``run_app`` catches to open in degraded mode.
    """
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except OSError as exc:
        raise ValueError(f"could not read config file {path!r}: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in config file {path!r}: {exc}") from exc

    if not isinstance(data, dict):
        # ValueError (not TypeError) keeps one uniform error surface for any malformed config file.
        raise ValueError(f"config file {path!r} must contain a JSON object")  # noqa: TRY004

    return data


def body_of(data: Mapping[str, Any]) -> Body:
    """The body the sections of *data* describe: the robot whose section is set, else the computer.

    With two robots' sections set, the first in ``ROBOTS``: ``config_problems`` refuses that file."""
    for robot in ROBOTS:
        if data.get(robot.section or "") is not None:
            return robot
    return COMPUTER


def config_problems(data: Mapping[str, Any]) -> list[str]:
    """What is wrong across the sections of *data*, in plain words; empty when nothing is.

    An absent and a ``null`` section are alike (off). Unknown sections are not this function's:
    ``load_config`` refuses them first."""
    on = {key for key in SECTIONS if data.get(key) is not None}
    problems: list[str] = []
    robots = [robot for robot in ROBOTS if robot.section in on]
    if len(robots) > 1:
        names = " and ".join(repr(robot.section) for robot in robots)
        problems.append(f"{names} cannot both be set: one config is one body")
    body = body_of(data)
    for other in BODIES:
        if other is body or other in robots:
            continue
        for key in sorted(other.sections & on):
            problems.append(
                f"{body.section!r} and {key!r} cannot both be set: {body.reason}"
            )
    if "audio_processing" in on and "asr" not in on:
        problems.append(
            "'audio_processing' needs 'asr': it cleans the microphone the recognizer reads"
        )
    return problems


def load_app_config(data: Mapping[str, Any], *, path: str) -> AppConfig:
    """The shared sections of an already-parsed config object, as an ``AppConfig``.

    Each is delegated to its owner's ``from_dict`` (no temp files): WICA's is located against the
    config file's own directory so a relative ``system_prompt_file`` resolves there, exactly as
    ``WicaConfig.from_json`` would. No env var or prompt file is read here — that stays deferred to
    engine build — so this loads even with credentials unset. `asr` and `vision` are optional:
    absent or ``null``, the field is ``None``.

    Raises ``ValueError`` for a missing required section; field-level errors propagate from the
    owners' loaders unchanged.
    """
    missing = [key for key in _REQUIRED_SECTIONS if data.get(key) is None]
    if missing:
        raise ValueError(
            f"config file {path!r} is missing required section(s): "
            f"{', '.join(repr(k) for k in missing)}"
        )

    return AppConfig(
        wica=WicaConfig.from_dict(data["wica"], base_dir=os.path.dirname(path)),
        asr_engine=(
            ASREngineConfig.from_dict(engine_block(data["asr"], name="asr", path=path))
            if data.get("asr") is not None
            else None
        ),
        vision=(
            VisionConfig.from_dict(data["vision"], path=path)
            if data.get("vision") is not None
            else None
        ),
    )


def load_config(path: str) -> ComputerConfig | ReachyConfig:
    """Load the config file at *path* into the config object of the body it describes.

    In order: read and parse the file, refuse an unknown section, a missing required one and a
    broken rule across sections, build the shared ``AppConfig``, then hand the body's own sections
    to its package. Raises ``ValueError`` for anything wrong with the file — and for a body whose
    extra is not installed, so the entry point has one thing to catch.
    """
    data = read_config_file(path)
    unknown = sorted(set(data) - SECTIONS)
    if unknown:
        raise ValueError(
            f"config file {path!r}: unknown section(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )
    problems = config_problems(data)
    if problems:
        raise ValueError(f"config file {path!r}: {problems[0]}")
    app = load_app_config(data, path=path)
    body = body_of(data)
    return import_body(body, body.config_module).from_data(data, app, path=path)


def import_body(body: Body, module: str) -> Any:
    """Import *module* of *body*'s package; a failed import is a ``ValueError`` naming the extra.

    The body's package imports its library at the top, so this is where a missing extra shows."""
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise ValueError(
            f"the {body.name} body needs the '{body.extra}' extra "
            f"(install wica-interaction[{body.extra}]): {exc}"
        ) from exc


def engine_block(section: Any, *, name: str, path: str) -> dict[str, Any]:
    """Return the `engine` block of an engine section, or raise a clear error about its shape.

    Public because a body's package calls it for its own engine sections (the computer's ``tts``),
    the same way this module calls it for ``asr``."""
    if not isinstance(section, dict) or "engine" not in section:
        raise ValueError(
            f"config file {path!r}: section {name!r} must be an object with an 'engine' block"
        )
    return section["engine"]
