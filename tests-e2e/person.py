"""The person in front of the app (specs/e2e.md, "The person"): a voice played into the cable the
app listens on, and a hand shown to its camera.

The voice is a tts-engine phonon engine in the room, a process of its own (`room.py`) playing into
the cable's playback end, which also plays the app's echo back when the run has an echo device.
What the camera sees is a *stage*: on the computer, the image file the webcam reads; on the robot,
the props of the sim's scene — a hand photo, and a person: a portrait of the bridge's pool, which the
robot's people input sees (specs/e2e.md, "The Reachy Mini embodiment").
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NO_HAND = FIXTURES / "no_hand.jpg"
ROOM = Path(__file__).resolve().parent / "room.py"

# The person's phonon voice, not the app's (`Micah`), so a transcript always tells them apart.
PERSON_VOICE = "Harper"

# Each photo and the sign the app delivers for it (specs/e2e.md, "The hand photos").
HAND_PHOTOS: dict[str, str] = {
    "hand_stop": "stop",
    "hand_fist": "stop",
    "hand_palm": "five",
    "hand_one": "one",
    "hand_three2": "three",
}


class Stage(Protocol):
    def show(self, photo: str) -> None: ...
    def hide(self) -> None: ...


# Where the robot's person stands (x ahead, y left, z up; metres from the robot's base): far is
# about 0.65 m from the camera, well outside the personal space (0.40 m); near, about 0.25 m, well
# inside it. The bridge's live tests found its default 0.45 m to sit on the boundary.
PERSON_FAR = (0.70, 0.0, 0.20)
PERSON_NEAR = (0.30, 0.0, 0.20)


class FileCamera:
    """The computer's camera as one image file: `camera.device` names it, and the webcam source
    reads it again at every poll (an image file is a one-frame stream it reopens). Changing what the
    camera sees is replacing the file — atomically, so a read never sees half an image."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.hide()

    def _put(self, source: Path) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=self.path.suffix)
        os.close(fd)
        shutil.copyfile(source, tmp)
        os.replace(tmp, self.path)

    def show(self, photo: str) -> None:
        self._put(FIXTURES / f"{photo}.jpg")

    def hide(self) -> None:
        self._put(NO_HAND)


class SceneStage:
    """The robot's camera stage: the hand props of the sim's scene (`hand_1` … in `HAND_PHOTOS`'
    order, declared by the conftest), one spawned straight ahead of the head to show a hand and
    hidden to take it away; and a person, the first portrait of the pool the harness puts in every
    scene (`face_1`, a frontal face), spawned, moved and hidden on its own — showing a hand never
    takes the person away."""

    # 0.45 m ahead at head height: the middle of the band where the spike read every sign.
    HAND_POS = (0.45, 0.0, 0.20)
    PERSON = "face_1"

    def __init__(self, scene: Any) -> None:
        self._scene = scene
        self._names = {photo: f"hand_{n}" for n, photo in enumerate(HAND_PHOTOS, 1)}
        self._hand: str | None = None

    def show(self, photo: str) -> None:
        self.hide()
        name = self._names[photo]
        self._scene.spawn(self.HAND_POS, name=name)
        self._hand = name

    def hide(self) -> None:
        if self._hand is not None:
            self._scene.despawn(self._hand)
            self._hand = None

    def arrive(self, pos: tuple[float, float, float]) -> None:
        self._scene.spawn(pos, name=self.PERSON)

    def step_to(self, pos: tuple[float, float, float], duration: float) -> None:
        """Walk the person to *pos* over *duration* seconds; returns once they stand there."""
        self._scene.place(self.PERSON, pos, duration=duration)
        self._scene.wait_still(self.PERSON, timeout=duration + 10.0)

    def leave(self) -> None:
        self._scene.despawn(self.PERSON)


# Where a NAOqi robot's person stands (FRAME_ROBOT: x ahead, y to its left, z up from the floor,
# metres), by robot: a metre ahead, at the height its top camera sees. A Nao's camera is about
# 0.4 m up whether it crouches or stands; an awake Pepper's is 1.17 m up and looks a little upward,
# and a Pepper at rest looks at the floor (the bridge's live tier measured both on the sims).
NAOQI_PERSON = {"nao": (1.0, 0.0, 0.45), "pepper": (1.0, 0.0, 1.4)}


class SimStage:
    """A NAOqi robot's camera stage: naoqi-sim's world. A person is a face prop, a portrait NAOqi's own
    perception detects, placed in the robot's frame. The sim has no picture prop, so no hand can
    be shown to its camera: `show` fails, `hide` has nothing to take away."""

    def __init__(self, props: Any) -> None:
        self._props = props
        self._person: str | None = None

    def show(self, photo: str) -> None:
        raise NotImplementedError("naoqi-sim has no prop to show a hand photo with")

    def hide(self) -> None:
        """Nothing: no hand is ever shown."""

    def arrive(self, pos: tuple[float, float, float]) -> None:
        self._person = self._props.spawn("face", pos, frame="robot").name

    def step_to(self, pos: tuple[float, float, float], duration: float) -> None:
        assert self._person is not None, "nobody arrived"
        self._props.place(self._person, pos, frame="robot", duration=duration)
        time.sleep(duration)

    def leave(self) -> None:
        if self._person is not None:
            self._props.despawn(self._person)
            self._person = None

    def clear(self) -> None:
        self._props.clear()
        self._person = None


