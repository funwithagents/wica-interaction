"""The registry: what is installed, by name (specs/session.md, "The registry").

A config holds type names (``"type": "hearing"``, ``"type": "reachy"``); the class behind each is
declared by the package that provides it, as a Python entry point. The registry reads those
declarations and translates a name into its class, and does nothing else. So a package installed
next to the app adds a body, a capability or an external agent without the app naming it, and the core imports none
of them.

Reading the declarations imports nothing: a class is loaded when its name is looked up, so listing
what a computer-only install offers never imports a robot's SDK.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import inspect
from collections.abc import Iterable
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from wica_interaction.capability import Capability
from wica_interaction.embodiment import Embodiment
from wica_interaction.external_agent import ExternalAgent

if TYPE_CHECKING:
    from wica_interaction.setup import TypeSetup

# The entry point groups a package declares its classes under.
EMBODIMENTS_GROUP = "wica_interaction.embodiments"
CAPABILITIES_GROUP = "wica_interaction.capabilities"
AGENTS_GROUP = "wica_interaction.agents"
# Each type's setup module, by type name (specs/setup.md, "Found by name").
SETUP_GROUP = "wica_interaction.setup"
# A config's kind of definition, to its group.
_GROUPS = {
    "embodiment": EMBODIMENTS_GROUP,
    "capability": CAPABILITIES_GROUP,
    "agent": AGENTS_GROUP,
}
# The folder a type's presets are in, next to its module (specs/configuration.md, "Presets").
PRESETS_FOLDER = "presets"

T = TypeVar("T", Embodiment, Capability, ExternalAgent)


class Registry:
    """The body types, the capability types and the external agent types a config can name.

    ``Registry.installed()`` is what the entry points declare; ``Registry()`` is empty, for a test
    or an app that names everything itself. A class added from code (``add_embodiment``,
    ``add_capability``) wins over the entry points: that is how a name two packages declare is
    settled, how a built-in is replaced on purpose, and how a class no package declares becomes a
    type a config can name."""

    def __init__(
        self,
        *,
        embodiments: Iterable[EntryPoint] = (),
        capabilities: Iterable[EntryPoint] = (),
        agents: Iterable[EntryPoint] = (),
        setups: Iterable[EntryPoint] = (),
    ) -> None:
        self._declared: dict[str, dict[str, list[EntryPoint]]] = {
            EMBODIMENTS_GROUP: _by_name(embodiments),
            CAPABILITIES_GROUP: _by_name(capabilities),
            AGENTS_GROUP: _by_name(agents),
        }
        groups = (EMBODIMENTS_GROUP, CAPABILITIES_GROUP, AGENTS_GROUP)
        self._added: dict[str, dict[str, Any]] = {group: {} for group in groups}
        self._loaded: dict[str, dict[str, Any]] = {group: {} for group in groups}
        self._setups: dict[str, list[EntryPoint]] = _by_name(setups)
        self._setup_modules: dict[str, Any] = {}

    @classmethod
    def installed(cls) -> Registry:
        """What the installed packages declare, read without importing any of them."""
        return cls(
            embodiments=importlib.metadata.entry_points(group=EMBODIMENTS_GROUP),
            capabilities=importlib.metadata.entry_points(group=CAPABILITIES_GROUP),
            agents=importlib.metadata.entry_points(group=AGENTS_GROUP),
            setups=importlib.metadata.entry_points(group=SETUP_GROUP),
        )

    # --- Names -----------------------------------------------------------------------------------

    @property
    def embodiment_names(self) -> tuple[str, ...]:
        """Every body type a config can name, sorted. Nothing is loaded."""
        return self._names(EMBODIMENTS_GROUP)

    @property
    def capability_names(self) -> tuple[str, ...]:
        """Every capability type a config can name, sorted. Nothing is loaded."""
        return self._names(CAPABILITIES_GROUP)

    @property
    def agent_names(self) -> tuple[str, ...]:
        """Every external agent type a config can name, sorted. Nothing is loaded."""
        return self._names(AGENTS_GROUP)

    def _names(self, group: str) -> tuple[str, ...]:
        return tuple(sorted({*self._declared[group], *self._added[group]}))

    # --- Lookup ----------------------------------------------------------------------------------

    def embodiment(self, name: str) -> type[Embodiment]:
        """The body class *name* stands for, loaded now. ``ValueError`` when the name is unknown,
        declared by two packages, fails to load, or is not such a class."""
        return self._lookup(EMBODIMENTS_GROUP, name, Embodiment, "embodiment")

    def capability(self, name: str) -> type[Capability]:
        """The capability class *name* stands for, loaded now. ``ValueError`` as for a body."""
        return self._lookup(CAPABILITIES_GROUP, name, Capability, "capability")

    def agent(self, name: str) -> type[ExternalAgent]:
        """The external agent class *name* stands for, loaded now. ``ValueError`` as for a body."""
        return self._lookup(AGENTS_GROUP, name, ExternalAgent, "agent")

    def _lookup(self, group: str, name: str, base: type[T], label: str) -> type[T]:
        added = self._added[group].get(name)
        if added is not None:
            return added
        loaded = self._loaded[group].get(name)
        if loaded is not None:
            return loaded
        # Two entries naming the same class are one: some install modes list a package twice.
        entries = list(
            {
                entry.value: entry for entry in self._declared[group].get(name, ())
            }.values()
        )
        if not entries:
            known = ", ".join(repr(n) for n in self._names(group)) or "none"
            raise ValueError(f"unknown {label} type {name!r} (installed: {known})")
        if len(entries) > 1:
            declared = " and ".join(f"{_package(e)} ({e.value})" for e in entries)
            raise ValueError(
                f"{label} type {name!r} is declared by two installed packages: {declared}; "
                "add the one to use to the registry from code"
            )
        (entry,) = entries
        try:
            found = entry.load()
        except Exception as exc:
            raise ValueError(_load_failure(entry, label, exc)) from exc
        if (
            not isinstance(found, type)
            or not issubclass(found, base)
            or found.type_name != name
        ):
            raise ValueError(
                f"{label} type {name!r} ({entry.value}) is not {_article(label)} {label} type "
                f"named {name!r}"
            )
        self._loaded[group][name] = found
        return found

    # --- Presets ---------------------------------------------------------------------------------

    def presets(self, kind: str, name: str) -> Path | None:
        """The ``presets`` folder of type *name* of *kind* (``"embodiment"``, ``"capability"`` or
        ``"agent"``), or ``None`` when it ships none or is unknown (specs/session.md, "The
        registry"). Nothing of the type is imported: the folder is found from its entry point's
        module with ``find_spec``, which imports that module's parents only; for a class added from
        code, beside the class's module. ``ValueError`` for a name two packages declare."""
        group = _GROUPS[kind]
        added = self._added[group].get(name)
        if added is not None:
            folder = Path(inspect.getfile(added)).parent / PRESETS_FOLDER
            return folder if folder.is_dir() else None
        entries = list(
            {
                entry.value: entry for entry in self._declared[group].get(name, ())
            }.values()
        )
        if not entries:
            return None
        if len(entries) > 1:
            self._lookup(group, name, Embodiment, kind)  # raises: declared twice
        try:
            spec = importlib.util.find_spec(entries[0].module)
        except (ImportError, ValueError):
            return None
        if spec is None or spec.origin is None:
            return None
        folder = Path(spec.origin).parent / PRESETS_FOLDER
        return folder if folder.is_dir() else None

    def preset_names(self, kind: str, name: str) -> tuple[str, ...]:
        """The presets type *name* ships, by name (each file's stem), sorted."""
        folder = self.presets(kind, name)
        if folder is None:
            return ()
        return tuple(sorted(path.stem for path in folder.glob("*.json")))

    # --- Classes that cannot load --------------------------------------------------------------

    def unloadable(self, kind: str, name: str) -> str | None:
        """Why type *name* of *kind* (``"embodiment"``, ``"capability"`` or ``"agent"``) is
        declared once but its class cannot be loaded: its extra not installed, a broken install.
        ``None`` when it loads, and for a name that is unknown, added from code or declared twice,
        which stay the loader's own refusals (specs/setup.md, "The check at launch")."""
        group = _GROUPS[kind]
        if name in self._added[group] or name in self._loaded[group]:
            return None
        entries = list(
            {
                entry.value: entry for entry in self._declared[group].get(name, ())
            }.values()
        )
        if len(entries) != 1:
            return None
        try:
            entries[0].load()
        except Exception as exc:  # noqa: BLE001 - any failure to load is the reason
            return _load_failure(entries[0], kind, exc)
        return None

    # --- Setups ----------------------------------------------------------------------------------

    def setup(self, name: str) -> TypeSetup:
        """Type *name*'s setup, its module loaded now: the entry point's, else, for a class
        added from code, a ``setup`` module next to the class's package, else the defaults
        (specs/setup.md, "Found by name"). Loading it imports nothing of the type's class.
        ``ValueError`` for a name two packages declare."""
        from wica_interaction.setup import TypeSetup

        if name in self._setup_modules:
            return TypeSetup(self._setup_modules[name], name)
        entries = list({e.value: e for e in self._setups.get(name, ())}.values())
        if len(entries) > 1:
            declared = " and ".join(f"{_package(e)} ({e.value})" for e in entries)
            raise ValueError(
                f"the setup of type {name!r} is declared by two installed packages: {declared}"
            )
        module: Any = None
        if entries:
            module = importlib.import_module(entries[0].value)
        else:
            added = next(
                (group[name] for group in self._added.values() if name in group), None
            )
            if added is not None:
                package = added.__module__.rpartition(".")[0]
                candidate = f"{package}.setup" if package else ""
                if candidate and _findable(candidate):
                    module = importlib.import_module(candidate)
        self._setup_modules[name] = module
        return TypeSetup(module, name)

    # --- From code -------------------------------------------------------------------------------

    def add_embodiment(
        self, body: type[Embodiment], *, name: str | None = None
    ) -> None:
        """Make *body* the body type *name* (its ``type_name`` by default) stands for."""
        self._added[EMBODIMENTS_GROUP][_name_of(body, name, "embodiment")] = body

    def add_capability(
        self, kind: type[Capability], *, name: str | None = None
    ) -> None:
        """Make *kind* the capability type *name* (its ``type_name`` by default) stands for."""
        self._added[CAPABILITIES_GROUP][_name_of(kind, name, "capability")] = kind

    def add_agent(self, kind: type[ExternalAgent], *, name: str | None = None) -> None:
        """Make *kind* the external agent type *name* (its ``type_name`` by default) stands for."""
        self._added[AGENTS_GROUP][_name_of(kind, name, "agent")] = kind


def _findable(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _by_name(entries: Iterable[EntryPoint]) -> dict[str, list[EntryPoint]]:
    declared: dict[str, list[EntryPoint]] = {}
    for entry in entries:
        declared.setdefault(entry.name, []).append(entry)
    return declared


def _name_of(found: type[Any], name: str | None, label: str) -> str:
    chosen = name if name is not None else found.type_name
    if not chosen:
        raise ValueError(
            f"{found.__name__} sets no type_name: give the {label} type a name to add it under"
        )
    return chosen


def _package(entry: EntryPoint) -> str:
    """The distribution that declares *entry*, for a message."""
    dist = entry.dist
    return dist.name if dist is not None else "a package"


def _article(label: str) -> str:
    return "an" if label[0] in "aeiou" else "a"


def _load_failure(entry: EntryPoint, label: str, exc: Exception) -> str:
    """Why *entry* could not be loaded, naming the extra to install when the entry gives one
    (``reachy = "…:ReachyEmbodiment [reachy]"``)."""
    if entry.extras:
        extras = ",".join(entry.extras)
        return (
            f"the {entry.name} {label} needs the {extras!r} extra "
            f"(install {_package(entry)}[{extras}]): {exc}"
        )
    return f"{label} type {entry.name!r} ({entry.value}) failed to load: {exc}"
