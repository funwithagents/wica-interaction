"""The package's areas keep to their import rules (specs/project.md, "Layout").

The core is what a body, a capability, an external agent and the app are written against, so it
imports none of them; a body, a capability or an external agent imports only the core, so that each
can later move to a repository of its own by moving its folder. A library that recognizes, speaks, sees or drives hardware is named by one
area. The app is a consumer and may import anything.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

_PKG = Path(__file__).resolve().parent.parent / "src" / "wica_interaction"
_PACKAGED = ("embodiments", "capabilities", "agents")

# The one area that imports each library (specs/project.md, "Layout"); the app may too.
_LIBRARY_OF = {
    "asr_engine": ("capabilities", "hearing"),
    "tts_engine": ("capabilities", "speech"),
    "vision_modules": ("capabilities", "hand_signs"),
    "sounddevice": ("embodiments", "computer"),
    "soundfile": ("embodiments", "computer"),
    "cv2": ("embodiments", "computer"),
    "reachy_mini_bridge": ("embodiments", "reachy"),
    "naoqi_bridge": ("embodiments", "naoqi"),
}


def _area(module: Path) -> tuple[str, ...]:
    """Where *module* lives: ``()`` for the core, ``("capabilities", "hearing")`` for a module of
    that capability, ``("app",)`` for the app."""
    parts = list(module.relative_to(_PKG).parts)
    top = parts[0]
    if top == "app":
        return ("app",)
    if top in _PACKAGED:
        return (top, parts[1]) if len(parts) > 2 else (top,)
    return ()


def _names(module: Path) -> set[str]:
    """Every dotted name *module* imports, anywhere in it (a lazy import included)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names |= {node.module} | {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
    return names


def _imported(module: Path) -> set[tuple[str, ...]]:
    """The areas of this package *module* imports."""
    found: set[tuple[str, ...]] = set()
    for name in _names(module):
        parts = name.split(".")
        if parts[0] != "wica_interaction" or len(parts) < 2:
            continue
        if parts[1] == "app":
            found.add(("app",))
        elif parts[1] in _PACKAGED and len(parts) > 2:
            found.add((parts[1], parts[2]))
    return found


def _modules() -> list[Path]:
    return sorted(_PKG.rglob("*.py"))


def test_the_core_imports_no_embodiment_no_capability_and_not_the_app() -> None:
    broken = {
        name: sorted(found)
        for module in _modules()
        if _area(module) == ()
        for name in [module.relative_to(_PKG).as_posix()]
        for found in [_imported(module)]
        if found
    }
    assert not broken, (
        f"core modules importing an area built on the core: {broken}. The core reaches a body or "
        "a capability by name, through its entry point."
    )


def test_an_area_imports_only_the_core() -> None:
    broken: dict[str, list[tuple[str, ...]]] = {}
    for module in _modules():
        own = _area(module)
        if own == () or own == ("app",):
            continue
        name = module.relative_to(_PKG).as_posix()
        others = sorted(area for area in _imported(module) if area != own)
        if others:
            broken[name] = others
    assert not broken, (
        f"an area importing another one: {broken}. What two areas share belongs in the "
        "core."
    )


def test_a_kind_of_device_stands_on_the_base_alone() -> None:
    """The base knows no kind, and no kind knows another (specs/device.md, "Devices")."""
    kinds = ("microphone_device", "camera_device", "speaker_device")
    for name, own in {"device": set(), **{k: {"device"} for k in kinds}}.items():
        core = {
            n.split(".")[1]
            for n in _names(_PKG / f"{name}.py")
            if n.startswith("wica_interaction.")
        }
        assert core == own, name


def test_a_library_is_imported_by_its_own_area_alone() -> None:
    broken: dict[str, list[str]] = {}
    imported: set[str] = set()
    for module in _modules():
        own = _area(module)
        libraries = {name.split(".")[0] for name in _names(module)} & set(_LIBRARY_OF)
        if own == ("app",):
            continue
        imported |= libraries
        others = sorted(lib for lib in libraries if _LIBRARY_OF[lib] != own)
        if others:
            broken[module.relative_to(_PKG).as_posix()] = others
    assert not broken, (
        f"modules importing a library of another area: {broken}. A device deals in the core's own "
        "types (`microphone_device`, `camera_device`, `speaker_device`)."
    )
    assert imported == set(_LIBRARY_OF)  # the table names nothing nobody imports


@pytest.mark.parametrize(
    ("absent", "modules"),
    [
        (
            sorted(_LIBRARY_OF),
            [
                "wica_interaction.app.main",
                "wica_interaction.session",
                "wica_interaction.device",
                "wica_interaction.microphone_device",
                "wica_interaction.camera_device",
                "wica_interaction.speaker_device",
                "wica_interaction.latency",
                "wica_interaction.embodiments.computer.embodiment",
                "wica_interaction.agents.realtime.agent",
            ],
        ),
        (
            ["asr_engine", "tts_engine", "vision_modules"],
            [
                "wica_interaction.embodiments.reachy.config",
                "wica_interaction.embodiments.naoqi.embodiment",
            ],
        ),
    ],
)
def test_it_loads_without_the_libraries_of_the_others(
    absent: list[str], modules: list[str]
) -> None:
    """In a process of its own, where importing one of *absent* fails: what an install that lacks
    them would meet."""
    code = (
        "import importlib, sys\n"
        f"for name in {absent!r}: sys.modules[name] = None\n"
        f"for name in {modules!r}: importlib.import_module(name)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
