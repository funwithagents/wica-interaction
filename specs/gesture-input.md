---
code:
  - src/wica_interaction/capabilities/hand_signs/gesture_input.py
  - src/wica_interaction/capabilities/hand_signs/capability.py
  - src/wica_interaction/capabilities/hand_signs/config.py
  - src/wica_interaction/app/system.py
tests:
  - tests/capabilities/hand_signs/test_gesture_input.py
  - tests/capabilities/hand_signs/test_hand_signs.py
  - tests/app/test_system.py
  - tests-e2e/test_computer.py
---

# Gesture input

**Status:** Implemented

## Purpose

The **vision-in** half of the app — the first perception besides speech. The embodiment's camera — the robot's own, or a webcam on the computer — is run through the `vision-modules` hand pipeline (hand detection + HaGRID gesture classification, up to `max_hands` hands per frame), and each hand's gesture is turned into a WICA Input: a small, app-owned **hand-sign vocabulary** — `stop`, `like`, `dislike`, `ok`, and the counts `one` … `five` — one World entry **per hand**. Showing a sign wakes the agent, which decides for itself whether (and how) it matters in the current interaction; only `stop` carries an explicit persona rule (stop whatever it is doing). No hand, an unconfident classification, or a HaGRID class outside the vocabulary is "no sign" — and a value has to **hold** before it counts — a sign for `hold_s` (default 0.3 s), a sign going away for `release_hold_s` (default 0.5 s) — so a one-frame flicker of the classifier never reaches the agent.

`vision-modules` *perceives* and this module *decides*: the library reports a label per frame with a score; this module owns the threshold, the label → sign reduction, the per-hand hold filter and change detection, and the rule for which changes wake the agent. It is the one place that knows how a stream of per-frame classifications maps onto "the person is showing a sign", so the rest of the app (the WICA agent, the UI) never touches the vision pipeline directly. It is built as the **`hand_signs` capability** ([capability.md](capability.md)), which owns the hand entries and the "Hand signs" section ("The `hand_signs` capability", below).

Two consumers read from it, as for speech ([asr-bridge.md](asr-bridge.md)):

- **The WICA World** — the sign a hand just showed is its `hand_gesture_<n>` entry: a hand *showing a new sign* triggers a reasoning step, and the entry is a one-shot observation — cleared by the capability's TTL three seconds later and omitted from the prompt while it holds nothing ([app.md](app.md), "Inputs are transient").
- **The Gradio UI** — each published hand's current label/confidence and the pipeline's health are displayed (see [app.md](app.md), "Vision line").

## Decided

### Frames come from the embodiment

The video source is whatever camera the embodiment looks through: its **camera device**, in the `camera` slot ([device.md](device.md), "Devices"), whose `feed(fps=…)` gives the feed — the robot's camera through the bridge's camera feed, `bridge.camera`, on the Reachy Mini ([reachy-embodiment.md](reachy-embodiment.md), `RobotCameraFeed`), a local webcam through `vision-modules`' `OpenCVSource` on the computer ([computer-embodiment.md](computer-embodiment.md), `WebcamSource` behind a `StreamFeed`). `GestureInput` takes the feed, it never builds one. What it requires of a feed is a **latest-value frame slot** — the shape the library's stages sample (`Upstream[FrameLike]`: a `latest()` returning items carrying `frame_id`, `ts` and a BGR `image`) — plus its lifecycle and its health, the module's `CameraFeed`:

```python
class CameraFeed(Protocol):
    """A latest-value frame slot the hand stage samples, with its lifecycle and health."""

    def open(
        self,
    ) -> None: ...  # GestureInput.start(): begin publishing (or nothing to do)
    def close(
        self,
    ) -> None: ...  # GestureInput.stop(): stop publishing (or nothing to do)
    def latest(self) -> FrameLike | None: ...  # the newest frame; None before the first
    @property
    def published_count(
        self,
    ) -> int: ...  # frames published, ever: the achieved-rate counter
    @property
    def capture_error(
        self,
    ) -> (
        str | None
    ): ...  # the feed's own failure; None while healthy, or when it has none to report
```

**Why a slot and not a `FrameSource`: the robot already has one.** The bridge reads its camera in exactly one place — `bridge.camera`, a feed thread publishing the newest `CameraFrame` (`frame_id`, `ts`, `image`, `head_pose`) for any number of consumers to sample at their own rate, because upstream's one-shot `get_frame()` hands each frame out once and two readers steal frames from each other, silently (`reachy-mini-bridge/specs/vision/camera.md`). The bridge's own face-detection loop samples that same feed. Re-reading it through a `StreamProvider` would add a second thread, a second `frame_id` numbering and a copy of every frame for nothing — and the library's `FrameLike` protocol exists precisely so a host's own slot plugs into `HandStage` as it stands (`vision-modules/specs/stream.md`, "`FrameLike`"). The webcam has no such slot, so the computer's source goes through a `StreamProvider`, wrapped as a `StreamFeed` (below), and both bodies present the same shape here.

Two rules every feed obeys, so the pipeline behaves the same over any camera:

