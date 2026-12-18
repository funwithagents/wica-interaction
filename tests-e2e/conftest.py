# Live tier shared fixtures.
#
# This tier is NOT collected by the default `uv run pytest` (testpaths = ["tests"]);
# run it explicitly with `uv run pytest tests-e2e`. Mirror any isolation fixture the
# fast tier uses here — tests-e2e/ isn't a package that can import from tests/, so the
# few lines are duplicated rather than shared.
#
# The end-to-end fixtures (specs/e2e.md, "Layout and fixtures"): the devices the run names, the
# person, and the real system of each embodiment, built from its committed config with the run's
# values filled in, started, and torn down whatever happens. The robot's run over the sim the
# bridge's harness spawns, through the harness's pytest plugin.

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from person import (
    FIXTURES,
    HAND_PHOTOS,
    FileCamera,
    Person,
    SceneStage,
    SimStage,
    SimVoice,
    Stage,
)
from support import (
    E2E,
    EchoRecorder,
    InputLog,
    echo_device,
    failed_checks,
    forget_earlier,
    missing,
    require_device,
    require_env,
    settled,
    wait_until,
)
from wica.contrib.gradio import TranscriptLog
from wica.testing import TestRun

from wica_interaction.app.system import AppSystem, _shutdown, _start, build_system
from wica_interaction.app.ui import entry_display
from wica_interaction.capabilities.hand_signs.gesture_input import preload_mediapipe
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.computer.config import ComputerConfig
from wica_interaction.embodiments.computer.embodiment import ComputerEmbodiment
from wica_interaction.embodiments.naoqi.config import NaoqiConfig
from wica_interaction.embodiments.naoqi.embodiment import NaoqiEmbodiment
from wica_interaction.embodiments.reachy.config import ReachyConfig
from wica_interaction.embodiments.reachy.embodiment import ReachyEmbodiment

CONFIGS = Path(__file__).resolve().parent / "configs"

# The app's inputs a scenario reads back: speech, the hands (`vision.max_hands` is 2) and, on the
# robot, the people it sees (an entry a body does not register is skipped).
INPUT_KEYS = (
    "speech_input",
    "hand_gesture_1",
    "hand_gesture_2",
    "person_event",
    "people_in_view",
    "personal_space",
    "tracked_person",
    "touch_event",
)

# Each photo's prop is 0.36 m wide (0.24 m tall): the size the hand-render spike validated.
HAND_WIDTH_M = 0.36


def pytest_configure(config: pytest.Config) -> None:
    """Give the sim the cable before the harness spawns it, then register the harness's plugin.

    The tier names its devices once (`WICA_E2E_*_DEVICE`); the bridge's harness reads its own
    variables when it spawns the sim's daemon, so they are copied across here, unless the run set
    them itself. A conftest below the rootdir cannot declare `pytest_plugins`, hence the import."""
    mic = os.environ.get("WICA_E2E_MIC_DEVICE")
    speaker = os.environ.get("WICA_E2E_SPEAKER_DEVICE")
    if mic:
        os.environ.setdefault("REACHY_MINI_E2E_AUDIO_INPUT", mic)
    if speaker:
        os.environ.setdefault("REACHY_MINI_E2E_AUDIO_OUTPUT", speaker)
    config.pluginmanager.import_plugin("reachy_mini_bridge.testing.fixtures")
    # The app imports MediaPipe before entering the robot's body, because once GStreamer media runs
    # in a process MediaPipe's import aborts it on Linux (`preload_mediapipe`). In this process the
    # harness's own bridge sessions (its capability probe) run before any app is built, so the
    # import comes first here too.
    preload_mediapipe()


