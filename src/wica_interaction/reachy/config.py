"""The Reachy Mini embodiment's config: its definition under ``embodiments``.

``from_definition`` is what ``wica_interaction.config.load_config`` calls for a ``reachy``
definition. Its ``reachy`` block is a bridge config, every field, default and validation rule the
bridge's own — less the three parts the agent sees, which are capabilities and written under
``capabilities``: the voice (``speech`` → the bridge's ``tts``), face detection (``people`` →
``face_detection``, always enabled) and head tracking (``tracking`` → ``motion.tracking``). The
bridge's config is composed from the block and the capabilities listed, then handed whole to
``ReachyMiniConfig.from_dict``. See specs/reachy-embodiment.md, "Configuration".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from reachy_mini_bridge.config import ReachyMiniConfig

from wica_interaction.config import definition_keys

_DEFINITION_KEYS = frozenset({"reachy"})

# The parts of the bridge's config that are capabilities: (path in the bridge's config, capability).
_CAPABILITY_PARTS = (
    (("tts",), "speech"),
    (("face_detection",), "people"),
    (("motion", "tracking"), "tracking"),
)

# The face detector `people` uses when its settings name none.
_DEFAULT_DETECTOR = "yunet"


@dataclass
class ReachyConfig:
    """This embodiment's whole config: the bridge's config, and which capabilities are listed."""

    body: ClassVar[Literal["reachy"]] = "reachy"

    name: str
    reachy: ReachyMiniConfig
    capabilities: frozenset[str]

    @property
    def audio_source(self) -> Mapping[str, Any]:
        """The robot's own microphone, which the embodiment hands the recognizer."""
        return {"type": "custom"}


def from_definition(
    name: str, definition: Mapping[str, Any], *, path: str
) -> ReachyConfig:
    """This body's config from its *definition*. ``{}`` as the ``reachy`` block is the bridge's
    own defaults (the ``real`` backend, upstream defaults). Field-level errors propagate from the
    bridge's loader unchanged (its ``ConfigError`` is a ``ValueError`` subclass)."""
    definition_keys(definition, _DEFINITION_KEYS, name=name, path=path)
    block = definition.get("reachy")
    if block is None:
        block = {}
    if not isinstance(block, Mapping):
        raise ValueError(  # noqa: TRY004
            f"config file {path!r}: 'reachy' of embodiment {name!r} must be an object "
            "(the bridge's config)"
        )
    capabilities = definition.get("capabilities") or {}
    for (*parents, key), capability in _CAPABILITY_PARTS:
        node: Any = block
        for parent in parents:
            node = node.get(parent) if isinstance(node, Mapping) else None
        if isinstance(node, Mapping) and key in node:
            dotted = ".".join((*parents, key))
            raise ValueError(
                f"config file {path!r}: the 'reachy' block of embodiment {name!r} cannot "
                f"hold {dotted!r}: it is the {capability!r} capability, under its "
                "'capabilities'"
            )
    for capability, settings in capabilities.items():
        if not isinstance(settings, Mapping):
            raise ValueError(  # noqa: TRY004
                f"config file {path!r}: {capability!r} of embodiment {name!r} must be an object"
            )
    if capabilities.get("robot_control"):
        raise ValueError(
            f"config file {path!r}: 'robot_control' of embodiment {name!r} takes no settings"
        )
    bridge = _compose(block, capabilities, path=path, name=name)
    return ReachyConfig(
        name=name,
        reachy=ReachyMiniConfig.from_dict(bridge),
        capabilities=frozenset(capabilities),
    )


def _compose(
    block: Mapping[str, Any],
    capabilities: Mapping[str, Mapping[str, Any]],
    *,
    path: str,
    name: str,
) -> dict[str, Any]:
    """The bridge's config: the ``reachy`` block with each listed capability written into it."""
    bridge: dict[str, Any] = {**block}
    if "speech" in capabilities:
        bridge["tts"] = dict(capabilities["speech"])
    if "people" in capabilities:
        people = dict(capabilities["people"])
        if "enabled" in people:
            raise ValueError(
                f"config file {path!r}: 'people' of embodiment {name!r} has no 'enabled': "
                "it is on when activated"
            )
        if people.get("detector", _DEFAULT_DETECTOR) is None:
            raise ValueError(
                f"config file {path!r}: 'people' of embodiment {name!r} needs a detector"
            )
        bridge["face_detection"] = {
            "detector": _DEFAULT_DETECTOR,
            **people,
            "enabled": True,
        }
    if "tracking" in capabilities:
        motion = block.get("motion") or {}
        if not isinstance(motion, Mapping):
            motion = {}
        bridge["motion"] = {**motion, "tracking": dict(capabilities["tracking"])}
    return bridge
