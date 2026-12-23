"""``extends``: a definition's ``config`` merged over a preset its type ships or a file of its own
(specs/configuration.md, "`extends`: presets and shared files").

The loaders and the check resolve a document before reading anything else in it, so what a
type's ``parse`` receives is the merged ``config``, as if it had been written out whole: the
libraries' loaders never see ``extends``.

- ``"<type>:<name>"`` is a preset: ``<name>.json`` in the type's ``presets`` folder, found by the
  registry without importing the type. A preset may extend another preset of its type, never a
  file.
- A value ending in ``.json`` is a file, relative to the file that holds the ``extends``.
- Objects merge key by key; anything else replaces, ``null`` included; the extending side wins.
"""

from __future__ import annotations

import copy
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from wica_interaction.registry import Registry

KEY = "extends"

# The definitions a config holds, by top-level key, and their kind for the registry.
_MAPS = (("embodiments", "embodiment"), ("capabilities", "capability"))
_PRESET = re.compile(r"^(?P<type>[A-Za-z0-9_.-]+):(?P<name>[A-Za-z0-9_.-]+)$")


class ExtendsError(ValueError):
    """An ``extends`` that cannot be resolved; the message says why."""


@dataclass(frozen=True)
class Resolved:
    """A document with every definition's ``extends`` merged and removed."""

    data: dict[str, Any]
    # For each definition that extends: its dotted place ("embodiments.naoqi") and the chain,
    # nearest first ("presets/my-mac.json", "naoqi:sim-desktop").
    chains: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Each `extends` that could not be resolved: its place ("embodiments.naoqi.config.extends")
    # and why. The definition keeps its block as written, without `extends`.
    problems: Mapping[str, str] = field(default_factory=dict)


def merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    """*over* merged onto *base*, both left untouched: objects key by key, recursively; any other
    value of *over* (a list, a scalar, ``null``) replaces *base*'s whole."""
    merged = copy.deepcopy(dict(base))
    for key, value in over.items():
        below = merged.get(key)
        if isinstance(value, Mapping) and isinstance(below, Mapping):
            merged[key] = merge(below, value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def chain_text(chain: tuple[str, ...]) -> str:
    """A chain as a problem says it: ``the config extends A, which extends B``."""
    text = f"the config extends {chain[0]}"
    for ref in chain[1:]:
        text += f", which extends {ref}"
    return text


def resolve_extends(
    data: Mapping[str, Any],
    *,
    base_dir: str,
    registry: Registry | None = None,
) -> Resolved:
    """*data* with each definition's ``extends`` resolved (``embodiments``, ``capabilities``,
    ``agent``), relative paths located against *base_dir*. Raises nothing: a problem is recorded
    at its place. A definition or a ``config`` that is not an object is left for the shape to
    refuse."""
    registry = registry if registry is not None else Registry.installed()
    resolved = copy.deepcopy(dict(data))
    chains: dict[str, tuple[str, ...]] = {}
    problems: dict[str, str] = {}

    def resolve(definition: Any, place: str, kind: str) -> None:
        if not isinstance(definition, dict):
            return
        config = definition.get("config")
        type_name = definition.get("type")
        if not isinstance(config, dict) or KEY not in config:
            return
        ref = config.pop(KEY)
        if not isinstance(type_name, str):
            return
        try:
            base, chain = _load(
                ref,
                here=base_dir,
                type_name=type_name,
                kind=kind,
                registry=registry,
                seen=(),
                from_preset=False,
            )
        except ExtendsError as exc:
            problems[f"{place}.config.{KEY}"] = str(exc)
            return
        definition["config"] = merge(base, config)
        chains[place] = chain

    for key, kind in _MAPS:
        definitions = resolved.get(key)
        if isinstance(definitions, dict):
            for name, definition in definitions.items():
                resolve(definition, f"{key}.{name}", kind)
    resolve(resolved.get("agent"), "agent", "agent")
    return Resolved(resolved, chains, problems)


def _load(
    ref: Any,
    *,
    here: str,
    type_name: str,
    kind: str,
    registry: Registry,
    seen: tuple[tuple[str, str], ...],
    from_preset: bool,
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """The document *ref* names, its own ``extends`` merged under it, and the chain from *ref*
    down. *here* is the folder relative paths start from; *seen* the documents above it, each a
    key (an absolute path, or the preset) and its label as written, for the loop."""
    if not isinstance(ref, str) or not ref:
        raise ExtendsError(
            "must be a preset ('<type>:<name>') or a path to a .json file"
        )
    if ref.endswith(".json"):
        if from_preset:
            raise ExtendsError(
                f"a preset cannot extend a file ({ref!r}): only another preset of its type"
            )
        path = os.path.abspath(ref if os.path.isabs(ref) else os.path.join(here, ref))
        key, label, folder = path, ref, os.path.dirname(path)
        document = _read_file(path, ref)
    else:
        match = _PRESET.match(ref)
        if match is None:
            raise ExtendsError(
                f"{ref!r} is neither a preset ('<type>:<name>') nor a path to a .json file"
            )
        if match["type"] != type_name:
            raise ExtendsError(
                f"preset {ref!r} is for type {match['type']!r}, not {type_name!r}"
            )
        try:
            presets = registry.presets(kind, type_name)
        except ValueError as exc:
            raise ExtendsError(str(exc)) from exc
        names = registry.preset_names(kind, type_name)
        if presets is None or not names:
            raise ExtendsError(f"type {type_name!r} ships no presets")
        if match["name"] not in names:
            raise ExtendsError(
                f"unknown preset {ref!r}; {type_name!r} has {', '.join(names)}"
            )
        path = str(presets / f"{match['name']}.json")
        key, label, folder = f"preset:{ref}", ref, str(presets)
        document = _read_file(path, ref)
    if any(key == above for above, _ in seen):
        labels = [above_label for _, above_label in seen] + [label]
        raise ExtendsError(
            "the chain loops: "
            + labels[0]
            + "".join(f", which extends {each}" for each in labels[1:])
        )
    if KEY not in document:
        return document, (label,)
    below = document.pop(KEY)
    if not isinstance(below, str) or not below:
        # As at a definition: `null` or an empty value is no reference, not "nothing below".
        raise ExtendsError(
            f"{label}: extends must be a preset ('<type>:<name>') or a path to a .json file"
        )
    base, chain = _load(
        below,
        here=folder,
        type_name=type_name,
        kind=kind,
        registry=registry,
        seen=(*seen, (key, label)),
        from_preset=from_preset or not ref.endswith(".json"),
    )
    return merge(base, document), (label, *chain)


def _read_file(path: str, label: str) -> dict[str, Any]:
    from wica_interaction.config import read_config_file

    try:
        return read_config_file(path)
    except ValueError as exc:
        raise ExtendsError(f"{label}: {exc}") from exc
