---
code:
  - .github/workflows/ci.yml
  - .github/actions/apt-install/action.yml
tests:
---

# Continuous integration

**Status:** Implemented

## Purpose

The verification gate of [AGENTS.md](../AGENTS.md) — lint, format, type check, tests — runs on GitHub's hosted runners for every pull request and every push to `main`, so it is a machine's verdict on each change and not only a local command. The end-to-end tier, which pays two live services per run, runs on pushes to `main` and by hand only. Like [testing.md](testing.md) this is a cross-cutting practice, not a runtime concept: nothing here ships in the package, and the one file that implements it is the workflow.

This spec covers the **static gate, the fast tier and the end-to-end tier's three jobs**, one per embodiment ([e2e.md](e2e.md)). A nightly run with the production providers joins it later.

The model is the sibling bridge's CI (`reachy-mini-bridge/specs/testing/ci.md`): the same runners, the same system packages for the robot SDK where the robot's media runs, the same shape of jobs.

## Decided

### The runners

- **GitHub-hosted runners, the free tier.** The repository is public, so every runner is free. No self-hosted runner.
- **Images pinned by name** — `ubuntu-24.04`, `ubuntu-24.04-arm`, `macos-15`, `windows-2025` — never `*-latest`, so the system packages the jobs were validated against move only when a pin is bumped on purpose.
- **One Python**, 3.12: the floor of `requires-python`, the version `.python-version` names. uv installs it on the runner.
- **The fast tier on four platforms**: Linux x86_64 and arm64, macOS on Apple silicon, Windows x86_64. The fast tier needs no device, no network and no key ([testing.md](testing.md)), so it runs the same on all four, and each is where that platform's install and code paths meet a real machine: the lock's environment markers, wheels, paths, clocks and the event loop.
- **Linux arm64 is a robot's own computer** (a Raspberry Pi, a Jetson): it runs the fast tier, on Ubuntu, and the Reachy Mini's end-to-end job, on the wireless robot's own Debian ("The Reachy Mini's job, twice", below). It joined on 2026-12-23, once the hand pipeline no longer needed MediaPipe, which has no wheel for it. naoqi-sim does not install there (`qi`, the NAOqi client library, has no released wheel for it), so the tests that load a simulator config of the `naoqi` body skip on that platform, and on no other. The other end-to-end jobs there are open question 2.
- **Not Intel macOS.** torch and onnxruntime ship no wheel for it, so the dev group does not install there either.
- **CI is the project's Linux and Windows target.** Development happens on macOS. A Linux-only or Windows-only failure is a bug to fix, not a reason to drop the platform.

### System packages

Installed on the Linux runners only, before the sync where the sync needs them; the workflow is the one place that lists them, the user-facing list being [docs/reference/install.md](../docs/reference/install.md) ("System packages"). They come in **three lists**, and each job installs only the ones it uses:

| List | What | Installed by |
|---|---|---|
| `APT_RUNTIME` | What the app loads: `libportaudio2`, which `sounddevice` loads when asr-engine and tts-engine import it; `libgles2` and `libegl1`, which MediaPipe loaded while the hand pipeline used it (kept until an end-to-end run without them: the headless simulators render their camera through EGL); PyGObject's and pycairo's shared libraries (`libgirepository-1.0-1`, `libcairo2`) and GLib's introspection data (`gir1.2-glib-2.0`), since upstream `reachy-mini`, pulled by the bridge, imports `gi` | the fast tier, the end-to-end jobs |
| `APT_BUILD` | What the sdist-only packages build with: the girepository and cairo headers with `pkg-config` for PyGObject and pycairo (sdist-only in the locked range), and a C++ toolchain, `build-essential` and `cmake`, for `aec-audio-processing` (sdist-only on Linux and macOS: its 1.0.1 wheels are Windows-only) | every Linux job, **only when the uv cache misses** (below): a hit already holds the wheels built from them |
| `APT_GSTREAMER` | The system GStreamer the robot's media runs on: its introspection data and the base, good and bad plugin sets. The same set as the bridge's CI | the end-to-end jobs only |

