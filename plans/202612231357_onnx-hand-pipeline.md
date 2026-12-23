# The hand pipeline on ONNX Runtime

**Status:** Done

Implements the settled behavior in `specs/gesture-input.md` ("The pipeline", "The reduction", "`GestureInput`", "The `hand_signs` capability"). It moves the app to `vision-modules`' hand pipeline on ONNX Runtime: `OnnxHandDetector` and `HaGRIDResNetClassifier` in place of MediaPipe and the torch ViT. It also adds Linux arm64 to the fast tier in CI (`specs/ci.md`, "The runners"), which MediaPipe kept out, and runs the Reachy Mini's end-to-end job on the wireless robot's own system, Debian trixie on arm64. It deliberately leaves out: trimming CI's system packages, and any measurement on a robot ("After this plan").

**Compatibility.** The `hand_signs` setting `device` is gone: a config file that still sets it is refused as an unknown key. `preload_mediapipe`, `preload_transformers` and `HandSignsCapability.prepare` are removed. The `vision` extra no longer installs `mediapipe`, `torch` or `transformers`.

## Scope

- `pyproject.toml`, `uv.lock` — `vision-modules` on the branch of its pull request #6 until it merges; `torch` named in the `dev` group so its CPU-index source still applies on Linux.
- `src/wica_interaction/capabilities/hand_signs/gesture_input.py` — no `device` argument, no preload functions.
- `src/wica_interaction/capabilities/hand_signs/capability.py` — no `device` setting, no `prepare`.
- `examples/configs/*.json`, `tests-e2e/configs/*.json` — the `device` line removed from every `hand_signs` block.
- `tests/capabilities/hand_signs/`, `tests/fakes.py`, `tests-e2e/conftest.py`, `tests-e2e/support.py` — `device` refused as an unknown key, `no_gesture` reads as no sign, the preload tests and the tier's MediaPipe import removed.
- `.github/workflows/ci.yml` — the model cache also holds `~/.cache/vision-modules`; `ubuntu-24.04-arm` in the fast tier, `miniaudio` among the packages built from source; `e2e-reachy` a second time, in a `debian:trixie` container on `ubuntu-24.04-arm`.
- `.github/actions/apt-install/action.yml` — the cache keyed on the distribution, which a container has and `ImageOS` does not say.
- `tests/embodiments/naoqi/test_config.py` — the tests that load a simulator config skip on Linux arm64, where naoqi-sim does not install.
- `specs/gesture-input.md`, `specs/app.md`, `specs/capability.md`, `specs/session.md`, `specs/ci.md`, `specs/e2e.md`, `specs/project.md`, `specs/embodiment.md` — the new backends, sizes and cache, no imports ahead, the platforms.
- `docs/guides/hand-signs.md`, `docs/guides/latency.md`, `docs/guides/library.md`, `docs/reference/configuration.md`, `docs/reference/install.md` — the same, for a user.

## Steps

1. **The pin.** Point the `vision-modules` source at `rev = "onnx-hand-pipeline"`, `uv lock --upgrade-package vision-modules`. The lock loses `mediapipe`, `matplotlib` and `opencv-contrib-python`.
2. **torch on Linux.** `vision-modules[hand]` required torch itself, and its own source put the CPU build in this lock. With it gone, `pocket-tts` alone pulls torch and the lock took PyPI's CUDA build, NVIDIA libraries included. Name `torch` in the `dev` group so this project's source applies; check the lock holds no `nvidia-*` package.
3. **The code.** Drop `device` from `GestureInput`, `HandSignsConfig` and its `_KEYS`; drop the two preload functions and `HandSignsCapability.prepare`. `Capability.prepare` stays, the hook of any capability class.
4. **The configs.** Remove `"device": null` from every `hand_signs` block.
5. **The tests.** `device` joins the unknown keys; `no_gesture` joins the unmapped classes; the Transformers race tests and the fake's empty `prepare` go.
6. **Specs and docs**, as listed in Scope.
7. **Linux arm64.** `ubuntu-24.04-arm` joins the `fast-tier` matrix; the 10 NAOqi simulator config tests skip there, by platform, so a missing naoqi-sim still fails anywhere else.
8. **The Reachy Mini's live job on the robot's system.** The arm64 Rust webrtc plugin from `reachy-mini-os`'s release, pinned by its URL and SHA-256; the packages a bare Debian lacks installed first.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: clean, 1104 passed.
- Live, macOS arm64, the real models downloaded into `~/.cache/vision-modules`: `tests-e2e/test_computer.py -k "startup or each_hand_sign"` passes, so `hand_fist.jpg` and `hand_stop.jpg` deliver `stop`, `hand_palm.jpg` `five`, `hand_one.jpg` `one` and `hand_three2.jpg` `three` at the default threshold and holds.
- Live, Linux arm64, in a local `debian:trixie` container limited to 4 cores, with that plugin: `tests-e2e/test_reachy.py` (16) and `tests-e2e/test_switch.py` (2) pass, nothing skipped.
- Not run locally: the NAOqi robots' live scenarios.

## After this plan

1. **The pin back to `main`** once `vision-modules`' pull request #6 merges: `rev = "main"`, `uv lock --upgrade-package vision-modules`. This one merges after it.
2. **The other end-to-end jobs on Linux arm64** (`specs/ci.md`, open question 2).
3. **`libgles2` and `libegl1`** out of CI's `APT_RUNTIME` once an end-to-end run passes without them (`specs/ci.md`, open question 3).
4. **Rates on a robot's own computer**, and whether `max_hands: 1` should be a robot preset's default.