def pytest_reachy_mini_scene_props() -> tuple[Any, ...]:
    """The hand photos as props of the sim's scene: `hand_1` … `hand_5`, in `HAND_PHOTOS`' order,
    hidden until shown. Props must be PNG, so the photos are converted once per run."""
    import cv2
    from reachy_mini_bridge.testing.sim_scene import image_pool

    out = Path(tempfile.gettempdir()) / "wica-e2e-props"
    out.mkdir(exist_ok=True)
    pngs: list[Path] = []
    for photo in HAND_PHOTOS:
        png = out / f"{photo}.png"
        if not png.exists():
            image = cv2.imread(str(FIXTURES / f"{photo}.jpg"))
            if image is None:
                raise pytest.UsageError(f"cannot read the hand photo {photo}.jpg")
            cv2.imwrite(str(png), image)
        pngs.append(png)
    return image_pool("hand", pngs, width=HAND_WIDTH_M)


@dataclass(frozen=True)
class Devices:
    """The audio devices the run names (specs/e2e.md, "The virtual audio cable")."""

    mic: str
    person_voice: str
    speaker: str | None
    echo: str | None


@pytest.fixture(scope="session")
def devices() -> Devices:
    mic = require_device(require_env("WICA_E2E_MIC_DEVICE"), "input")
    person_voice = require_device(
        os.environ.get("WICA_E2E_PERSON_VOICE_DEVICE") or mic, "output"
    )
    speaker = os.environ.get("WICA_E2E_SPEAKER_DEVICE") or None
    if speaker is not None:
        require_device(speaker, "output")
    echo = echo_device(speaker)
    if echo is not None:
        require_device(echo, "input")
    return Devices(mic=mic, person_voice=person_voice, speaker=speaker, echo=echo)


@pytest.fixture(scope="session")
def keys() -> None:
    require_env("WICA_ANTHROPIC_API_KEY")
    require_env("DEEPGRAM_API_KEY")


def _absolute_parts(data: dict[str, Any], folder: Path) -> None:
    """Each body's part of the persona made absolute, as the character is
    (specs/embodiment-switch.md, "The persona")."""
    for body in data.get("embodiments", {}).values():
        if body.get("persona_file"):
            body["persona_file"] = str((folder / body["persona_file"]).resolve())


def _fill(name: str, values: dict[str, Any], out: Path) -> Path:
    """The committed config *name* with the run's *values* set (dotted paths) and its persona path
    made absolute, written to *out*."""
    path = CONFIGS / name
    data = json.loads(path.read_text())
    data["persona_file"] = str((path.parent / data["persona_file"]).resolve())
    _absolute_parts(data, path.parent)
    for dotted, value in values.items():
        *parents, leaf = dotted.split(".")
        node = data
        for part in parents:
            node = node[part]
        node[leaf] = value
    out.write_text(json.dumps(data, indent=2))
    return out


def _evidence(e2e: E2E, out: Path) -> None:
    """What a failed scenario is read from (specs/e2e.md, "Evidence on failure")."""
    report = e2e.run.report()
    report.write(out / "report.json")
    report.write(out / "report.md")
    delivered = [
        {"t": d.t, "key": d.key, "value": repr(d.value)} for d in e2e.inputs.delivered()
    ]
    (out / "inputs.json").write_text(json.dumps(delivered, indent=2))


def _running(
    system: AppSystem,
    devices: Devices | None,
    stage: Stage,
    out: Path,
    scenario: str,
    *,
    echo: bool,
    speak: Any = None,
) -> Iterator[E2E]:
    """Wire and start a built *system*, yield it with what observes it and the person in front of
    it, then write the evidence and tear it all down, whatever happens."""
    person: Person | None = None
    run: TestRun | None = None
    try:
        assert not system.missing, system.missing
        assert system.wica is not None
        TranscriptLog(system.wica, entry_display(system))
        run = TestRun(system.wica, scenario=scenario)
        world = system.wica.world
        inputs = InputLog(world, [k for k in INPUT_KEYS if world.is_registered(k)])
        # The person's voice opens the cable on its first `say`, after the scenario has waited
        # for the app to listen (specs/e2e.md, "The virtual audio cable").
        # With *speak*, the person's voice needs no cable and no room (the Nao's sim).
        person = (
            Person(None, stage, speak=speak)
            if devices is None
            else Person(
                devices.person_voice,
                stage,
                devices.echo if echo else None,
                room_log=out / "room.npz" if echo else None,
            )
        )
        _start(system)
        e2e = E2E(system=system, run=run, inputs=inputs, person=person, echo=echo)
        try:
            yield e2e
        finally:
            _evidence(e2e, out)
    finally:
        if run is not None:
            run.close()
        if person is not None:
            person.close()
        _shutdown(system)


