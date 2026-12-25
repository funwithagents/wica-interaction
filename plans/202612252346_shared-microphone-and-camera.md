# A microphone and a camera shared by several users

**Status:** Todo

Implements `specs/device.md` ("One capture, several listeners", "A stream as a microphone's capture", "One camera, several readers"), with what follows in `reachy-embodiment.md`, `naoqi-embodiment.md` and `computer-embodiment.md`. It delivers one capture per microphone, muted once and handed to each listener through a bounded queue of its own, on every body; and one webcam feed for all its readers. It leaves out converting audio in the core, a mute for the camera, the echo canceller's leftover reference, and the Reachy Mini's speaker.

It builds on `202612251505_neutral-device-kinds.md`, which gives each kind of device its module.

## Scope

- `src/wica_interaction/microphone_device.py` — the shared capture and its listeners' sources in place of `_MutableSource`; `StreamSource`
- `src/wica_interaction/camera_device.py` — `SharedFeed` and its readers
- `src/wica_interaction/embodiment.py` — `exit()` releases a microphone's capture
- `src/wica_interaction/embodiments/reachy/embodiment.py`, `embodiments/naoqi/embodiment.py` — `RobotMicSource` removed from both for `StreamSource`; the NAOqi gate as a generator over the stream
- `src/wica_interaction/embodiments/computer/camera.py` — `WebcamSource.set_fps`; the device over one `SharedFeed`
- `tests/test_microphone_device.py`, `tests/test_camera_device.py`, `tests/test_embodiment.py`, `tests/fakes.py`, the three bodies' tests, `tests/test_after_a_switch.py`
- `AGENTS.md` (two rows), `docs/guides/extending/embodiment.md`, the specs' statuses

## Steps

Each step leaves the fast tier passing.

1. **The shared capture**, in `microphone_device.py`.
   - A private class holds what `capture(preferred)` returned, its format (the declared one, else `preferred`), its listeners' queues and one pump task. The pump reads the capture's queue, replaces a chunk by silence while `muted`, and puts it on each listener's queue. Anything on the queue that is not audio passes as it is, as today.
   - The bound: before a put, while the listener's queued chunks hold more than 5 s, counted from the chunk's length and the format's bytes per second, the oldest is dropped. One warning when a listener starts to lose audio, none again until it has caught up.
   - `source(preferred)` makes the shared capture on the first call, calling `capture` once, and returns a listener's source with its `audio_format`, `start` and `stop`. `start` adds a queue, and starts the capture and the pump when it is the first; if the capture raises, the queue is removed and the error raised. `stop` removes it, and stops both when it was the last.
   - `release()` ends the pump, stops a running capture and forgets it. `Embodiment.exit()` calls it on each `MicrophoneDevice` before `close()`, a raise logged like a failing close.
   - A subclass overriding `source` is still refused; so is one overriding `release`.
   - Tests: the cases of "Sharing a microphone" in `device.md`, "Testing", and the present mute tests unchanged in what they expect.
2. **`StreamSource`**, in the same module: `StreamSource(stream, audio_format)`, the pump both `RobotMicSource` share, without a bound (the shared capture always drains it). Move the tests of the Reachy's source that are about the pump to `tests/test_microphone_device.py`.
3. **The robots.** Each `RobotMicrophoneDevice.open()` builds a `StreamSource`; `error` stays its `capture_error`. NAOqi: a generator over `bridge.audio_input()` replaces a chunk by zeros while the gate is closed; check that stopping the source ends the bridge's subscription through the generator. Remove both `RobotMicSource`, their constants and the tests of a second `start()` that stops the first; add, for each body, two listeners that both hear over the fake bridge from one subscription.
4. **The computer's microphone**: no code. Add the case that failed: with audio processing on, two listeners hear from one capture.
5. **`SharedFeed`**, in `camera_device.py`: over one `StreamFeed`, a lock, and the open readers with their rates; `reader(fps=…)`; `set_fps` called on the source when it has one, before the open and at each change. `WebcamSource.set_fps` changes its interval from the next read. `ComputerCameraDevice` keeps one `SharedFeed` and one source for its life; `latest()` and `error` are theirs.
   - Tests: the cases of "Sharing a camera"; the computer's camera opened once by two readers, over the injected opener.
6. **What follows.** `docs/guides/extending/embodiment.md`: a microphone of one's own gets the sharing with the mute, `StreamSource` for a stream, `SharedFeed` for a camera that is read. The two rows of `AGENTS.md`. The specs back to `Implemented`, this plan `Done`, in both indexes.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- The two-listener test of each body, run first against the code before the change: it fails for the Reachy Mini, for NAOqi and for the computer with audio processing, and passes for the computer without.
- Live, on macOS: `test_computer.py`, `test_realtime.py`, `test_switch.py`, `test_reachy.py` and `test_naoqi.py`. They cover each body's microphone, the webcam and the release at a switch. `test_the_agent_switches_to_a_robot_kept_ready_and_back` fails now and then before this change.
- Not covered: two real listeners in one session, since no shipped capability reads the microphone beside `hearing`; the fast tests stand for it.
