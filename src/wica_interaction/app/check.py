"""``wica-interaction check``: what a config file describes, and everything wrong with it
(specs/activation.md, "The check that reports").

It reads the file as the app does, builds nothing and enters no body, and prints the body with its
devices, one line per capability (its state, its kind, what it gives, what it needs, why it is
unavailable), then the problems. It exits with 1 when there is a problem, else 0.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence

from wica_interaction.config import (
    ConfigReport,
    Listed,
    config_report,
    read_config_file,
)
from wica_interaction.extends import resolve_extends
from wica_interaction.setup import MachineCheck, check_machine, prepare_machine


def format_report(
    report: ConfigReport, *, path: str, machine: MachineCheck | None = None
) -> str:
    """The report as the command prints it; with *machine*, the Machine block, each blocker one
    more problem (specs/setup.md, "The command")."""
    lines = [f"Config: {path}"]
    chains = report.extends
    if "agent" in chains:
        lines.append(f"Agent extends: {_chain(chains['agent'])}")
    start = next((b.name for b in report.bodies if b.state == "activated"), None)
    if report.body is not None:
        lines.append(f"Body: {report.body}")
        if start is not None and f"embodiments.{start}" in chains:
            lines.append(f"Extends: {_chain(chains[f'embodiments.{start}'])}")
        lines.append(f"Devices: {_devices(report.devices)}")
    lines += _listing(report.capabilities, chains)
    # With several bodies, a block for each of the others (specs/embodiment-switch.md, "What the
    # loader returns").
    for body in report.bodies if len(report.bodies) > 1 else ():
        if body.state == "activated":
            continue
        state = body.state + (f": {body.reason}" if body.reason else "")
        if body.keep_ready and body.state == "defined":
            state = "kept ready (connected at start, while another body is the agent's)"
        lines += ["", f"Body: {body.name} ({body.type}), {state}"]
        if f"embodiments.{body.name}" in chains:
            lines.append(f"Extends: {_chain(chains[f'embodiments.{body.name}'])}")
        if body.devices:
            lines.append(f"Devices: {_devices(body.devices)}")
        lines += _listing(body.capabilities, chains)
    problems = [(p.where, p.message) for p in report.problems]
    if machine is not None:
        lines += _machine(machine)
        problems += [(f"machine.{c}", why) for c, why in machine.blocked.items()]
    if problems:
        lines += ["", f"Problems ({len(problems)}):"]
        lines += [f"  {where}: {message}" for where, message in problems]
    else:
        lines += ["", "No problem."]
    return "\n".join(lines)


def _machine(machine: MachineCheck) -> list[str]:
    """Each part's setup items, one line each."""
    if not machine.components:
        return []
    lines = ["", "Machine:"]
    for part in machine.components:
        lines.append(f"  {part.component} ({part.type})")
        for problem in part.problems:
            lines.append(
                f"    problem    {problem.get('path') or ''} {problem.get('message')}"
            )
        for entry in part.items:
            status = str(entry.get("status"))
            text = f"    {status:<10} {entry.get('title')}"
            if status != "ready":
                text += f" — {entry.get('detail')}"
            if not entry.get("required", True):
                text += " (optional)"
            lines.append(text)
        lines += [f"    note       {note}" for note in part.notes]
        if not part.problems and not part.items and not part.notes:
            lines.append("    nothing to check")
    return lines


def _devices(devices: Mapping[str, bool]) -> str:
    on = [slot for slot, active in devices.items() if active]
    off = [slot for slot, active in devices.items() if not active]
    text = ", ".join(on) or "none"
    if off:
        text += f" (off: {', '.join(off)})"
    return text


def _chain(chain: Sequence[str]) -> str:
    """A chain as the check prints it: ``presets/my-mac.json, then naoqi:sim-desktop``."""
    return ", then ".join(chain)


def _listing(
    capabilities: Sequence[Listed], chains: Mapping[str, Sequence[str]]
) -> list[str]:
    if not capabilities:
        return []
    lines = ["", "Capabilities:"]
    width = max(len(c.name) for c in capabilities)
    for listed in capabilities:
        line = f"  {listed.state:<11} {listed.name:<{width}}  {listed.kind}"
        if listed.description:
            line += f": {listed.description}"
        if listed.needs:
            line += f" [needs {', '.join(listed.needs)}]"
        if listed.requires:
            line += f" [requires {', '.join(listed.requires)}]"
        if listed.reason:
            line += f" — {listed.reason}"
        lines.append(line)
        chain = chains.get(f"capabilities.{listed.name}")
        if chain is not None:
            lines.append(f"  {'':<11} {'':<{width}}  extends {_chain(chain)}")
    return lines


def check(
    path: str,
    activated: str | None = None,
    *,
    resolved: bool = False,
    prepare: bool = False,
    progress: Callable[[str], None] = lambda line: None,
) -> tuple[str, int]:
    """The printed report of the file at *path* (with *activated*, an activation file, in place
    of its block) and the exit code. With *resolved*, the file with every ``extends`` merged, as
    JSON, instead of the report (specs/activation.md, "The check that reports"). With *prepare*,
    each line of the preparation goes to *progress* as it comes: building a simulator's images
    takes minutes."""
    try:
        data = read_config_file(path)
        on = read_config_file(activated) if activated is not None else None
    except ValueError as exc:
        return f"Config: {path}\n\nProblems (1):\n  file: {exc}", 1
    if resolved:
        document = {**data, "activated": on} if on is not None else data
        result = resolve_extends(document, base_dir=os.path.dirname(path))
        if result.problems:
            lines = [f"Config: {path}", "", f"Problems ({len(result.problems)}):"]
            lines += [
                f"  {where}: {message}" for where, message in result.problems.items()
            ]
            return "\n".join(lines), 1
        return json.dumps(result.data, indent=2), 0
    base_dir = os.path.dirname(path)
    document = {**data, "activated": on} if on is not None else data
    # The machine first, on the resolved file, whatever is wrong in it: a missing extra is what
    # makes a class fail to load, and the report then reads that part as blocked
    # (specs/setup.md, "The command").
    machine: MachineCheck | None = None
    failed = False
    result = resolve_extends(document, base_dir=base_dir)
    if not result.problems:
        if prepare:
            progress("Preparing:")
            said = False

            def step(part: str, news: Mapping[str, object]) -> None:
                nonlocal said
                said = True
                progress(f"  {part}: {news.get('message', '')}")

            failures = prepare_machine(result.data, base_dir=base_dir, on_progress=step)
            for line in failures:
                progress(f"  failed: {line}")
            if not said and not failures:
                progress("  nothing to prepare")
            progress("")
            failed = bool(failures)
        machine = check_machine(result.data, base_dir=base_dir, source=path)
    report = config_report(
        data,
        activated=on,
        base_dir=base_dir,
        source=path,
        blocked=machine.blocked if machine is not None else None,
    )
    text = format_report(report, path=path, machine=machine)
    bad = bool(report.problems) or bool(machine and machine.blocked) or failed
    return text, 1 if bad else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wica-interaction check",
        description="Say what a config file describes and everything wrong with it, "
        "without starting anything.",
    )
    parser.add_argument("--config", required=True, help="The config file to check.")
    parser.add_argument(
        "--activated",
        help="An activation file, in place of the config's 'activated' block.",
    )
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="Prepare what can be (models, a simulator's images) before the report.",
    )
    parser.add_argument(
        "--resolved",
        action="store_true",
        help="Print the file with every 'extends' merged, as JSON, instead of the report.",
    )
    args = parser.parse_args(argv)
    text, code = check(
        args.config,
        args.activated,
        resolved=args.resolved,
        prepare=args.prepare,
        progress=lambda line: print(line, flush=True),
    )
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
