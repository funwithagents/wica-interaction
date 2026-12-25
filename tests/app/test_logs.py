"""The terminal's logs (specs/app.md, "Startup logs"): the levels `configure_logging` sets, the
`--log-level` items, the line format, and what `run_app` logs of the file it loaded."""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import pytest

from wica_interaction.app import system as system_module
from wica_interaction.app.logs import (
    ENV_VAR,
    accepts,
    configure_logging,
    parse_log_level,
)
from wica_interaction.app.system import AppSystem, loaded_line, run_app
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiment import Embodiment

_AGENT = {
    "agent": {
        "provider": "anthropic",
        "model": "claude-sonnet-5",
        "api_key_env": "WICA_ANTHROPIC_API_KEY",
    }
}


def _level(name: str) -> int:
    return logging.getLogger(name).level


# --- configure_logging ----------------------------------------------------------------------------


def _typed() -> Any:
    """The settings of a file with a NAOqi robot, `hearing`, and a type that finds one of its
    libraries chatty: the loggers their types drive, each at its type's level."""
    from wica_interaction.capabilities.hearing.capability import HearingCapability
    from wica_interaction.config import logging_settings
    from wica_interaction.log_context import type_loggers

    return logging_settings(
        {},
        base_dir=".",
        loggers={
            "naoqi": {"naoqi_bridge": logging.INFO, "naoqi_sim": logging.INFO},
            "hearing": type_loggers(HearingCapability),
            "acme": {"acme_arm": logging.INFO, "acme_arm.motors": logging.WARNING},
        },
    )


def test_before_the_file_only_our_steps_and_the_agents_are_at_info() -> None:
    """No list of libraries in the app: what a type drives comes with the file."""
    configure_logging(None)

    assert _level("wica_interaction") == logging.INFO
    assert _level("wica") == logging.INFO
    assert logging.getLogger("naoqi_sim").getEffectiveLevel() == logging.WARNING
    assert logging.getLogger().level == logging.WARNING


def test_the_files_types_bring_their_loggers_each_at_its_level() -> None:
    configure_logging(None, _typed())

    assert _level("naoqi_sim") == logging.INFO
    assert _level("asr_engine") == logging.INFO
    # A type may hold back a chatty part of what it drives.
    assert _level("acme_arm.motors") == logging.WARNING
    # Everything else falls to the root.
    assert logging.getLogger("httpx").getEffectiveLevel() == logging.WARNING


def test_a_reconfigure_starts_from_the_levels_before_the_first() -> None:
    """A second file's types do not inherit the first's: what a call set is put back first."""
    logging.getLogger("naoqi_bridge").setLevel(logging.ERROR)  # a library's own choice
    configure_logging(None, _typed())
    assert _level("naoqi_bridge") == logging.INFO

    configure_logging(None)
    assert _level("naoqi_bridge") == logging.ERROR
    assert logging.getLogger("naoqi_sim").getEffectiveLevel() == logging.WARNING


def test_a_bare_level_moves_what_is_at_info_and_leaves_the_others() -> None:
    configure_logging("DEBUG", _typed())

    assert all(
        _level(name) == logging.DEBUG
        for name in ("wica_interaction", "wica", "naoqi_sim", "asr_engine")
    )
    assert _level("acme_arm.motors") == logging.WARNING
    assert logging.getLogger().level == logging.WARNING


def test_items_apply_in_order_and_a_later_one_wins() -> None:
    configure_logging("warning, naoqi_sim=DEBUG, acme_arm.motors=info", _typed())

    assert _level("wica_interaction") == logging.WARNING
    assert _level("naoqi_sim") == logging.DEBUG
    assert _level("acme_arm.motors") == logging.INFO

    configure_logging("naoqi_sim=DEBUG,WARNING", _typed())
    assert _level("naoqi_sim") == logging.WARNING


@pytest.mark.parametrize(
    "value", ["loud", "naoqi_sim=LOUD", "=DEBUG", "naoqi_sim=", "a=b=INFO"]
)
def test_an_item_that_is_neither_form_is_refused_by_name(value: str) -> None:
    item = value.strip()
    with pytest.raises(ValueError, match=re.escape(repr(item))):
        parse_log_level(value)


def test_every_level_python_names_is_taken_warn_as_warning() -> None:
    assert parse_log_level("critical,WARN,naoqi_sim=Critical") == [
        (None, logging.CRITICAL),
        (None, logging.WARNING),
        ("naoqi_sim", logging.CRITICAL),
    ]


