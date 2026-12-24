"""Setup per type, and the check at launch (specs/setup.md).

A type's **setup** is a module of its own, found by the type's name (entry point group
``wica_interaction.setup``), that implements version 1 of app-setup's module contract over the
type's ``config`` block, as plain data: its schema, the extras it needs, what is wrong in it, what
this machine lacks to run it, preparing what can be prepared, a field's choices, one light real
run. It imports nothing heavy, so it answers on an install without the type's extra. Like the
libraries, it imports nothing from app-setup: app-setup is a dev dependency, whose
``check_contract`` the tests run on every setup.

``TypeSetup`` wraps a module, a missing function replaced by its default. ``compose`` builds a
type's contract from its own part and the libraries' contracts it embeds. ``check_machine`` runs
every part of a resolved config through its type's setup before any class is loaded: a part this
machine cannot run is blocked, with why, and the rest comes up.
"""

from __future__ import annotations

import importlib
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from dataclasses import field as dc_field
from types import ModuleType
from typing import TYPE_CHECKING, Any

from wica_interaction.log_context import in_component

if TYPE_CHECKING:
    from wica_interaction.registry import Registry

DISTRIBUTION = "wica-interaction"
# The version of app-setup's module contract the setups implement; a test checks it is
# app-setup's own.
CONTRACT_VERSION = 1
# The seven functions of the contract.
FUNCTIONS = (
    "config_schema",
    "required_extras",
    "check_config",
    "check_setup",
    "prepare",
    "options",
    "probe",
)
STATUSES = ("ready", "missing", "unknown")
AGENT = "agent"


def prepare_hint(source: str | None) -> str:
    """What a required item that is missing and preparable says to do."""
    return f"run: wica-interaction check --prepare --config {source or '<file>'}"


# --- The contract, with its defaults --------------------------------------------------------------


@dataclass(frozen=True)
class Member:
    """One of a body's own capabilities whose settings are one block of the body's config, checked
    as a part of its own (specs/setup.md, "A body's own capabilities"): the body runs without it,
    so what is wrong with it turns off the capability, not the body."""

    # The key of its block in the body's config.
    at: str
    # The setup module of the library that reads the block, by name; imported only once what
    # brings it is installed.
    library: str


class TypeSetup:
    """A type's setup: *module*'s functions, each one it lacks replaced by its default
    (specs/setup.md, "The defaults"). ``TypeSetup(None)`` is a type with no setup."""

    def __init__(self, module: ModuleType | Any | None, name: str = "") -> None:
        self.module = module
        self.name = name

    def _own(self, function: str) -> Callable[..., Any] | None:
        found = (
            getattr(self.module, function, None) if self.module is not None else None
        )
        return found if callable(found) else None

    @property
    def members(self) -> Mapping[str, Member]:
        """The body's own capabilities that are parts of their own (``MEMBERS``), by name."""
        return getattr(self.module, "MEMBERS", None) or {}

    @property
    def defined(self) -> tuple[str, ...]:
        """The functions the module has itself."""
        return tuple(f for f in FUNCTIONS if self._own(f) is not None)

    def config_schema(self) -> dict[str, Any]:
        own = self._own("config_schema")
        if own is not None:
            return own()
        return free_form(
            f"{self.name} (no setup)" if self.name else "A type with no setup"
        )

    def required_extras(self, config: dict[str, Any]) -> list[str]:
        own = self._own("required_extras")
        return list(own(config)) if own is not None else []

    def check_config(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        own = self._own("check_config")
        return list(own(config)) if own is not None else []

    def check_setup(
        self, config: dict[str, Any], *, base_dir: str | None = None
    ) -> list[dict[str, Any]]:
        own = self._own("check_setup")
        return list(own(config, base_dir=base_dir)) if own is not None else []

    def prepare(
        self,
        config: dict[str, Any],
        item: str,
        *,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        base_dir: str | None = None,
    ) -> None:
        own = self._own("prepare")
        if own is None:
            raise no_item(item)
        own(config, item, on_progress=on_progress, base_dir=base_dir)

    def options(
        self, name: str, config: dict[str, Any], *, base_dir: str | None = None
    ) -> list[dict[str, Any]]:
        own = self._own("options")
        return list(own(name, config, base_dir=base_dir)) if own is not None else []

    def probe(
        self, config: dict[str, Any], *, base_dir: str | None = None
    ) -> dict[str, Any]:
        own = self._own("probe")
        if own is None:
            return nothing_to_test()
        return own(config, base_dir=base_dir)


# --- Helpers a setup module uses ------------------------------------------------------------------


def describe(title: str, schema: dict[str, Any]) -> dict[str, Any]:
    """``config_schema()``'s result in app-setup's description format (contract version 1):
    *schema* the object schema of the block, each field with its ``description``."""
    return {
        "contract": CONTRACT_VERSION,
        "distribution": DISTRIBUTION,
        "title": title,
        "schema": schema,
    }


def free_form(title: str) -> dict[str, Any]:
    """The description of a block whose fields are not described: any object."""
    return describe(title, {"type": "object", "additionalProperties": True})


def field(kind: str | list[str], description: str, **more: Any) -> dict[str, Any]:
    """One field of an object schema, in app-setup's format."""
    return {"type": kind, "description": description, **more}


def obj(
    description: str, properties: dict[str, Any], *, title: str | None = None
) -> dict[str, Any]:
    """A nested object of an object schema, in app-setup's format."""
    node: dict[str, Any] = {
        "type": "object",
        "description": description,
        "properties": properties,
    }
    if title is not None:
        node["title"] = title
    return node


def item(
    item_id: str,
    title: str,
    status: str,
    detail: str,
    *,
    preparable: bool = False,
    required: bool = True,
) -> dict[str, Any]:
    """One item of ``check_setup``. ``ValueError`` for what the contract refuses: a status other
    than ``ready``, ``missing`` and ``unknown``, an item neither required nor preparable."""
    if status not in STATUSES:
        raise ValueError(f"status {status!r} is not one of {', '.join(STATUSES)}")
    if not required and not preparable:
        raise ValueError(
            f"item {item_id!r} is neither required nor preparable: only what prepare can "
            "get may be optional"
        )
    return {
        "id": item_id,
        "title": title,
        "status": status,
        "detail": detail,
        "preparable": preparable,
        "required": required,
    }


def extra_item(extra: str, modules: Sequence[str]) -> dict[str, Any]:
    """The item of one of the app's extras: ``extra:wica-interaction[<extra>]``, required, never
    preparable. It tries the imports of *modules*, as app-setup's contract asks and as the
    libraries' setups do, so a broken install shows too; what it imports stays loaded for the
    build that follows."""
    requirement = f"{DISTRIBUTION}[{extra}]"
    title = f"the {extra} extra"
    for module in modules:
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 - any failure to import is the extra missing
            return item(
                f"extra:{requirement}",
                title,
                "missing",
                f"Not usable ({module}: {type(exc).__name__}: {exc}): install the {extra} "
                f"extra, uv sync --extra {extra}.",
            )
    return item(f"extra:{requirement}", title, "ready", "Installed.")


def env_item(variable: str, what: str) -> dict[str, Any]:
    """The item of a key variable *what* needs: ``env:<variable>``, required, never preparable,
    ready when it is set and not empty."""
    if os.environ.get(variable):
        return item(f"env:{variable}", variable, "ready", f"Set ({what}).")
    return item(
        f"env:{variable}",
        variable,
        "missing",
        f"Not set: export {variable} in the shell that runs the app ({what}).",
    )


def no_item(item_id: str) -> ValueError:
    return ValueError(f"{item_id!r} is not a preparable item of this config")


def nothing_to_test(message: str = "Nothing to test for this type.") -> dict[str, Any]:
    return {"ok": True, "message": message, "duration_s": 0}


def probed(run: Callable[[], str]) -> dict[str, Any]:
    """``probe``'s result: *run* returns what it did, or raises what failed. Never raises."""
    started = time.perf_counter()
    try:
        message = run()
    except Exception as exc:  # noqa: BLE001 - a probe never raises: the failure is its answer
        ok, message = False, str(exc) or type(exc).__name__
    else:
        ok = True
    return {
        "ok": ok,
        "message": message,
        "duration_s": round(time.perf_counter() - started, 3),
    }


def parse_problems(parse: Callable[[], Any]) -> list[dict[str, Any]]:
    """``check_config`` through a type's own parser: what it refuses, as one problem; ``[]``
    when it accepts."""
    try:
        parse()
    except Exception as exc:  # noqa: BLE001 - every refusal is a problem, never a raise
        message = str(exc) or type(exc).__name__
        # The loader names the file; a setup sees the block alone.
        message = re.sub(r"^config file '[^']*': ", "", message)
        return [{"path": "", "message": message}]
    return []


def reroot(problems: Iterable[Mapping[str, Any]], at: str) -> list[dict[str, Any]]:
    """*problems* of a block embedded at key *at*, their JSON Pointers under it."""
    return [
        {"path": f"/{at}{p.get('path') or ''}", "message": p.get("message", "")}
        for p in problems
    ]


def library_setup(module: str) -> TypeSetup:
    """A library's own setup module (``naoqi_bridge.setup``), imported now."""
    return TypeSetup(importlib.import_module(module), module)


# --- Composing a type's contract ------------------------------------------------------------------


@dataclass(frozen=True)
class Embedded:
    """A library's contract a type embeds (specs/setup.md, "Composing a type's contract")."""

    # The key of its block in the type's; None: the type's block is the library's, whole.
    at: str | None
    # The library's setup module, by name, imported on first use.
    library: str
    # The app's extra that brings the library, and the modules it provides; while its item is
    # missing, the library's setup is not imported. None: the library is always installed.
    extra: str | None = None
    imports: tuple[str, ...] = ()
    # The item of what brings the library, when it is not one of the app's extras.
    presence: Callable[[], dict[str, Any]] | None = None
    # Properties of the library's schema the type does not take (the body's microphone).
    drop: tuple[str, ...] = ()
    # The block's description in the type's schema; required with `at`.
    description: str | None = None


@dataclass
class _Part:
    spec: Embedded
    loaded: TypeSetup | None = None
    lock: threading.Lock = dc_field(default_factory=threading.Lock)

    def gate(self) -> dict[str, Any] | None:
        if self.spec.presence is not None:
            return self.spec.presence()
        if self.spec.extra is not None:
            return extra_item(self.spec.extra, self.spec.imports)
        return None

    def ready(self) -> bool:
        gate = self.gate()
        return gate is None or gate["status"] == "ready"

    def contract(self) -> TypeSetup:
        with self.lock:
            if self.loaded is None:
                self.loaded = library_setup(self.spec.library)
            return self.loaded

    def block(self, config: Mapping[str, Any]) -> dict[str, Any]:
        if self.spec.at is None:
            return dict(config)
        value = config.get(self.spec.at)
        return dict(value) if isinstance(value, Mapping) else {}


class Composed:
    """A type's contract built from its own part and the libraries' contracts it embeds."""

    def __init__(
        self, title: str, own: TypeSetup | None, embedded: Sequence[Embedded]
    ) -> None:
        if any(e.at is None for e in embedded) and (
            own is not None or len(embedded) != 1
        ):
            raise ValueError("a contract embedded whole comes alone, with no own part")
        for spec in embedded:
            if spec.at is not None and not spec.description:
                raise ValueError(
                    f"the contract embedded at {spec.at!r} needs a description"
                )
        self.title = title
        self.own = own or TypeSetup(None)
        self.parts = [_Part(spec) for spec in embedded]

    def _schema_of(self, part: _Part) -> dict[str, Any]:
        if not part.ready():
            node: dict[str, Any] = {"type": "object", "additionalProperties": True}
        else:
            node = dict(part.contract().config_schema()["schema"])
            if part.spec.drop:
                node["properties"] = {
                    k: v
                    for k, v in node.get("properties", {}).items()
                    if k not in part.spec.drop
                }
                if "required" in node:
                    node["required"] = [
                        k for k in node["required"] if k not in part.spec.drop
                    ]
        if part.spec.description:
            node["description"] = part.spec.description
        return node

    def config_schema(self) -> dict[str, Any]:
        if self.parts and self.parts[0].spec.at is None:
            node = self._schema_of(self.parts[0])
            node.pop("description", None)
            return describe(self.title, node)
        schema: dict[str, Any] = (
            dict(self.own.config_schema()["schema"])
            if self.own.module is not None
            else {"type": "object"}
        )
        properties = dict(schema.get("properties", {}))
        for part in self.parts:
            properties[str(part.spec.at)] = self._schema_of(part)
        schema["properties"] = properties
        return describe(self.title, schema)

    def required_extras(self, config: dict[str, Any]) -> list[str]:
        found = self.own.required_extras(config)
        for part in self.parts:
            if part.spec.extra is not None:
                found.append(f"{DISTRIBUTION}[{part.spec.extra}]")
            if part.ready():
                found += part.contract().required_extras(part.block(config))
        return list(dict.fromkeys(found))

    def check_config(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        problems = self.own.check_config(config)
        for part in self.parts:
            if not part.ready():
                continue  # its extra is the machine's: check_setup says it
            found = part.contract().check_config(part.block(config))
            problems += (
                reroot(found, part.spec.at) if part.spec.at is not None else found
            )
        return problems

    def check_setup(
        self, config: dict[str, Any], *, base_dir: str | None = None
    ) -> list[dict[str, Any]]:
        items = self.own.check_setup(config, base_dir=base_dir)
        for part in self.parts:
            gate = part.gate()
            if gate is not None:
                items.append(gate)
                if gate["status"] != "ready":
                    continue
            items += part.contract().check_setup(part.block(config), base_dir=base_dir)
        return items

    def prepare(
        self,
        config: dict[str, Any],
        item: str,
        *,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        base_dir: str | None = None,
    ) -> None:
        for part in self.parts:
            if not part.ready():
                continue
            block = part.block(config)
            contract = part.contract()
            if item in {
                i["id"] for i in contract.check_setup(block, base_dir=base_dir)
            }:
                contract.prepare(
                    block, item, on_progress=on_progress, base_dir=base_dir
                )
                return
        self.own.prepare(config, item, on_progress=on_progress, base_dir=base_dir)

    def options(
        self, name: str, config: dict[str, Any], *, base_dir: str | None = None
    ) -> list[dict[str, Any]]:
        found = self.own.options(name, config, base_dir=base_dir)
        if found:
            return found
        for part in self.parts:
            if part.ready():
                found = part.contract().options(
                    name, part.block(config), base_dir=base_dir
                )
                if found:
                    return found
        return []

    def probe(
        self, config: dict[str, Any], *, base_dir: str | None = None
    ) -> dict[str, Any]:
        if self.own._own("probe") is not None:
            return self.own.probe(config, base_dir=base_dir)
        results: list[dict[str, Any]] = []
        for part in self.parts:
            gate = part.gate()
            if gate is not None and gate["status"] != "ready":
                results.append(
                    {"ok": False, "message": gate["detail"], "duration_s": 0}
                )
                continue
            results.append(part.contract().probe(part.block(config), base_dir=base_dir))
        if not results:
            return nothing_to_test()
        return {
            "ok": all(r["ok"] for r in results),
            "message": " ".join(r["message"] for r in results),
            "duration_s": round(sum(r["duration_s"] for r in results), 3),
        }


def compose(
    title: str, *, own: Any = None, embedded: Sequence[Embedded] = ()
) -> Composed:
    """A type's contract from its *own* part (a module or an object with any of the seven
    functions) and the libraries' contracts it embeds (specs/setup.md, "Composing a type's
    contract")."""
    return Composed(title, TypeSetup(own) if own is not None else None, embedded)


# --- The check at launch --------------------------------------------------------------------------


@dataclass(frozen=True)
class ComponentCheck:
    """One part of a config through its type's setup: what is wrong in its block, what this
    machine has and lacks for it, and what the app notes beside (specs/setup.md, "The check at
    launch")."""

    component: str
    type: str
    problems: tuple[dict[str, Any], ...] = ()
    items: tuple[dict[str, Any], ...] = ()
    notes: tuple[str, ...] = ()
    source: str | None = None

    @property
    def blocker(self) -> str | None:
        """Why the part cannot start on this machine, or ``None``."""
        for problem in self.problems:
            path = problem.get("path") or ""
            return f"{path + ': ' if path else ''}{problem.get('message', '')}"
        for found in self.items:
            if found.get("required", True) and found.get("status") == "missing":
                reason = f"{found.get('title')}: {found.get('detail')}"
                if found.get("preparable"):
                    reason += f" ({prepare_hint(self.source)})"
                return reason
        return None

    @property
    def warnings(self) -> tuple[str, ...]:
        """What is not ready and the part can run without, what could not be looked up, and
        the app's notes."""
        found = [
            f"{entry.get('title')}: {entry.get('detail')}"
            for entry in self.items
            if entry.get("status") == "unknown"
            or (entry.get("status") == "missing" and not entry.get("required", True))
        ]
        return (*found, *self.notes)


@dataclass(frozen=True)
class MachineCheck:
    """Every part of a config through its type's setup."""

    components: tuple[ComponentCheck, ...] = ()

    @property
    def blocked(self) -> dict[str, str]:
        """Each part that cannot start, with why."""
        return {
            c.component: blocker
            for c in self.components
            if (blocker := c.blocker) is not None
        }

    def of(self, component: str) -> ComponentCheck | None:
        return next((c for c in self.components if c.component == component), None)


@dataclass(frozen=True)
class Part:
    """One part of a config as its type's setup sees it: its component, its type, the setup, its
    block as resolved, the items the app adds (the persona file), and its notes."""

    component: str
    type: str
    setup: TypeSetup
    block: dict[str, Any]
    extra: tuple[dict[str, Any], ...] = ()
    notes: tuple[str, ...] = ()
    # Why it cannot be checked (its setup could not be loaded, its block is no object); the part
    # is blocked with it.
    error: str | None = None
    # The body's own capabilities that are parts of their own, with their blocks.
    members: tuple[tuple[str, Member, Any], ...] = ()
    # For such a part, the key of its block in the body's: where its problems are.
    at: str | None = None


def _readable(path: str) -> str | None:
    """Why the text file at *path* cannot be read, or ``None``: all of it is, since one byte that
    is not UTF-8 is enough."""
    try:
        with open(path, encoding="utf-8") as file:
            file.read()
    except OSError as exc:
        return f"Cannot be read ({exc.strerror or exc}): {path}."
    except UnicodeDecodeError:
        return f"Cannot be read (not UTF-8 text): {path}."
    return None


def _setup_of(registry: Registry, type_name: str) -> tuple[TypeSetup, str | None]:
    """Type *type_name*'s setup, or the defaults and why it could not be loaded (a module that
    raises on import, a name two packages declare): that costs its part only."""
    try:
        return registry.setup(type_name), None
    except Exception as exc:  # noqa: BLE001 - a setup that cannot load blocks its part only
        return TypeSetup(None, type_name), (
            f"its setup ({type_name}) could not be loaded: {exc or type(exc).__name__}"
        )


def _part(component: str, definition: Mapping[str, Any], registry: Registry) -> Part:
    """The part *definition* describes. A ``config`` that is no object is its error."""
    type_name = str(definition.get("type"))
    setup, error = _setup_of(registry, type_name)
    config = definition.get("config")
    if config is not None and not isinstance(config, Mapping):
        return Part(
            component, type_name, setup, {}, error=error or "'config' must be an object"
        )
    return Part(component, type_name, setup, dict(config or {}), error=error)


def _objects(value: Any) -> dict[str, Mapping[str, Any]]:
    """The definitions of *value* that are objects; the loader refuses any other shape."""
    if not isinstance(value, Mapping):
        return {}
    return {str(k): v for k, v in value.items() if isinstance(v, Mapping)}


def parts(
    document: Mapping[str, Any], *, base_dir: str, registry: Registry | None = None
) -> list[Part]:
    """Every part a resolved config *document* defines, for its type's setup, read without
    loading any class: each body, each capability definition, and the agent with its persona
    file."""
    from wica_interaction.registry import Registry

    registry = registry if registry is not None else Registry.installed()
    found: list[Part] = []

    def path_of(value: Any) -> str | None:
        if not isinstance(value, str) or not value:
            return None
        return os.path.abspath(os.path.join(base_dir, value))

    bodies = document.get("embodiments") or {"computer": {"type": "computer"}}
    for name, definition in _objects(bodies).items():
        notes: list[str] = []
        persona_part = path_of(definition.get("persona_file"))
        if persona_part is not None and (why := _readable(persona_part)) is not None:
            notes.append(f"{name}'s part of the persona: {why}")
        body = _part(name, definition, registry)
        members = body.setup.members if body.error is None else {}
        own = {member.at for member in members.values()}
        found.append(
            replace(
                body,
                block={k: v for k, v in body.block.items() if k not in own},
                notes=tuple(notes),
                members=tuple(
                    (capability, member, body.block[member.at])
                    for capability, member in members.items()
                    if body.block.get(member.at) is not None
                ),
            )
        )

    for name, definition in _objects(document.get("capabilities")).items():
        found.append(_part(name, definition, registry))

    persona: list[dict[str, Any]] = []
    character = path_of(document.get("persona_file"))
    if character is not None and (why := _readable(character)) is not None:
        persona.append(item(f"file:{character}", "the persona file", "missing", why))
    agent = document.get("agent")
    if isinstance(agent, Mapping):
        found.append(replace(_part(AGENT, agent, registry), extra=tuple(persona)))
    elif isinstance(wica_block := document.get("wica"), Mapping):
        found.append(
            Part(
                AGENT,
                "wica",
                library_setup("wica.setup"),
                dict(wica_block),
                tuple(persona),
            )
        )
    return found


def _member_part(body: Part, capability: str, member: Member, block: Any) -> Part:
    """The part of *body*'s own *capability*, over its *block*."""
    component = f"{body.component}.{capability}"
    empty = Part(component, member.at, TypeSetup(None, member.at), {}, at=member.at)
    if not isinstance(block, Mapping):
        return replace(empty, error=f"{member.at!r} must be an object")
    try:
        setup = library_setup(member.library)
    except Exception as exc:  # noqa: BLE001 - a setup that cannot load blocks its part only
        return replace(
            empty, error=f"its setup ({member.library}) could not be loaded: {exc}"
        )
    return replace(empty, setup=setup, block=dict(block))


def _checked(
    document: Mapping[str, Any],
    *,
    base_dir: str,
    registry: Registry | None,
    source: str | None = None,
) -> Iterator[tuple[Part, ComponentCheck]]:
    """Every part with its check, a body's own capabilities after it. They are left out while what
    brings the body is missing: their setups come with it."""
    for part in parts(document, base_dir=base_dir, registry=registry):
        found = _run(part, base_dir, source)
        yield part, found
        if _extra_missing(found.items):
            continue
        for capability, member, block in part.members:
            own = _member_part(part, capability, member, block)
            yield own, _run(own, base_dir, source)


def _extra_missing(items: Sequence[Mapping[str, Any]]) -> bool:
    """Whether what brings a part's library is missing: its parser may need it."""
    return any(
        str(entry.get("id", "")).startswith(("extra:", "package:"))
        and entry.get("required", True)
        and entry.get("status") == "missing"
        for entry in items
    )


def _run(part: Part, base_dir: str, source: str | None) -> ComponentCheck:
    """One part through its setup: what is wrong in its block, and what the machine has and lacks
    for it. The first is asked for first, and kept when the second fails on a block it cannot
    read. With its extra missing, that is the reason: its parser may need it. A setup that cannot
    be loaded, or raises, blocks its part only."""
    failure = part.error
    problems: list[dict[str, Any]] = []
    items: tuple[dict[str, Any], ...] = ()
    if failure is None:
        with in_component(part.component):
            raised: Exception | None = None
            try:
                problems = part.setup.check_config(part.block)
            except Exception as exc:  # noqa: BLE001 - a setup that fails blocks its part only
                raised = exc
            try:
                items = tuple(part.setup.check_setup(part.block, base_dir=base_dir))
            except Exception as exc:  # noqa: BLE001 - as above
                raised = raised or exc
        if _extra_missing(items):
            problems, raised = [], None
        if raised is not None and not problems:
            failure = (
                f"its setup ({part.setup.name or part.type}) failed: "
                f"{raised or type(raised).__name__}"
            )
    if part.at is not None:
        problems = reroot(problems, part.at)
    if failure is not None:
        path = f"/{part.at}" if part.at is not None else ""
        problems = [{"path": path, "message": failure}]
    return ComponentCheck(
        part.component,
        part.type,
        tuple(problems),
        (*part.extra, *items),
        part.notes,
        source,
    )


def check_machine(
    document: Mapping[str, Any],
    *,
    base_dir: str,
    registry: Registry | None = None,
    source: str | None = None,
) -> MachineCheck:
    """Every part of a resolved config *document* through its type's setup, before any class is
    loaded (specs/setup.md, "The check at launch"). *source* is the file, named in the hint to
    prepare."""
    return MachineCheck(
        tuple(
            found
            for _, found in _checked(
                document, base_dir=base_dir, registry=registry, source=source
            )
        )
    )


def prepare_machine(
    document: Mapping[str, Any],
    *,
    base_dir: str,
    registry: Registry | None = None,
    on_progress: Callable[[str, dict[str, Any]], None] | None = None,
) -> list[str]:
    """``prepare`` every preparable item that is not ready, of every part of *document*
    (specs/setup.md, "The command"). *on_progress* gets the part and each progress message.
    Returns a line per item that could not be prepared."""
    failures: list[str] = []
    for part, found in _checked(document, base_dir=base_dir, registry=registry):
        if found.problems:
            # Nothing is downloaded or built for a block that is wrong.
            failures.append(f"{part.component}: not prepared: {found.blocker}")
            continue
        report: Callable[[dict[str, Any]], None] | None = (
            (lambda progress, c=part.component: on_progress(c, progress))
            if on_progress is not None
            else None
        )
        with in_component(part.component):
            for entry in found.items:
                if not entry.get("preparable") or entry.get("status") == "ready":
                    continue
                try:
                    part.setup.prepare(
                        part.block, entry["id"], on_progress=report, base_dir=base_dir
                    )
                except Exception as exc:  # noqa: BLE001 - reported, the next item goes on
                    failures.append(f"{part.component}: {entry.get('title')}: {exc}")
    return failures
