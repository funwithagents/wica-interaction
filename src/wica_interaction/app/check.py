"""``wica-interaction check``: what a config file describes, and everything wrong with it
(specs/activation.md, "The check that reports").

It reads the file as the app does, builds nothing and enters no body, and prints the body with its
devices, one line per capability (its state, its kind, what it gives, what it needs, why it is
unavailable), then the problems. It exits with 1 when there is a problem, else 0.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from wica_interaction.config import ConfigReport, config_report, read_config_file


def format_report(report: ConfigReport, *, path: str) -> str:
    """The report as the command prints it."""
    lines = [f"Config: {path}"]
    if report.body is not None:
        on = [slot for slot, active in report.devices.items() if active]
        off = [slot for slot, active in report.devices.items() if not active]
        devices = ", ".join(on) or "none"
        if off:
            devices += f" (off: {', '.join(off)})"
        lines += [f"Body: {report.body}", f"Devices: {devices}"]
    if report.capabilities:
        lines += ["", "Capabilities:"]
        width = max(len(c.name) for c in report.capabilities)
        for listed in report.capabilities:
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
    if report.problems:
        lines += ["", f"Problems ({len(report.problems)}):"]
        lines += [f"  {p.where}: {p.message}" for p in report.problems]
    else:
        lines += ["", "No problem."]
    return "\n".join(lines)


def check(path: str, activated: str | None = None) -> tuple[str, int]:
    """The printed report of the file at *path* (with *activated*, an activation file, in place
    of its block) and the exit code."""
    try:
        data = read_config_file(path)
        on = read_config_file(activated) if activated is not None else None
    except ValueError as exc:
        return f"Config: {path}\n\nProblems (1):\n  file: {exc}", 1
    report = config_report(
        data,
        activated=on,
        base_dir=os.path.dirname(path),
        source=path,
    )
    return format_report(report, path=path), 1 if report.problems else 0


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
    args = parser.parse_args(argv)
    text, code = check(args.config, args.activated)
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
