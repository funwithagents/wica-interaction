"""The one config file the app is stood up from (specs/configuration.md).

A JSON object with five keys: WICA's (``wica``), an external agent when one is named
(``agent``, specs/external-agent.md), the body as one named definition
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

import copy
import json
import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from wica.config import WicaConfig

from wica_interaction.capability import (
    BodyConfig,
    Capability,
    ParseContext,
    written_for,
)
from wica_interaction.embodiment import Embodiment
from wica_interaction.embodiment_switch import not_for
from wica_interaction.extends import chain_text, resolve_extends
from wica_interaction.external_agent import ExternalAgent
from wica_interaction.log_context import type_loggers
from wica_interaction.registry import Registry

# The top-level keys a config may carry.
SECTIONS = frozenset(
    {
        "persona_file",
        "wica",
        "agent",
        "embodiments",
        "capabilities",
        "activated",
        "logging",
    }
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

# The keys of a definition, a capability's; an embodiment's adds its part of the persona.
DEFINITION_KEYS = frozenset({"type", "config", "logs"})
EMBODIMENT_KEYS = frozenset({"type", "config", "persona_file", "keep_ready", "logs"})
# A capability definition may name the bodies it is for (specs/embodiment-switch.md, "A definition
# for some bodies only").
CAPABILITY_KEYS = frozenset({"type", "config", "embodiments", "logs"})

# Where a component's log lines go, and at which level (specs/logging.md, "The config").
LOG_DESTINATIONS = ("main", "file")
LOG_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}
_LOGS_KEYS = frozenset({"to", "level"})
_LOGGING_KEYS = frozenset({"directory", "to", "keep_runs", "native", "main_file"})


@dataclass(frozen=True)
class ComponentLogs:
    """One component's ``logs``: where its lines go (``None``: the default) and at which level
    (``None``: the main log's), and the loggers its type drives."""

    to: tuple[str, ...] | None = None
    level: int | None = None
    loggers: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoggingSettings:
    """The file's ``logging`` block and each definition's ``logs``, by component (specs/logging.md,
    "The config"). ``directory`` is absolute once loaded."""

    directory: str = "logs"
    to: tuple[str, ...] = ("main",)
    keep_runs: int = 10
    native: bool = False
    # The main log written to `main.log` in the run's folder, even with no component in a file.
    main_file: bool = False
    components: Mapping[str, ComponentLogs] = field(default_factory=dict)
    # The default level of each logger the file's types drive, as each type says
    # (specs/logging.md, "The levels").
    type_levels: Mapping[str, int] = field(default_factory=dict)
    # Every component the file defines (its bodies, its capability definitions, the agent): the
    # width the prefix is padded to at first.
    names: tuple[str, ...] = ()

    def destinations(self, component: str) -> tuple[str, ...]:
        """Where *component*'s lines go."""
        own = self.components.get(component)
        return own.to if own is not None and own.to is not None else self.to

    def level(self, component: str) -> int | None:
        """*component*'s own level, or ``None`` for the main log's."""
        own = self.components.get(component)
        return own.level if own is not None else None

    @property
    def writes_files(self) -> bool:
        """Whether the run has a folder: the main log or any component goes to a file."""
        return (
            self.main_file
            or "file" in self.to
            or any(
                c.to is not None and "file" in c.to for c in self.components.values()
            )
        )


# The keys of `activated`, of its `embodiment` as an object, and of a body's entry in its
# `embodiments`.
_ACTIVATED_KEYS = frozenset({"embodiment", "embodiments", "capabilities"})
_ACTIVATED_BODY_KEYS = frozenset({"name", "devices", "capabilities"})
_ACTIVATED_LISTS_KEYS = frozenset({"devices", "capabilities"})

# The capability the app builds always, which a file cannot define.
PAGE = "page"
# The agent's part, in what the check at launch blocks (specs/setup.md).
AGENT_KEY = "agent"
# The main log's name in a run's folder, which no part's own file may take (specs/logging.md).
MAIN_LOG = "main"


# The body of a file with `wica` alone: the computer, at its defaults, with nothing activated.
_DEFAULT_BODY = "computer"


@dataclass(frozen=True)
class CapabilityDefinition:
    """An activated capability definition of the file: its name, its type, and what the type's
    ``parse`` returned of its ``config``."""

    name: str
    type: type[Capability]
    settings: Any
    # The bodies it is for, as the file names them; ``None``: every body (specs/embodiment-switch.md,
    # "A definition for some bodies only").
    embodiments: tuple[str, ...] | None = None


@dataclass(frozen=True)
class AgentDefinition:
    """The file's external agent (specs/external-agent.md, "The config"): its type's name, its class, and
    what the class's ``parse`` returned of its ``config``."""

    name: str
    type: type[ExternalAgent]
    settings: Any


@dataclass(frozen=True)
class BodyDefinition:
    """One body of the file (specs/embodiment-switch.md, "What the loader returns"): its name, its
    class, its config parsed with its own activated devices and capabilities, its part of the
    persona (absolute; ``None`` without one), and the definitions with it: activated and able to
    run (in order), not activated and able to run, activated and suspended (with why), not
    activated and unable to run (with why)."""

    name: str
    type: type[Embodiment] | None
    config: BodyConfig
    persona_file: str | None = None
    capabilities: Sequence[CapabilityDefinition] = ()
    ready: Sequence[CapabilityDefinition] = ()
    # Made ready at start and kept ready once switched away from (specs/embodiment-switch.md,
    # "A body kept ready").
    keep_ready: bool = False
    suspended: Mapping[str, str] = field(default_factory=dict)
    unavailable: Mapping[str, str] = field(default_factory=dict)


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
    # The class the body's `type` names: `body_type.from_config(body)` constructs the body.
    body_type: type[Embodiment] | None = None
    # The activated definitions the body's own capability of their type replaces: checked, not
    # built (specs/device.md, "What is active").
    set_aside: tuple[str, ...] = ()
    # The external agent the file names (``None``: WICA's own, configured by ``wica.agent``).
    agent: AgentDefinition | None = None
    # The definitions not activated that can run in this file, in the file's order: held ready
    # (specs/activation.md, "The config").
    ready: Sequence[CapabilityDefinition] = ()
    # The definitions that cannot run in this file, by name, with why.
    unavailable: Mapping[str, str] = field(default_factory=dict)
    # Every body the file defines that can be loaded, in the file's order; the starting one's
    # name; the others that cannot, with why (specs/embodiment-switch.md, "What the loader
    # returns"). Empty for a config built in code: its one body is `body`.
    bodies: Mapping[str, BodyDefinition] = field(default_factory=dict)
    start: str | None = None
    unavailable_bodies: Mapping[str, str] = field(default_factory=dict)
    # Every definition that was parsed, by name, and the names `activated.capabilities` lists.
    definitions: Mapping[str, CapabilityDefinition] = field(default_factory=dict)
    activated_names: tuple[str, ...] = ()
    # Each definition whose config extends, by place ("embodiments.naoqi"): its chain, nearest
    # first (specs/configuration.md, "`extends`").
    extends: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Where the logs go: the file's `logging` and each definition's `logs` (specs/logging.md).
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    # The parts the check at launch found cannot run, with why, and those that follow from them
    # (an external agent whose body is blocked): none is started (specs/setup.md).
    blocked: Mapping[str, str] = field(default_factory=dict)
    # Those of them the file does not turn on: unavailable, with no line on the banner.
    blocked_off: frozenset[str] = frozenset()
    # The starting body and its type as the file names them, when it is one of them: `body` is
    # then what stands in for it.
    start_blocked: tuple[str, str] | None = None

    def embodiment(self, name: str | None = None) -> Embodiment:
        """The body *name* (the starting one when ``None``) this config describes, constructed
        through its class (no I/O: whoever runs it enters it)."""
        if name is not None and name in self.bodies and name != self.start:
            definition = self.bodies[name]
            if definition.type is None:
                raise ValueError(f"no body type to construct {name!r} from")
            return definition.type.from_config(definition.config)
        if self.body_type is None:
            raise ValueError(
                "this config names no body type to construct its body from"
            )
        return self.body_type.from_config(self.body)

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        base_dir: str | None = None,
        registry: Registry | None = None,
        source: str | None = None,
        activated: Mapping[str, Any] | None = None,
        blocked: Mapping[str, str] | None = None,
    ) -> WicaInteractionConfig:
        """From an already-parsed document. A document has no location of its own, so relative
        paths (``persona_file``, WICA's) resolve against *base_dir* (the working directory when
        ``None``). *source* names it in error messages (a host's file and section, say).
        *registry* is where each ``type`` finds its class: the installed one when ``None``.
        *activated*, an activation file's content, replaces the document's ``activated`` block
        whole (specs/activation.md, "Activation in a file of its own")."""
        if activated is not None:
            data = {**data, "activated": activated}
        return _from_document(
            data,
            base_dir=base_dir if base_dir is not None else ".",
            path=source if source is not None else "<config>",
            registry=registry,
            blocked=blocked,
        )

    @classmethod
    def from_json(
        cls,
        text: str,
        *,
        base_dir: str | None = None,
        registry: Registry | None = None,
        source: str | None = None,
    ) -> WicaInteractionConfig:
        """From a JSON string: like ``from_dict``, a key written twice refused."""
        where = source if source is not None else "<config>"
        return cls.from_dict(
            _parse_json(text, where), base_dir=base_dir, registry=registry, source=where
        )

    @classmethod
    def from_json_file(
        cls,
        path: str,
        *,
        registry: Registry | None = None,
        activated: str | None = None,
        blocked: Mapping[str, str] | None = None,
    ) -> WicaInteractionConfig:
        """From a JSON file, its relative paths resolving against the file's directory. With
        *activated*, the path of an activation file, its object replaces the file's ``activated``
        block."""
        return cls.from_dict(
            read_config_file(path),
            base_dir=os.path.dirname(path),
            registry=registry,
            source=path if activated is None else f"{path} with {activated}",
            activated=read_config_file(activated) if activated is not None else None,
            blocked=blocked,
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


def _definition_problems(
    kind: str, name: str, definition: Any, *, keys: frozenset[str] = DEFINITION_KEYS
) -> list[str]:
    """What is wrong with one definition: an object with a ``type`` (a string) and an optional
    ``config`` (an object), and nothing else but the other *keys*."""
    if not isinstance(definition, Mapping):
        return [f"{kind} {name!r} must be an object, with a 'type' and a 'config'"]
    problems: list[str] = []
    unknown = sorted(set(definition) - keys)
    if unknown:
        if "persona_file" in keys:
            holds = "its 'type', its 'config', its 'persona_file' and 'keep_ready'"
        elif "embodiments" in keys:
            holds = "its 'type', its 'config' and the 'embodiments' it is for"
        else:
            holds = "its 'type' and its 'config'"
        problems.append(
            f"{kind} {name!r} has unknown key(s): {', '.join(repr(k) for k in unknown)} "
            f"(a definition holds {holds})"
        )
    if not isinstance(definition.get("type"), str):
        problems.append(f"{kind} {name!r} needs a 'type', a string")
    config = definition.get("config")
    if config is not None and not isinstance(config, Mapping):
        problems.append(f"'config' of {kind} {name!r} must be an object")
    logs = definition.get("logs")
    if logs is not None:
        problems += _logs_problems(logs, f"'logs' of {kind} {name!r}")
    return problems


def _to_problems(value: Any, where: str) -> list[str]:
    """What is wrong with a ``to``: a non-empty list of ``main`` and ``file``, each once."""
    if (
        not isinstance(value, list)
        or not value
        or any(item not in LOG_DESTINATIONS for item in value)
        or len(set(value)) != len(value)
    ):
        return [
            f"{where}: 'to' must be a non-empty list of 'main' and 'file', each once"
        ]
    return []


def _logs_problems(logs: Any, where: str) -> list[str]:
    """What is wrong with a definition's ``logs``: an object with ``to`` and ``level`` only."""
    if not isinstance(logs, Mapping):
        return [f"{where} must be an object, with 'to' and 'level'"]
    problems: list[str] = []
    unknown = sorted(set(logs) - _LOGS_KEYS)
    if unknown:
        problems.append(
            f"{where} has unknown key(s): {', '.join(repr(k) for k in unknown)} "
            "(it holds 'to' and 'level')"
        )
    if "to" in logs:
        problems += _to_problems(logs["to"], where)
    level = logs.get("level")
    if "level" in logs and (
        not isinstance(level, str) or level.upper() not in LOG_LEVELS
    ):
        problems.append(f"{where}: 'level' must be one of {', '.join(LOG_LEVELS)}")
    return problems


def _logging_problems(block: Any) -> list[str]:
    """What is wrong with the top-level ``logging`` block."""
    where = "'logging'"
    if not isinstance(block, Mapping):
        return [f"{where} must be an object"]
    problems: list[str] = []
    unknown = sorted(set(block) - _LOGGING_KEYS)
    if unknown:
        problems.append(
            f"{where} has unknown key(s): {', '.join(repr(k) for k in unknown)} "
            "(it holds 'directory', 'to', 'keep_runs', 'native' and 'main_file')"
        )
    directory = block.get("directory")
    if "directory" in block and (not isinstance(directory, str) or not directory):
        problems.append(f"{where}: 'directory' must be a non-empty string")
    if "to" in block:
        problems += _to_problems(block["to"], where)
    runs = block.get("keep_runs")
    if "keep_runs" in block and (
        isinstance(runs, bool) or not isinstance(runs, int) or runs < 1
    ):
        problems.append(f"{where}: 'keep_runs' must be an integer of at least 1")
    for key in ("native", "main_file"):
        if key in block and not isinstance(block[key], bool):
            problems.append(f"{where}: {key!r} must be true or false")
    return problems


def _component_logs(logs: Any, loggers: tuple[str, ...]) -> ComponentLogs:
    level = logs.get("level")
    return ComponentLogs(
        to=tuple(logs["to"]) if "to" in logs else None,
        level=LOG_LEVELS[level.upper()] if isinstance(level, str) else None,
        loggers=loggers,
    )


def logging_settings(
    data: Mapping[str, Any],
    *,
    base_dir: str,
    loggers: Mapping[str, Mapping[str, int]] | None = None,
) -> LoggingSettings:
    """The file's logging settings: its ``logging`` block, ``directory`` made absolute against
    *base_dir*, and each definition's ``logs`` by component, with the loggers its type drives
    and their default levels (*loggers*, by component). Two types that give one logger different
    levels: the more detailed one. Reads a document whose shape has been checked."""
    loggers = loggers or {}
    type_levels: dict[str, int] = {}
    for levels in loggers.values():
        for name, level in levels.items():
            type_levels[name] = min(level, type_levels.get(name, level))
    block = data.get("logging") or {}
    components: dict[str, ComponentLogs] = {}
    for key in ("embodiments", "capabilities"):
        for name, definition in (data.get(key) or {}).items():
            if isinstance(definition, Mapping) and definition.get("logs") is not None:
                components[name] = _component_logs(
                    definition["logs"], tuple(loggers.get(name, ()))
                )
    agent = data.get("agent")
    if isinstance(agent, Mapping) and agent.get("logs") is not None:
        components["agent"] = _component_logs(
            agent["logs"], tuple(loggers.get("agent", ()))
        )
    return LoggingSettings(
        directory=os.path.abspath(
            os.path.join(base_dir, block.get("directory", "logs"))
        ),
        to=tuple(block.get("to", ("main",))),
        keep_runs=block.get("keep_runs", 10),
        native=block.get("native", False),
        main_file=block.get("main_file", False),
        components=components,
        type_levels=type_levels,
        names=(
            *(data.get("embodiments") or {}),
            *(data.get("capabilities") or {}),
            "agent",
        ),
    )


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


class _Tagged(list[str]):
    """The shape check's problems, each tagged with the part of the file being checked when it
    was found (``where``), for the report."""

    def __init__(self) -> None:
        super().__init__()
        self.where = "file"
        self.tags: list[str] = []

    def append(self, message: str) -> None:
        super().append(message)
        self.tags.append(self.where)

    def extend(self, messages: Iterable[str]) -> None:
        for message in messages:
            self.append(message)


def _shape_problems(
    data: Mapping[str, Any], *, registry: Registry | None = None
) -> list[Problem]:
    """``config_problems``, each tied to the part of the file it comes from."""
    found = _shape(data, registry=registry)
    return [
        Problem(where, message)
        for where, message in zip(found.tags, found, strict=True)
    ]


def config_problems(
    data: Mapping[str, Any], *, registry: Registry | None = None
) -> list[str]:
    """What is wrong with the shape of *data*, in plain words; empty when nothing is.

    The keys, the definitions, the one embodiment, what ``activated`` names, the rules across the
    body and the capabilities (specs/configuration.md, "Rules"). The body's catalogue is its
    class's, found in *registry* (the installed one when ``None``). The rules that read the
    body's own config are its class's (``parse``). An absent key and one set to ``null`` are
    alike."""
    return list(_shape(data, registry=registry))


def _shape(data: Mapping[str, Any], *, registry: Registry | None = None) -> _Tagged:
    """What is wrong with the shape of *data*, in plain words; empty when nothing is.

    The keys, the definitions, the one embodiment, what ``activated`` names, the rules across the
    body and the capabilities (specs/configuration.md, "Rules"). The body's catalogue is its
    class's, found in *registry* (the installed one when ``None``). The rules that read the
    body's own config are its class's (``parse``). An absent key and one set to ``null`` are
    alike."""
    registry = registry if registry is not None else Registry.installed()
    problems = _Tagged()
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
    named_agent = data.get("agent")
    # A part's name is its own: the check at launch, the logs and the page name parts by it
    # (specs/setup.md, "The check at launch").
    bodies_named = data.get("embodiments")
    bodies_named = bodies_named if isinstance(bodies_named, Mapping) else {}
    capabilities_named = data.get("capabilities")
    capabilities_named = (
        capabilities_named if isinstance(capabilities_named, Mapping) else {}
    )
    problems.where = "capabilities"
    for name in capabilities_named:
        if name in bodies_named:
            problems.append(
                f"capability {name!r} has the name of a body: a part's name is its own"
            )
    for key, label in (("embodiments", "embodiment"), ("capabilities", "capability")):
        problems.where = key
        named = bodies_named if key == "embodiments" else capabilities_named
        if AGENT_KEY in named:
            problems.append(f"{label} {AGENT_KEY!r}: the name is the agent's")
        if MAIN_LOG in named:
            problems.append(f"{label} {MAIN_LOG!r}: the name is the main log's")
    problems.where = "logging"
    if data.get("logging") is not None:
        problems.extend(_logging_problems(data["logging"]))
    problems.where = "wica"
    if data.get("wica") is None and named_agent is None:
        problems.append("'wica' is required")
    problems.where = "agent"
    if named_agent is not None:
        problems.extend(
            problem.replace("agent 'agent'", "'agent'")
            for problem in _definition_problems("agent", "agent", named_agent)
        )
    problems.where = "persona_file"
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
    problems.where = "agent"
    if agent is not None and isinstance(named_agent, Mapping):
        kind = named_agent.get("type")
        problems.append(
            f"two agents: 'wica.agent' configures WICA's own and 'agent' names a {kind!r} "
            "one; keep one"
        )
    problems.where = "wica"
    if isinstance(agent, Mapping):
        for key in _PERSONA_KEYS:
            if key in agent:
                problems.append(
                    f"'wica.agent.{key}' moved: the persona is the app's, named at the top "
                    "level as 'persona_file' (a path relative to the config file)"
                )
    if problems:
        return problems
    problems.where = "agent"
    if named_agent is not None:
        kind = named_agent["type"]
        if kind not in registry.agent_names:
            known = ", ".join(repr(n) for n in registry.agent_names) or "none"
            problems.append(f"agent has an unknown type {kind!r} (installed: {known})")
            return problems
        try:
            registry.agent(kind)
        except ValueError as exc:
            problems.append(str(exc))
            return problems

    problems.where = "embodiments"
    embodiments = data.get("embodiments")
    capabilities = data.get("capabilities")
    activated = data.get("activated")
    if embodiments is None:
        if capabilities is not None or activated is not None:
            problems.append("'capabilities' and 'activated' need 'embodiments'")
        return problems
    if not isinstance(embodiments, Mapping) or not embodiments:
        problems.append("'embodiments' must hold at least one definition")
        return problems
    for body_name, definition in embodiments.items():
        problems.where = f"embodiments.{body_name}"
        problems.extend(
            _definition_problems(
                "embodiment", body_name, definition, keys=EMBODIMENT_KEYS
            )
        )
        if isinstance(definition, Mapping):
            persona = definition.get("persona_file")
            if persona is not None and (
                not isinstance(persona, str) or not persona.strip()
            ):
                problems.append(
                    f"'persona_file' of embodiment {body_name!r} must be a non-empty string: "
                    "the path of the body's part of the persona"
                )
            keep_ready = definition.get("keep_ready")
            if keep_ready is not None and not isinstance(keep_ready, bool):
                problems.append(
                    f"'keep_ready' of embodiment {body_name!r} must be true or false: whether "
                    "the body is made ready at start and kept ready when switched away from"
                )
    problems.where = "embodiments"
    defined = capabilities or {}
    if not isinstance(defined, Mapping):
        problems.append("'capabilities' must be an object, one definition per name")
        return problems
    for name, capability in defined.items():
        problems.where = f"capabilities.{name}"
        problems.extend(
            _definition_problems("capability", name, capability, keys=CAPABILITY_KEYS)
        )
        if isinstance(capability, Mapping) and "embodiments" in capability:
            for_bodies = capability["embodiments"]
            where = f"capabilities.{name}.embodiments"
            if for_bodies is not None and (
                not isinstance(for_bodies, list) or not for_bodies
            ):
                problems.append(
                    f"{where!r} must be a non-empty list of the embodiments it is for"
                )
                continue
            for body_name in _names(for_bodies, where, problems):
                if body_name not in embodiments:
                    problems.append(
                        f"{where!r} names {body_name!r}, which 'embodiments' does not define"
                    )
    problems.where = "capabilities.page"
    if PAGE in defined:
        problems.append("'page' cannot be defined: the app builds it always")
    if problems:
        return problems

    problems.where = "activated"
    if not isinstance(activated, Mapping):
        problems.append("'activated' is required with 'embodiments', as an object")
        return problems
    unknown_activated = sorted(set(activated) - _ACTIVATED_KEYS)
    if unknown_activated:
        problems.append(
            f"'activated' has unknown key(s): {', '.join(repr(k) for k in unknown_activated)}"
        )
    several = len(embodiments) > 1
    lists = _activated_lists(activated, embodiments, problems)
    if lists is None:
        return problems
    start, per_body = lists

    for body_name, definition in embodiments.items():
        problems.where = f"embodiments.{body_name}"
        if definition["type"] not in registry.embodiment_names:
            known = ", ".join(repr(n) for n in registry.embodiment_names) or "none"
            problems.append(
                f"embodiment {body_name!r} has an unknown type {definition['type']!r} "
                f"(installed: {known})"
            )
            continue
        try:
            body = registry.embodiment(definition["type"])
        except ValueError as exc:
            # Its class cannot be loaded (its extra is not installed), or two packages declare it:
            # the starting body refuses the file, another is unavailable for this run.
            if body_name == start:
                problems.append(str(exc))
            continue
        where = (
            "activated.embodiment"
            if body_name == start and not isinstance(activated.get("embodiment"), str)
            else f"activated.embodiments.{body_name}"
        )
        problems.where = "activated"
        on_devices, of_body = per_body.get(body_name, ([], []))
        for name in on_devices:
            if name not in body.fills:
                problems.append(
                    f"embodiment {body_name!r} has no {name!r} device "
                    f"(a {body.type_name} has "
                    f"{', '.join(repr(d) for d in body.fills) or 'none'})"
                )
        for name in of_body:
            if name not in body.catalogue:
                problems.append(
                    f"embodiment {body_name!r} provides no {name!r} capability "
                    f"(a {body.type_name} provides "
                    f"{', '.join(repr(p) for p in body.catalogue) or 'none'})"
                )
        for name, capability_type in body.catalogue.items():
            for needed in capability_type.requires:
                if name in of_body and needed not in of_body:
                    problems.append(
                        f"{name!r} needs {needed!r} activated"
                        + (f" in {where!r}" if several else "")
                    )

    problems.where = "activated.capabilities"
    names = _names(activated.get("capabilities"), "activated.capabilities", problems)
    for name in names:
        if name not in defined:
            problems.append(
                f"'activated.capabilities' names {name!r}, which 'capabilities' does not define"
            )
    # One definition of a type on with each body: two of a type clash when a body is one both are
    # for (specs/embodiment-switch.md, "Rules").
    by_type: dict[str, list[str]] = {}
    for name in dict.fromkeys(names):
        if name in defined:
            by_type.setdefault(defined[name]["type"], []).append(name)
    for kind, same in by_type.items():
        for i, one in enumerate(same):
            for other in same[i + 1 :]:
                shared = [
                    b
                    for b in embodiments
                    if _is_for(defined[one], b) and _is_for(defined[other], b)
                ]
                if not shared:
                    continue
                with_body = (
                    f" and both for {', '.join(repr(b) for b in shared)}"
                    if several
                    else ""
                )
                problems.append(
                    f"{one!r} and {other!r} are both of type {kind!r}{with_body}: one "
                    "definition of a type is activated with each embodiment"
                )
    return problems


def _for_bodies(definition: Mapping[str, Any]) -> tuple[str, ...] | None:
    """The bodies a capability definition is for, as the file names them; ``None``: every body."""
    named = definition.get("embodiments")
    return tuple(named) if named is not None else None


def _is_for(definition: Mapping[str, Any], body: str) -> bool:
    """Whether a capability definition is for the body named *body*."""
    named = _for_bodies(definition)
    return named is None or body in named


def _activated_lists(
    activated: Mapping[str, Any],
    embodiments: Mapping[str, Any],
    problems: list[str],
) -> tuple[str, dict[str, tuple[list[str], list[str]]]] | None:
    """The starting body's name and each body's activated devices and capabilities, from
    ``activated.embodiment`` (a name, or an object holding that body's lists) and
    ``activated.embodiments``; ``None`` when the starting body cannot be read."""
    several = len(embodiments) > 1
    chosen = activated.get("embodiment")
    per_body: dict[str, tuple[list[str], list[str]]] = {}
    if isinstance(chosen, str):
        if chosen not in embodiments:
            problems.append(
                f"'activated.embodiment' names {chosen!r}, which 'embodiments' does not define"
            )
            return None
        start = chosen
    elif isinstance(chosen, Mapping):
        unknown_chosen = sorted(set(chosen) - _ACTIVATED_BODY_KEYS)
        if unknown_chosen:
            problems.append(
                "'activated.embodiment' has unknown key(s): "
                f"{', '.join(repr(k) for k in unknown_chosen)}"
            )
        start = chosen.get("name")
        if not isinstance(start, str) or start not in embodiments:
            if several:
                problems.append(
                    "'activated.embodiment.name' must name one of the embodiments "
                    f"({', '.join(repr(n) for n in embodiments)})"
                )
            else:
                problems.append(
                    "'activated.embodiment.name' must name the embodiment, "
                    f"{next(iter(embodiments))!r}"
                )
            return None
        per_body[start] = (
            _names(chosen.get("devices"), "activated.embodiment.devices", problems),
            _names(
                chosen.get("capabilities"),
                "activated.embodiment.capabilities",
                problems,
            ),
        )
    else:
        problems.append(
            "'activated.embodiment' must name the embodiment activated at start, or be an "
            "object: the embodiment's 'name' and the 'capabilities' of it that are activated"
        )
        return None
    others = activated.get("embodiments")
    if others is None:
        return start, per_body
    if not isinstance(others, Mapping):
        problems.append("'activated.embodiments' must be an object, one entry per body")
        return start, per_body
    for name, entry in others.items():
        where = f"activated.embodiments.{name}"
        if name not in embodiments:
            problems.append(f"{where!r} names a body 'embodiments' does not define")
            continue
        if name in per_body:
            problems.append(
                f"{name!r} is given twice: in 'activated.embodiment' and in "
                "'activated.embodiments'; keep one"
            )
            continue
        if not isinstance(entry, Mapping):
            problems.append(
                f"{where!r} must be an object, with the body's 'devices' and 'capabilities'"
            )
            continue
        unknown = sorted(set(entry) - _ACTIVATED_LISTS_KEYS)
        if unknown:
            problems.append(
                f"{where!r} has unknown key(s): {', '.join(repr(k) for k in unknown)}"
            )
        per_body[name] = (
            _names(entry.get("devices"), f"{where}.devices", problems),
            _names(entry.get("capabilities"), f"{where}.capabilities", problems),
        )
    return start, per_body


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a file (specs/activation.md, "The check that reports"): *where* names
    the part it comes from (``"file"``, ``"wica"``, ``"embodiments.laptop"``, ``"agent"``,
    ``"capabilities.hearing"``), *message* says what, in plain words."""

    where: str
    message: str


@dataclass(frozen=True)
class Listed:
    """One capability a file describes, as the check lists it: its name in the session, its kind,
    what it gives, the slots it needs, what it requires, and its state at start —
    ``"activated"``, ``"ready"`` or ``"unavailable"`` with the *reason*."""

    name: str
    kind: str
    description: str
    needs: tuple[str, ...]
    requires: tuple[str, ...]
    state: str
    reason: str = ""


@dataclass(frozen=True)
class BodyReport:
    """One body as the check lists it: its name, its type, its state at start (``"activated"``,
    ``"defined"`` or ``"unavailable"`` with the *reason*), each device its type has and whether
    it is on, its catalogue then the definitions, each with its state with this body."""

    name: str
    type: str
    state: str
    reason: str
    devices: Mapping[str, bool]
    capabilities: tuple[Listed, ...]
    # Made ready at start and kept ready once switched away from.
    keep_ready: bool = False


@dataclass(frozen=True)
class ConfigReport:
    """What a file describes and everything wrong with it, read without building anything: the
    starting body (its name and type, ``None`` when it could not be read), each device its type
    has and whether it is on, its catalogue then the definitions, the problems, and every body
    the file defines."""

    body: str | None
    devices: Mapping[str, bool]
    capabilities: tuple[Listed, ...]
    problems: tuple[Problem, ...]
    bodies: tuple[BodyReport, ...] = ()
    # Each definition whose config extends, by place: its chain, nearest first.
    extends: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


class _Stop(Exception):
    """The examination stops: the loader's first problem, or a part nothing after can be read
    without."""


class _Examination:
    """One reading of a document, shared by the loader and the check so the two cannot disagree:
    each problem is recorded; the loader stops at the first (raising it), the check reads on."""

    def __init__(
        self,
        *,
        path: str,
        stop_at_first: bool,
        chains: Mapping[str, tuple[str, ...]] | None = None,
    ) -> None:
        self.path = path
        self.stop_at_first = stop_at_first
        self.problems: list[Problem] = []
        self.error: ValueError | None = None
        # Each definition whose config extends, by place: its chain (specs/configuration.md,
        # "`extends`").
        self.chains: Mapping[str, tuple[str, ...]] = chains or {}
        # What the check at launch took out (specs/setup.md, "The check at launch"): why the
        # starting body cannot start, the other bodies that cannot, and what nothing provides
        # any more. What follows from it is unavailable or suspended, never a problem.
        self.start_blocked: str | None = None
        self.gone: tuple[str, ...] = ()
        self.lost: set[str] = set()
        # An external agent was taken out: what it did the job of is not known, its block unread.
        self.agent_lost = False

    @property
    def bodies_lost(self) -> bool:
        """Whether a body the file defines was taken out."""
        return self.start_blocked is not None or bool(self.gone)

    def problem(
        self, where: str, message: str, error: ValueError | None = None
    ) -> None:
        self.problems.append(Problem(where, message))
        if self.stop_at_first:
            self.error = (
                error
                if error is not None
                else ValueError(f"config file {self.path!r}: {message}")
            )
            raise _Stop

    def fatal(self, where: str, message: str, error: ValueError | None = None) -> None:
        """A problem after which nothing further can be read."""
        self.problem(where, message, error)
        raise _Stop

    def parsed(
        self, where: str, message: str, error: ValueError, *, fatal: bool = False
    ) -> None:
        """A problem a type's ``parse`` raised on the block at *where*: when that block extends,
        the message names the chain it was resolved from."""
        chain = self.chains.get(where)
        if chain is not None:
            suffix = f" ({chain_text(chain)})"
            message += suffix
            error = ValueError(f"{error}{suffix}")
        (self.fatal if fatal else self.problem)(where, message, error)


def _examine(
    data: Mapping[str, Any],
    *,
    base_dir: str,
    path: str,
    registry: Registry | None,
    exam: _Examination,
) -> tuple[WicaInteractionConfig | None, ConfigReport]:
    """Read *data* as the loader does, recording each problem in *exam*: the shape and the rules,
    WICA's config, every body through its class, the external agent, then every definition, its
    state with each body: activated, suspended, ready or unavailable (specs/activation.md, "The
    config"; specs/embodiment-switch.md, "The config"). Returns the config (``None`` with a
    problem) and the report."""
    registry = registry if registry is not None else Registry.installed()
    listed: list[Listed] = []
    devices: dict[str, bool] = {}
    body_label: str | None = None
    reports: list[BodyReport] = []

    def report() -> ConfigReport:
        return ConfigReport(
            body_label,
            devices,
            tuple(listed),
            tuple(exam.problems),
            tuple(reports),
            dict(exam.chains),
        )

    try:
        shape = _shape_problems(data, registry=registry)
        for found in shape:
            exam.problem(found.where, found.message)
        if shape:
            raise _Stop
        # With an external agent, WICA's block may be left out: a Wica with no agent of its own.
        wica: WicaConfig | None = None
        try:
            wica = WicaConfig.from_dict(dict(data.get("wica") or {}), base_dir=base_dir)
        except ValueError as exc:
            exam.problem("wica", str(exc), exc)
        persona = data.get("persona_file")
        persona_file = (
            os.path.abspath(os.path.join(base_dir, persona))
            if persona is not None
            else None
        )

        embodiments: Mapping[str, Mapping[str, Any]] = data.get("embodiments") or {
            _DEFAULT_BODY: {"type": "computer"}
        }
        activated = data.get("activated") or {}
        lists = _activated_lists(activated, embodiments, []) if activated else None
        start, per_body = lists if lists is not None else (next(iter(embodiments)), {})
        several = len(embodiments) + len(exam.gone) > 1

        # Every body, through its class: the starting one refuses the file when it cannot be
        # loaded, another is unavailable for the run.
        bodies: dict[str, _ReadBody] = {}
        unavailable_bodies: dict[str, str] = {}
        for name, definition in embodiments.items():
            where_body = f"embodiments.{name}"
            try:
                body_type = registry.embodiment(definition["type"])
            except ValueError as exc:
                if name == start:
                    exam.fatal(where_body, str(exc))
                unavailable_bodies[name] = str(exc)
                reports.append(
                    BodyReport(
                        name, definition["type"], "unavailable", str(exc), {}, ()
                    )
                )
                continue
            on_devices, on_body = per_body.get(name, ([], []))
            try:
                body_config: BodyConfig = body_type.parse(
                    name,
                    definition.get("config") or {},
                    devices=tuple(on_devices),
                    capabilities=tuple(on_body),
                    path=path,
                )
            except ValueError as exc:
                exam.parsed(where_body, _bare(str(exc), path), exc, fatal=True)
                raise  # unreachable: fatal raises
            part = definition.get("persona_file")
            bodies[name] = _ReadBody(
                name,
                body_type,
                body_config,
                tuple(on_devices),
                tuple(on_body),
                os.path.abspath(os.path.join(base_dir, part)) if part else None,
                definition.get("keep_ready") is True,
            )
        first = bodies[start]
        body_label = f"{start} ({first.type.type_name})"
        devices.update({slot: slot in first.devices for slot in first.type.fills})

        defined: Mapping[str, Mapping[str, Any]] = data.get("capabilities") or {}
        names: list[str] = list(activated.get("capabilities") or [])
        context = ParseContext(path=path, body=first.config)
        agent: AgentDefinition | None = None
        try:
            agent = _parse_agent(
                data.get("agent"),
                registry=registry,
                context=context,
                # Every activated definition, whatever body it runs with: one the agent does the
                # job of would be suspended with every body, and never run.
                activated={name: defined[name]["type"] for name in names},
                path=path,
            )
        except ValueError as exc:
            exam.parsed("agent", _bare(str(exc), path), exc)
        stands_for = agent.type.stands_for(agent.settings) if agent is not None else ()

        per_listed: dict[str, list[Listed]] = {name: [] for name in bodies}
        for body in bodies.values():
            for name, own_type in body.type.catalogue.items():
                reason = body.config.unavailable.get(name, "")
                if not reason and name in stands_for and body is first:
                    reason = "the agent does that job itself"
                state = (
                    "activated"
                    if name in body.capabilities
                    else ("unavailable" if reason else "ready")
                )
                per_listed[body.name].append(
                    Listed(
                        f"{body.name}.{name}",
                        name,
                        own_type.description,
                        (),
                        tuple(own_type.requires),
                        state,
                        reason if state == "unavailable" else "",
                    )
                )

        parsed: dict[str, CapabilityDefinition] = {}
        unavailable: dict[str, str] = {}
        # Per definition, per body: why it cannot run with that body (None: it can).
        misfits: dict[str, dict[str, str | None]] = {}
        no_host: dict[str, Listed] = {}
        for name, entry in defined.items():
            where = f"capabilities.{name}"
            on = name in names
            kind = entry["type"]
            if kind not in registry.capability_names:
                known = ", ".join(repr(k) for k in registry.capability_names) or "none"
                exam.problem(
                    where,
                    f"capability {name!r} has an unknown type {kind!r} (installed: {known})",
                )
                continue
            try:
                capability_type = registry.capability(kind)
            except ValueError as exc:
                if on:
                    exam.problem(where, f"capability {name!r}: {exc}")
                else:
                    unavailable[name] = str(exc)
                continue
            description = capability_type.description
            needs = tuple(capability_type.needs)
            requires = tuple(capability_type.requires)

            def item(
                state: str,
                reason: str = "",
                *,
                name: str = name,
                kind: str = kind,
                description: str = description,
                needs: tuple[str, ...] = needs,
                requires: tuple[str, ...] = requires,
            ) -> Listed:
                return Listed(name, kind, description, needs, requires, state, reason)

            # A class written for a body type runs only in a body of that type; checked before
            # its `parse`, which may read the body's config as that type's (specs/device.md, "What
            # is active"). It is parsed with the first body it can run with, the starting one
            # first.
            # One for some bodies only is parsed with one of them.
            for_bodies = _for_bodies(entry)
            # A starting body that cannot start hosts nothing written for a body.
            typed = [
                b
                for b in bodies.values()
                if written_for(capability_type, b.type)
                and not (
                    exam.start_blocked is not None
                    and b is first
                    and capability_type.embodiment is not None
                )
            ]
            hosts = [b for b in typed if _is_for(entry, b.name)]
            if not hosts or (not several and first not in hosts):
                if typed and for_bodies is not None:
                    why = f"{not_for(for_bodies)}; none of them can run it in this run"
                elif not several:
                    why = (
                        f"is for a {capability_type.embodiment} embodiment; embodiment "
                        f"{start!r} is a {first.type.type_name}"
                    )
                else:
                    why = (
                        f"is for a {capability_type.embodiment} embodiment; no defined "
                        "embodiment is one"
                    )
                if on and not exam.bodies_lost:
                    exam.problem(where, f"capability {name!r} {why}")
                    continue
                if exam.start_blocked is not None:
                    why = _needs_blocked(capability_type, start, exam.start_blocked)
                elif on:
                    why = _with_gone(why, exam.gone)
                exam.lost.add(kind)
                unavailable[name] = why
                no_host[name] = item("unavailable", why)
                continue
            host = first if first in hosts else hosts[0]
            try:
                settings = capability_type.parse(
                    dict(entry.get("config") or {}),
                    ParseContext(path=path, body=host.config),
                )
            except ValueError as exc:
                exam.parsed(where, _bare(str(exc), path), exc)
                continue
            except Exception as exc:  # noqa: BLE001 - a class's parse may raise anything; named
                message = f"capability {name!r}: {exc}"
                exam.parsed(
                    where, message, ValueError(f"config file {path!r}: {message}")
                )
                continue
            parsed[name] = CapabilityDefinition(
                name, capability_type, settings, for_bodies
            )
            misfits[name] = {}
            for body in bodies.values():
                why = None
                if (
                    exam.start_blocked is not None
                    and body is first
                    and (needs or capability_type.embodiment or for_bodies is not None)
                ):
                    why = _needs_blocked(capability_type, start, exam.start_blocked)
                elif for_bodies is not None and body.name not in for_bodies:
                    why = not_for(for_bodies)
                elif not written_for(capability_type, body.type):
                    why = f"is for a {capability_type.embodiment} embodiment"
                elif body is first and kind in stands_for and agent is not None:
                    why = f"agent {agent.name!r} does the job of {kind!r} itself"
                else:
                    why = _needs_problem(capability_type, body.config)
                misfits[name][body.name] = why

        # The starting body, as one body is checked: the rules of a file with one body.
        definitions: list[CapabilityDefinition] = []
        set_aside: list[str] = []
        suspended_at_start: dict[str, str] = {}
        for name in names:
            found = parsed.get(name)
            if found is None:
                continue  # its problem is recorded
            # One capability of a kind is on at start: the body's own, when its list activates
            # one of this type's name, and the definition waits (specs/device.md, "What is
            # active").
            why = misfits[name].get(start)
            # With several bodies, a misfit is the reason first, as at a switch: one reason for
            # one state, whichever body the run starts with.
            if defined[name]["type"] in first.capabilities and (
                why is None or not several
            ):
                set_aside.append(name)
                if several:
                    suspended_at_start[name] = (
                        f"{start}'s own {defined[name]['type']} is on"
                    )
                continue
            nowhere = all(misfits[name].get(b) is not None for b in bodies)
            if why is not None and nowhere and exam.bodies_lost:
                if exam.start_blocked is None:
                    misfits[name][start] = _with_gone(why, exam.gone)
                exam.lost.add(defined[name]["type"])
                continue
            if why is not None and not several:
                exam.problem(f"capabilities.{name}", f"capability {name!r} {why}")
                continue
            if why is not None:
                if exam.bodies_lost:
                    exam.lost.add(defined[name]["type"])
                if nowhere:
                    exam.problem(
                        f"capabilities.{name}",
                        f"capability {name!r} can run with no defined embodiment "
                        f"({start!r}: {why})",
                    )
                    continue
                suspended_at_start[name] = why
                continue
            definitions.append(found)
        # What needs a capability that was taken out waits with it, until nothing more does.
        dropped = True
        while dropped:
            dropped = False
            for found in list(definitions):
                # What is still on provides it, whatever else of its kind was taken out.
                on_now = {*first.capabilities, *(d.name for d in definitions)}
                absent = [
                    r
                    for r in found.type.requires
                    if r not in on_now
                    and r not in stands_for
                    and (r in exam.lost or exam.agent_lost)
                ]
                if absent:
                    definitions.remove(found)
                    exam.lost.update({found.name, defined[found.name]["type"]})
                    needed = ", ".join(absent)
                    why = (
                        f"needs {needed}, which cannot start"
                        if exam.lost.issuperset(absent)
                        else f"needs {needed}, which nothing gives without the agent"
                    )
                    if several:
                        suspended_at_start[found.name] = why
                    else:
                        misfits[found.name][start] = why
                    dropped = True
        on_at_start = {*first.capabilities, *(d.name for d in definitions), *stands_for}
        for found in definitions:
            for required in found.type.requires:
                if required not in on_at_start:
                    exam.problem(
                        f"capabilities.{found.name}",
                        f"capability {found.name!r} needs {required!r} activated",
                    )
        activated_names = {d.name for d in definitions}

        # What each body holds of the definitions, and the listing.
        body_definitions: dict[str, BodyDefinition] = {}
        for body in bodies.values():
            on_with: list[CapabilityDefinition] = []
            ready_with: list[CapabilityDefinition] = []
            suspended_with: dict[str, str] = {}
            unavailable_with: dict[str, str] = {}
            for name in [*names, *(n for n in parsed if n not in names)]:
                found = parsed.get(name)
                if found is None:
                    continue
                why = misfits[name].get(body.name)
                wanted = name in names
                if body is first:
                    if name in activated_names:
                        on_with.append(found)
                    elif name in suspended_at_start:
                        suspended_with[name] = suspended_at_start[name]
                    elif why is None or name in set_aside:
                        ready_with.append(found)
                    else:
                        unavailable_with[name] = why
                elif (
                    wanted
                    and why is None
                    and defined[name]["type"] in body.capabilities
                ):
                    suspended_with[name] = (
                        f"{body.name}'s own {defined[name]['type']} is on"
                    )
                elif wanted and why is None:
                    on_with.append(found)
                elif wanted:
                    suspended_with[name] = why or ""
                elif why is None:
                    ready_with.append(found)
                else:
                    unavailable_with[name] = why
            body_definitions[body.name] = BodyDefinition(
                name=body.name,
                type=body.type,
                config=body.config,
                persona_file=body.persona_file,
                keep_ready=body.keep_ready,
                capabilities=tuple(on_with),
                ready=tuple(ready_with),
                suspended=suspended_with,
                unavailable=unavailable_with,
            )
            rows = per_listed[body.name]
            for name, entry in defined.items():
                found = parsed.get(name)
                if found is None:
                    if name in no_host:
                        rows.append(no_host[name])
                    continue
                kind = found.type.type_name or name
                description = found.type.description
                needs = tuple(found.type.needs)
                requires = tuple(found.type.requires)
                if name in (d.name for d in on_with):
                    state, reason = "activated", ""
                elif name in suspended_with:
                    state, reason = "suspended", suspended_with[name]
                elif name in (d.name for d in ready_with):
                    state, reason = "ready", ""
                else:
                    state, reason = "unavailable", unavailable_with.get(name, "")
                rows.append(
                    Listed(name, kind, description, needs, requires, state, reason)
                )
            reports.append(
                BodyReport(
                    body.name,
                    body.type.type_name or body.type.__name__,
                    "activated" if body is first else "defined",
                    "",
                    {slot: slot in body.devices for slot in body.type.fills},
                    tuple(rows),
                    body.keep_ready,
                )
            )
        # The starting body's listing, as one body was listed: its catalogue then the
        # definitions, in the file's order.
        listed[:] = per_listed[start]
        reports.sort(key=lambda r: list(embodiments).index(r.name))
        if exam.problems or wica is None:
            return None, report()
        config = WicaInteractionConfig(
            wica=wica,
            body=first.config,
            capabilities=tuple(definitions),
            base_dir=base_dir,
            persona_file=persona_file,
            body_type=first.type,
            set_aside=tuple(set_aside),
            agent=agent,
            ready=tuple(
                d
                for n, d in parsed.items()
                if n not in activated_names
                and n not in suspended_at_start
                and (misfits[n].get(start) is None or n in set_aside)
            ),
            unavailable={
                **unavailable,
                **body_definitions[start].unavailable,
            },
            bodies=body_definitions,
            start=start,
            unavailable_bodies=unavailable_bodies,
            definitions=dict(parsed),
            activated_names=tuple(n for n in names if n in parsed),
            extends=dict(exam.chains),
            logging=logging_settings(
                data,
                base_dir=base_dir,
                loggers={
                    **{n: type_loggers(b.type) for n, b in bodies.items()},
                    **{n: type_loggers(d.type) for n, d in parsed.items()},
                    **(
                        {"agent": {"wica": logging.INFO, **type_loggers(agent.type)}}
                        if agent is not None
                        else {}
                    ),
                },
            ),
        )
        return config, report()
    except _Stop:
        return None, report()


@dataclass(frozen=True)
class _ReadBody:
    """One body as the loader read it: its name, its class, its parsed config, its activated
    devices and capabilities, and its part of the persona (absolute)."""

    name: str
    type: type[Embodiment]
    config: BodyConfig
    devices: tuple[str, ...]
    capabilities: tuple[str, ...]
    persona_file: str | None
    keep_ready: bool = False


def _bare(message: str, path: str) -> str:
    """*message* without the ``config file '<path>': `` its owner put in front, for the check,
    which names the file once."""
    return message.removeprefix(f"config file {path!r}: ")


def _from_document(
    data: Mapping[str, Any],
    *,
    base_dir: str,
    path: str,
    registry: Registry | None,
    blocked: Mapping[str, str] | None = None,
) -> WicaInteractionConfig:
    """Build the config from an already-parsed document (``_examine``), raising the first problem:
    a ``ValueError`` for anything wrong with it — and for a body whose extra is not installed —
    so the entry point has one thing to catch."""
    registry = registry if registry is not None else Registry.installed()
    resolved = resolve_extends(data, base_dir=base_dir, registry=registry)
    for where, message in resolved.problems.items():
        raise ValueError(f"config file {path!r}: {where}: {message}")
    kept = _without_blocked(
        resolved.data,
        {**_unloadable(resolved.data, registry), **(blocked or {})},
        registry,
    )
    exam = _Examination(path=path, stop_at_first=True, chains=resolved.chains)
    kept.tell(exam)
    config, _ = _examine(
        kept.data, base_dir=base_dir, path=path, registry=registry, exam=exam
    )
    if exam.error is not None:
        raise exam.error
    if config is None:  # a problem with no error of its own cannot stop the loader
        raise ValueError(f"config file {path!r}: {exam.problems[0].message}")
    return replace(
        config,
        unavailable={**config.unavailable, **kept.unavailable},
        unavailable_bodies={**config.unavailable_bodies, **kept.unavailable_bodies},
        blocked=kept.blocked,
        blocked_off=frozenset(kept.off),
        start_blocked=kept.start_blocked,
    )


def config_report(
    data: Mapping[str, Any],
    *,
    registry: Registry | None = None,
    activated: Mapping[str, Any] | None = None,
    base_dir: str | None = None,
    source: str | None = None,
    blocked: Mapping[str, str] | None = None,
) -> ConfigReport:
    """Every problem of *data* and what it describes, raising nothing and building nothing
    (specs/activation.md, "The check that reports"). *activated* replaces the document's block, as
    an activation file does; *blocked* are the parts the machine cannot run, read as unavailable
    (specs/setup.md)."""
    if activated is not None:
        data = {**data, "activated": activated}
    path = source if source is not None else "<config>"
    base_dir = base_dir if base_dir is not None else "."
    registry = registry if registry is not None else Registry.installed()
    resolved = resolve_extends(data, base_dir=base_dir, registry=registry)
    exam = _Examination(path=path, stop_at_first=False, chains=resolved.chains)
    for where, message in resolved.problems.items():
        exam.problem(where, message)
    unread: dict[str, str] = {}
    unloadable = {
        name: why
        for name, why in _unloadable(resolved.data, registry).items()
        if name not in (blocked or {})
    }
    # A config whose preset or file could not be read lacks what it was to supply: that is its one
    # problem, and it is not read further.
    for where in resolved.problems:
        section, _, rest = where.partition(".")
        name = rest.removesuffix(".config.extends") if section in data else ""
        part = AGENT_KEY if section == AGENT_KEY else name
        unread.setdefault(
            part, f"its config could not be read: {resolved.problems[where]}"
        )
    for name, why in unloadable.items():
        # Its class cannot load, and no setup said why: one more problem, its part blocked.
        exam.problems.append(Problem(f"load.{name}", why))
    kept = _without_blocked(
        resolved.data, {**unread, **unloadable, **(blocked or {})}, registry
    )
    kept.tell(exam)
    _, report = _examine(
        kept.data,
        base_dir=base_dir,
        path=path,
        registry=registry,
        exam=exam,
    )
    blocked_listed = tuple(
        Listed(name, kind, "", (), (), "unavailable", kept.unavailable[name])
        for name, kind in kept.kinds.items()
    )
    bodies = tuple(
        BodyReport(name, kept.body_types.get(name, "?"), "unavailable", why, {}, ())
        for name, why in kept.unavailable_bodies.items()
    )
    body = report.body
    if kept.start_blocked is not None:
        start, kind = kept.start_blocked
        body = f"{start} ({kind}), not started: {kept.blocked[start]}"

    def reasoned(rows: tuple[Listed, ...]) -> tuple[Listed, ...]:
        # A body's own capability that was taken out: the check's reason, not what its absence
        # from the config looks like.
        return tuple(
            replace(row, state="unavailable", reason=kept.blocked[row.name])
            if row.name in kept.blocked
            else row
            for row in rows
        )

    return replace(
        report,
        body=body,
        # What stands in for a body that cannot start has devices of its own: not the file's.
        devices=report.devices if kept.start_blocked is None else {},
        capabilities=(*reasoned(report.capabilities), *blocked_listed),
        bodies=(
            *(replace(b, capabilities=reasoned(b.capabilities)) for b in report.bodies),
            *bodies,
        ),
    )


@dataclass
class _Kept:
    """A document with the blocked parts taken out, and what follows from them."""

    data: dict[str, Any]
    blocked: dict[str, str]
    unavailable: dict[str, str]
    unavailable_bodies: dict[str, str]
    # The blocked capability definitions' types, and the blocked bodies' types, by name.
    kinds: dict[str, str]
    body_types: dict[str, str]
    # The starting body, when blocked, and its type.
    start_blocked: tuple[str, str] | None = None
    # The blocked parts the file does not turn on.
    off: set[str] = field(default_factory=set)
    # What no body or definition provides any more: types and names, as `requires` names them.
    lost: set[str] = field(default_factory=set)
    # Whether an external agent was taken out.
    agent_lost: bool = False

    def tell(self, exam: _Examination) -> None:
        """Give *exam* what was taken out, so that what follows is no problem of the file."""
        if self.start_blocked is not None:
            exam.start_blocked = self.blocked[self.start_blocked[0]]
        exam.gone = tuple(self.unavailable_bodies)
        exam.lost = set(self.lost)
        exam.agent_lost = self.agent_lost


def _needs_blocked(kind: type[Capability], start: str, why: str) -> str:
    """Why a capability of *kind* waits for the starting body *start*, which cannot start."""
    device = "a device of " if kind.needs else ""
    return f"needs {device}{start}, which cannot start: {why}"


def _with_gone(why: str, gone: tuple[str, ...]) -> str:
    """*why* no body left can run a capability, and the bodies that might have."""
    return f"{why}; {', '.join(gone)} cannot start, and was not checked for it"


def _starting_body(data: Mapping[str, Any]) -> str | None:
    activated = data.get("activated")
    if not isinstance(activated, Mapping):
        return None
    embodiment = activated.get("embodiment")
    if isinstance(embodiment, str):
        return embodiment
    if isinstance(embodiment, Mapping) and isinstance(embodiment.get("name"), str):
        return embodiment["name"]
    return None


def _unloadable(data: Mapping[str, Any], registry: Registry) -> dict[str, str]:
    """Each part whose type is installed but whose class cannot be loaded (its extra missing,
    a broken install), with why: a part its setup did not block, or a type with no setup. It is
    blocked like one the check at launch blocked, so it costs its part only (specs/setup.md, "The
    check at launch")."""
    found: dict[str, str] = {}
    for key, kind in (("embodiments", "embodiment"), ("capabilities", "capability")):
        definitions = data.get(key)
        if not isinstance(definitions, Mapping):
            continue
        for name, definition in definitions.items():
            if isinstance(definition, Mapping) and isinstance(
                definition.get("type"), str
            ):
                why = registry.unloadable(kind, definition["type"])
                if why is not None:
                    found[name] = why
    agent = data.get("agent")
    if isinstance(agent, Mapping) and isinstance(agent.get("type"), str):
        why = registry.unloadable("agent", agent["type"])
        if why is not None:
            found[AGENT_KEY] = why
    return found


def _without_blocked(
    data: Mapping[str, Any], blocked: Mapping[str, str], registry: Registry
) -> _Kept:
    """*data* with each part the check at launch blocked taken out before anything reads it, so
    a class whose extra is missing is never looked up (specs/setup.md, "The check at launch"):

    - a capability definition: removed, unavailable with its reason;
    - a body's own capability (``reachy.speech``): its block and its place in the body's list
      removed, the body kept;
    - a body other than the starting one: removed, unavailable for the run;
    - the agent: the external one removed, WICA's block emptied;
    - the starting body: stood in for by a computer with no device, never entered; an external
      agent, which takes its microphone, is blocked with it.

    What the file turns on and needs a body that was taken out stays in the document: the reading
    finds it suspended, or unavailable, and never refuses the file for it."""
    kept = copy.deepcopy(dict(data))
    found = _Kept(kept, dict(blocked), {}, {}, {}, {})
    if not blocked:
        return found
    capabilities = kept.get("capabilities")
    capabilities = capabilities if isinstance(capabilities, dict) else {}
    activated = kept.get("activated")
    activated = activated if isinstance(activated, dict) else {}
    on = activated.get("capabilities")
    on = on if isinstance(on, list) else []
    lists = activated.get("embodiments")
    lists = lists if isinstance(lists, dict) else {}
    start = _starting_body(kept)

    def drop_capability(name: str, why: str) -> None:
        definition = capabilities.pop(name, None)
        if isinstance(definition, Mapping):
            found.kinds[name] = str(definition.get("type"))
            found.lost.add(found.kinds[name])
        found.unavailable[name] = why
        if name in on:
            on.remove(name)
        else:
            found.off.add(name)

    for name in list(capabilities):
        if name in blocked:
            drop_capability(name, blocked[name])

    if AGENT_KEY in blocked:
        found.agent_lost = kept.pop("agent", None) is not None
        kept["wica"] = {}

    bodies = kept.get("embodiments")
    if not isinstance(bodies, dict):
        return found

    def body_lists(name: str) -> list[dict[str, Any]]:
        """Where the file lists what body *name* has on."""
        embodiment = activated.get("embodiment")
        places = [lists.get(name), embodiment if name == start else None]
        return [p for p in places if isinstance(p, dict)]

    for name, definition in bodies.items():
        own = [b for b in blocked if b.startswith(f"{name}.")]
        if name in blocked:
            for member in own:
                del found.blocked[member]  # the body's own reason covers it
            continue
        if not own or not isinstance(definition, Mapping):
            continue
        members = registry.setup(str(definition.get("type"))).members
        config = definition.get("config")
        for full in own:
            capability = full.removeprefix(f"{name}.")
            if capability in members and isinstance(config, dict):
                config.pop(members[capability].at, None)
            found.unavailable[full] = blocked[full]
            turned_on = False
            for place in body_lists(name):
                listed = place.get("capabilities")
                if isinstance(listed, list) and capability in listed:
                    listed.remove(capability)
                    turned_on = True
            if not turned_on:
                found.off.add(full)
            if name == start:
                found.lost.add(capability)

    for name in list(bodies):
        if name not in blocked or name == start:
            continue
        definition = bodies.pop(name)
        if isinstance(definition, Mapping):
            found.body_types[name] = str(definition.get("type"))
        found.unavailable_bodies[name] = blocked[name]
        found.off.add(name)
        lists.pop(name, None)
        # A definition for some bodies only forgets this one; for none left, it is out.
        for other, entry in list(capabilities.items()):
            for_bodies = (
                entry.get("embodiments") if isinstance(entry, Mapping) else None
            )
            if isinstance(for_bodies, list) and name in for_bodies:
                for_bodies.remove(name)
                if not for_bodies:
                    drop_capability(other, f"is for {name}, which cannot start")

    if (
        start is not None
        and start in blocked
        and isinstance(original := bodies.get(start), Mapping)
    ):
        stand_in: dict[str, Any] = {"type": _DEFAULT_BODY, "config": {}}
        if "persona_file" in original:
            stand_in["persona_file"] = original["persona_file"]
        bodies[start] = stand_in
        for place in body_lists(start):
            own_on = place.get("capabilities")
            found.lost.update(own_on if isinstance(own_on, list) else ())
            place.update(devices=[], capabilities=[])
        if isinstance(kept.get("agent"), Mapping):
            del kept["agent"]
            found.agent_lost = True
            kept.setdefault("wica", {})
            found.blocked.setdefault(
                AGENT_KEY, f"its body {start!r} cannot start: {blocked[start]}"
            )
        found.start_blocked = (start, str(original.get("type")))
    return found


def _parse_agent(
    definition: Mapping[str, Any] | None,
    *,
    registry: Registry,
    context: ParseContext,
    activated: Mapping[str, str],
    path: str,
) -> AgentDefinition | None:
    """The file's external agent, parsed through its class, or ``None`` (specs/external-agent.md, "The
    config"). Refused: a slot it needs that the body does not fill with an activated device of that
    kind, and an activated capability (the body's own, or a definition: *activated* maps a name to
    its type) of a type it stands for."""
    if definition is None:
        return None
    name = definition["type"]
    agent_type = registry.agent(name)
    try:
        settings = agent_type.parse(dict(definition.get("config") or {}), context)
    except ValueError as exc:
        raise ValueError(f"config file {path!r}: agent {name!r}: {exc}") from exc
    body = context.body
    for slot, kind in agent_type.needs(settings).items():
        filled = body.slots.get(slot)
        if filled is None:
            raise ValueError(
                f"config file {path!r}: agent {name!r} needs a {slot}; embodiment "
                f"{body.name!r} has none activated"
            )
        if not issubclass(filled, kind):
            raise ValueError(  # noqa: TRY004 - one error type for a bad file
                f"config file {path!r}: agent {name!r} needs a {kind.__name__} in the {slot} "
                f"slot; embodiment {body.name!r} fills it with a {filled.__name__}"
            )
    for kind in agent_type.stands_for(settings):
        clashing = [f"{body.name}.{kind}"] if kind in body.capabilities else []
        clashing += [n for n, k in activated.items() if k == kind]
        for other in clashing:
            raise ValueError(
                f"config file {path!r}: agent {name!r} does the job of {kind!r} itself; "
                f"{other!r} cannot be activated with it"
            )
    return AgentDefinition(name, agent_type, settings)


def _needs_problem(capability_type: type[Capability], body: Any) -> str | None:
    """Why *capability_type* cannot run on *body*: a slot it needs that the body does not fill, or
    fills with another kind of device (specs/device.md, "Needs"); ``None`` when it can."""
    slots = body.slots
    for slot, kind in capability_type.needs.items():
        filled = slots.get(slot)
        if filled is None:
            return f"needs a {slot}; embodiment {body.name!r} fills no such slot"
        if not issubclass(filled, kind):
            return (
                f"needs a {kind.__name__} in the {slot} slot; embodiment {body.name!r} fills "
                f"it with a {filled.__name__}"
            )
    return None


def _check_needs(
    name: str, capability_type: type[Capability], body: Any, *, path: str
) -> None:
    """Refuse an activated capability that cannot run on *body* (``_needs_problem``)."""
    why = _needs_problem(capability_type, body)
    if why is not None:
        raise ValueError(f"config file {path!r}: capability {name!r} {why}")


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