- **The fast tier never loads GStreamer.** Its robot tests run over fakes, and a whole run imports `gi` and GLib but no GStreamer module, so the plugin sets — about two thirds of the download, `gstreamer1.0-plugins-bad` alone pulling a speech synthesizer, a soundfont and video codecs — stay with the jobs that run the robot.
- **The static gate needs no system library** to lint, format or type check: it installs `APT_BUILD` on a uv cache miss, and nothing otherwise.
- **The `.deb` files are cached.** The archive mirror the hosted runners use is now and then slow enough to turn a 20-second install into several minutes (one fast-tier run spent over eight, at about 150 kB/s). A composite action, `.github/actions/apt-install`, installs a list through an Actions cache of the downloaded `.deb` files, keyed on the distribution and its version, the sorted list and the ISO week: within a week a run installs from the cache and downloads nothing; a new week restores the last week's files, downloads what changed and saves the result, after dropping the files the archive no longer serves (`apt-get autoclean`). `apt-get update` always runs, so the installed versions are the archive's current ones, never a stale cache's. The files live in a directory of the action's own (`Dir::Cache::Archives`), out of reach of any image configuration that empties apt's.

macOS and Windows need none: GStreamer comes with the `reachy-mini` wheels, and the audio and echo-cancellation packages ship wheels or build with the toolchain the image ships.

### The workflow

One file, `.github/workflows/ci.yml`. It triggers on `pull_request`, on `push` to `main` and on `workflow_dispatch`. The end-to-end jobs skip pull requests (`if: github.event_name != 'pull_request'`): each run calls the LLM and the ASR, so they run on `main` after a merge, and on a branch when started by hand from the Actions tab. Concurrency is one run per ref: a newer push cancels the older run still in flight.

| Job | Runners | What |
|---|---|---|
| `check` | `ubuntu-24.04` | `APT_BUILD` on a uv cache miss, `uv sync --locked`, then `ruff check .`, `ruff format --check .`, `pyright` |
| `fast-tier` | `ubuntu-24.04`, `ubuntu-24.04-arm`, `macos-15`, `windows-2025` | on Linux `APT_RUNTIME` (and `APT_BUILD` on a uv cache miss), `uv sync --locked`, then `pytest` |
| `e2e-computer` | `ubuntu-24.04` | `uv sync --locked`, the virtual cable, then `pytest tests-e2e/test_computer.py tests-e2e/test_realtime.py tests-e2e/test_front_door.py` |
| `e2e-reachy` | `ubuntu-24.04`, and `ubuntu-24.04-arm` in a `debian:trixie` container | `uv sync --locked`, the virtual cable, the Rust webrtc plugin, then `pytest tests-e2e/test_reachy.py tests-e2e/test_switch.py` against the headless sim, the body switch's scenario included |
| `e2e-naoqi` | `ubuntu-24.04`, once per NAOqi version (`2.1`, `2.5`, `2.8`) | `uv sync --locked`, the sim's images from the cache or built, then `pytest tests-e2e/test_naoqi.py` against the headless naoqi-sim |

