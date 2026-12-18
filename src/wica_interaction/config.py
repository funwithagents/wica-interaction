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

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from wica.config import WicaConfig

from wica_interaction.capability import (
    BodyConfig,
    Capability,
    ParseContext,
    written_for,
)
from wica_interaction.embodiment import Embodiment
from wica_interaction.external_agent import ExternalAgent
from wica_interaction.registry import Registry

# The top-level keys a config may carry.
SECTIONS = frozenset(
    {"persona_file", "wica", "agent", "embodiments", "capabilities", "activated"}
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
_ACTIVATED_BODY_KEYS = frozenset({"name", "devices", "capabilities"})

# The capability the app builds always, which a file cannot define.
PAGE = "page"


# The body of a file with `wica` alone: the computer, at its defaults, with nothing activated.
_DEFAULT_BODY = "computer"


@dataclass(frozen=True)
class CapabilityDefinition:
    """An activated capability definition of the file: its name, its type, and what the type's
    ``parse`` returned of its ``config``."""

    name: str
    type: type[Capability]
    settings: Any


@dataclass(frozen=True)
class AgentDefinition:
    """The file's external agent (specs/external-agent.md, "The config"): its type's name, its class, and
    what the class's ``parse`` returned of its ``config``."""

    name: str
    type: type[ExternalAgent]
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

    def embodiment(self) -> Embodiment:
        """The body this config describes, constructed through its class (no I/O: whoever runs
        it enters it)."""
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
    if not isinstance(embodiments, Mapping) or len(embodiments) != 1:
        problems.append(
            "'embodiments' must hold exactly one definition: switching body is not built yet"
        )
        return problems
    ((body_name, definition),) = embodiments.items()
    problems.where = f"embodiments.{body_name}"
    problems.extend(_definition_problems("embodiment", body_name, definition))
    defined = capabilities or {}
    if not isinstance(defined, Mapping):
        problems.append("'capabilities' must be an object, one definition per name")
        return problems
    for name, capability in defined.items():
        problems.where = f"capabilities.{name}"
        problems.extend(_definition_problems("capability", name, capability))
    problems.where = "capabilities.page"
    if PAGE in defined:
        problems.append("'page' cannot be defined: the app builds it always")
    if problems:
        return problems
    problems.where = f"embodiments.{body_name}"
    if definition["type"] not in registry.embodiment_names:
        known = ", ".join(repr(n) for n in registry.embodiment_names) or "none"
        problems.append(
            f"embodiment {body_name!r} has an unknown type {definition['type']!r} "
            f"(installed: {known})"
        )
        return problems
    try:
        body = registry.embodiment(definition["type"])
    except ValueError as exc:
        # Its class cannot be loaded (its extra is not installed), or two packages declare it.
        problems.append(str(exc))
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
    for name in _names(chosen.get("devices"), "activated.embodiment.devices", problems):
        if name not in body.fills:
            problems.append(
                f"embodiment {body_name!r} has no {name!r} device "
                f"(a {body.type_name} has "
                f"{', '.join(repr(d) for d in body.fills) or 'none'})"
            )
    of_body = _names(
        chosen.get("capabilities"), "activated.embodiment.capabilities", problems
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
                problems.append(f"{name!r} needs {needed!r} activated")

    problems.where = "activated.capabilities"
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
class ConfigReport:
    """What a file describes and everything wrong with it, read without building anything: the
    body (its name and type, ``None`` when it could not be read), each device its type has and
    whether it is on, the body's catalogue then the definitions, and the problems."""

    body: str | None
    devices: Mapping[str, bool]
    capabilities: tuple[Listed, ...]
    problems: tuple[Problem, ...]


class _Stop(Exception):
    """The examination stops: the loader's first problem, or a part nothing after can be read
    without."""


class _Examination:
    """One reading of a document, shared by the loader and the check so the two cannot disagree:
    each problem is recorded; the loader stops at the first (raising it), the check reads on."""

    def __init__(self, *, path: str, stop_at_first: bool) -> None:
        self.path = path
        self.stop_at_first = stop_at_first
        self.problems: list[Problem] = []
        self.error: ValueError | None = None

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


def _examine(
    data: Mapping[str, Any],
    *,
    base_dir: str,
    path: str,
    registry: Registry | None,
    exam: _Examination,
) -> tuple[WicaInteractionConfig | None, ConfigReport]:
    """Read *data* as the loader does, recording each problem in *exam*: the shape and the rules,
    WICA's config, the body through its class, the external agent, then every definition, each
    activated, ready or unavailable (specs/activation.md, "The config"). Returns the config (``None``
    with a problem) and the report."""
    registry = registry if registry is not None else Registry.installed()
    listed: list[Listed] = []
    devices: dict[str, bool] = {}
    body_label: str | None = None

    def report() -> ConfigReport:
        return ConfigReport(body_label, devices, tuple(listed), tuple(exam.problems))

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
        ((body_name, definition),) = embodiments.items()
        where_body = f"embodiments.{body_name}"
        try:
            body_type = registry.embodiment(definition["type"])
        except ValueError as exc:
            exam.fatal(where_body, str(exc))
            raise  # unreachable: fatal raises
        body_label = f"{body_name} ({body_type.type_name})"
        activated = data.get("activated") or {}
        chosen = activated.get("embodiment") or {}
        on_devices = tuple(chosen.get("devices") or ())
        on_body = tuple(chosen.get("capabilities") or ())
        devices.update({slot: slot in on_devices for slot in body_type.fills})
        try:
            body_config: BodyConfig = body_type.parse(
                body_name,
                definition.get("config") or {},
                devices=on_devices,
                capabilities=on_body,
                path=path,
            )
        except ValueError as exc:
            exam.fatal(where_body, _bare(str(exc), path), exc)
            raise  # unreachable: fatal raises

        defined: Mapping[str, Mapping[str, Any]] = data.get("capabilities") or {}
        names: list[str] = list(activated.get("capabilities") or [])
        context = ParseContext(path=path, body=body_config)
        agent: AgentDefinition | None = None
        try:
            agent = _parse_agent(
                data.get("agent"),
                registry=registry,
                context=context,
                activated={name: defined[name]["type"] for name in names},
                path=path,
            )
        except ValueError as exc:
            exam.problem("agent", _bare(str(exc), path), exc)
        stands_for = agent.type.stands_for(agent.settings) if agent is not None else ()

        for name, own_type in body_type.catalogue.items():
            reason = body_config.unavailable.get(name, "")
            if not reason and name in stands_for:
                reason = "the agent does that job itself"
            state = (
                "activated"
                if name in on_body
                else ("unavailable" if reason else "ready")
            )
            listed.append(
                Listed(
                    f"{body_name}.{name}",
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

            def mark(
                state: str,
                reason: str = "",
                *,
                name: str = name,
                kind: str = kind,
                description: str = description,
                needs: tuple[str, ...] = needs,
                requires: tuple[str, ...] = requires,
            ) -> None:
                listed.append(
                    Listed(name, kind, description, needs, requires, state, reason)
                )

            # A class written for a body type runs only in a body of that type; checked before
            # its `parse`, which may read the body's config as that type's (specs/device.md, "What
            # is active").
            if not written_for(capability_type, body_type):
                why = (
                    f"is for a {capability_type.embodiment} embodiment; embodiment "
                    f"{body_name!r} is a {body_type.type_name}"
                )
                if on:
                    exam.problem(where, f"capability {name!r} {why}")
                else:
                    unavailable[name] = why
                    mark("unavailable", why)
                continue
            try:
                settings = capability_type.parse(
                    dict(entry.get("config") or {}), context
                )
            except ValueError as exc:
                exam.problem(where, _bare(str(exc), path), exc)
                continue
            except Exception as exc:  # noqa: BLE001 - a class's parse may raise anything; named
                message = f"capability {name!r}: {exc}"
                exam.problem(
                    where, message, ValueError(f"config file {path!r}: {message}")
                )
                continue
            if not on:
                why = (
                    f"agent {agent.name!r} does the job of {kind!r} itself"
                    if agent is not None and kind in stands_for
                    else _needs_problem(capability_type, body_config)
                )
                if why is not None:
                    unavailable[name] = why
                    mark("unavailable", why)
                    continue
            parsed[name] = CapabilityDefinition(name, capability_type, settings)
            mark("activated" if on and kind not in on_body else "ready")

        definitions: list[CapabilityDefinition] = []
        set_aside: list[str] = []
        for name in names:
            found = parsed.get(name)
            if found is None:
                continue  # its problem is recorded
            # One capability of a kind is on at start: the body's own, when its list activates
            # one of this type's name, and the definition waits ready (specs/device.md, "What is
            # active").
            if defined[name]["type"] in on_body:
                set_aside.append(name)
                continue
            why = _needs_problem(found.type, body_config)
            if why is not None:
                exam.problem(f"capabilities.{name}", f"capability {name!r} {why}")
                continue
            definitions.append(found)
        on_at_start = {*on_body, *(d.name for d in definitions), *stands_for}
        for found in definitions:
            for required in found.type.requires:
                if required not in on_at_start:
                    exam.problem(
                        f"capabilities.{found.name}",
                        f"capability {found.name!r} needs {required!r} activated",
                    )
        if exam.problems or wica is None:
            return None, report()
        activated_names = {d.name for d in definitions}
        config = WicaInteractionConfig(
            wica=wica,
            body=body_config,
            capabilities=tuple(definitions),
            base_dir=base_dir,
            persona_file=persona_file,
            body_type=body_type,
            set_aside=tuple(set_aside),
            agent=agent,
            ready=tuple(d for n, d in parsed.items() if n not in activated_names),
            unavailable=unavailable,
        )
        return config, report()
    except _Stop:
        return None, report()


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
) -> WicaInteractionConfig:
    """Build the config from an already-parsed document (``_examine``), raising the first problem:
    a ``ValueError`` for anything wrong with it — and for a body whose extra is not installed —
    so the entry point has one thing to catch."""
    exam = _Examination(path=path, stop_at_first=True)
    config, _ = _examine(
        data, base_dir=base_dir, path=path, registry=registry, exam=exam
    )
    if exam.error is not None:
        raise exam.error
    if config is None:  # a problem with no error of its own cannot stop the loader
        raise ValueError(f"config file {path!r}: {exam.problems[0].message}")
    return config


def config_report(
    data: Mapping[str, Any],
    *,
    registry: Registry | None = None,
    activated: Mapping[str, Any] | None = None,
    base_dir: str | None = None,
    source: str | None = None,
) -> ConfigReport:
    """Every problem of *data* and what it describes, raising nothing and building nothing
    (specs/activation.md, "The check that reports"). *activated* replaces the document's block, as
    an activation file does."""
    if activated is not None:
        data = {**data, "activated": activated}
    path = source if source is not None else "<config>"
    exam = _Examination(path=path, stop_at_first=False)
    _, report = _examine(
        data,
        base_dir=base_dir if base_dir is not None else ".",
        path=path,
        registry=registry,
        exam=exam,
    )
    return report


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