def _computer(
    devices: Devices, out: Path, scenario: str, config_name: str = "computer.json"
) -> Iterator[E2E]:
    """The computer embodiment's real system: the cable as its mic, an image file as its webcam,
    echo cancellation on when the room plays its voice back, started, with the person in front.
    *config_name* is the committed end-to-end config it is built from."""
    camera = FileCamera(out / "camera.jpg")
    config_path = _fill(
        config_name,
        {
            "embodiments.computer.config.microphone.device": devices.mic,
            "embodiments.computer.config.speaker.device": devices.speaker,
            "embodiments.computer.config.audio_processing.echo_cancellation.enabled": (
                devices.echo is not None
            ),
            "embodiments.computer.config.camera.device": str(camera.path),
        },
        out / "config.json",
    )
    config = WicaInteractionConfig.from_json_file(str(config_path))
    assert isinstance(config.body, ComputerConfig)
    if devices.echo is None:
        system = build_system(config, ComputerEmbodiment(config.body))
        yield from _running(system, devices, camera, out, scenario, echo=False)
        return
    # Entered before the build, which opens the voice's output stream, so it is logged too.
    with EchoRecorder() as recorder:
        system = build_system(config, ComputerEmbodiment(config.body))
        try:
            yield from _running(system, devices, camera, out, scenario, echo=True)
        finally:
            recorder.save(out / "audio.npz")


@pytest.fixture
def computer(devices: Devices, keys: None, tmp_path: Path) -> Iterator[E2E]:
    yield from _computer(devices, tmp_path, "computer")


@pytest.fixture
def computer_self_setup(devices: Devices, keys: None, tmp_path: Path) -> Iterator[E2E]:
    """The computer starting with hearing and `self_setup` only: its voice ready, off
    (specs/activation.md, "Testing")."""
    yield from _computer(
        devices, tmp_path, "computer self-setup", "computer-self-setup.json"
    )


