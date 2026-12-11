"""The one config file the app is stood up from (specs/configuration.md).

A JSON object with four keys: the agent (``wica``), the body as one named definition
(``embodiments``), the other capabilities as named definitions (``capabilities``), and what is
activated at start (``activated``). Each library's document is nested verbatim where it belongs and
handed to that library's own ``from_dict``, so field-level validation and defaults are the
library's. This module owns the shape and the rules across its parts (``config_problems``), and
``load_config``, which hands the body's definition to that body's package — imported only then, so
a config for one body needs only that body's extra — and each capability's settings to its type.
"""

from __future__ import annotations

import importlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wica.config import WicaConfig

from wica_interaction.capability import CapabilityType, ParseContext, load_types

if TYPE_CHECKING:
    from wica_interaction.computer.config import ComputerConfig
    from wica_interaction.reachy.config import ReachyConfig

# The top-level keys a config may carry.
SECTIONS = frozenset({"wica", "embodiments", "capabilities", "activated"})

# The keys of the flat shape this one replaced, and where each part went: refused with that message.
_OLD_SECTIONS = {
    "asr": "the 'hearing' capability under 'capabilities' (its microphone in the body's 'mic')",
    "vision": "the 'hand_signs' capability under 'capabilities' (on when activated)",
    "tts": "the computer's 'speech' capability, under its definition's 'capabilities'",
    "audio_processing": "the computer's definition under 'embodiments'",
    "camera": "the computer's definition under 'embodiments'",
    "reachy": "a 'reachy' definition under 'embodiments' (its voice, face detection and "
    "tracking as its 'speech', 'people' and 'tracking' capabilities)",
}

# The capability the app builds always, which a file cannot list.
PAGE = "page"


@dataclass(frozen=True)
class Body:
    """One body the app can run in: what a definition's ``type`` names, and what it takes.

    ``config_module`` exposes ``from_definition(name, definition, *, path)``; ``embodiment_module``
    the embodiment class ``embodiment_class``. ``provides`` are the capabilities the body can
    provide, and ``requires`` which of them need another."""

    type_name: str
    extra: str
    config_module: str
    embodiment_module: str
    embodiment_class: str
    provides: tuple[str, ...]
    requires: Mapping[str, tuple[str, ...]]


COMPUTER = Body(
    type_name="computer",
    extra="computer",
    config_module="wica_interaction.computer.config",
    embodiment_module="wica_interaction.computer.embodiment",
    embodiment_class="ComputerEmbodiment",
    provides=("speech",),
    requires={},
)
REACHY = Body(
    type_name="reachy",
    extra="reachy",
    config_module="wica_interaction.reachy.config",
    embodiment_module="wica_interaction.reachy.embodiment",
    embodiment_class="ReachyEmbodiment",
    provides=("speech", "robot_control", "people", "tracking"),
    requires={"tracking": ("people",)},
)
BODIES: tuple[Body, ...] = (COMPUTER, REACHY)

# The body of a file with `wica` alone: the computer, at its defaults, providing nothing.
_DEFAULT_BODY = "computer"


@dataclass(frozen=True)
class CapabilityDefinition:
    """A top-level capability of the file: its name, its type, and what the type's ``parse``
    returned."""

    name: str
    type: CapabilityType
    settings: Any


@dataclass
class AppConfig:
    """What the lifecycle (system.py) is built from.

    ``body`` is the activated body's config, its capabilities' settings included; ``capabilities``
    the top-level definitions, in the order of ``activated``; ``activated`` the names of
    ``activated.capabilities``, the body's and the top-level ones alike, in order."""

    wica: WicaConfig
    body: ComputerConfig | ReachyConfig
    capabilities: Sequence[CapabilityDefinition]
    activated: Sequence[str]
    base_dir: str