- **The jobs run side by side**, each on its own runner, and none waits on another. Gating the fast tier behind the static gate would only save a run on a commit that fails lint, which costs nothing on a public repository.
- **`fail-fast: false`** on the fast tier's matrix, so one platform's failure leaves the others running and the run shows every platform's verdict.
- **`--locked`.** The sync fails when `uv.lock` does not match `pyproject.toml`, so a dependency edit lands with its relock or not at all.
- **The sync installs the `dev` group**, the default: the same environment as a contributor's `uv sync`, so pyright and the tests see every module.
- **The format check is the local one**: `ruff format --check .` over the same scope as the `ruff format .` of [AGENTS.md](../AGENTS.md) ("Commands").
- **The fast tier runs as locally**: `uv run pytest`, collecting `tests/` only (`testpaths`), in parallel over the runner's logical cores ([testing.md](testing.md), "The fast tier runs in parallel").
- **Real-clock margins are sized for the hosted Mac.** The `macos-15` runner is a virtual machine whose short sleeps run several times long (the bridge measured a 10 ms sleep taking 34). A fast-tier test that asserts something has *not yet* happened inside a window — a hold, a stall — keeps that window at 0.5 s or more, so the check lands inside it there too.
- **Paths are compared as POSIX.** A test that compares file paths with Markdown or frontmatter text builds them with `as_posix()`, so the Windows entry sees the same strings.
- **Caches.** The system packages' `.deb` files are cached per list and week ("System packages", above). The uv setup action caches uv's cache, which its CI prune reduces to the wheels uv built itself. The ones that cost minutes are the sdist-only packages — `aec-audio-processing` on Linux and macOS (about two minutes), PyGObject and pycairo on Linux, miniaudio on Linux arm64 — so the cache is **keyed on their locked entries**, not on the whole `uv.lock`: a sibling bump, which changes the lock and nothing they build from, keeps the cache, and pull requests reuse `main`'s. The key also holds **uv's version, pinned in the workflow** (`UV_VERSION`): a newer uv can stop reusing the wheels an older one built, and a key blind to it keeps reporting a hit over a stale cache — from uv 0.13.9 on, every Linux job rebuilt the three packages, about two minutes each, behind a hit. Bumping the pin is a deliberate change, as for the runner images; the next run rebuilds once and saves a fresh entry. The uv step runs before the system packages, since whether it hit decides whether `APT_BUILD` is installed; a hit that still had to build would then fail the sync loudly, never slow it silently. The workflow names the packages in one pattern; a new sdist-only dependency joins it, or it rebuilds on every run.
- **The end-to-end jobs on Linux only.** The tier's devices are virtual: a PulseAudio null sink is the cable the person plays into, a source remapped over its monitor is the app's mic, a second null sink is the app's speaker, and its monitor is the echo device the room records the computer's voice from, to put it back on the cable ([e2e.md](e2e.md), "The room"). PortAudio, under `sounddevice`, lists ALSA devices only, so each gets an ALSA name (`wica_cable`, `wica_mic`, `wica_speaker`, `wica_echo`) through the ALSA pulse plugin (`libasound2-plugins`), written to `~/.asoundrc`; the jobs set the tier's `WICA_E2E_*_DEVICE` variables to them. The robot's job also makes each device findable by the bridge and the sim's daemon, and the mic and the speaker the defaults: they find devices through upstream's GStreamer listing, which matches PulseAudio's description, skips monitor sources (hence the remapped source), and on a host without PipeWire takes a virtual device only through its `device.string` (no `udev.id` or profile, as hardware has); so the mic and the speaker carry a description and a `device.string` equal to their name, which is both their PulseAudio and their ALSA name. It is the bridge's own live job otherwise (`reachy-mini-bridge/.github/workflows/ci.yml`, `e2e-sim`): Mesa's EGL renders the sim's camera offscreen, `gstreamer1.0-pulseaudio` and the ICE library serve the daemon's media, upstream's pinned action installs the Rust webrtc plugin no Ubuntu archive ships, and `REACHY_MINI_E2E_REQUIRED_CAPS=audio,camera,props:hand,props:face` fails a sim that comes up without them. macOS is the development machine, with BlackHole, and Windows would need VB-Audio's cable, so neither runs the job ([e2e.md](e2e.md), "Platforms"). The models' caches (the hand models in `~/.cache/vision-modules`, the phonon voice in Hugging Face's) are kept across runs, keyed on `uv.lock` with a fallback to the last one. On a failure the scenarios' evidence is uploaded as an artifact; the computer's job uploads it on every run, kept 30 days, since its `audio.npz` recordings are the data a better echo canceller is measured on ([audio-processing.md](audio-processing.md), open question 3).
- **The Reachy Mini's job, twice.** The second entry stands for the wireless robot, whose own computer, a Raspberry Pi, is where the app is meant to run: arm64, in a `debian:trixie` container, the Debian its OS image is built on (`pollen-robotics/reachy-mini-os`), so the GStreamer under the daemon is the robot's (1.26, against Ubuntu 24.04's 1.24), with the same Python 3.12 from uv.
  - **Its Rust webrtc plugin is the robot's.** Upstream's action installs an x86_64 binary only. The arm64 one is the release asset the robot's OS image installs, pinned by the URL and the SHA-256 of that repository's `gst-plugins-rs.pin`.
  - **What it does not stand for:** the Pi's speed and memory (the runner is faster), its hardware video encoder, the camera and the audio card, and the `real` backend over the robot's own daemon.
  - **The fast tier stays on Ubuntu**, arm64 included: it loads no GStreamer and starts no daemon, which is what differs between the two systems.
- **The Nao's job, once per NAOqi version.** A matrix over `2.1`, `2.8` (a Nao) and `2.5` (a Pepper), `fail-fast: false`: one sim runs per machine, so each version has its runner. It is the sibling bridge's own live job (`naoqi-bridge/.github/workflows/ci.yml`, `e2e-sim`) around this tier's test file:
  - **The images are built on the runner and cached.** `naoqi-sim fetch-and-build-images --naoqi <version>` downloads Aldebaran's software and builds the version's NAOqi image and the engines' images (and, on 2.5, the image of a Pepper's tablet); `docker save` puts them in an Actions cache with naoqi-sim's record of the verified images (`NAOQI_SIM_IMAGE_DATA`), keyed on the version and on what naoqi-sim compares to the image labels (its version, the digest of its container recipes, its suite pins), so the key changes exactly when a start would find the images outdated. The images hold Aldebaran's software: this repository's cache only, never a registry or an artifact. The 2.8 image and its archive take about 13 GB, so the job first drops the toolchains the image ships and the project never uses.
  - **No cable.** The person's voice goes into the sim's fake microphone ([e2e.md](e2e.md), "The NAOqi embodiment"), so the job starts no PulseAudio. It installs `APT_RUNTIME`, `APT_GSTREAMER` (the tier's conftest imports the Reachy embodiment too) and Mesa's EGL driver, which the headless viewer renders the sim's camera through.
  - **Nothing skips.** `NAOQI_E2E_TARGET=sim` fails a sim that cannot start, `NAOQI_E2E_REQUIRED_CAPS=sim,audio_inject,camera,face_props` one that comes up without what the scenarios use, and `WICA_E2E_FAIL_ON_MISSING=1` a missing key. One test is not for every entry: the realtime agent's runs on 2.8 and skips on 2.1 and 2.5.
  - **On a failure** the containers' logs are printed and the scenarios' evidence uploaded, one artifact per version.
- **Timeouts.** Each job carries a `timeout-minutes` well under GitHub's default, so a hung job fails in minutes.

### Secrets and protection

- **Two secrets**, `WICA_ANTHROPIC_API_KEY` and `DEEPGRAM_API_KEY`, for the end-to-end jobs: the tier's LLM and ASR. The other jobs call no provider. Since the jobs never run on a pull request, a fork's lack of secrets never reaches them: they set `WICA_E2E_FAIL_ON_MISSING=1` and require the sim's capabilities always, so a missing key, device or capability fails the job rather than turning it green with nothing tested.
- **The status checks to require on `main`** are `check` and the four `fast-tier` entries. `e2e-computer`, the two `e2e-reachy` entries and the three `e2e-naoqi` ones are not required until their history shows them stable: the tier calls live services and is not deterministic. Requiring them is a repository setting on GitHub, outside the repository.

## Relationship to the other specs

- **[testing.md](testing.md):** the two tiers and what a good test is. CI is the hosted run of that strategy, with no rule of its own about what a test does.
- **[project.md](project.md):** the dependency groups CI installs, and the repository shape that holds `.github/workflows/`.

## Open questions

1. **A nightly run with the production providers**: the example configs' providers instead of the tier's.
2. **The other end-to-end jobs on Linux arm64.** The computer's has no known blocker and has not been tried. The NAOqi robots' needs a `qi` release with a Linux arm64 wheel, the platform markers of `naoqi-bridge` and naoqi-sim opened to it, and naoqi-sim's `linux/amd64` containers emulated.
3. **`libgles2` and `libegl1`.** Nothing this package installs names them any more; drop them from `APT_RUNTIME` once an end-to-end run on `main` passes without them.
