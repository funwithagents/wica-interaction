"""The package's areas keep to their import rules (specs/project.md, "Layout").

The core is what a body, a capability, an external agent and the app are written against, so it
imports none of them; a body, a capability or an external agent imports only the core, so that each can later move to a repository of
its own by moving its folder. The app is a consumer and may import anything.
"""

from __future__ import annotations

import ast
from pathlib import Path

_PKG = Path(__file__).resolve().parent.parent / "src" / "wica_interaction"

# Imports still crossing an area while the devices plan is being built
# (plans/202612141552_devices.md): each goes with the step named. An entry that is no longer
# needed fails the test, so the list only shrinks.
_PENDING: dict[str, set[tuple[str, ...]]] = {}


def _area(module: Path) -> tuple[str, ...]:
    """Where *module* lives: ``()`` for the core, ``("capabilities", "hearing")`` for a module of
    that capability, ``("app",)`` for the app."""
    parts = list(module.relative_to(_PKG).parts)
    top = parts[0]
    if top == "app":
        return ("app",)
    if top in ("embodiments", "capabilities", "agents"):
        return (top, parts[1]) if len(parts) > 2 else (top,)
    return ()


def _imported(module: Path) -> set[tuple[str, ...]]:
    """The areas of this package *module* imports, anywhere in it (a lazy import included)."""
    found: set[tuple[str, ...]] = set()
    for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        for name in names:
            parts = name.split(".")
            if parts[0] != "wica_interaction" or len(parts) < 2:
                continue
            if parts[1] == "app":
                found.add(("app",))
            elif (
                parts[1] in ("embodiments", "capabilities", "agents") and len(parts) > 2
            ):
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
        for found in [_imported(module) - _PENDING.get(name, set())]
        if found
    }
    assert not broken, (
        f"core modules importing an area built on the core: {broken}. The core reaches a body or "
        "a capability by name, through its entry point."
    )


def test_an_embodiment_a_capability_or_an_agent_imports_only_the_core() -> None:
    broken: dict[str, list[tuple[str, ...]]] = {}
    for module in _modules():
        own = _area(module)
        if own == () or own == ("app",):
            continue
        name = module.relative_to(_PKG).as_posix()
        others = sorted(
            area
            for area in _imported(module) - _PENDING.get(name, set())
            if area != own
        )
        if others:
            broken[name] = others
    assert not broken, (
        f"an embodiment, a capability or an agent importing another area: {broken}. What two "
        "areas share "
        "belongs in the core."
    )


def test_no_pending_exception_outlives_its_import() -> None:
    stale = {
        name: sorted(areas - _imported(_PKG / name))
        for name, areas in _PENDING.items()
        if areas - _imported(_PKG / name)
    }
    assert not stale, f"pending exceptions no longer needed, remove them: {stale}"
