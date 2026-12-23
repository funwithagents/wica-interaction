"""Functional tests for the registry (specs/session.md, "The registry"): what is installed, by
name, read from the entry points packages declare, and what an app adds from code."""

from __future__ import annotations

import importlib.metadata
import sys
from importlib.metadata import EntryPoint
from typing import Any

import pytest

from wica_interaction.capability import Capability
from wica_interaction.embodiment import Embodiment
from wica_interaction.registry import (
    CAPABILITIES_GROUP,
    EMBODIMENTS_GROUP,
    Registry,
)


class _Game(Capability):
    type_name = "game"

    @classmethod
    def parse(cls, settings: Any, context: Any) -> Any:
        return settings

    @classmethod
    def from_definition(cls, name: str, settings: Any, context: Any) -> _Game:
        return cls(name, "plays a game")


class _OtherGame(_Game):
    """Another package's capability of the same name."""


class _Arm(Embodiment):
    type_name = "arm"

    @classmethod
    def parse(
        cls, name: str, config: Any, *, devices: Any, capabilities: Any, path: str
    ) -> Any:
        return config

    @classmethod
    def from_config(cls, config: Any) -> _Arm:
        return cls("arm")


NOT_A_CLASS = object()
RENAMED = type("Renamed", (_Game,), {"type_name": "chess"})


def _capability(name: str, attribute: str, extras: str = "") -> EntryPoint:
    """An entry point naming *attribute* of this module, as a package would declare it."""
    return EntryPoint(name, f"{__name__}:{attribute}{extras}", CAPABILITIES_GROUP)


def _embodiment(name: str, attribute: str, extras: str = "") -> EntryPoint:
    return EntryPoint(name, f"{__name__}:{attribute}{extras}", EMBODIMENTS_GROUP)


# --- What is installed ---------------------------------------------------------------------------


def test_the_apps_own_types_are_found_by_name() -> None:
    registry = Registry.installed()

    assert {"computer", "reachy"} <= set(registry.embodiment_names)
    assert {"hearing", "hand_signs", "speech"} <= set(registry.capability_names)
    assert registry.capability("hearing").type_name == "hearing"
    assert registry.embodiment("computer").type_name == "computer"


def test_the_groups_are_the_ones_pyproject_declares() -> None:
    capabilities = importlib.metadata.entry_points(group=CAPABILITIES_GROUP)
    embodiments = importlib.metadata.entry_points(group=EMBODIMENTS_GROUP)
    assert {"hearing", "hand_signs", "speech"} <= {e.name for e in capabilities}
    assert {"computer", "reachy"} <= {e.name for e in embodiments}


def test_a_type_another_package_declares_is_found() -> None:
    registry = Registry(
        capabilities=[_capability("game", "_Game")],
        embodiments=[_embodiment("arm", "_Arm")],
    )

    assert registry.capability_names == ("game",)
    assert registry.capability("game") is _Game
    assert registry.embodiment("arm") is _Arm


def test_listing_the_names_loads_nothing() -> None:
    """A computer-only install lists the robot without importing its SDK: a class is loaded when
    its name is looked up, not before."""
    registry = Registry(capabilities=[_capability("game", "no_such_attribute")])

    assert registry.capability_names == ("game",)  # no load, so no error
    with pytest.raises(ValueError, match="'game'.*failed to load"):
        registry.capability("game")


def test_an_empty_registry_knows_nothing() -> None:
    registry = Registry()
    assert registry.capability_names == () and registry.embodiment_names == ()
    with pytest.raises(
        ValueError, match=r"unknown capability type 'game' \(installed: none\)"
    ):
        registry.capability("game")


# --- What a lookup refuses -----------------------------------------------------------------------


def test_an_unknown_name_lists_the_names_there_are() -> None:
    registry = Registry(capabilities=[_capability("game", "_Game")])
    with pytest.raises(
        ValueError, match=r"unknown capability type 'chess' \(installed: 'game'\)"
    ):
        registry.capability("chess")
    with pytest.raises(ValueError, match="unknown embodiment type 'arm'"):
        registry.embodiment("arm")


def test_a_class_that_fails_to_load_names_the_extra_its_entry_gives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "wica_interaction_missing_sdk", None)
    entry = EntryPoint(
        "arm", "wica_interaction_missing_sdk:Arm [arm]", EMBODIMENTS_GROUP
    )
    with pytest.raises(
        ValueError,
        match=r"the arm embodiment needs the 'arm' extra \(install .*\[arm\]\)",
    ):
        Registry(embodiments=[entry]).embodiment("arm")

    # Without an extra to name, the failure itself.
    plain = EntryPoint("arm", "wica_interaction_missing_sdk:Arm", EMBODIMENTS_GROUP)
    with pytest.raises(ValueError, match="embodiment type 'arm'.*failed to load"):
        Registry(embodiments=[plain]).embodiment("arm")


@pytest.mark.parametrize("attribute", ["NOT_A_CLASS", "RENAMED", "_Arm"])
def test_an_entry_that_is_not_a_type_of_its_name_is_refused(attribute: str) -> None:
    registry = Registry(capabilities=[_capability("game", attribute)])
    with pytest.raises(ValueError, match="is not a capability type named 'game'"):
        registry.capability("game")


def test_a_name_two_packages_declare_is_refused_when_it_is_used() -> None:
    """Never resolved by install order: the lookup names both. A name nobody looks up harms
    nothing."""
    registry = Registry(
        capabilities=[
            _capability("game", "_Game"),
            _capability("game", "_OtherGame"),
            _capability("notes", "_Game"),
        ]
    )

    assert registry.capability_names == ("game", "notes")  # listing is harmless
    with pytest.raises(ValueError) as refused:
        registry.capability("game")
    message = str(refused.value)
    assert "capability type 'game' is declared by two installed packages" in message
    assert f"{__name__}:_Game" in message and f"{__name__}:_OtherGame" in message


def test_two_entries_naming_the_same_class_are_one() -> None:
    """Some install modes list a package twice."""
    registry = Registry(
        capabilities=[_capability("game", "_Game"), _capability("game", "_Game")]
    )
    assert registry.capability("game") is _Game


# --- From code -----------------------------------------------------------------------------------


def test_a_class_added_from_code_is_found_under_its_type_name_or_a_given_one() -> None:
    registry = Registry()
    registry.add_capability(_Game)
    registry.add_capability(_OtherGame, name="other_game")
    registry.add_embodiment(_Arm)

    assert registry.capability("game") is _Game
    assert registry.capability("other_game") is _OtherGame
    assert registry.embodiment("arm") is _Arm
    assert registry.capability_names == ("game", "other_game")


def test_a_class_added_from_code_wins_and_settles_an_ambiguity() -> None:
    registry = Registry(
        capabilities=[_capability("game", "_Game"), _capability("game", "_OtherGame")]
    )
    registry.add_capability(_OtherGame)
    assert registry.capability("game") is _OtherGame


def test_a_class_with_no_type_name_needs_a_name_to_be_added_under() -> None:
    registry = Registry()
    with pytest.raises(ValueError, match="sets no type_name"):
        registry.add_capability(Capability)
    registry.add_capability(Capability, name="plain")
    assert registry.capability("plain") is Capability


# --- Presets (specs/session.md, "The registry"; specs/configuration.md, "Presets") ---------------


def test_a_types_presets_are_found_by_its_entry_point_without_importing_it(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "acme_presets"
    (package / "presets").mkdir(parents=True)
    (package / "__init__.py").write_text("raise ImportError('not to be imported')\n")
    for name in ("sim", "robot"):
        (package / "presets" / f"{name}.json").write_text("{}")
    (package / "presets" / "notes.txt").write_text("not a preset")
    monkeypatch.syspath_prepend(str(tmp_path))
    registry = Registry(
        embodiments=[
            EntryPoint(name="acme", value="acme_presets:Body", group=EMBODIMENTS_GROUP)
        ]
    )

    assert registry.presets("embodiment", "acme") == package / "presets"
    assert registry.preset_names("embodiment", "acme") == ("robot", "sim")
    assert "acme_presets" not in sys.modules
    # Another kind, or a name nobody declares, ships none.
    assert registry.presets("capability", "acme") is None
    assert registry.preset_names("embodiment", "nobody") == ()


def test_the_installed_bodies_ship_their_presets_and_a_type_without_a_folder_none() -> (
    None
):
    registry = Registry.installed()
    assert registry.preset_names("embodiment", "computer") == ("laptop",)
    assert registry.preset_names("embodiment", "naoqi") == (
        "robot",
        "sim-desktop",
        "sim-headless",
    )
    assert registry.presets("capability", "hearing") is None


def test_a_class_added_from_code_has_its_presets_beside_its_module() -> None:
    from wica_interaction.embodiments.reachy.embodiment import ReachyEmbodiment

    registry = Registry()
    registry.add_embodiment(ReachyEmbodiment, name="my_reachy")
    assert registry.preset_names("embodiment", "my_reachy") == (
        "robot",
        "sim-desktop",
        "sim-headless",
    )