@pytest.fixture(scope="class")
def computer_conversation(
    devices: Devices, keys: None, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[E2E]:
    """One computer app for a whole conversation (specs/e2e.md, "The conversation")."""
    out = tmp_path_factory.mktemp("computer-conversation")
    yield from _computer(devices, out, "computer conversation")


@pytest.fixture(scope="session")
def sim_audio(live_daemon: tuple[str, int], devices: Devices) -> None:
    """The sim's daemon listens on the cable (specs/e2e.md, "The Reachy Mini embodiment"). It
    reports the devices it opened; a daemon borrowed from an earlier run, started without the
    cable, would leave the robot on the real mic and every spoken scenario timing out."""
    host, port = live_daemon
    with urllib.request.urlopen(
        f"http://{host}:{port}/api/bridge/daemon", timeout=10
    ) as answer:
        report = json.load(answer)
    audio = report.get("audio") or {}
    heard = audio.get("input_device")
    if heard != devices.mic:
        pytest.fail(
            f"the sim's daemon listens on {heard!r}, not the cable {devices.mic!r}: stop it "
            f"and let the run spawn its own (its report: {report})",
            pytrace=False,
        )


def _reachy(
    devices: Devices,
    live_daemon: tuple[str, int],
    sim_scene: Any,
    out: Path,
    scenario: str,
) -> Iterator[E2E]:
    """The Reachy Mini embodiment's real system over the run's sim: its own bridge on the harness's
    daemon, the cable as the robot's mic, the hand props in front of its camera. No echo: the real
    robot cancels it in hardware, which the sim does not have (specs/e2e.md, "The room")."""
    from reachy_mini_bridge.testing import robot_options

    if sim_scene is None:
        missing("the sim has no scene to show hands in")
    sim_scene.clear()
    host, port = live_daemon
    config_path = _fill(
        "reachy.json",
        {"embodiments.reachy.config.robot": robot_options(host, port)},
        out / "config.json",
    )
    config = WicaInteractionConfig.from_json_file(str(config_path))
    assert isinstance(config.body, ReachyConfig)
    system = build_system(config, ReachyEmbodiment(config.body))
    try:
        yield from _running(
            system, devices, SceneStage(sim_scene), out, scenario, echo=False
        )
    finally:
        sim_scene.clear()


@pytest.fixture
def reachy(
    devices: Devices,
    keys: None,
    live_daemon: tuple[str, int],
    sim_audio: None,
    sim_scene: Any,
    tmp_path: Path,
) -> Iterator[E2E]:
    yield from _reachy(devices, live_daemon, sim_scene, tmp_path, "reachy")


@pytest.fixture
def computer_and_reachy(
    devices: Devices,
    keys: None,
    live_daemon: tuple[str, int],
    sim_audio: None,
    sim_scene: Any,
    tmp_path: Path,
) -> Iterator[E2E]:
    """The computer and the sim's Reachy Mini in one app, the computer activated at start
    (specs/embodiment-switch.md, "Testing"): the cable is the computer's microphone and the
    robot's, the computer plays through the run's speaker."""
    yield from _computer_and_reachy(
        devices, live_daemon, sim_scene, tmp_path, keep_ready=False
    )


@pytest.fixture
def computer_and_kept_reachy(
    devices: Devices,
    keys: None,
    live_daemon: tuple[str, int],
    sim_audio: None,
    sim_scene: Any,
    tmp_path: Path,
) -> Iterator[E2E]:
    """The same, the robot kept ready (specs/embodiment-switch.md, "A body kept ready"): made
    ready as the app starts, and still ready once switched away from."""
    yield from _computer_and_reachy(
        devices, live_daemon, sim_scene, tmp_path, keep_ready=True
    )


def _computer_and_reachy(
    devices: Devices,
    live_daemon: tuple[str, int],
    sim_scene: Any,
    tmp_path: Path,
    *,
    keep_ready: bool,
) -> Iterator[E2E]:
    from reachy_mini_bridge.testing import robot_options

    if sim_scene is not None:
        sim_scene.clear()
    host, port = live_daemon
    config_path = _fill(
        "computer-and-reachy.json",
        {
            "embodiments.computer.config.microphone.device": devices.mic,
            "embodiments.computer.config.speaker.device": devices.speaker,
            "embodiments.reachy.config.robot": robot_options(host, port),
            "embodiments.reachy.keep_ready": keep_ready,
        },
        tmp_path / "config.json",
    )
    config = WicaInteractionConfig.from_json_file(str(config_path))
    assert isinstance(config.body, ComputerConfig)
    system = build_system(config, ComputerEmbodiment(config.body))
    stage = (
        SceneStage(sim_scene)
        if sim_scene is not None
        else FileCamera(tmp_path / "camera.jpg")
    )
    yield from _running(
        system, devices, stage, tmp_path, "computer and reachy", echo=False
    )


@pytest.fixture(scope="class")
def reachy_conversation(
    devices: Devices,
    keys: None,
    live_daemon: tuple[str, int],
    sim_audio: None,
    sim_scene: Any,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[E2E]:
    """One robot app for a whole conversation (specs/e2e.md, "The conversation")."""
    out = tmp_path_factory.mktemp("reachy-conversation")
    yield from _reachy(devices, live_daemon, sim_scene, out, "reachy conversation")


@pytest.fixture(scope="session")
def naoqi_target() -> Iterator[Any]:
    """The run's NAOqi target, from the bridge's harness (`naoqi_bridge.testing`): a headless
    naoqi-sim the session starts and owns (`NAOQI_E2E_SIM_VERSION`: 2.1, 2.5 or 2.8), probed for what
    it can do. Without Docker, the images or the `naoqi-sim` extra the tests skip, or fail under
    `NAOQI_E2E_TARGET=sim`. Requested by the Nao's tests alone: the harness's pytest plugin is not
    registered, since its autouse target would start a sim for the other bodies' tests too."""
    from naoqi_bridge.testing.target import live_settings, open_target

    with open_target(live_settings()) as target:
        yield target


def _naoqi(target: Any, out: Path, scenario: str) -> Iterator[E2E]:
    """The NAOqi embodiment's real system over the run's sim, borrowed by its own bridge: the
    person's voice played into the sim's fake microphone, a face prop as the person in front of
    it. The sim's microphone hears the robot's own voice, as a Nao's does (`echo` is on)."""
    from naoqi_bridge.testing import live_bridge_dict, requires_caps

    requires_caps(target, "sim", "audio_inject", "camera", "face_props")
    sim = target.sim
    assert sim is not None  # audio_inject: the session's own sim
    # What the file activates, the bridge's config runs: the microphone, the top camera, people.
    bridge = live_bridge_dict(
        {"audio": {"enabled": True}, "cameras": {"top": {"enabled": True}}}
    )
    bridge["perception"] = {"people": {"enabled": True}}
    # As the template: stop() within the session's teardown bound (specs/naoqi-embodiment.md).
    bridge["state"] = {"restore_at_stop": False}
    config_path = _fill(
        "naoqi.json", {"embodiments.naoqi.config.bridge": bridge}, out / "config.json"
    )
    config = WicaInteractionConfig.from_json_file(str(config_path))
    assert isinstance(config.body, NaoqiConfig)
    stage = SimStage(sim.props)
    stage.clear()
    system = build_system(config, NaoqiEmbodiment(config.body))
    try:
        yield from _running(
            system,
            None,
            stage,
            out,
            scenario,
            echo=True,
            speak=SimVoice(sim.fake_audio),
        )
    finally:
        stage.clear()


@pytest.fixture
def naoqi(keys: None, naoqi_target: Any, tmp_path: Path) -> Iterator[E2E]:
    yield from _naoqi(naoqi_target, tmp_path, "naoqi")


# --- The realtime agent (specs/realtime-agent.md, "Testing") ----------------------------------------
#
# The real app with the realtime agent in place of WICA's own. By default each test starts the fake
# realtime server the package ships, so it runs anywhere with no model and no key: it proves the
# wiring. With `WICA_E2E_REALTIME_URL` set, the computer's tests run against that server instead.
# WICA's tester needs a Wica with an agent of its own, so these tests read the World and the agent
# Events themselves.

REALTIME_URL_ENV = "WICA_E2E_REALTIME_URL"


class FakeRealtime:
    """The fake realtime server on a loop of its own, as a real server would be; `last` is the
    session the app opened on it."""

    def __init__(self, script: dict[str, Any]) -> None:
        import asyncio
        import threading

        from wica_interaction.agents.realtime.fake_server import FakeServer, serve

        self.sessions: list[FakeServer] = []
        self._loop = asyncio.new_event_loop()
        self._server = self._loop.run_until_complete(
            serve("127.0.0.1", 0, script, on_server=self.sessions.append)
        )
        port = next(iter(self._server.sockets)).getsockname()[1]
        self.url = f"ws://127.0.0.1:{port}/v1/realtime"
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    @property
    def last(self) -> Any:
        return self.sessions[-1] if self.sessions else None

    def close(self) -> None:
        async def closed() -> None:
            self._server.close()
            await self._server.wait_closed()

        asyncio.run_coroutine_threadsafe(closed(), self._loop).result(5)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)


@dataclass
class Realtime:
    """A running app with the realtime agent: what the scenarios drive and read. *run* is WICA's
    tester on it, given the agent's Commands and its voice's name, since the `Wica` holds no agent
    of its own."""

    system: AppSystem
    run: TestRun
    inputs: InputLog
    person: Person
    # The fake server's sessions (`FakeRealtime`), None against a real server.
    server: Any

    @property
    def voice(self) -> str:
        name = self.run.probe.output_command_name
        assert name is not None, "the agent has no voice"
        return name

    def begin(self, step: str, within: float = 30.0) -> float:
        """Start a step once the agent has settled, its expectations matching only what follows;
        returns its wall-clock start, for the checks over its own window."""
        assert wait_until(lambda: settled(self.run), within), "the agent never settled"
        self.run.note(f"step: {step}")
        forget_earlier(self.run)
        return time.time()

    def said(self, within: float) -> None:
        """A reply was said to its end within *within* s, since the step began."""
        spoken = self.run.expect_action(self.voice, state="complete", within=within)
        assert spoken.ok, spoken.detail

    def checks(self, since: float) -> None:
        """The framework's checks over the run since *since* (a step's wall-clock start)."""
        failed = failed_checks(self.run, since=since)
        assert not failed, [f"{f.expectation}: {f.detail}" for f in failed]


def realtime_config(
    name: str,
    *,
    url: str,
    audio_replies: bool,
    values: dict[str, Any],
    out: Path,
) -> Path:
    """The committed config *name* with the realtime agent in place of WICA's own and of `hearing`,
    no hand signs, and, with *audio_replies*, no voice but the server's (the robot's speaker
    activated); then the run's *values* set, as `_fill` does."""
    path = CONFIGS / name
    data = json.loads(path.read_text())
    data["persona_file"] = str((path.parent / data["persona_file"]).resolve())
    _absolute_parts(data, path.parent)
    data.pop("wica", None)
    data["agent"] = {
        "type": "realtime",
        "config": {
            "server": {"url": url},
            "reply_mode": "audio" if audio_replies else "text",
            # The room returns the app's voice to its microphone: the server hears only the person.
            "mute_while_speaking": True,
        },
    }
    dropped = {"hearing", "hand_signs"} | ({"speech"} if audio_replies else set())
    data["capabilities"] = {
        k: v for k, v in data.get("capabilities", {}).items() if k not in dropped
    }
    activated = data["activated"]
    activated["capabilities"] = [
        c for c in activated.get("capabilities", []) if c not in dropped
    ]
    body = activated["embodiment"]
    body["capabilities"] = [c for c in body.get("capabilities", []) if c not in dropped]
    devices = [
        d for d in body.get("devices", []) if d != "camera" or name != "computer.json"
    ]
    if audio_replies and "speaker" not in devices:
        devices.append("speaker")
    body["devices"] = devices
    if name == "computer.json":
        # No hand signs, so no webcam: its block names a device the run would have to fill.
        data["embodiments"]["computer"]["config"].pop("camera", None)
    for dotted, value in values.items():
        *parents, leaf = dotted.split(".")
        node = data
        for part in parents:
            node = node[part]
        node[leaf] = value
    out.write_text(json.dumps(data, indent=2))
    return out


def run_realtime(
    system: AppSystem,
    person: Person,
    server: Any,
    *,
    extra: Any = None,
    scenario: str = "realtime",
) -> Iterator[Realtime]:
    """Add *extra* (a capability of the test's own), open WICA's tester on *system*, start it,
    yield it, tear it all down."""
    run: TestRun | None = None
    try:
        session = system.session
        assert session is not None
        if extra is not None:
            session.add(extra)
        assert not system.missing, system.missing
        assert system.wica is not None
        agent = session.external_agent
        assert agent is not None
        run = TestRun(
            system.wica,
            scenario=scenario,
            commands=getattr(agent, "commands", {}),
            output_command_name=lambda: session.output_command_name,
        )
        world = system.wica.world
        inputs = InputLog(world, [k for k in INPUT_KEYS if world.is_registered(k)])
        _start(system)
        assert not system.missing, system.missing
        yield Realtime(system, run, inputs, person, server)
    finally:
        if run is not None:
            run.close()
        person.close()
        _shutdown(system)