def read_config_file(path: str) -> dict[str, Any]:
    """Read and JSON-parse the config file at *path* into the raw object its loader validates.

    Raises ``ValueError`` if it is missing, unreadable, not valid JSON, or not a JSON object — the
    one error type ``run_app`` catches to open in degraded mode.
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


def type_of(name: str, definition: Mapping[str, Any]) -> str:
    """A definition's type: its ``type`` key, or its name when it has none."""
    kind = definition.get("type", name)
    return kind if isinstance(kind, str) else repr(kind)


def body_named(type_name: str) -> Body | None:
    return next((body for body in BODIES if body.type_name == type_name), None)


def config_problems(data: Mapping[str, Any]) -> list[str]:
    """What is wrong with the shape of *data*, in plain words; empty when nothing is.

    Everything that needs no library: the keys, the one body, what ``activated`` names, the rules
    across the body and the capabilities (specs/configuration.md, "Rules"). An absent key and one
    set to ``null`` are alike."""
    problems: list[str] = []
    old = [key for key in data if key in _OLD_SECTIONS]
    if old:
        where = "; ".join(f"{key!r} is now {_OLD_SECTIONS[key]}" for key in old)
        problems.append(
            "the file is in the old shape: the config now lists 'embodiments', "
            f"'capabilities' and what is 'activated' ({where})"
        )
    unknown = sorted(set(data) - SECTIONS - set(_OLD_SECTIONS))
    if unknown:
        problems.append(f"unknown key(s): {', '.join(repr(k) for k in unknown)}")
    if data.get("wica") is None:
        problems.append("'wica' is required")
    if problems:
        return problems

    embodiments = data.get("embodiments")
    capabilities = data.get("capabilities")
    activated = data.get("activated")
    if embodiments is None:
        if capabilities is not None or activated is not None:
            problems.append("'capabilities' and 'activated' need 'embodiments'")
        return problems
    if not isinstance(embodiments, Mapping) or len(embodiments) != 1:
        problems.append(
            "'embodiments' must hold exactly one definition: switching body is not built yet"
        )
        return problems
    ((body_name, definition),) = embodiments.items()
    if not isinstance(definition, Mapping):
        problems.append(f"embodiment {body_name!r} must be an object")
        return problems
    body = body_named(type_of(body_name, definition))
    if body is None:
        known = ", ".join(repr(b.type_name) for b in BODIES)
        problems.append(
            f"embodiment {body_name!r} has an unknown type "
            f"{type_of(body_name, definition)!r} (known: {known})"
        )
        return problems
    body_caps = definition.get("capabilities") or {}
    if not isinstance(body_caps, Mapping):
        problems.append(f"'capabilities' of embodiment {body_name!r} must be an object")
        return problems
    for name in body_caps:
        if name not in body.provides:
            problems.append(
                f"embodiment {body_name!r} provides no {name!r} capability "
                f"(a {body.type_name} provides {', '.join(repr(p) for p in body.provides)})"
            )
    top_caps = capabilities or {}
    if not isinstance(top_caps, Mapping):
        problems.append("'capabilities' must be an object")
        return problems
    for name, settings in top_caps.items():
        if not isinstance(settings, Mapping):
            problems.append(f"capability {name!r} must be an object")
    for name in sorted(set(body_caps) & set(top_caps)):
        problems.append(
            f"{name!r} is both a capability of embodiment {body_name!r} and a top-level one: "
            "'activated' names each without saying whose it is"
        )
    if PAGE in body_caps or PAGE in top_caps:
        problems.append("'page' cannot be listed: the app builds it always")

    if not isinstance(activated, Mapping):
        problems.append("'activated' is required with 'embodiments', as an object")
        return problems
    unknown_activated = sorted(set(activated) - {"embodiment", "capabilities"})
    if unknown_activated:
        problems.append(
            f"'activated' has unknown key(s): {', '.join(repr(k) for k in unknown_activated)}"
        )
    if activated.get("embodiment") != body_name:
        problems.append(
            f"'activated.embodiment' must name the embodiment, {body_name!r}"
        )
    names = activated.get("capabilities", [])
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        problems.append("'activated.capabilities' must be a list of names")
        return problems
    listed = set(body_caps) | set(top_caps)
    for name in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f"'activated.capabilities' names {name!r} twice")
    for name in names:
        if name not in listed:
            problems.append(
                f"'activated.capabilities' names {name!r}, which is not listed"
            )
    for name in sorted(listed - set(names)):
        problems.append(
            f"{name!r} is listed but not activated: activation while the agent runs is not "
            "built yet, so every listed capability must be in 'activated.capabilities'"
        )
    for name, required in body.requires.items():
        for needed in required:
            if name in names and needed not in names:
                problems.append(f"{name!r} needs {needed!r} activated")
    if body is COMPUTER and definition.get("audio_processing") is not None:
        hearing = [
            n
            for n in names
            if n in top_caps
            and isinstance(top_caps[n], Mapping)
            and type_of(n, top_caps[n]) == "hearing"
        ]
        if not hearing:
            problems.append(
                f"'audio_processing' of embodiment {body_name!r} needs 'hearing' activated: "
                "it cleans the microphone the recognizer reads"
            )
    return problems


def load_config(
    path: str, *, types: Mapping[str, CapabilityType] | None = None
) -> AppConfig:
    """Load the config file at *path*.

    In order: read and parse the file, refuse a broken shape or rule, build WICA's config, hand the
    body's definition to its package, then each top-level capability's settings to its type's
    ``parse`` (*types*, or the installed entry points when ``None``). Raises ``ValueError`` for
    anything wrong with the file — and for a body whose extra is not installed — so the entry
    point has one thing to catch.
    """
    data = read_config_file(path)
    problems = config_problems(data)
    if problems:
        raise ValueError(f"config file {path!r}: {problems[0]}")
    base_dir = os.path.dirname(path)
    wica = WicaConfig.from_dict(data["wica"], base_dir=base_dir)

    embodiments = data.get("embodiments") or {_DEFAULT_BODY: {"type": "computer"}}
    ((body_name, definition),) = embodiments.items()
    body = body_named(type_of(body_name, definition))
    assert body is not None  # config_problems refused an unknown type
    module = import_body(body, body.config_module)
    body_config = module.from_definition(body_name, definition, path=path)

    activated = (data.get("activated") or {}).get("capabilities", [])
    top = data.get("capabilities") or {}
    definitions: list[CapabilityDefinition] = []
    if any(name in top for name in activated):
        installed = types if types is not None else load_types()
        context = ParseContext(path=path, body=body_config)
        for name in activated:
            if name not in top:
                continue
            kind = type_of(name, top[name])
            capability_type = installed.get(kind)
            if capability_type is None:
                known = ", ".join(repr(k) for k in sorted(installed)) or "none"
                raise ValueError(
                    f"config file {path!r}: capability {name!r} has an unknown type {kind!r} "
                    f"(installed: {known})"
                )
            settings = {k: v for k, v in top[name].items() if k != "type"}
            try:
                parsed = capability_type.parse(settings, context)
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(
                    f"config file {path!r}: capability {name!r}: {exc}"
                ) from exc
            definitions.append(CapabilityDefinition(name, capability_type, parsed))
    return AppConfig(
        wica=wica,
        body=body_config,
        capabilities=tuple(definitions),
        activated=tuple(activated),
        base_dir=base_dir,
    )


def import_body(body: Body, module: str) -> Any:
    """Import *module* of *body*'s package; a failed import is a ``ValueError`` naming the extra.

    The body's package imports its library at the top, so this is where a missing extra shows."""
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise ValueError(
            f"the {body.type_name} body needs the '{body.extra}' extra "
            f"(install wica-interaction[{body.extra}]): {exc}"
        ) from exc


def definition_keys(
    definition: Mapping[str, Any], known: frozenset[str], *, name: str, path: str
) -> None:
    """Refuse a key of a body's *definition* outside *known* (``type`` and ``capabilities`` always
    allowed), so a misspelt key never loads as "off"."""
    unknown = sorted(set(definition) - known - {"type", "capabilities"})
    if unknown:
        raise ValueError(
            f"config file {path!r}: embodiment {name!r} has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )
