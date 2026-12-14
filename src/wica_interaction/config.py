"""The one config file the app is stood up from (specs/configuration.md).

A JSON object with four keys: the agent (``wica``), the body as one named definition
(``embodiments``), the app's capabilities as named definitions (``capabilities``), and what is
activated at start (``activated``: the embodiment with the capabilities of its catalogue that are
on, and the capability definitions that are). A definition is a ``type`` and its ``config``. Each
library's document is nested verbatim where it belongs and handed to that library's own
``from_dict``, so field-level validation and defaults are the library's. This module owns the
shape and the rules across its parts (``config_problems``), and ``WicaInteractionConfig``, loaded like
every config of the family (``from_dict``, ``from_json``, ``from_json_file``), which hands the
body's ``config`` to that body's package — imported only then, so a config for one body needs only
that body's extra — and each activated capability's ``config`` to its class.
"""

from __future__ import annotations

import importlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from wica.config import WicaConfig

from wica_interaction.capability import (
    BodyConfig,
    Capability,
    ParseContext,
    load_types,
)

# The top-level keys a config may carry.
SECTIONS = frozenset(
    {"persona_file", "wica", "embodiments", "capabilities", "activated"}
)
# The persona's keys in WICA's block, before the persona became the app's: refused with where it went.
_PERSONA_KEYS = ("system_prompt", "system_prompt_file")

# The keys of the flat shape this one replaced, and where each part went: refused with that message.
_OLD_SECTIONS = {
    "asr": "a 'hearing' definition under 'capabilities' (its microphone in the computer's "
    "'config.microphone')",
    "vision": "a 'hand_signs' definition under 'capabilities' (on when activated)",
    "tts": "a 'speech' definition under 'capabilities' (its output device in the computer's "
    "'config.speaker')",
    "audio_processing": "the computer's 'config' under 'embodiments'",
    "camera": "the computer's 'config' under 'embodiments'",
    "reachy": "a 'reachy' definition under 'embodiments', the bridge's config as its 'config'",
}

# The keys of a definition, an embodiment's or a capability's.
DEFINITION_KEYS = frozenset({"type", "config"})
# The keys of `activated`, and of its `embodiment`.
_ACTIVATED_KEYS = frozenset({"embodiment", "capabilities"})
_ACTIVATED_BODY_KEYS = frozenset({"name", "capabilities"})

# The capability the app builds always, which a file cannot define.
PAGE = "page"


@dataclass(frozen=True)
class Body:
    """One embodiment type the app can run in: what a definition's ``type`` names, and what it
    takes.

    ``config_module`` exposes ``from_definition(name, config, *, capabilities, path)``;
    ``embodiment_module`` the embodiment class ``embodiment_class``. ``provides`` is the type's
    catalogue, the capabilities it can provide, and ``requires`` which of them need another."""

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
    config_module="wica_interaction.embodiments.computer.config",
    embodiment_module="wica_interaction.embodiments.computer.embodiment",
    embodiment_class="ComputerEmbodiment",
    provides=(),
    requires={},
)
REACHY = Body(
    type_name="reachy",
    extra="reachy",
    config_module="wica_interaction.embodiments.reachy.config",
    embodiment_module="wica_interaction.embodiments.reachy.embodiment",
    embodiment_class="ReachyEmbodiment",
    provides=("speech", "robot_control", "people", "tracking"),
    requires={"tracking": ("people",)},
)
BODIES: tuple[Body, ...] = (COMPUTER, REACHY)

# The body of a file with `wica` alone: the computer, at its defaults, with nothing activated.
_DEFAULT_BODY = "computer"


@dataclass(frozen=True)
class CapabilityDefinition:
    """An activated capability definition of the file: its name, its type, and what the type's
    ``parse`` returned of its ``config``."""

    name: str
    type: type[Capability]
    settings: Any


@dataclass
class WicaInteractionConfig:
    """A WICA Interaction config: the agent, the body and the capabilities the lifecycle
    (system.py) is built from, loaded like every config of the family — from a dict
    (``from_dict``), a JSON string (``from_json``) or a JSON file (``from_json_file``).

    ``body`` is the activated embodiment's config, which carries the names of its activated
    capabilities (``body.capabilities``, in order); ``capabilities`` the activated capability
    definitions, in the order of ``activated.capabilities``."""

    wica: WicaConfig
    body: BodyConfig
    capabilities: Sequence[CapabilityDefinition]
    base_dir: str
    # The persona file, absolute (``None``: no persona); read when the agent is built.
    persona_file: str | None = None
    # The activated definitions the body's own capability of their type replaces: checked, not
    # built (specs/device.md, "What is active").
    set_aside: tuple[str, ...] = ()

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        base_dir: str | None = None,
        types: Mapping[str, type[Capability]] | None = None,
        source: str | None = None,
    ) -> WicaInteractionConfig:
        """From an already-parsed document. A document has no location of its own, so relative
        paths (``persona_file``, WICA's) resolve against *base_dir* (the working directory when
        ``None``). *source* names it in error messages (a host's file and section, say);
        *types* replaces the installed capability classes (a test seam)."""
        return _from_document(
            data,
            base_dir=base_dir if base_dir is not None else ".",
            path=source if source is not None else "<config>",
            types=types,
        )

    @classmethod
    def from_json(
        cls,
        text: str,
        *,
        base_dir: str | None = None,
        types: Mapping[str, type[Capability]] | None = None,
        source: str | None = None,
    ) -> WicaInteractionConfig:
        """From a JSON string: like ``from_dict``, a key written twice refused."""
        where = source if source is not None else "<config>"
        return cls.from_dict(
            _parse_json(text, where), base_dir=base_dir, types=types, source=where
        )

    @classmethod
    def from_json_file(
        cls, path: str, *, types: Mapping[str, type[Capability]] | None = None
    ) -> WicaInteractionConfig:
        """From a JSON file, its relative paths resolving against the file's directory."""
        return cls.from_dict(
            read_config_file(path),
            base_dir=os.path.dirname(path),
            types=types,
            source=path,
        )


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object, refusing a key it holds twice (``json`` would keep the last silently)."""
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"the key {key!r} appears twice in one object")
        data[key] = value
    return data


def read_config_file(path: str) -> dict[str, Any]:
    """Read and JSON-parse the config file at *path* into the raw object its loader validates.

    Raises ``ValueError`` if it is missing, unreadable, not valid JSON (an object holding a key
    twice included), or not a JSON object — the one error type ``run_app`` catches to open in
    degraded mode. A host whose own file holds this config under a section of its own reads its
    file with it and hands the section to ``WicaInteractionConfig.from_dict``.
    """
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except OSError as exc:
        raise ValueError(f"could not read config file {path!r}: {exc}") from exc
    return _parse_json(raw, path)


def _parse_json(text: str, path: str) -> dict[str, Any]:
    """*text* parsed into a JSON object, a key written twice refused (``json`` would keep the
    last silently); ``ValueError`` naming *path* otherwise."""
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
    except ValueError as exc:
        raise ValueError(f"invalid JSON in config file {path!r}: {exc}") from exc

    if not isinstance(data, dict):
        # ValueError (not TypeError) keeps one uniform error surface for any malformed config file.
        raise ValueError(f"config file {path!r} must contain a JSON object")  # noqa: TRY004

    return data


def body_named(type_name: str) -> Body | None:
    return next((body for body in BODIES if body.type_name == type_name), None)


def _definition_problems(kind: str, name: str, definition: Any) -> list[str]:
    """What is wrong with one definition: an object with a ``type`` (a string) and an optional
    ``config`` (an object), nothing else."""
    if not isinstance(definition, Mapping):
        return [f"{kind} {name!r} must be an object, with a 'type' and a 'config'"]
    problems: list[str] = []
    unknown = sorted(set(definition) - DEFINITION_KEYS)
    if unknown:
        problems.append(
            f"{kind} {name!r} has unknown key(s): {', '.join(repr(k) for k in unknown)} "
            "(a definition holds its 'type' and its 'config')"
        )
    if not isinstance(definition.get("type"), str):
        problems.append(f"{kind} {name!r} needs a 'type', a string")
    config = definition.get("config")
    if config is not None and not isinstance(config, Mapping):
        problems.append(f"'config' of {kind} {name!r} must be an object")
    return problems


def _names(value: Any, where: str, problems: list[str]) -> list[str]:
    """*value* as a list of names, an absent one empty; a problem when it is not one, or names one
    twice."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(n, str) for n in value):
        problems.append(f"{where!r} must be a list of names")
        return []
    for name in sorted({n for n in value if value.count(n) > 1}):
        problems.append(f"{where!r} names {name!r} twice")
    return value


def config_problems(data: Mapping[str, Any]) -> list[str]:
    """What is wrong with the shape of *data*, in plain words; empty when nothing is.

    Everything that needs no library: the keys, the definitions, the one embodiment, what
    ``activated`` names, the rules across the body and the capabilities (specs/configuration.md,
    "Rules"). The rules that read the body's own config are its package's (``from_definition``).
    An absent key and one set to ``null`` are alike."""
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
    persona = data.get("persona_file")
    if persona is not None and (not isinstance(persona, str) or not persona.strip()):
        problems.append(
            "'persona_file' must be a non-empty string: the persona file's path"
        )
    agent = (
        data.get("wica", {}).get("agent")
        if isinstance(data.get("wica"), Mapping)
        else None
    )
    if isinstance(agent, Mapping):
        for key in _PERSONA_KEYS:
            if key in agent:
                problems.append(
                    f"'wica.agent.{key}' moved: the persona is the app's, named at the top "
                    "level as 'persona_file' (a path relative to the config file)"
                )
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
    problems.extend(_definition_problems("embodiment", body_name, definition))
    defined = capabilities or {}
    if not isinstance(defined, Mapping):
        problems.append("'capabilities' must be an object, one definition per name")
        return problems
    for name, capability in defined.items():
        problems.extend(_definition_problems("capability", name, capability))
    if PAGE in defined:
        problems.append("'page' cannot be defined: the app builds it always")
    if problems:
        return problems
    body = body_named(definition["type"])
    if body is None:
        known = ", ".join(repr(b.type_name) for b in BODIES)
        problems.append(
            f"embodiment {body_name!r} has an unknown type {definition['type']!r} "
            f"(known: {known})"
        )
        return problems

    if not isinstance(activated, Mapping):
        problems.append("'activated' is required with 'embodiments', as an object")
        return problems
    unknown_activated = sorted(set(activated) - _ACTIVATED_KEYS)
    if unknown_activated:
        problems.append(
            f"'activated' has unknown key(s): {', '.join(repr(k) for k in unknown_activated)}"
        )
    chosen = activated.get("embodiment")
    if not isinstance(chosen, Mapping):
        problems.append(
            "'activated.embodiment' must be an object: the embodiment's 'name' and the "
            "'capabilities' of it that are activated"
        )
        return problems
    unknown_chosen = sorted(set(chosen) - _ACTIVATED_BODY_KEYS)
    if unknown_chosen:
        problems.append(
            "'activated.embodiment' has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown_chosen)}"
        )
    if chosen.get("name") != body_name:
        problems.append(
            f"'activated.embodiment.name' must name the embodiment, {body_name!r}"
        )
    of_body = _names(
        chosen.get("capabilities"), "activated.embodiment.capabilities", problems
    )
    for name in of_body:
        if name not in body.provides:
            problems.append(
                f"embodiment {body_name!r} provides no {name!r} capability "
                f"(a {body.type_name} provides "
                f"{', '.join(repr(p) for p in body.provides) or 'none'})"
            )
    for name, required in body.requires.items():
        for needed in required:
            if name in of_body and needed not in of_body:
                problems.append(f"{name!r} needs {needed!r} activated")

    names = _names(activated.get("capabilities"), "activated.capabilities", problems)
    for name in names:
        if name not in defined:
            problems.append(
                f"'activated.capabilities' names {name!r}, which 'capabilities' does not define"
            )
    by_type: dict[str, list[str]] = {}
    for name in dict.fromkeys(names):
        if name in defined:
            by_type.setdefault(defined[name]["type"], []).append(name)
    for kind, same in by_type.items():
        if len(same) > 1:
            problems.append(
                f"{' and '.join(repr(n) for n in same)} are both of type {kind!r}: one "
                "definition of a type is activated at a time"
            )
    return problems


def _from_document(
    data: Mapping[str, Any],
    *,
    base_dir: str,
    path: str,
    types: Mapping[str, type[Capability]] | None,
) -> WicaInteractionConfig:
    """Build the config from an already-parsed document: refuse a broken shape or rule, build
    WICA's config, hand the body's ``config`` and its activated capabilities to its package, then
    each activated definition's ``config`` to its class's ``parse`` (*types*, or the installed
    entry points when ``None``). *base_dir* locates relative paths; *path* names the document in
    messages. Raises ``ValueError`` for anything wrong with it — and for a body whose extra is not
    installed — so the entry point has one thing to catch."""
    problems = config_problems(data)
    if problems:
        raise ValueError(f"config file {path!r}: {problems[0]}")
    wica = WicaConfig.from_dict(dict(data["wica"]), base_dir=base_dir)
    persona = data.get("persona_file")
    persona_file = (
        os.path.abspath(os.path.join(base_dir, persona))
        if persona is not None
        else None
    )

    embodiments = data.get("embodiments") or {_DEFAULT_BODY: {"type": "computer"}}
    ((body_name, definition),) = embodiments.items()
    body = body_named(definition["type"])
    assert body is not None  # config_problems refused an unknown type
    activated = data.get("activated") or {}
    module = import_body(body, body.config_module)
    body_config = module.from_definition(
        body_name,
        definition.get("config") or {},
        capabilities=tuple(
            (activated.get("embodiment") or {}).get("capabilities") or ()
        ),
        path=path,
    )

    defined = data.get("capabilities") or {}
    names = activated.get("capabilities") or []
    definitions: list[CapabilityDefinition] = []
    set_aside: list[str] = []
    if names:
        installed = types if types is not None else load_types()
        context = ParseContext(path=path, body=body_config)
        for name in names:
            kind = defined[name]["type"]
            capability_type = installed.get(kind)
            if capability_type is None:
                known = ", ".join(repr(k) for k in sorted(installed)) or "none"
                raise ValueError(
                    f"config file {path!r}: capability {name!r} has an unknown type {kind!r} "
                    f"(installed: {known})"
                )
            try:
                parsed = capability_type.parse(
                    dict(defined[name].get("config") or {}), context
                )
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(
                    f"config file {path!r}: capability {name!r}: {exc}"
                ) from exc
            # One capability of a type: the body's own, when its list activates one of this
            # type's name, is the one that runs, and the definition is set aside, its needs
            # unchecked (specs/device.md, "What is active").
            if kind in body_config.capabilities:
                set_aside.append(name)
                continue
            _check_needs(name, capability_type, body_config, path=path)
            definitions.append(CapabilityDefinition(name, capability_type, parsed))
    return WicaInteractionConfig(
        wica=wica,
        body=body_config,
        capabilities=tuple(definitions),
        base_dir=base_dir,
        persona_file=persona_file,
        set_aside=tuple(set_aside),
    )


def _check_needs(
    name: str, capability_type: type[Capability], body: Any, *, path: str
) -> None:
    """Refuse a capability that needs a slot *body* does not fill, or fills with another kind of
    device (specs/device.md, "Needs")."""
    slots = body.slots
    for slot, kind in capability_type.needs.items():
        filled = slots.get(slot)
        if filled is None:
            raise ValueError(
                f"config file {path!r}: capability {name!r} needs a {slot}; embodiment "
                f"{body.name!r} fills no such slot"
            )
        if not issubclass(filled, kind):
            raise ValueError(  # noqa: TRY004 - one error type for a bad file
                f"config file {path!r}: capability {name!r} needs a {kind.__name__} in the "
                f"{slot} slot; embodiment {body.name!r} fills it with a {filled.__name__}"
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


def config_keys(
    config: Mapping[str, Any], known: frozenset[str], *, name: str, path: str
) -> None:
    """Refuse a key of an embodiment's *config* outside *known*, so a misspelt key never loads as
    "off"."""
    unknown = sorted(set(config) - known)
    if unknown:
        raise ValueError(
            f"config file {path!r}: 'config' of embodiment {name!r} has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )
