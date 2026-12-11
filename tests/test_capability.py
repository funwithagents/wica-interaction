"""Functional tests for the capability's own module (specs/capability.md, "Capability types"):
finding the installed types by entry point. How the lifecycle builds, registers, wires, starts and
stops a capability is tested in ``tests/test_system.py``; a third-party type through the loader in
``tests/test_config.py``."""

from __future__ import annotations

import importlib.metadata
from typing import Any

import pytest

from wica_interaction import capability as capability_module
from wica_interaction.capability import ENTRY_POINT_GROUP, Capability, load_types


def test_the_apps_two_types_are_found_by_name() -> None:
    types = load_types()
    assert types["hearing"].type_name == "hearing"
    assert types["hand_signs"].type_name == "hand_signs"


class _Entry:
    """An entry point as `importlib.metadata` returns one."""

    def __init__(self, name: str, loaded: Any = None, error: Exception | None = None):
        self.name = name
        self.value = f"somewhere:{name.upper()}"
        self._loaded = loaded
        self._error = error

    def load(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._loaded


class _Game:
    type_name = "game"

    def parse(self, settings: Any, context: Any) -> Any:
        return settings

    def build(self, name: str, settings: Any, context: Any) -> Capability:
        return Capability(name, "plays a game")


def _installed(monkeypatch: pytest.MonkeyPatch, *entries: _Entry) -> None:
    def entry_points(*, group: str) -> tuple[_Entry, ...]:
        assert group == ENTRY_POINT_GROUP
        return entries

    monkeypatch.setattr(
        capability_module.importlib.metadata, "entry_points", entry_points
    )


def test_a_type_another_package_declares_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = _Game()
    _installed(monkeypatch, _Entry("game", game))
    assert load_types() == {"game": game}


def test_an_entry_that_fails_to_load_is_a_value_error_naming_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _installed(monkeypatch, _Entry("game", error=ImportError("no module named game")))
    with pytest.raises(
        ValueError, match="'game'.*failed to load.*no module named game"
    ):
        load_types()


@pytest.mark.parametrize(
    "loaded", [object(), type("Named", (_Game,), {"type_name": "chess"})()]
)
def test_an_entry_that_is_not_a_type_of_its_name_is_refused(
    monkeypatch: pytest.MonkeyPatch, loaded: Any
) -> None:
    _installed(monkeypatch, _Entry("game", loaded))
    with pytest.raises(ValueError, match="is not a capability type named 'game'"):
        load_types()


def test_the_group_is_the_one_pyproject_declares() -> None:
    names = {
        entry.name for entry in importlib.metadata.entry_points(group=ENTRY_POINT_GROUP)
    }
    assert {"hearing", "hand_signs"} <= names