- **The feed's lifecycle is the embodiment's; `open()` / `close()` are the module's only calls into it.** `GestureInput.start()` calls `open()` before the stages start, `stop()` calls `close()` after they are joined. A feed the embodiment owns end to end (the robot's, alive for the whole session) makes both no-ops; a feed built for this module (the webcam's provider) starts and stops its capture thread there. The module never touches anything else on the feed — in particular it never starts or stops the bridge's `camera` feed (`bridge.camera`), whose `stop()` would blind the bridge's own face detection; the protocol's vocabulary (`open`/`close`, not `start`/`stop`) keeps the bridge's feed from satisfying it by accident, so an adapter is always in between.
- **A missing frame is visible, not fatal — and never the end.** A stage samples `latest()` and simply finds no new `frame_id` while nothing arrives, so a camera that goes quiet (a daemon before its first frame, the headless sim's absent camera, an unplugged webcam) never ends the graph. Health has two sources: the feed's own `capture_error` — what only it can know (a webcam that cannot be opened or read, retried at its pace and cleared on success) — and the module's **stall** detection: `published_count` not advancing for `stall_s` seconds (`3.0` by default) reads `no camera frame for 3 s`, cleared the moment a frame lands. `status()["capture_error"]` is the feed's error when it has one, else the stall line, else `None` — so the Vision line says *why* frames stopped whatever the camera, and the robot's feed, which has no error of its own to report, still shows a dead camera.

The configured `fps` paces what the module can pace: the hand stage and the classifier (their `target_fps`), and — through the embodiment — a webcam source (a webcam delivering 30 fps into a 10 fps hand stage would be wasted captures). The robot's feed runs at the daemon's own rate (10 fps on a local daemon) whatever `fps` says; the stages sample it at theirs.

No mirroring: the classifier sees the frame as captured (`StreamFeed` builds its provider with `mirror=False`).

### `StreamFeed` — a `FrameSource` as a feed

For a camera that is a `FrameSource` rather than a slot (the webcam, the tests' scripted source), the module supplies the adapter: `StreamFeed(source)` owns a `StreamProvider(source, mirror=False)`; `open()` / `close()` are the provider's `start()` / `stop()` (which open and close the source), `latest()` and `published_count` the provider's, `capture_error` the source's. What it requires of the source is the library's `FrameSource` plus that one accessor, the module's `CameraSource`:

```python
class CameraSource(FrameSource, Protocol):
    """A FrameSource that paces itself to the configured fps and reports its own health."""

    @property
    def capture_error(
        self,
    ) -> str | None: ...  # why the last read failed; None while healthy
```

Such a source obeys three rules: **it paces itself** to `fps` (the provider's capture loop calls `read()` back-to-back) — **waiting before it reads the device, never after**, so the frame it returns was just captured: a source that read first and then waited out the interval handed every frame over a whole interval old; **a missing frame is not the end of the stream** — the provider ends its loop for good on a `None` from `read()`, so "nothing yet" waits one interval and tries again, and only `close()` makes `read()` return `None`; **a failing read is visible, not fatal** — logged once per transition, recorded in `capture_error`, retried at the same pace, cleared by a later success. `WebcamSource` is the one implementation ([computer-embodiment.md](computer-embodiment.md)).

### The pipeline

The hand demo's graph with the embodiment's feed in the provider's place and one consumer:

```
CameraFeed ──────────────────────▶ HandStage ─▶ GestureClassifier ─▶ watcher ─▶ on_gesture(hand, sign)
 (robot: bridge.camera, daemon rate;      (fps)      (fps, threshold)   (every 10 ms)
  computer: StreamFeed over the webcam, paced at fps)
```

- `HandStage(feed, target_fps=fps, max_hands=max_hands, detector=…)` — the feed is the stage's `Upstream[FrameLike]` directly, no provider of this module's in between; `max_hands` from the config ([configuration.md](configuration.md), the `hand_signs` `max_hands`, default **2**, the library's own default), default padding, rank (`"area"`) and hysteresis; the shipped detector, `OnnxHandDetector` (a palm detector and a hand landmark model on ONNX Runtime, which follows a hand from one call to the next), unless one is injected. The app always passes `max_hands` explicitly, so a change of the library's default never silently changes what the camera looks at.
  - **Why 2 by default.** `max_hands` is also the detector's tracking capacity (`vision-modules/specs/hand.md`, "One count"): with 1, the detector locks onto the first hand it sees and a second hand is not even considered until the first is lost — so a person whose relaxed hand was tracked first could sign with the other and never be seen. With 2, both hands of the person are detected, published and classified — and each gets its own World entry (below), so `max_hands` is also the number of `hand_gesture_<n>` entries. The price: up to one more landmark pass and one more classifier pass per frame while two hands are in view, and the palm detector on every frame while only one is (the detector looks for new hands whenever it follows fewer than `max_hands`); if that starves the stages on a slow machine (the Vision line's achieved rate shows it), `max_hands: 1` is the fallback.
- `GestureClassifier(hands, target_fps=fps, threshold=threshold, classifier=…)` — the shipped `HaGRIDResNetClassifier` (a ResNet18 trained on HaGRID, on ONNX Runtime) unless one is injected. Both shipped models run on the CPU, one thread each: there is no device to choose (until 2026-12-23 the classifier was a ViT on torch, with a `device` setting). `threshold` is the library's own validation rule: a hand's `label` is its top class **only when its score reaches the threshold**, else `None`. The app's default is **0.55** ([configuration.md](configuration.md), the `hand_signs` `threshold`), and the module adds no second threshold of its own.
- **Models load lazily**, on each stage's worker thread, at the first frame (that is the library's rule — see `vision-modules/specs/pipeline.md`). The first run downloads three ONNX files, about 53 MB in all (the two hand models, about 4 MB each, and the 45 MB classifier), into the library's cache (`~/.cache/vision-modules`, or `VISION_MODULES_CACHE`), each checked against a pinned SHA-256; until they are ready the classifier publishes nothing and the status shows no label. A load failure (no network on first run, a missing extra) is recorded by the library in the stage's `last_error` and the graph keeps running; this module surfaces it in `status()["error"]` — vision never crashes the app.
- **Nothing here touches the World or WICA.** The `on_gesture` callback is injected, like `AsrBridge`'s `on_final_segment`, so the module is unit-testable with a recording callback, a scripted `CameraSource`, and scripted detector/classifier seams (no camera, no model).

### The reduction: label → sign, per hand

The watcher thread looks at `gestures.latest()` every 10 ms (`_WATCH_INTERVAL_S`) — **not** at `fps`: the read is a lock and a comparison, and a watcher polling at the stages' rate added up to one more frame period before a result was seen — and, once per new `frame_id`, reduces **each hand slot** `n` (1 … `max_hands`) to one value through a hardcoded table, `SIGNS` (HaGRID class → sign):

| HaGRID label(s) | Sign |
|---|---|
| `fist`, `stop`, `stop_inverted` | `"stop"` |
| `like` | `"like"` |
| `dislike` | `"dislike"` |
| `ok` | `"ok"` |
| `one` | `"one"` |
| `two_up`, `two_up_inverted`, `peace`, `peace_inverted`, `rock` | `"two"` |
| `three`, `three2` | `"three"` |
| `four` | `"four"` |
| `palm` | `"five"` |

16 of the model's 18 gestures are mapped; `call` and `mute` are not (`mute` was in the vocabulary until 2026-09-24 and dropped after use — see open question 1), and neither is anything else the classifier might report. The model has a 19th class, `no_gesture`, for a hand that makes none of them (a relaxed hand): it is a label like the others, unmapped, so it reads as no sign. For slot `n`:

| Classifier result | Value of hand `n` |
|---|---|
| fewer than `n` hands published (no hand in frame, or only `n-1`) | `None` |
| `hands[n-1].label` is `None` (top score below threshold, or no crop) | `None` |
| `hands[n-1].label` is a class outside `SIGNS` (`call`, `mute`, `no_gesture`) | `None` |
| `hands[n-1].label` is in `SIGNS` | `SIGNS[label]` |

The signs are the **app's** vocabulary, not HaGRID's: several classes that mean the same thing to a person collapse to one value (a fist or a flat hand are both `stop`; `peace`, `rock`, `two_up` all show two fingers), and the counts are named by fingers (`palm` → `five`). The mapping is a module constant for now (not a config knob) — the prompt and the persona depend on it.

**Hands are slots, not identities.** Hand `n` is the library's `hands[n-1]`, which stays the same physical hand while it stays in view (`vision-modules/specs/hand.md`, "slot stability"). But the published tuple is **compacted**: when hand 1 leaves while hand 2 stays, the remaining hand becomes `hands[0]`. That shows up as hand 1 taking hand 2's sign (a change, so it triggers) and hand 2 going to `None`. Accepted for now — the agent is told the numbers are not left/right (see "What the agent does with it"); stable identity is open question 5.

**No cross-hand logic here.** Each hand is reported on its own: two hands showing `three` and `two` are two entries, not a `five`. Whether to combine them (a count on two hands, a sign on each) is left to the agent, deliberately not explained in the prompt.

### The hold filter: a value must be visible for its hold

A per-frame label flickers: between neighbouring classes (`stop` / `five`, `two` / `three`), or across the threshold (a sign → `None` → the same sign), and with change detection alone every flicker would wake the agent — `vision-modules/specs/gesture_classifier.md`, open question 4. So the watcher does not deliver a hand's reduced value the moment it is seen: it becomes a **candidate**, and it is delivered only once it has been the hand's value on **every** result for at least its hold — **consecutive**, wall-clock, per hand. There are **two holds, by what the candidate is**: a **sign** (appearing, or replacing another sign) waits `hold_s`; **no sign** (`None`: the hand relaxing or leaving) waits `release_hold_s`:

- A hand's value differing from its last *delivered* value starts (or continues) a candidate: the first result showing it stamps the time; each later result showing the same value checks `now - since >=` its hold and delivers on the first result that satisfies it. A result showing a *different* value restarts the candidate from scratch — one dissenting frame resets the clock (a strict, not a majority, rule). A result showing the delivered value again drops the candidate.
- **It applies to every transition**, `None` included: a hand going away is delivered `release_hold_s` after it is last seen, so a dip below the threshold never produces `two → None → two` (which would be a second trigger). `stop` gets the same `hold_s` as any sign, deliberately.
- **Why two holds (2026-11-18).** The two directions cost differently. The sign's hold is the delay a person feels between showing a sign and the agent reacting, so it is short: `hold_s`, default **0.3**. The release's hold delays nothing — a sign going away never wakes the agent (below) — and only has to outlast a dip below the threshold, so it stays long: `release_hold_s`, default **0.5**. Until then one `hold_s` of 0.5 served both, and with the 5 fps stages and a watcher at their rate a sign reached the World about 1.2 s after it was shown (felt in use as "not reactive").
- The clock is read when a result is *observed*, so a stalled classifier (a model still loading) never validates anything: "visible for 0.3 s" means seen on results spanning 0.3 s. At the default 10 fps that is four consecutive results; the hold can only end on a result, so a slower classifier rounds it up to its next one.
- **What a sign costs, end to end**, at the defaults: the camera's frame (up to 100 ms old), each stage sampling its upstream at `fps` (up to 100 ms each, plus its model), the hold (0.3 s), then WICA's coalescing window (~200 ms) — a little over half a second on a machine that holds 10 fps, before the model's own step. The stages' two sampling waits are the library's (a stage polls its upstream once per period); removing them is open question 7.
- A hold of `0` disables that direction's filter — the first result showing the value delivers it (what the fast tests use). Both are config knobs, the `hand_signs` `hold_s` and the `hand_signs` `release_hold_s` ([configuration.md](configuration.md)), because the right values depend on the camera, the machine and the person; `status()["hold_s"]` and `status()["release_hold_s"]` echo them.
- **The first frame is kept with the candidate.** `observe(value, now, stamp=None)` takes an optional stamp — the watcher passes a `FrameStamp`: the result's frame `ts`, its `StageTiming`s and when the watcher read it — and the filter keeps the stamp of the observation that *started* the candidate; `delivered_stamp` is that stamp once the value is delivered. A delivered sign is then measured from the first frame of its unbroken run, not the last ([latency-view.md](latency-view.md), "The perception span"). The hold's own clock stays `time.monotonic()`.
- The filter is a small pure component, `HoldFilter(hold_s, release_hold_s=None)` (the release's hold defaulting to the sign's) — one per hand slot, `observe(value, now) -> bool` returning whether `value` just became the delivered one (`value` is then the filter's `.value`) — so the rule is unit-testable without threads or a clock.

### Change detection and the trigger rule (the core decision)

Two rules, at two layers:

1. **The module delivers changes only, per hand.** `on_gesture(hand, value)` is called for hand `n` when its (held) reduced value differs from the last one delivered **for that hand** — including a change to `None` — never on every frame (the classifier runs at 10 fps; the World must not be churned at that rate with an unchanged value, which would also spam the World panel). Every hand's last-delivered value starts at `None`, matching the entries' initial `None`, so the first sign-less frames deliver nothing. A frame that changes both hands delivers twice (hand 1 then hand 2). The app wires `on_gesture` to `world.update(f"hand_gesture_{hand}", value)`.
2. **The World triggers on a sign being shown, never on it going away.** The app registers one entry per hand, each with the same trigger predicate:

   ```python
   def sign_shown(old: str | None, new: str | None) -> bool:
       return new is not None and new != old


   for n in range(1, max_hands + 1):
       wica.world.register(
           f"hand_gesture_{n}",
           str,
           serialize_fn=hand_gesture_line(n),
           triggers_llm_call=True,
           trigger_condition_fn=sign_shown,
       )
   ```

   So `None → two` wakes the agent, and so does `two → three` (a direct switch, no sign-less frame between); `three → None` updates the entry silently; `two → two` never reaches the World at all (rule 1), and even if it did the predicate would not fire. The app also registers each entry with a **TTL** (`HAND_GESTURE_TTL`, 3 s — [app.md](app.md), "Inputs are transient"): the World clears a sign that long after it lands, a reset that never triggers. 3 s rather than less because the TTL is also how long a sign shown while WICA's agent is in a step stays worth answering: the agent keeps that trigger for the step after, and it lapses once the TTL has cleared the sign. At 1 s a stop sign shown during a step of a second and a half went unanswered. The cost: a step that starts within 3 s of the sign, the one a `say` finishing wakes for instance, still sees it. Since deliveries are change-only, a sign the hand keeps holding is not refreshed — it reads as no sign once expired, until the hand changes — and the `old` value the predicate sees is usually already `None` when a new sign arrives.

   **Coalescing is not bypassed** (no `bypass_coalescing`, unlike the fist-only version): signs ride WICA's ~200 ms coalescing window like every other Input (`wica-framework/specs/inputs.md`). That is what folds two hands changing on the same frame — or a speech segment closing alongside a sign — into **one** reasoning step instead of two. The price is up to ~200 ms before a `stop` acts; revisit if that is felt in use.

### In the prompt: a one-shot event, then nothing

A `hand_gesture_<n>` entry is in the prompt **only while it holds a sign** — in practice the step the sign triggered, and any step that starts within the TTL:

| Value of hand `n` | Rendered |
|---|---|
| `None` | nothing — an empty `Content`, so WICA omits the entry, envelope included |
| a sign | `Hand gesture detected on hand {n}: "{sign}".` — a detection, not something the person is said to do: the camera cannot tell whose hand it is |

`None` is what an entry holds before any sign, once the hand drops or relaxes (rule 1 delivers that change), and once the TTL clears a sign; in every case the prompt simply carries no line for that hand, rather than a "not showing a sign" placeholder — the agent is never left believing a sign is still up, and a sign-less hand costs no tokens. The step's own history keeps the sign it observed, so the agent still sees what was shown in earlier turns, as past observations. The person-facing counterpart (`display_entry` in [app.md](app.md)) shows `✋ hand {n}: {sign}` / `✋ hand {n}: no sign` (the latter only labels a reaction whose trigger carried a sign-less hand, which the trigger rule never produces in practice).

### What the agent does with it — the persona, seeded at startup

The "Hand signs" section of the persona is **not** written in either prompt file: this module owns it as `hand_signs_prompt_section()`, and it is the `hand_signs` capability's instructions, appended to the persona when, and only when, that capability is activated ([capability.md](capability.md), "Lifecycle"). A persona never describes hands the agent cannot see, and the vocabulary lives in one place next to the `SIGNS` table it must match.

The section **describes the perception, not the reactions**: a camera detects hand gestures; when one is detected on hand `n` a `hand_gesture_<n>` state appears naming it — one of `stop`, `like`, `dislike`, `ok`, `one`, `two`, `three`, `four`, `five` — and is gone a moment later, so it says a gesture was just detected, not that it is still held, and no state means none just now; hand numbers follow the hands detected in the order they appeared and are not left/right; the camera cannot tell whose hand it is. It does **not** say what `like`, `ok`, a count, or two hands at once mean, nor whether to respond: the agent decides from the interaction context whether a sign is meant for it and what to make of it. That is deliberate — the point is to see how the agent interprets the signs unprompted.

**`stop` is the one exception**: when `stop` is detected on any hand, stop what you are doing — cancel every running Command (`cancel_command` on each in-flight `say` / action / whatever runs) and start nothing new; then, in the next turn, once the cancellation is observed done, say a short confirmation (a `<say>` tag; `cancel_command`'s own completion wakes that turn) (a stop is a request like any other and gets a spoken reply); if nothing was running, just acknowledge briefly. Do not issue the cancel and the confirmation in the same turn (the robot persona's no-collision rule — [reachy-embodiment.md](reachy-embodiment.md); harmless on the computer). The `stop` state disappearing is not a request for anything.

**A known limit** (WICA's, not this module's): the agent handles one reasoning step at a time; a trigger arriving mid-step is kept for the step after, and lapses if that step does not start before the TTL clears the sign. A running `say` is an output execution, not a step, so a sign shown *while the agent speaks* wakes the agent at once — the common case. A sign shown while the model is still reasoning is answered after it, within the TTL; past it, the person lowers and shows it again (or shows another), and the next change triggers. With a whole vocabulary this happens more often than with the fist alone; barge-in proper is deferred in WICA.

### `GestureInput`

```python
OnGesture = Callable[[int, str | None], None]  # (hand number 1…max_hands, sign or None)


@dataclass(frozen=True)
class GestureModels:
    """Injectable perception backends (tests); None → the library's shipped models."""

    detector: HandDetector | None = None
    classifier: ImageClassifier | None = None


def hand_signs_prompt_section() -> (
    str
): ...  # the "## Hand signs" persona section (above)


class GestureInput:
    def __init__(
        self,
        feed: CameraFeed,
        *,
        on_gesture: OnGesture,
        threshold: float = 0.55,
        fps: float = 10.0,
        max_hands: int = 2,
        hold_s: float = 0.3,
        release_hold_s: float = 0.5,
        models: GestureModels | None = None,
        stall_s: float = 3.0,
    ) -> None: ...

    def start(
        self,
    ) -> (
        None
    ): ...  # open the feed, start the stages (upstream-first) and the watcher thread
    def stop(
        self,
    ) -> None: ...  # stop the watcher, then the stages (downstream-first), then close the feed; joins
    @property
    def running(self) -> bool: ...
    def save_detector_snapshot(
        self, folder, now=None
    ) -> str: ...  # the frame the hand stage last detected on
    def save_classifier_snapshot(
        self, folder, now=None
    ) -> str: ...  # the crop(s) the classifier last classified
    def status(
        self,
    ) -> dict: ...  # {"running", "signs", "hands", "max_hands", "hold_s", "release_hold_s", "target_fps", "stream_fps", "hand_fps", "classifier_fps", "capture_error", "error"}
```

- `start()` / `stop()` are **synchronous** (threads, like the library's `Pipeline`), called from the app's main/Gradio thread, never from the loop. `start()` calls `feed.open()` and then starts the two stages (a `Pipeline([hands, gestures])`, upstream-first); `stop()` joins the watcher, stops the stages (downstream-first) and then calls `feed.close()`. `stop()` joins every thread; the stages' `close()` hooks release the models. Both are idempotent.
- **Each `start()` is a new run**: new stages, new holds, nothing of the last one, not even the frame a closed feed still holds, so a sign held when it stopped is not delivered at the next, and an error is not shown again. With the shipped models, it raises `ImportError` when their packages are missing, once, instead of failing at each frame.
- **`stop()` waits at most 2 s for the stages.** A stage loading or downloading its model cannot be cut: past that it is left to end by itself, on a daemon thread that never holds the process, the feed is closed, and the other stage is given no more frames, a robot's camera included. A run started meanwhile starts its own stages once that load has ended: two at once would download one file over each other.
- **An error is over once a frame goes through.** The library keeps a stage's last error for good; `status()["error"]` is that error until the stage publishes again.
- `status()` is a cheap read the UI timer polls: `signs` is the last *delivered* value of every hand — past the hold filter — a list of length `max_hands` (`["two", None]`), `hands` one `{"label", "confidence"}` per hand in the latest classifier result, **in the library's slot order** (so entry *i* stays the same physical hand while it is in view) — each hand's validated top class (`None` below threshold or with no crop) and raw top score (`0.0` with no crop); an empty list with no hand or no result yet — `max_hands` the configured cap, `hold_s` and `release_hold_s` the configured holds, `target_fps` the configured rate, `stream_fps` / `hand_fps` / `classifier_fps` each node's **achieved** rate (below), `capture_error` the feed's own error or else the stall line (above), `error` the message of the last exception a stage recorded (`hands.last_error` or `gestures.last_error`, the classifier's first), `None` when healthy, and, for the newest classifier result, `frame_age_s` (how old its frame is, `None` before the first) and `stage_ms` (each stage's time on it, named as the latency view names them: `hand detection`, `classification`).
- **A delivered sign is written inside a perception span.** `on_gesture(hand, sign)` for a sign runs inside `latency.perception("hand sign", …)`, a root span backdated to the first frame, with one step per stage wait and work, the app reading the result and the hold, so the reaction it wakes is measured from that frame ([latency-view.md](latency-view.md)). A release (`None`) opens no span.
- **Achieved rates, the hand demo's way.** A stage's real rate is capped by its upstream and by the model's speed, so `target_fps` is a ceiling, not a fact. Every node's `published_count` increments exactly once per publish — the two stages' and the feed's alike (the bridge's `CameraFeed.published_count`, the `StreamProvider`'s; the library's exact counter for this — `frame_id` would not do, it is inherited from the camera frame) — so the watcher samples the three counters once per window (`fps_window_s`, default 1 s) and keeps (Δcount / Δtime) as that node's rate; `None` until two samples exist. The stream's rate is the rate the camera actually delivered frames at: the daemon's on the robot (10 fps on a local daemon, whatever the configured `fps`), the paced webcam's on the computer. The UI shows the camera's rate on its own and each stage's next to the configured rate, so a camera returning nothing, or a classifier starved by a slow model, is visible at a glance. The watcher also keeps the time `published_count` last advanced, for the stall line.
- `max_hands` must be `>= 1` (the library's `HandStage` raises `ValueError` otherwise; the config validates it first). `hold_s` and `release_hold_s` must be `>= 0` (the config validates them too).
- **Snapshots, the hand demo's way.** `save_detector_snapshot(folder)` / `save_classifier_snapshot(folder)` write what the hand stage / the classifier **last consumed** — the full camera frame it detected on, the hand crop(s) it classified — through the library's `save_input(stage, path)` (`vision-modules/specs/snapshot.md` — it accepts any `FrameLike`, the bridge's `CameraFrame` included; its writer is OpenCV's, the library's `opencv` extra, which the app's `vision` extra pulls — [project.md](project.md)), under `<folder>/snapshot_<stage name>_<YYYYMMDDHHMMSS>.jpg` (`snapshot_path`; the classifier's crops get `_<i>` before the suffix, one per hand). They run on the **caller's** thread (the Gradio click handler), as the library requires — never on a worker — and **never raise**: a `ValueError` (nothing consumed yet, an unsupported suffix), `TypeError`, or `OSError` (an unwritable folder) comes back as a `⚠️ <stage>: …` status line, a classifier input with no hand as `⚠️ …: no crop to save`, and a success as `Saved \`<path>\`, …`. The UI shows that line under the buttons (see [app.md](app.md), "Vision line").

### The `hand_signs` capability

`capabilities/hand_signs/capability.py` holds `HandSignsCapability`, the capability a config defines with type `hand_signs` ([capability.md](capability.md), "Capabilities a config can define"), declared under the `wica_interaction.capabilities` entry point.

- **Its settings** are the app's own schema, a frozen `HandSignsConfig(threshold, fps, max_hands, hold_s, release_hold_s)` that `parse` validates; not an object, an unknown key, or an out-of-range value raises `ValueError` naming the file, the definition and the field:
  - `threshold`: the gesture classifier's validation threshold; a number in `[0, 1]`, default **`0.55`**.
  - `fps`: one rate for the camera poll, the hand stage and the classifier; a number `> 0`, default **`10`**.
  - `max_hands`: how many hands are detected, published and classified per frame, and so how many `hand_gesture_<n>` entries exist; an integer `>= 1` (not a bool, not a float), default **`2`**.
  - `hold_s`: how long a hand's sign must be seen, unbroken, before it is delivered ("The hold filter"); a number `>= 0`, default **`0.3`**; `0` delivers on the first frame.
  - `release_hold_s`: how long a hand must show no sign, unbroken, before its sign is delivered as gone; a number `>= 0`, default **`0.5`**.

  There is no `device` either (there was until 2026-12-23, the torch classifier's): a file that still sets it is refused as an unknown key.

  There is no `enabled`: the capability is on when it is activated ([configuration.md](configuration.md), "`activated`"). Activation is opt-in: it opens the camera, and its first run downloads about 53 MB of models.
- **`needs`**: `{"camera": CameraDevice}`, checked against the body's slots when the file loads ([device.md](device.md), "Needs").
- **The constructor, `HandSignsCapability(camera, settings=None, *, models=None, name="hand_signs")`**, takes a `CameraDevice`, builds a `GestureInput` over its `feed(fps=settings.fps)` with the settings above (their defaults when `None`) and keeps it as `gesture`; `from_definition(name, settings, context)` calls it with `context.device("camera", CameraDevice)`. Construction never loads a model or opens the camera (both happen on `start()`); a build failure raises, which costs `hand_signs` only, as a `hand_signs: …` banner line.
- **The capability**:
  - `entries`: `hand_gesture_1` … `hand_gesture_<max_hands>`, `str`, triggering with `sign_shown` as the condition, `ttl` `HAND_GESTURE_TTL` (3 s), rendered `Hand gesture detected on hand <n>: "<sign>".` and nothing for `None`; shown in the transcript as `✋ hand <n>: <sign>`;
  - `instructions`: `hand_signs_prompt_section()`;
  - `producer`: starts the gesture input, which delivers each hand's change as `hand_gesture_<n>`, and stops it (a synchronous join, run off the loop, isolated like every teardown step). It stops before the embodiment's `exit()`: the robot's feed is the session's and resets to `None` at exit, so the stages are joined while it is still live;
  - its `gesture`, which the page's Vision panel and snapshot buttons read.
- **Without a body** there is no camera, so `hand_signs` is not built.
- **Nothing is imported ahead.** ONNX Runtime and Pillow are imported by each stage on its own thread, at its first frame. Until 2026-12-23 the capability's `prepare` imported MediaPipe before the body was entered (on Linux its import aborted the process once the robot's GStreamer media had loaded the system's native libraries) and Transformers before any worker thread started (two threads importing through it at once failed); neither library is loaded any more, and `hand_signs` has no `prepare`.

## Changing body

`HandSignsCapability` builds its `GestureInput` over a feed whose source can change between a stop and a start; its `rebind` gives that feed the new body's camera, so the settings and entries stay the same; the run that follows loads its models again, from the cache ([embodiment-switch.md](embodiment-switch.md), "Rebinding a capability").

## Testing

Drive `GestureInput` end-to-end through the real `vision-modules` pipeline with a scripted `CameraFeed` (a settable synthetic frame republished under a new `frame_id`, an injectable `capture_error`, `open`/`close` recorded) and a scripted `HandDetector` / `ImageClassifier` (no camera, no model, no network), at a high `fps` so the tests run in well under a second:

- Frames with a hand the classifier scores `like` at ≥ threshold deliver `(1, "like")` exactly once, even across many frames.
- Then frames with no hand deliver `(1, None)` once; the hand back at `like` delivers `(1, "like")` again (`None → like → None → like` ⇒ three deliveries).
- The table: every mapped label reduces to its sign (e.g. `fist` and `stop_inverted` → `"stop"`, `rock` → `"two"`, `three2` → `"three"`, `palm` → `"five"`), and a switch between two signs with no sign-less frame (`one → two`) delivers the new sign directly. Two labels mapping to the same sign (`peace → rock`) deliver nothing new.
- An unconfident classification (score below the threshold) and an unmapped class (`call`, `mute`, `no_gesture`) both deliver nothing (stay `None`).
- **The hold filter**, on `HoldFilter` alone with explicit times: a value observed once at `hold_s > 0` is not delivered; the same value observed again at `+hold_s` is, once; a dissenting observation in between restarts the clock from the dissent, not from the first sighting; a one-frame dip to `None` between two `two`s delivers nothing (the candidate is dropped when the delivered value returns); a `x → None` transition waits the same hold when no release hold is given; with a longer release hold, a sign and a switch between two signs wait `hold_s` and the release `release_hold_s`, and a dip to `None` longer than `hold_s` but shorter than `release_hold_s` delivers nothing; `hold_s = 0` delivers on the first observation; a negative hold of either kind is rejected. Then through `GestureInput` with a real clock: at a short hold, a sign is delivered once after at least `hold_s` and not before; a classifier flipping between two signs faster than the hold delivers neither, and settling on one delivers it. **The watcher's rate:** with the stages at 1 fps, a result is delivered well inside the 1 s period after the classifier produced it.
- `status()` reports each hand's raw `label` / `confidence` even when the value is `None` (a sub-threshold `like` shows `hands == [{"label": None, "confidence": 0.5}]`), and `signs` has one entry per `max_hands`.
- **Two hands** (a scripted detector returning two boxes, a classifier scoring each crop by its position): a sign on the *second* hand only delivers `(2, sign)` and nothing for hand 1; different signs on both hands deliver one change each; hand 2 relaxing delivers `(2, None)` only; `hands` lists both in slot order. With `max_hands=1` the same frame publishes one hand and only hand 1 is ever delivered.
- `sign_shown`: `None → x` and `x → y` fire; `x → None` and `x → x` do not.
- With a short `fps_window_s`, `stream_fps` / `hand_fps` / `classifier_fps` go from `None` to a positive rate once frames flow, and `target_fps` is the configured rate.
- Snapshots: before any frame both save methods return a `⚠️` line and write nothing; once frames flow, the detector snapshot writes `snapshot_HandStage_<ts>.jpg` (the full frame) and the classifier snapshot `snapshot_GestureClassifier_<ts>_0.jpg` (the crop), each reporting `Saved …`; with no hand in frame the classifier snapshot reports `no crop to save`; an unwritable folder reports the `OSError` instead of raising.
- `hand_signs_prompt_section()` names every sign of the vocabulary (exactly the values of `SIGNS`), does not name `mute`, states the `stop` rule, and describes a sign state as what the person just did (never promising a "showing none" state).
- **Health:** with a feed that stops advancing, `status()["capture_error"]` is `None` until `stall_s` has passed and the stall line after; a frame landing clears it; a feed reporting its own `capture_error` shows that message instead of the stall line; `open()` is called once by `start()` and `close()` once by `stop()`, and nothing else on the feed.
- **`StreamFeed`** over a scripted `CameraSource`: `open()` opens the source and starts publishing (`latest()` a `Frame` of the source's image, `published_count` counting); `close()` closes the source and stops the thread; `capture_error` is the source's; a source returning nothing yet never ends the provider.
- The embodiments' feeds are tested with them: `RobotCameraFeed` in [reachy-embodiment.md](reachy-embodiment.md), `WebcamSource` in [computer-embodiment.md](computer-embodiment.md).
- `stop()` joins the threads and the callback is not called afterwards.
- **From one run to the next:** stopped while a model loads, `stop()` returns, and a run started before the load ends sees signs after it, never two loads at once; the last run's sign is not delivered again, and is when shown anew; an error goes once a frame goes through; without the models' packages, `start()` raises and the camera stays closed.
- `HandSignsConfig` (`tests/capabilities/hand_signs/test_hand_signs.py`): `{}` ⇒ the defaults (`fps` 10, `hold_s` 0.3 and `release_hold_s` 0.5 among them); each field's type and range rule (a negative or non-numeric `hold_s` or `release_hold_s` included); an unknown key, `enabled` and `device` included.
- In `tests/app/test_system.py`, with a `FakeEmbodiment` whose camera is a scripted feed of synthetic frames + `GestureModels`, `hand_signs` activated: `max_hands` entries `hand_gesture_1…n` are registered, `hold_s` and `release_hold_s` reach the gesture input, and the hand-signs section is in the first prompt; a `None → two` update on `hand_gesture_2` triggers a reasoning step whose prompt renders the hand-2 sign line and no line for the sign-less hand 1; `HAND_GESTURE_TTL` later the World has cleared the sign with no step and renders no hand entry; `two → None` does not trigger; the serializer renders `None` as an empty `Content`; with no embodiment no `GestureInput` is built; `hand_signs` not activated builds none either (registers no entry, seeds no section); teardown stops vision before the embodiment exits.
- The **real** models are exercised by the end-to-end tier's hand scenario ([e2e.md](e2e.md), scenario 3), through the real camera path, at the default holds: with `no_hand.jpg` in view nothing is delivered; then `hand_fist.jpg` and `hand_stop.jpg` deliver `"stop"` on hand 1, `hand_palm.jpg` `"five"`, `hand_one.jpg` `"one"`, `hand_three2.jpg` `"three"`. Until 2026-11-10 a live test (`tests-e2e/test_gesture_input_live.py`) fed the same photos to `GestureInput` through a scripted source.

## Open questions

1. **Tuning the vocabulary.** The `SIGNS` table is hardcoded and chosen by hand (`call` left out; `rock` counted as two fingers). `mute` was the first sign dropped after use (2026-09-24). Once more of the agent's unprompted interpretations are observed on the robot, the table and the persona's one-line vocabulary may change again — or move to config if it needs per-deployment tuning.
2. **Debouncing.** **Resolved (2026-09-24):** the flicker was observed, and the hold filter above is the fix — time-based (`hold_s`) rather than a frame count, so it means the same thing whatever rate the classifier actually achieves. Still open within it: the strict consecutive rule may prove too strict on a flickery camera (a sign never validating); a majority-over-the-window rule is the fallback, and a sign-specific hold (a shorter one for `stop`) the other knob. **2026-11-18:** the single hold was split in two, a short one for a sign and a long one for its release ("The hold filter"), after 0.5 s for both was felt as lag.
3. **Showing the camera in the UI.** Only a status line is shown; the frame with the hand box (as in the hand demo) would be a natural debug panel, at the cost of a per-tick image round-trip. Deferred.
4. **Vision without the robot.** **Resolved (2026-09-17):** the camera is the embodiment's, so the computer embodiment's `WebcamSource` runs the same pipeline over a laptop webcam ([computer-embodiment.md](computer-embodiment.md)); the bridge's `fake` backend still exercises the robot plumbing with its synthetic frame.
5. **Hand identity and handedness.** Entries are keyed by slot, and the library compacts slots when a hand leaves (see "Hands are slots, not identities"), so hand 2's sign can move to hand 1. Keying by `left` / `right` would need the landmark model's handedness exposed on `Hand` (`vision-modules/specs/hand.md`, open question 1) and a stable identity across gaps (open question 3 there). Deferred until the slot shift is seen to confuse the agent.
6. **Coalescing for `stop`.** Signs no longer bypass the coalescing window, so `stop` waits up to ~200 ms. A separate `bypass_coalescing` entry for the stop sign alone is the fix if that latency is felt.
7. **The stages' sampling waits.** A `vision-modules` stage samples its upstream once per `1 / target_fps` and sleeps the whole period when it finds nothing new, so a frame waits up to one period at the hand stage and its result up to one more at the classifier — up to 200 ms at 10 fps, with the two loops' phases unrelated. Making `target_fps` a ceiling on *processing* (idle-poll every millisecond or two, process as soon as an item lands and the minimum interval has passed) would remove both waits; it is a change to the library's `Stage._run`, not to this module. Left out on 2026-11-18, when the watcher, the webcam's pacing, the rate and the hold were done.