def test_a_refused_value_changes_nothing() -> None:
    configure_logging(None)
    with pytest.raises(ValueError):
        configure_logging("DEBUG,loud")
    assert _level("wica_interaction") == logging.INFO


def test_a_line_carries_the_time_the_level_and_the_part_it_comes_from() -> None:
    configure_logging(None)
    handler = logging.getLogger().handlers[0]
    record = logging.LogRecord(
        "wica_interaction.session",
        logging.INFO,
        __file__,
        1,
        "Entering naoqi",
        (),
        None,
    )

    line = handler.format(record)

    assert re.fullmatch(
        r"\d\d:\d\d:\d\d\.\d{3} INFO    \[app\]   wica_interaction\.session: Entering naoqi",
        line,
    ), line


# --- run_app --------------------------------------------------------------------------------------


def _config() -> WicaInteractionConfig:
    return WicaInteractionConfig.from_dict(
        {
            "wica": _AGENT,
            "embodiments": {"laptop": {"type": "computer"}},
            "capabilities": {
                "hearing": {
                    "type": "hearing",
                    "config": {"module": {"type": "deepgram-v2"}},
                },
                "hearing_too": {
                    "type": "hearing",
                    "config": {"module": {"type": "deepgram-v2"}},
                },
            },
            "activated": {
                "embodiment": {"name": "laptop", "devices": ["microphone"]},
                "capabilities": ["hearing"],
            },
        }
    )


def _run(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    load: Any,
) -> list[str | None]:
    """`run_app` with *argv*, its logging setup recorded instead of applied (so `caplog` keeps its
    handler), the build and the page stubbed. Returns the values logging was configured with."""
    configured: list[str | None] = []

    def _configure(value: str | None, settings: Any = None, **_: Any) -> None:
        if settings is None:  # the first call, before the file is read
            configured.append(value)

    monkeypatch.setattr(system_module, "configure_logging", _configure)
    monkeypatch.setattr(
        system_module,
        "build_system",
        lambda *_, **__: system_module._degraded_system("x"),
    )
    served: list[AppSystem] = []
    monkeypatch.setattr(system_module, "_serve", served.append)
    monkeypatch.setattr(sys, "argv", ["wica-interaction", "--config", "my.json", *argv])
    run_app(description="test", load=load)
    assert len(served) == 1
    return configured


def _load(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
    return _config(), Embodiment("laptop")


def test_the_loaded_line_names_the_body_and_counts_what_is_on_and_ready() -> None:
    assert loaded_line("my.json", _config()) == (
        "Loaded my.json: body laptop (computer), 1 capability activated, 1 ready"
    )


def test_run_app_checks_the_machine_before_it_loads_and_logs_the_file_and_the_build(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="wica_interaction.app")
    order: list[str] = []

    def machine(path: str, activated: str | None = None) -> dict[str, str]:
        order.append("machine")
        return {}

    def load(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
        order.append("load")
        return _load(path)

    monkeypatch.setattr(system_module, "run_machine_check", machine)
    _run(monkeypatch, [], load)

    # The machine checked before the file's classes are loaded (specs/setup.md).
    assert order == ["machine", "load"]
    lines = [r.getMessage() for r in caplog.records if r.name == "wica_interaction.app"]
    assert lines[0] == loaded_line("my.json", _config())
    assert re.fullmatch(r"Built in \d+\.\d s", lines[-1])


def test_a_file_that_fails_to_load_is_in_the_terminal_too(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _bad(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
        raise ValueError(f"config file {path!r}: unknown key(s): 'reachy'")

    _run(monkeypatch, [], _bad)

    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert [r.getMessage() for r in errors] == [
        "config file 'my.json': unknown key(s): 'reachy'"
    ]


def test_the_variable_is_used_without_the_option_and_ignored_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ENV_VAR, "DEBUG")
    assert _run(monkeypatch, [], _load) == ["DEBUG"]
    assert _run(monkeypatch, ["--log-level", "naoqi_sim=DEBUG"], _load) == [
        "naoqi_sim=DEBUG"
    ]
    monkeypatch.delenv(ENV_VAR)
    assert _run(monkeypatch, [], _load) == [None]


def test_a_bad_level_stops_the_command_before_the_file_is_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "argv", ["wica-interaction", "--config", "my.json", "--log-level", "loud"]
    )
    loaded: list[str] = []

    def _never(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
        loaded.append(path)
        raise AssertionError("load must not be reached")

    with pytest.raises(SystemExit) as exc:
        run_app(description="test", load=_never)

    assert exc.value.code == 2
    assert "--log-level: 'loud'" in capsys.readouterr().err
    assert loaded == []


def test_a_bad_variable_is_refused_under_its_own_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The option was not given: the error names the variable the value came from."""
    monkeypatch.setenv(ENV_VAR, "loud")
    monkeypatch.setattr(sys, "argv", ["wica-interaction", "--config", "my.json"])

    def _never(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
        raise AssertionError("load must not be reached")

    with pytest.raises(SystemExit) as exc:
        run_app(description="test", load=_never)

    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert f"{ENV_VAR}: 'loud'" in err
    assert "--log-level:" not in err


def test_run_app_says_what_each_block_extends(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="wica_interaction.app")
    config = WicaInteractionConfig.from_dict(
        {
            "wica": _AGENT,
            "embodiments": {
                "laptop": {"type": "computer", "config": {"extends": "computer:laptop"}}
            },
            "activated": {"embodiment": {"name": "laptop"}},
        }
    )

    _run(monkeypatch, [], lambda path: (config, Embodiment("laptop")))

    lines = [r.getMessage() for r in caplog.records if r.name == "wica_interaction.app"]
    assert "embodiments.laptop extends computer:laptop" in lines


# --- Where each component's lines go (specs/logging.md, "Where lines go") --------------------------


def _settings(tmp_path: Any, **components: Any) -> Any:
    from wica_interaction.config import ComponentLogs, LoggingSettings

    return LoggingSettings(
        directory=str(tmp_path / "logs"),
        components={
            name: ComponentLogs(**fields) for name, fields in components.items()
        },
        # As a file with a NAOqi robot and `hearing` has them, from their types.
        type_levels={"naoqi_sim": logging.INFO, "asr_engine": logging.INFO},
    )


def _say(component: str, logger: str, message: str, level: int = logging.INFO) -> None:
    from wica_interaction.log_context import in_component

    with in_component(component):
        logging.getLogger(logger).log(level, message)


def test_each_component_goes_to_the_main_log_its_file_or_both(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(
        tmp_path,
        naoqi={"to": ("file",)},
        hearing={"to": ("main", "file")},
    )
    folder = configure_logging(None, settings)
    assert folder is not None

    _say("naoqi", "naoqi_sim.sim", "starting the containers")
    _say("hearing", "asr_engine", "model loaded")
    _say("agent", "wica.agent", "agent starting")

    terminal = capsys.readouterr().err
    assert "starting the containers" not in terminal
    assert re.search(r"\[hearing\] +asr_engine: model loaded", terminal)
    assert re.search(r"\[agent\] +wica\.agent: agent starting", terminal)
    assert "starting the containers" in (folder / "naoqi.log").read_text()
    assert "model loaded" in (folder / "hearing.log").read_text()
    # main.log holds what the terminal held, and only that.
    main = (folder / "main.log").read_text()
    assert "model loaded" in main and "agent starting" in main
    assert "starting the containers" not in main
    # A component that goes nowhere near a file has none.
    assert not (folder / "agent.log").exists()


def test_a_component_at_debug_in_its_file_leaves_the_terminal_at_info(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(
        tmp_path,
        naoqi={"to": ("file",), "level": logging.DEBUG, "loggers": ("naoqi_sim",)},
    )
    folder = configure_logging(None, settings)
    assert folder is not None

    # Its loggers are lowered, so its debug lines are made at all.
    assert logging.getLogger("naoqi_sim").level == logging.DEBUG
    _say("naoqi", "naoqi_sim.sim", "a detail", logging.DEBUG)
    _say("app", "wica_interaction.app", "an app detail", logging.DEBUG)

    assert "a detail" in (folder / "naoqi.log").read_text()
    assert "detail" not in capsys.readouterr().err


def test_what_a_body_or_the_agent_brings_follows_its_logs_under_its_full_name(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from wica_interaction.log_context import belongs

    belongs("agent.hearing", "agent")
    belongs("reachy.people", "reachy")
    # Built from a definition of the file, which has `logs` of its own: they win.
    belongs("reachy.robot_voice", "robot_voice", "reachy")
    settings = _settings(
        tmp_path,
        agent={"to": ("file",)},
        reachy={"to": ("file",), "level": logging.WARNING},
        robot_voice={"to": ("main",)},
    )
    folder = configure_logging(None, settings)
    assert folder is not None

    _say("agent.hearing", "asr_engine", "listening")
    _say("reachy.people", "wica_interaction.session", "someone left")
    _say("reachy.people", "wica_interaction.session", "no camera", logging.WARNING)
    _say("reachy.robot_voice", "asr_engine", "voice loaded")

    terminal = capsys.readouterr().err
    assert "[reachy.robot_voice]" in terminal and "voice loaded" in terminal
    assert "listening" not in terminal and "no camera" not in terminal
    # One file per owner, each line under its full name.
    assert "[agent.hearing]" in (folder / "agent.log").read_text()
    reachy = (folder / "reachy.log").read_text()
    assert "[reachy.people]" in reachy and "no camera" in reachy
    assert "someone left" not in reachy
    assert sorted(p.name for p in folder.iterdir()) == [
        "agent.log",
        "main.log",
        "reachy.log",
    ]


def test_the_column_grows_with_the_names_and_a_very_long_one_moves_its_line_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(None)
    long = "reachy.a_capability_with_a_very_long_name"
    for component in ("agent", "agent.hearing", "agent", long, "agent"):
        _say(component, "wica", "x")

    lines = capsys.readouterr().err.splitlines()
    columns = [line.index(" wica: x") - line.index("[") for line in lines]
    grown = len("[agent.hearing]")
    # Printed whole, and the lines after it stay where they were.
    assert columns == [len("[agent]"), grown, grown, len(f"[{long}]"), grown]
    assert f"[{long}]" in lines[3]


def test_the_run_folder_is_named_by_the_start_and_old_runs_are_pruned(
    tmp_path: Any,
) -> None:
    from datetime import UTC, datetime

    from wica_interaction.config import ComponentLogs, LoggingSettings

    logs = tmp_path / "logs"
    for name in ("2026-12-01_10-00-00", "2026-12-02_10-00-00", "2026-12-03_10-00-00"):
        (logs / name).mkdir(parents=True)
    (logs / "keep-me").mkdir()
    settings = LoggingSettings(
        directory=str(logs),
        keep_runs=2,
        components={"naoqi": ComponentLogs(to=("file",))},
    )

    folder = configure_logging(
        None, settings, started=datetime(2026, 12, 20, 13, 14, 17, tzinfo=UTC)
    )

    assert folder == logs / "2026-12-20_13-14-17"
    assert sorted(p.name for p in logs.iterdir()) == [
        "2026-12-03_10-00-00",
        "2026-12-20_13-14-17",
        "keep-me",
    ]


def _goes(component: str, logger: str, level: int, settings: Any) -> bool:
    record = logging.LogRecord(logger, level, __file__, 1, "a line", (), None)
    record.component = component  # type: ignore[attr-defined]
    return accepts(record, "main", settings)


def test_the_command_lines_logger_wins_over_a_definitions_level_and_a_bare_level_does_not(
    tmp_path: Any,
) -> None:
    settings = _settings(
        tmp_path, hearing={"level": logging.DEBUG, "loggers": ("asr_engine",)}
    )

    configure_logging("asr_engine=WARNING", settings)
    assert not _goes("hearing", "asr_engine.modules", logging.INFO, settings)
    assert _goes("hearing", "asr_engine.modules", logging.WARNING, settings)
    # Not lowered for the definition: the command line decides for what it names.
    assert _level("asr_engine") == logging.WARNING

    # A bare level moves the defaults only: the definition asked for its detail.
    configure_logging("WARNING", settings)
    assert _goes("hearing", "asr_engine.modules", logging.DEBUG, settings)
    assert not _goes("app", "wica_interaction.app", logging.INFO, settings)


def test_a_components_level_reaches_a_child_logger_with_a_level_of_its_own(
    tmp_path: Any,
) -> None:
    from dataclasses import replace

    settings = replace(
        _settings(
            tmp_path, hearing={"level": logging.DEBUG, "loggers": ("asr_engine",)}
        ),
        type_levels={"asr_engine": logging.INFO, "asr_engine.engine": logging.WARNING},
    )
    configure_logging(None, settings)

    assert _level("asr_engine") == logging.DEBUG
    assert _level("asr_engine.engine") == logging.DEBUG
    assert _goes("hearing", "asr_engine.engine", logging.DEBUG, settings)


def test_main_file_writes_the_terminal_to_a_file_with_no_component_in_one(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from dataclasses import replace

    settings = replace(_settings(tmp_path), main_file=True)
    folder = configure_logging(None, settings)
    assert folder is not None

    _say("agent", "wica.agent", "agent starting")

    assert "agent starting" in capsys.readouterr().err
    assert "agent starting" in (folder / "main.log").read_text()
    assert [p.name for p in folder.iterdir()] == ["main.log"]


def test_a_folder_that_cannot_be_made_costs_the_files_not_the_run(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from dataclasses import replace

    blocked = tmp_path / "logs"
    blocked.write_text("a file where the folder should be")
    settings = replace(_settings(tmp_path), main_file=True)

    assert configure_logging(None, settings) is None
    _say("agent", "wica.agent", "still logging")

    terminal = capsys.readouterr().err
    assert "no log files for this run" in terminal
    assert "still logging" in terminal


def test_two_runs_started_in_the_same_second_get_two_folders(tmp_path: Any) -> None:
    from dataclasses import replace
    from datetime import UTC, datetime

    settings = replace(_settings(tmp_path), main_file=True)
    started = datetime(2026, 12, 20, 13, 14, 17, tzinfo=UTC)
    first = configure_logging(None, settings, started=started)
    second = configure_logging(None, settings, started=started)

    assert first is not None and second is not None
    assert (first.name, second.name) == ("2026-12-20_13-14-17", "2026-12-20_13-14-17-2")


def test_nothing_is_written_when_nothing_goes_to_a_file(tmp_path: Any) -> None:
    settings = _settings(tmp_path, naoqi={"level": logging.DEBUG})
    assert configure_logging(None, settings) is None
    assert not (tmp_path / "logs").exists()


def test_native_stderr_comes_back_as_lines_of_its_own_component(tmp_path: Any) -> None:
    import os
    import time

    from wica_interaction.config import LoggingSettings

    settings = LoggingSettings(
        directory=str(tmp_path / "logs"), to=("file",), native=True
    )
    folder = configure_logging(None, settings)
    assert folder is not None

    os.write(2, b"I0000 gl_context.cc:407] GL version: 2.1\n")

    native = folder / "native.log"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not (
        native.exists() and "GL version" in native.read_text()
    ):
        time.sleep(0.02)
    assert "[native]" in native.read_text()
    assert "GL version: 2.1" in native.read_text()


def test_a_named_level_reaches_the_types_loggers_under_it() -> None:
    """`wica_interaction=DEBUG` is every part of the package, those a type put at INFO included."""
    hearing = "wica_interaction.capabilities.hearing"
    assert hearing in _typed().type_levels
    configure_logging("wica_interaction=DEBUG", _typed())
    assert logging.getLogger(f"{hearing}.asr_bridge").isEnabledFor(logging.DEBUG)
    assert not logging.getLogger("asr_engine").isEnabledFor(logging.DEBUG)

    # An item naming one of them wins, wherever it is written.
    for value in (f"{hearing}=WARNING,wica_interaction=DEBUG",) * 1 + (
        f"wica_interaction=DEBUG,{hearing}=WARNING",
    ):
        configure_logging(value, _typed())
        assert _level(hearing) == logging.WARNING
        assert _level("wica_interaction") == logging.DEBUG


def test_a_run_started_after_the_clock_went_back_keeps_its_folder(
    tmp_path: Any,
) -> None:
    from datetime import UTC, datetime

    from wica_interaction.config import LoggingSettings

    logs = tmp_path / "logs"
    for second in range(3):
        (logs / f"2026-12-20_15-00-0{second}").mkdir(parents=True)
    folder = configure_logging(
        None,
        LoggingSettings(directory=str(logs), keep_runs=2, main_file=True),
        started=datetime(2026, 12, 20, 14, 30, tzinfo=UTC),
    )
    assert folder is not None and folder.exists()
    assert sorted(p.name for p in logs.iterdir()) == [
        "2026-12-20_14-30-00",
        "2026-12-20_15-00-02",
    ]


def test_a_log_file_that_cannot_be_written_does_not_stop_the_app_with_native_on(
    tmp_path: Any,
) -> None:
    """The failure's traceback went to fd 2, read back into the log, which failed again. Run apart:
    before the fix it hangs."""
    import subprocess

    script = """
import logging, sys
from wica_interaction.app.logs import configure_logging
from wica_interaction.config import LoggingSettings

configure_logging(None, LoggingSettings(directory=sys.argv[1], native=True, main_file=True))

class Full:
    def write(self, text): raise OSError(28, "No space left on device")
    def flush(self): pass
    def close(self): pass

for handler in logging.getLogger().handlers:
    if isinstance(handler, logging.FileHandler):
        handler.stream = Full()
for i in range(200):
    logging.getLogger("wica_interaction.app").info("line %d", i)
print("done", flush=True)
"""
    done = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert "done" in done.stdout
    assert "line 199" in done.stderr  # the terminal's log goes on
    assert "No space left on device" in done.stderr  # and the failure is told there
