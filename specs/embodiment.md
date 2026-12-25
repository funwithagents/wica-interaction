---
code:
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/device.py
  - src/wica_interaction/camera_device.py
  - src/wica_interaction/voice.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/capability.py
tests:
  - tests/app/test_system.py
  - tests/test_embodiment.py
  - tests/test_voice.py
  - tests/fakes.py
---

# Embodiment

**Status:** Implemented

## Purpose

The app is one program that can be **embodied** in different things: a computer (a microphone, speakers, optionally a webcam), a Reachy Mini robot, a Nao or a Pepper. Everything WICA-side is the same whatever the body — the app's capabilities (`hearing` with its dictation Commands, `hand_signs`, the page's typed text), the transcript and observability panels, the build → UI → start → close lifecycle. What varies is only **the devices the body has** (where audio comes in and goes out, what it sees through) **and the capabilities the body provides**: what the agent can act with, what the body itself perceives (the robot's people in view), the robot's own voice. This spec names that variation: the `Embodiment` class the shared lifecycle in [app.md](app.md) is written against, and the three bodies built on it, [computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md) and [naoqi-embodiment.md](naoqi-embodiment.md).

The word is deliberate: the persona already says "you are the voice and mind of a Reachy Mini". An embodiment is the body the agent has in a given deployment — not a *backend* (the bridge uses that word for `real`/`sim`/`fake`), not a *device* (used for audio and camera devices throughout the configs), not a *setup* (static configuration; this object is live).

## The class

```python
# src/wica_interaction/embodiment.py
Voice = Callable[[OutputStream], Awaitable[str]]  # the `say` output Command


@dataclass(frozen=True)
class EmbodimentView:  # what the page shows of the body, read on the page's timer
    frame: np.ndarray | None = None  # (H, W, 3) uint8 RGB, display-ready
    status: str = ""  # Markdown under the frame ("" for none)


class Embodiment:
    type_name: ClassVar[str | None] = None  # set by a body a config can define
    fills: ClassVar[Mapping[str, type[Device]]] = {}  # the devices it has, by slot
    # its capabilities, by name, with their classes: what each gives and needs is the class's
    catalogue: ClassVar[Mapping[str, type[Capability]]] = {}

    def __init__(self, display_name: str) -> None: ...

    display_name: str  # "computer", "Reachy Mini": the page title, the banner lines
    missing: list[str]  # degrade lines gathered while entering (one per component)
    unavailable: dict[str, str]  # what of its catalogue it did not build, and why

    def add_device(self, slot: str, device: Device) -> None: ...
    def remove_device(self, slot: str) -> Device: ...
    @property
    def devices(self) -> Mapping[str, Device]: ...
    def device(self, slot: str, kind: type[D]) -> D: ...

    async def enter(self) -> None: ...  # connect(), then each device's open()
    async def exit(self) -> None: ...  # each device's close(), then disconnect()
    async def connect(self) -> None: ...  # a body's own; a raise ⇒ no embodiment
    async def disconnect(self) -> None: ...
    async def start(self) -> None: ...  # what it runs while it is the agent's body
    async def stop(self) -> None: ...

    # bind one to the body
    def add_capability(self, capability: Capability) -> None: ...
    def remove_capability(self, name: str) -> Capability: ...
    def capabilities(self) -> Sequence[Capability]: ...  # what the body holds
    def view(self) -> EmbodimentView: ...  # the camera and the body's state
```

An ordinary class, usable directly as an empty body or subclassed, as `Capability` is ([device.md](device.md), "The embodiment"). It holds what every body shares: its devices by slot, adding and removing one, opening and closing them around the body's own `connect` and `disconnect`. A body has two steps, as its drivers do: **connected** (`enter()`: everything slow or fallible is ready, nothing runs and nothing moves) and **started** (`start()`: what it runs while it is the agent's body, a robot's behaviours, its microphone and camera feeds). It was a `typing.Protocol` until bodies came from other packages and had this in common: a body found by entry point is checked when it is loaded, not by a type checker that never saw it. `InputEntry` and `Deliver` are the capability's ([capability.md](capability.md)). The body holds the capabilities bound to it, for its own lifetime: it adds its own with `add_capability`, the call anyone else uses to add theirs, and `capabilities()` lists them all ([capability.md](capability.md), "Capabilities bound to a body"). A body builds its whole catalogue its config can serve, activated or not, for the session to hold what is not activated ready; what its config cannot serve is in `unavailable`, with why. The catalogue maps each name to its capability class, whose `description` and `requires` let a tool list it without building anything ([activation.md](activation.md), "The body's catalogue").

## Member by member: who calls what, and when

Each member is touched at exactly one point of the lifecycle ([app.md](app.md), "Wiring and lifecycle"); the shared code never asks an embodiment what kind it is.

| Member | Called by, and when | Computer | Reachy Mini |
|---|---|---|---|
| `display_name` | `build_system`, which keeps it on `AppSystem.display_name` — also when `enter` raises, so `build_ui` still names the page after the body that was launched; for one the check at launch blocked, whose class is not loaded, it is the name the file gives it — and uses it for the banner line of a failed `enter` | `"computer"` | `"Reachy Mini"` |
| `add_device`, `remove_device` | an app's own code, before the body is entered ([device.md](device.md), "The embodiment") | its three devices are there from construction | its two |
| `enter()` | `build_system`, first, scheduled onto the app loop and awaited: the body's `connect()`, then each device's `open()`. **A raise means "no embodiment"**: the agent still builds, typed text still drives it, nothing that needs a body is wired. A device that fails to open costs its slot and one `missing` line | `connect()` builds the audio-processing coordinator, recording its failure in `missing` | `connect()` is `ReachyMiniBridge.connect()` (daemon, connection, media session, the checks, the emotions library), then the emotion-names fetch (with `robot_control`), then the people input (with `people`), built but not started, then its capabilities, each added with `add_capability` |
| `start()` | the session, right after `enter()` for the starting body, and in a switch before the body is put on the agent ([embodiment-switch.md](embodiment-switch.md), "Applying it"): what the body runs while it is the agent's. For the starting body **a raise means "no embodiment"**, the body exited again; in a switch it refuses the switch | nothing | `ReachyMiniBridge.start()` (the mic and camera feeds, wobbling, the detection loop, the motion loop), then face detection switched on when `people` needs it and the bridge's config does not run it |
| `missing` | `build_system`, right after `enter`, merged into the banner list | `Audio processing: …`, `<slot>: …` | `TTS: …`, `Robot: emotions unavailable: …`, `People: …` |
| `device(slot, kind)` | a capability's build, through `BuildContext.device`, for each slot it needs ([device.md](device.md), "Needs"): `hearing` the `microphone`, `hand_signs` the `camera`, `speech` the `speaker`. The ASR and Vision lines read the device's `error` | `microphone` (the processed capture, or the plain device), `speaker`, `camera` (a paced webcam), each when activated | `microphone` (over the bridge's microphone feed), `camera` (over `RobotCameraFeed`), each when activated; no `speaker` |
| `add_capability(capability)` | the body itself, in `connect()`, for each capability it provides; an app's own code, once the body is entered; `build_system`, for a definition whose class is written for the body's type. A name already held, or a capability written for another body type, is refused | never called by the body: it provides none | its own four, each when activated and it came up |
| `capabilities()` | `build_system`, right after `enter` and `missing`, only with a body: each capability that `activated.embodiment.capabilities` names is taken from it, in that order ([capability.md](capability.md), "Lifecycle"); one it did not provide is skipped | none, unless one was added to it | `speech`, `robot_control`, `people`, `tracking`, each when activated and it came up ([reachy-embodiment.md](reachy-embodiment.md)), then what was added to it |
| `view()` | the page's camera timer (`tick_view`, 0.2 s, on the Gradio thread — [app.md](app.md), "What the user sees"), only while the page is open. A cheap read: no I/O, no round trip to the loop, never raising (a body with nothing to show returns `EmbodimentView()`) | the base class's: the `camera` device's newest frame, mirrored, once its feed has published; no status | the robot's camera with each detected face boxed and labelled `#<id>` (the followed one thicker), mirrored; the status the head line and the users table ([reachy-embodiment.md](reachy-embodiment.md), "The page view") |
| `stop()` | the session, when it was started: at a switch, once the body is deactivated, and at close; the body is exited after it, unless it is kept ready | nothing | `ReachyMiniBridge.stop()`: the session's workers stopped, the connection kept |
| `exit()` | `_shutdown`, scheduled onto the loop after the agent and every capability's producer are stopped, and the body stopped, before the loop stops: each device's `close()`, in reverse, then `disconnect()` | closes the audio-processing coordinator's voice stream, when one was built | `ReachyMiniBridge.disconnect()` |

The NAOqi robots (a Nao, a Pepper) fill the same members from one `NaoqiBridge` ([naoqi-embodiment.md](naoqi-embodiment.md), "`NaoqiEmbodiment`"): `display_name` the robot the session found, `"Nao"` or `"Pepper"` (`"NAOqi robot"` until then); `connect()` the bridge's `connect()`, then the robot's catalog; `start()` the bridge's `start()`, then the voice's language; `stop()` and `exit()` the bridge's `stop()` and `disconnect()`; its `microphone` device a source that feeds silence while the robot speaks, its `camera` device the bridge's top-camera feed; `capabilities()` its `speech`, `robot_control`, `people`, `tracking` and `touch`; `view()` its own.

Read the "called by" column top to bottom and it is the lifecycle: construct the embodiment from its definition in the entry point (no I/O in the constructor), `enter` it, take its capabilities, build `hearing` over its microphone device, `hand_signs` over its camera device and `speech` over its speaker device, add every capability to the session, which registers its entries, wires its Commands and its output and seeds the prompt with its instructions ([session.md](session.md)), run, `exit` it.

**The body describes, the lifecycle connects.** A body's capability holds its Commands, its entries and the producer that writes them, its instructions and its effects, as data ([capability.md](capability.md), "The unit"). The lifecycle registers them: the body never sees the agent's registry, nor the World. An entry (`InputEntry`) is everything `world.register` takes (key, type, `serialize_fn`, whether and when it triggers a step, its TTL) plus a `display_fn`, how the transcript names it (`None`: the contrib's default); the wording belongs to the body that perceives, so it lives with it. No failure of a capability's own takes the app down: an entry the World refuses drops that capability, with a `<name>: …` banner line; a producer's `start()` that raises is logged and the capability stays silent; a `stop()` that raises or hangs is one isolated, time-bounded teardown step.

**The voice is the `speech` capability's `output`.** Its `say` coroutine is set directly as the output Command: its name is the tag the model writes (`<say>…</say>`) and its docstring is what WICA's primer teaches about it — "out of the robot's speaker" for the robot's own `speech`, where its speaker device says the voice plays for the one a config defines ([device.md](device.md), "`speech`"). The docstring describes the voice only, not a `text` argument or a return value: the model never calls it, it writes the tag. Its first parameter is annotated `OutputStream`, so WICA calls it at each tag's first words and hands it the body as the model writes it: the voice starts speaking before the response is complete. "First words" means once WICA's `garbled_text` guard has checked the first 80 characters (or the whole tag, if shorter): a reply that degenerates into dots or repetition is retried before anything is said, and one that degenerates mid-speech is cancelled, so the voice's task is cancelled like any cut-off output (`wica-framework/specs/agent.md`, "Garbled text"). It has no other parameter, so the tag takes no attribute. The contract is the same for both: non-raising, `"OK"` on success, a readable `"TTS error: …"` otherwise, awaiting real playback so the output stays `running` for the duration of the speech. Both voices share `speakable(text)`, from its own module `voice.py` (the protocol module holds no text cleaning): it returns the tag's body cleaned into sayable text (below) as a stream that starts with the first words, or `None` for a tag that ended with nothing to say — no letter or digit once cleaned — which then answers `"TTS error: text must not be empty"` (`EMPTY_UTTERANCE`) without touching a TTS. Both voices also share their instructions, "How you speak" (`speaking_prompt_section(played)`, in `voice.py`): what is said is heard, not read, so short replies in plain spoken language, numbers spelled out; `played` says where the voice comes out ("through the computer's speakers", "out of the robot's speaker"). **The mechanism is WICA's to teach, not ours.** How the model addresses the person (writing a `<say>` tag, text outside it private, a new tag replacing the one being spoken, `<noop/>` to stay silent, a `<next>` note) is in WICA's runtime primer, which also inserts the voice's docstring as what it does; with the output Command bound as a tool (`as_tool=True`) the primer teaches a tool call instead. So no section of this app names the tag: restating it would contradict the primer in tool mode. It is the `speech` capability's, so an agent without a voice is never told how it speaks. The voice a config defines is `SpeechCapability`, over a TTS engine and a speaker device; the robot's own is `RobotSpeechCapability`, over its bridge.

**What reaches a TTS is sayable.** A model sometimes writes text no voice can say: runs of ellipses spread over blank lines (`Sorry…    …\nWe …\n …`), tag fragments (`/?>`, `/><`), Markdown, emoji. WICA's `garbled_text` guard does not catch these when they are short — it judges filler only from 80 characters, and counts no tag fragment as filler — and a TTS speaks them badly: `tts-engine` splits its input into sentences at an ellipsis followed by a space, so `Sorry… …` reaches the synthesizer as `Sorry…` then a lone `…`, which comes out as noise (heard with phonon; a single ellipsis, `Sorry…`, `Sorry …` or `Sorry ...`, is spoken well). `tts-engine` has since stopped sending a piece without words on its own, but only for its engines that synthesize sentence by sentence; the cleaning here covers every engine and every body. So `speakable` cleans the stream before any TTS sees it, the same for every body and every engine:

1. **Unicode** is normalized (NFKC), and characters with nothing to say are dropped: control and format characters (zero-width spaces, joiners, the BOM), private-use characters, variation selectors, and symbols — emoji and pictographs (Unicode `So`, `Sk`) — except the degree sign (`°`).
2. **Markup** is removed: a Markdown link keeps its text (`[the docs](https://…)` → `the docs`); an HTML/XML-like tag (`<b>`, `</say>`, `<br/>`) goes whole; any other run of `<`, `>`, `/`, `?`, `!` that holds a `<` or `>` goes (`/?>`, `/><`, `</`), and so does a tag the utterance ends inside of (`Hello</say`); the Markdown characters `*`, `` ` ``, `#`, `~`, `|`, `\`, `_` become spaces.
3. **Whitespace** — line breaks included — collapses to one space, and none is left before `.` `!` `?` `,` `;` `:` (where removed markup leaves one).
4. **Punctuation runs** collapse: punctuation marks (`.` `!` `?` `…` `,` `;` `:`) separated by whitespace keep only the first group (`Sorry… … ...` → `Sorry…`, `Hi. …` → `Hi.`); inside a group, any mix of `…` and two or more dots becomes one `…` (`...…………` → `…`). A single ellipsis, however it is written, stays.
5. **The utterance's edges** are trimmed: whitespace and punctuation before its first words go (`… Hello` → `Hello`), whitespace after its last.

It streams: a piece is passed on as soon as nothing that follows can change how it is cleaned — up to its last letter or digit, the run after it (whitespace, punctuation, markup) held until the next word or the end of the tag, and an unclosed `<` (for 64 characters) or `[` (for 700) held until it closes. So speech still starts on the first words, and what the TTS receives is the same however the model's text was split into pieces. The model's history keeps the text it wrote: the cleaning is the voice's business, not a correction of the model. When cleaning changed the text, both versions are logged at debug level. Saying symbols as words (`3:20`, `%`, `&`) is left to the persona ("spell things out"): it depends on the language. A bare URL is not rewritten.

**A voice that cannot be built is no voice.** WICA's primer teaches the `<say>` tag *because* an output Command is set, and the tag must reach the person. So a voice that failed to build, the robot's own or a `speech` a config defines, costs that capability: unavailable with its reason, one banner line, and the page's text-only `say` takes over, so the tag is still taught and the replies are read ([device.md](device.md), "`speech`"). A voice that built and fails while speaking stays on, and `say` answers `"TTS error: …"`.

**An agent without `speech` keeps the tag too.** A file that activates no `speech` speaks nothing by choice. The page then provides the output, a text-only `say`, so the tag is still taught and the replies are read on the page ([capability.md](capability.md), "`page`"). That is a choice, not a failure: no `missing` line.

**Degradation is per component, never per embodiment.** `enter()` raises only when the body itself is unavailable (the robot cannot be connected). Anything narrower — the voice's key unset, an optional dependency absent, the emotions library unreadable — is recorded as one line in `missing` and the corresponding member degrades (the robot's `speech` is unavailable and the page shows the replies, `robot_control` still has its Commands with no emotion names, the `people` capability is not returned, a device that failed to open leaves its slot empty, …), so the rest of the body stays up. An `enter()` therefore catches **whatever** a component's build raises, not a shortlist of exception types: a provider constructor failing in an unforeseen way must cost that component, never the mic and the camera with it. The banner shows `missing` verbatim.

### A body that can be switched to

- **`description`**, a class attribute: one line saying what the body is, which the agent's section and the page show (`A Reachy Mini, a small desktop robot`).
- **`on_activation()` and `on_deactivation()`**, coroutines that do nothing by default: the body has just become the agent's body, or has just stopped being it. The session runs them bounded, and logs one that raises; they are apart from `connect` and `disconnect`, since a body is connected when it is made ready, before it is activated.
- **`start()` and `stop()`**, coroutines that do nothing by default: the body begins running, and stops running, what it runs while it is the agent's body. A body that is ready is connected and not started: a robot made ready for a switch acts on nothing, moves nothing, until the switch starts it ([embodiment-switch.md](embodiment-switch.md), "Applying it"). They are not hooks: `start()` can fail, and a failure refuses the switch.
- **A body is entered and exited more than once in a run**: it keeps the capabilities it built on its first `connect()`, and opens its devices anew at each entry, so a capability that reads them is rebound even to the body it was built over ([embodiment-switch.md](embodiment-switch.md), "Rebinding a capability").
- **A device that fails to open empties its slot for that entry only.** The body keeps the devices it was declared with, and `enter()` fills every slot again before it opens them: a microphone busy the first time is tried at the next entry.

## Not in the class

- **Config loading.** It is two classmethods of a body a config can define, `parse` and `from_config`, called by the one loader and the entry point ([device.md](device.md), "Bodies a config can define"; [configuration.md](configuration.md)).
- **The World.** `speech_input` and `hand_gesture_<n>` are the app's capabilities' ([asr-bridge.md](asr-bridge.md), [gesture-input.md](gesture-input.md)). An embodiment adds entries of its own only through its capabilities, described and delivered, never written directly: registration, the running guard and the order stay the lifecycle's.
- **Gradio.** The page is shared ([app.md](app.md), "What the user sees"); what a body adds to it is data — `view()`'s frame and Markdown — which `app_ui` places, so no embodiment imports Gradio and a body is tested without a page.

**A capability's `effects` say when a Command is perceived.** The latency view measures a reaction up to the moment it can first be perceived, and only the body knows what plays its Commands: the engine's own player, the app's echo-cancelling stream, the robot. So each body declares, per Command name, an `EffectStart`: an event on a span nested under the Command's span, plus a delay to add (an attribute of that event, or a value the body knows). A Command left out starts its effect when it starts. `speech` declares its voice's first sound, adding the latency its speaker device reports when it plays through the body's own stream (`SpeakerDevice.output_latency`); the robot its voice's first push to the speaker and an emotion's first motion. Without a voice the reply is on the page when `say` starts. Read once, at wiring, from every capability ([latency-view.md](latency-view.md), "`EffectStart`").

**`view()` is display-ready.** The body owns what its camera shows and what it knows about it, so the frame comes out as the page shows it: RGB, at most `VIEW_MAX_WIDTH` (640) pixels wide (`display_frame`, a whole-number subsample of the BGR image a feed publishes, shared by both bodies), and **mirrored** like a selfie — the person facing the camera sees themselves as in a mirror. Mirroring is display only: what the agent is told keeps the camera's own left and right (the robot's `to your left`). An overlay is drawn by the body before the flip, and any text on it after, so it reads the right way round.
- **The choice of body.** Which embodiment runs is read from the config, by the loader, before any embodiment exists: the definition `activated.embodiment` names, by its `type`, a class found by entry point ([configuration.md](configuration.md), "`embodiments`"). Only that body's class is loaded, so a computer-only install never imports the robot SDK ([project.md](project.md), "Extras").

## Testing

`tests/fakes.py` holds a `FakeEmbodiment`, a subclass that records what the lifecycle asked of it: an `entered`/`exited` flag and an ordered `log` shared with the fake ASR engine (to pin teardown order), fake devices in its slots (a microphone over an `AudioSource` fake, with a settable `error`; a camera over a scripted feed of frames for the gesture tests; a speaker recording what was played), `capabilities` to return (built with `fake_capability(...)`: a voice recording what it `said`, Commands, entries with a `ScriptedProducer` recording its start and stop and handing the test its `deliver`, instructions), `missing` lines, and `raise_on_enter`. The lifecycle tests in `tests/app/test_system.py` drive `build_system(config, FakeEmbodiment(...))`, then `_start`, against WICA's scripted `fake` provider, and assert ([app.md](app.md), "Testing"):

- a body's `speech` capability: the scripted `say` reaches its `said` (its `output` is the output Command); without it, the page's text-only `say` is;
- a body capability's Commands are registered and route back to the fake when the model calls it, and its instructions appear verbatim in the first step's prompt, the body's first, in the order `activated.embodiment.capabilities` gives;
- the microphone device's source is what the ASR engine was built over, asserted on the **engine's** side: the `hearing` capability builds the engine through its `engine_factory` ([asr-bridge.md](asr-bridge.md)), which the tests' `hearing` type fakes, so the fake factory records the `audio_source` it was handed; and the device's `error` reaches `bridge.status()["capture_error"]`;
- `raise_on_enter` degrades to a banner line naming `display_name` (kept on `AppSystem.display_name`), no body capability, no `hearing` (the engine factory is never called), no `hand_signs`, and typed text still reaches the agent;
- a body capability's entries are registered and its producer started once the agent runs: a value it delivers lands in the World, renders in the next step's prompt through its `serialize_fn`, wakes the agent only as its trigger rule says, and shows in the transcript through its `display_fn`; a key it did not declare is dropped; a delivery before start or after teardown is dropped, not raised; an entry the World refuses (a key twice) is a banner line, the rest of the app up; a `start()` that raises leaves the app running; nothing is registered or started without an agent;
- a capability `activated.embodiment.capabilities` names that the body did not return is skipped, with no second banner line;
- `missing` lines from `enter` reach `system.missing`;
- the body started right after it is entered, and a `start()` that raises degrading to no body, exited again;
- teardown order: `wica.close`, each capability's producer `stop` in the reverse of their start (the body's started first), `embodiment.stop`, `embodiment.exit`, then the loop — and `exit` runs even when a step before it raises, including a raise while building the page or wiring (the body is entered before either).

`tests/test_voice.py` pins the cleaning through `speakable` over `OutputStream`s, each case fed whole, one character at a time and in pieces of four, and always cleaned to the same text: the examples above (ellipsis runs over blank lines, tag fragments) come out as one sayable sentence; a single ellipsis in any form is kept; Markdown links, tags, emphasis, emoji and invisible characters are removed, `°` and accented letters kept; a tag of only punctuation, markup or emoji is `None`; the first words are passed on before the tag closes, and a held `<` or ellipsis run is not.

`tests/test_embodiment.py` pins the base class: the devices, their opening and closing around `connect` and `disconnect`, the capabilities added to it and listed, the default `view()` ([device.md](device.md), "Testing").

Each embodiment's own tests ([computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md), [naoqi-embodiment.md](naoqi-embodiment.md)) pin that it satisfies each member's contract against its own fakes; no test builds a real body.

## Open questions

1. ~~**Per-embodiment UI.**~~ Answered on 2026-11-18 by `view()`: the camera and the body's state as data the shared page places. Motor state, the computer's audio-processing state, would be more lines in its `status`.
2. **A timeout on `enter`.** The robot's enter can block for the bridge's `daemon.startup_timeout` (120 s) before failing; the app adds no timeout of its own ([reachy-embodiment.md](reachy-embodiment.md)). Whether the class should carry one, or leave it to each body, is deferred.