class SimVoice:
    """The person's voice on a naoqi-sim (a Nao's or a Pepper's): each line synthesized here with phonon and played into
    the robot's microphones through the sim's fake audio source (`sim.fake_audio`) — no cable, no
    room. `say` returns once the line has been played."""

    RATE = 48000  # what the sim's fake source takes

    def __init__(self, fake_audio: Any, voice: str = PERSON_VOICE) -> None:
        self._fake_audio = fake_audio
        self._voice = voice

    def __call__(self, text: str) -> None:
        samples = asyncio.run(self._synthesize(text))
        self._fake_audio.play(samples, self.RATE)
        time.sleep(len(samples) / self.RATE + 0.1)

    async def _synthesize(self, text: str) -> np.ndarray:
        from tts_engine.config import TTSEngineConfig
        from tts_engine.engine import TTSEngine

        chunks: list[bytes] = []

        class Sink:
            def feed(self, chunk: bytes) -> None:
                chunks.append(chunk)

            def drain(self) -> None:
                pass

        config = TTSEngineConfig.from_dict(
            {"module": {"type": "phonon", "voice": self._voice}}
        )
        async with TTSEngine(config, sink=Sink()) as engine:
            rate = engine.sample_rate
            await engine.say(text)
        voice = np.frombuffer(b"".join(chunks), np.int16).astype(np.float64)
        # To the sim's rate, by linear interpolation: plenty for a recognizer.
        n = round(len(voice) * self.RATE / rate)
        at = np.arange(n) * rate / self.RATE
        return np.interp(at, np.arange(len(voice)), voice).astype(np.int16)


class Person:
    """The person: a voice in the room (`room.py`), started on the first `say` — with the app's echo
    when *echo_device* is given — and a hand shown on the *stage*. `said` keeps every line spoken,
    for the echo check."""

    def __init__(
        self,
        voice_device: str | None,
        stage: Stage,
        echo_device: str | None = None,
        room_log: Path | None = None,
        *,
        speak: Callable[[str], None] | None = None,
    ) -> None:
        # *speak*: a voice that needs no room (the Nao's sim), used in place of the cable.
        self._speak = speak
        self._device = voice_device
        self._stage = stage
        self._echo = echo_device
        self._room_log = room_log
        self._voice: subprocess.Popen[str] | None = None
        self.said: list[str] = []

    def _started(self) -> subprocess.Popen[str]:
        if self._voice is None:
            assert self._device is not None, "no cable to speak into"
            echo = [self._echo] if self._echo is not None else []
            self._voice = subprocess.Popen(
                [sys.executable, str(ROOM), self._device, PERSON_VOICE, *echo],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                env=(
                    {**os.environ, "WICA_E2E_ROOM_LOG": str(self._room_log)}
                    if self._room_log is not None
                    else None
                ),
            )
            self._expect("ready")
        return self._voice

    def _expect(self, word: str) -> None:
        assert self._voice is not None and self._voice.stdout is not None
        line = self._voice.stdout.readline().strip()
        if line != word:
            raise RuntimeError(
                f"the room answered {line!r}, not {word!r} "
                f"(exit code {self._voice.poll()})"
            )

    def say(self, text: str) -> None:
        """Speak *text* into the cable; returns once it has been played."""
        if self._speak is not None:
            self.said.append(text)
            self._speak(" ".join(text.split()))
            return
        voice = self._started()
        assert voice.stdin is not None
        self.said.append(text)
        voice.stdin.write(" ".join(text.split()) + "\n")
        voice.stdin.flush()
        self._expect("done")

    def show(self, photo: str) -> None:
        """Hold up the hand of *photo* (a key of `HAND_PHOTOS`)."""
        self._stage.show(photo)

    def hide(self) -> None:
        """Take the hand away."""
        self._stage.hide()

    def _scene(self) -> SceneStage | SimStage:
        if not isinstance(self._stage, SceneStage | SimStage):
            raise TypeError("a person stands only in a robot's sim scene")
        return self._stage

    def arrive(self, pos: tuple[float, float, float] = PERSON_FAR) -> None:
        """Step in front of the robot, at *pos*."""
        self._scene().arrive(pos)

    def step_to(self, pos: tuple[float, float, float], duration: float = 2.0) -> None:
        """Walk to *pos*, slowly enough that the robot keeps seeing the same person."""
        self._scene().step_to(pos, duration)

    def leave(self) -> None:
        """Walk away: the portrait hidden."""
        self._scene().leave()

    def close(self) -> None:
        if self._voice is None:
            return
        if self._voice.stdin is not None:
            self._voice.stdin.close()
        try:
            self._voice.wait(10.0)
        except subprocess.TimeoutExpired:
            self._voice.kill()
