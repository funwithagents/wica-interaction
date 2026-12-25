---
code:
  - src/wica_interaction/device.py
  - src/wica_interaction/microphone_device.py
  - src/wica_interaction/camera_device.py
  - src/wica_interaction/speaker_device.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/config.py
  - src/wica_interaction/session.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/capabilities/hearing/capability.py
  - src/wica_interaction/capabilities/hand_signs/capability.py
  - src/wica_interaction/capabilities/speech/capability.py
  - src/wica_interaction/embodiments/computer/embodiment.py
  - src/wica_interaction/embodiments/computer/config.py
  - src/wica_interaction/embodiments/reachy/embodiment.py
  - src/wica_interaction/embodiments/reachy/config.py
tests:
  - tests/test_device.py
  - tests/test_microphone_device.py
  - tests/test_camera_device.py
  - tests/test_speaker_device.py
  - tests/test_layout.py
  - tests/agents/realtime/test_speaker_cut.py
  - tests/test_embodiment.py
  - tests/test_config.py
  - tests/app/test_system.py
  - tests/test_session.py
---

# Device

**Status:** Updated

## Purpose

A capability that reads hardware took it from a member written into the body's interface: `hearing` read `embodiment.mic`, `hand_signs` called `embodiment.camera(fps=…)`. So the interface every body satisfies named two kinds of hardware and no other. A body with a lidar or a drawing arm had nowhere to put it, a client could not add a kind of hardware, and a body with no microphone had to answer `None`. The computer's voice was built inside the computer, although a TTS engine playing through a speaker is nothing of the computer's own.

This spec makes the hardware generic:

- a **device** is one piece of hardware, behind a class of a declared **kind**;
- a body fills named **slots** with its devices, and code can add or remove one;
- a capability declares the slots it **needs** and is given their devices, without knowing which body they come from;
- `speech` becomes a capability like `hearing`, over the body's speaker;
- what a device carries (audio, frames) is typed by the core, so that a device kind needs no recognizer, voice or vision library installed;
- the code that drives a piece of hardware is a **device class** of the body it is for, and what every body's device of a kind shares is in the core, with the kind;
- a body type is found by entry point, like a capability type.

It also fixes, ahead of the body switch, what happens to a capability whose hardware is not there and which of two capabilities of one type is the active one.

## Decided

- **The word is device.** It is the hardware itself: a microphone, a camera, a speaker. "Input" is not used, since an input is a World entry ([app.md](app.md), "Inputs are transient"); the agent never sees a device, only what a capability makes of it.
- **A kind is a class, named `…Device`**: `MicrophoneDevice`, `CameraDevice`, `SpeakerDevice`. A client adds a kind by writing a subclass of `Device`. Nothing is registered: what provides it and what needs it import the same class. A class and not a `Protocol`, as for `Capability`: the check runs at runtime, on code no type checker of ours saw.
- **A slot is a named place for one device**: `microphone`, `camera`, `speaker`, or a client's own name. One device per slot. A capability and a body from different packages meet on the slot's name and the kind.
- **A capability binds to a slot, never to a body.** `hearing` needs the `microphone` slot. Which body fills it is not its concern, so the same capability follows the agent into another body ("Later").
- **`Embodiment` is an ordinary class**, usable directly as an empty body or subclassed, as `Capability` is. It holds what every body shares: its devices, adding and removing one, opening and closing them. It replaces the `Protocol`: bodies now come from other packages and have behaviour in common.
- **The computer stays an embodiment.** It is the group of devices the agent leaves together when it moves to a robot. It provides devices only: `microphone`, `speaker`, `camera`.
- **`speech` is a capability a config defines**, of type `speech`, with a TTS engine's settings, needing the `speaker` slot. It is no longer in the computer's catalogue.
- **The robot keeps its own `speech`** and fills no `speaker` slot. A body provides what is built on its own bridge, and the robot's voice is its bridge's, like its emotions and the people it sees: the computer, with no engine of its own, gets its voice from the generic `speech`. The bridge could play a voice built outside it ("Later").
- **Three rules decide what is active**, for `speech` and for any later case:
  1. a capability whose needed slot is empty is not active;
  2. one capability of a type is active at a time, and the active body's own wins over a definition;
  3. a capability written for a body type is active only in a body of that type, which holds it ([capability.md](capability.md), "Capabilities bound to a body").
- **A body's devices are activated like its capabilities**, under `activated.embodiment.devices`: no `enabled` flag in a device's block. A list left out is empty.
- **A body type is found by entry point**, group `wica_interaction.embodiments`.
- **One activated body** stays the rule ([configuration.md](configuration.md), "Rules").
- **The `computer` extra no longer pulls a voice.** It pulled `tts-engine`, which the computer no longer uses. A voice's provider extra (`tts-phonon`, `tts-elevenlabs`, …) is what installs `tts-engine`, so `speech` needs no extra of its own ([project.md](project.md), "Extras").
- **What a device carries is the core's own type** (2026-12-25): `AudioFormat`, `AudioSource`, `AudioSink`, `Frame`, `CameraFeed` ("What a device carries"). The kinds were typed with asr-engine's, tts-engine's and vision-modules' classes, so defining a microphone imported a recognizer library, which loads the machine's audio library as it is imported. The core now imports none of the three, and a capability adapts its own library to these types.
- **A device class belongs to the body it is for** (2026-12-25), in that body's package: the robots' microphone and camera read their bridge, and the computer's drive the machine's sound card and webcam, with no recognizer or vision library between. No other body uses the computer's, so they have no package of their own; "Standalone devices" ("Later") would be the reason to give them one.
- **One module per kind** (2026-12-25): `device.py` holds `Device` alone, and `microphone_device.py`, `camera_device.py` and `speaker_device.py` each hold a kind, the types it carries and what every body's device of that kind shares (the mute, `StreamFeed`, `play_stream`). They were all in `device.py`, which mixed the notion of a device with threads, queues and playback.
- **The base install holds no recognizer, vision or audio library** (2026-12-25): asr-engine and vision-modules leave it. The computer no longer runs on the base install: what drives its three devices is the `computer` extra ([project.md](project.md), "Extras").

- **One capture, several users** (2026-12-25), for a microphone as for a camera ("One capture, several listeners", "One camera, several readers"). A second listener on a robot's microphone, or on the computer's with audio processing, silently stopped the first; a second reader of the webcam opened it again. A robot's bridge already shares its camera and its microphone that way.

## Devices

```python
# src/wica_interaction/device.py
class Device:
    """One piece of hardware a capability reads or drives."""

    async def open(self) -> None: ...  # on the app loop, when its body is entered
    async def close(self) -> None: ...  # on the app loop, when its body exits

    @property
    def error(self) -> str | None: ...  # why it stopped on its own; None while healthy


# src/wica_interaction/microphone_device.py
class MicrophoneDevice(Device):
    muted: bool = False  # the session's to set, from any thread

    def source(self, preferred: AudioFormat) -> AudioSource: ...  # what a reader calls
    def capture(
        self, preferred: AudioFormat
    ) -> AudioSource: ...  # what a device writes


# src/wica_interaction/camera_device.py
class CameraDevice(Device):
    def feed(self, *, fps: float) -> CameraFeed: ...
    def latest(self) -> np.ndarray | None: ...  # its newest BGR frame, for a page


# src/wica_interaction/speaker_device.py
class SpeakerDevice(Device):
    played: str  # where a voice comes out: "through the computer's speakers"
    output_device: int | str | None  # what a voice's own player opens, without a sink
    sink: AudioSink | None  # set: a voice plays through it

    def bind_rate(self, sample_rate: int) -> None: ...  # what the sink will be fed

    @property
    def output_latency(self) -> float | None: ...  # with a sink: from queued to heard

    def stream_sink(self, rate: int) -> AudioSink: ...  # what play_stream feeds
    async def play_stream(self, chunks: AsyncIterable[bytes], rate: int) -> None: ...
```

`AudioFormat`, `AudioSource`, `AudioSink` and `CameraFeed` are the core's ("What a device carries").

**A kind has a module of its own**, `<kind>_device.py`, which imports `device.py` and no other kind. A client's own kind follows the same shape in its own package: a `plotter_device.py` with its class, what it carries and what its devices share. What drives one body's hardware stays in that body's package.

- **`open` and `close` do nothing by default.** A device may leave its hardware to first use: a webcam is opened by its feed's `open()`, when `hand_signs` starts, so a camera nobody reads is never opened. A device whose `open()` raises costs that device only: its slot is left empty, with one line in the body's `missing`, `<slot>: <why>`.
- **`error` is capture health.** It is what `mic_error` and a feed's `capture_error` were: why the device went silent while the app still runs. The ASR line and the Vision line show it.
- **`MicrophoneDevice.source(preferred)`** returns the `AudioSource` a listener reads: the one the device gives through `capture(preferred)`, silent while the microphone is muted ("Muting the microphone"), and shared with the other listeners ("One capture, several listeners"). `preferred` is the listener's own format. A device that can open at any format honours it (a plain input device); one with a format of its own ignores it and declares its `audio_format`, which the listener converts from (the computer's processed microphone, the robot's). The recognizer never opens a microphone itself: the "no microphone object" case of the computer is gone ([asr-bridge.md](asr-bridge.md), "The mic is the embodiment's").
- **`CameraDevice.feed(fps=…)`** returns the latest-value frame slot the hand stage samples ([gesture-input.md](gesture-input.md), "Frames come from the embodiment"), `fps` being the rate to deliver at if the camera can pace itself. `latest()` is the newest frame it published, `None` before the first: what a page shows.
- **`SpeakerDevice`** is where a voice plays. Without a `sink`, a TTS engine plays through its own player on `output_device`. With one, it plays through the sink, which is how the computer's echo canceller takes its reference ([audio-processing.md](audio-processing.md), "Far-end path"); `bind_rate` gives the sink the engine's sample rate once it is known. `output_latency` is, with a sink, the delay from audio queued on it to the sound, when the body knows it: what the voice adds to its first audio for the latency view ([latency-view.md](latency-view.md), "`EffectStart`"). The speaker names no span or event of a TTS engine: the voice, which owns its engine, declares the effect.

The three kinds ship with WICA Interaction, in the core, because its capabilities use them, with the types of what they carry. A kind two packages must agree on has to live in a package both import.

### What a device carries

The core defines the audio and the frames that pass between a device and what reads or feeds it, each in the module of the kind that carries it. Beyond the standard library, they need `numpy` alone.

```python
# src/wica_interaction/microphone_device.py
@dataclass(frozen=True)
class AudioFormat:
    sample_rate: int = 16000
    channels: int = 1
    encoding: str = "linear16"  # or "mulaw"


class AudioSource(Protocol):
    # audio_format: AudioFormat, optional: what it produces, readable before start()
    def start(self) -> asyncio.Queue[bytes]: ...  # the queue it owns and feeds
    def stop(self) -> None: ...  # restartable


# src/wica_interaction/speaker_device.py
class AudioSink(Protocol):
    def feed(
        self, chunk: bytes
    ) -> None: ...  # 16-bit mono PCM, one chunk after another
    def drain(self) -> None: ...  # once, after the last feed

    # discard(), optional: drop what is queued, for a cut


# src/wica_interaction/camera_device.py
class Frame(Protocol):
    frame_id: int
    ts: float  # time.perf_counter() when it was captured
    image: np.ndarray  # (H, W, 3) uint8 BGR, read-only


class CameraFeed(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...
    def latest(self) -> Frame | None: ...

    published_count: int
    capture_error: str | None
```

- **`AudioFormat`** is a value: a rate, a channel count and an encoding, `linear16` (signed 16-bit little-endian) or `mulaw` (G.711). Another encoding, or a rate or a count that is not positive, raises `ValueError`.
- **`AudioSource`** is what a microphone gives. `start()` opens it, on the running loop, and returns the queue it owns and feeds with chunks of raw audio, of any reasonable size; `stop()` closes it, and it can be started again. A source that produces a format of its own says so in an `audio_format` attribute, readable before `start()`; one without the attribute produces the format it was asked for.
- **`AudioSink`** is what a speaker takes: `feed` with each chunk, in order, possibly off the loop, never two at once; `drain` once after the last. A sink with a `discard()` drops what it has queued when a reply is cut.
- **`Frame`** is one image with its number and when it was captured. **`CameraFeed`** is the latest-value slot a camera gives, with its lifecycle and its health ([gesture-input.md](gesture-input.md), "Frames come from the embodiment").

**These are the shapes the libraries already use**, which is why no adapter class sits between a device and a capability:

| Type | Who reads or feeds it | What that takes |
|---|---|---|
| `AudioSink` | `speech`, giving it to its tts-engine engine | Nothing: tts-engine's sink is the same two methods |
| `Frame`, `CameraFeed` | `hand_signs`, giving the feed to vision-modules' stages | Nothing: a stage reads `frame_id`, `ts` and `image` |
| `AudioSource` | `hearing`, giving it to its asr-engine engine | Its format only: asr-engine wants its own `AudioFormat` class on the source it is given, so `hearing`'s relay declares the same three values in that class ([asr-bridge.md](asr-bridge.md), "The source is given after the engine") |
| `AudioSource` | the realtime agent | Nothing: it reads the three values |

A capability names its library's types in its own package only. A device, a body and an external agent name the core's.

### One capture, several listeners

Any number of listeners read one microphone, each through a source of its own: `hearing`, an external agent, a capability from another package. The base class does it, so every body has it and a microphone class still writes `capture` alone.

```
capture (one per microphone) ─▶ mute (once) ─┬─▶ queue ─▶ listener 1
                                             └─▶ queue ─▶ listener 2
```

- **The first listener to start starts the capture, the last to stop stops it.** One that joins hears from then on, not what came before; one that leaves changes nothing for the others. A source can be started again after a stop; a second `start()` with no `stop()` between gives that listener a new queue and ends its old one, the others untouched. Stopping one that is not started does nothing.
- **Each listener has a queue of its own, holding at most 5 s of audio.** One that falls behind loses its own oldest chunks, with one warning in the log each time it starts to, and the others lose nothing. This is the one place where a listener's lag is absorbed: nothing upstream needs a bound for it.
- **The format is fixed by the first listener that asks**, not the first that starts: a listener reads `audio_format` as soon as it has its source, to build its conversion before any audio. So the first `source(preferred)` calls `capture(preferred)`, once, and every source declares the format of that capture: what it declares, else that first `preferred`. A later listener that prefers another converts, as it does already from a robot's microphone. The core converts nothing. Where the order matters (a listener at 8 kHz asking first would leave the others with 8 kHz), the body's config sets the format.
- **It lasts until the body is exited.** `Embodiment.exit()` stops the capture if it still runs and forgets it with its format, before it closes the device, so the next entry captures afresh (a robot connected again has another stream). A listener asks for its source again after an entry, as rebinding to a body does.
- **A capture that cannot start raises to the listener that started it**, and the next `start()` tries again. One that dies while running is the device's `error`, as before: every listener's queue goes quiet.
- **Everything runs on the app loop**: `source`, a source's `start` and `stop`, and the one task that hands the chunks out.

### A stream as a microphone's capture

A robot's bridge gives its microphone as an async stream of chunks. **`StreamSource(stream, audio_format)`** makes an `AudioSource` of one, for any body: `stream` is a function that opens it (`bridge.audio_input`), called at each `start()`. A task reads it into the queue; `stop()` ends the task, and so the stream. A stream that raises, or ends by itself, is logged and kept as `capture_error` (`mic stream failed: …`, `mic stream ended`), which the device returns as its `error`; a new `start()` clears it.

A body that changes the audio on its way wraps the stream, not the source: the NAOqi body's silence while the robot speaks is a generator over `bridge.audio_input()` ([naoqi-embodiment.md](naoqi-embodiment.md)).

### Muting the microphone

The person can mute the microphone, talk to someone else in the room, and unmute: nothing said in between reaches the agent. The mute is the **microphone's**, not that of what listens to it: whatever reads the body's microphone hears silence, `hearing`, an external agent or a capability from another package, with nothing to implement and no way to forget it.

- **`source(preferred)` belongs to the base class, `capture(preferred)` to the device class.** A microphone class writes `capture`; the base class wraps what it gives. A subclass that overrides `source` is refused with a `TypeError` where it is defined, naming `capture`: its audio would not be muted.
- **Unmuted**, each chunk passes through unchanged. **Muted**, each chunk is replaced by silence of the same length, in the same format and at the same rhythm: zero bytes for `linear16`, `0xFF` for `mulaw`. What listens keeps receiving a continuous stream, so its connection stays up and unmuting is immediate; it hears a silent room.
- **The format is the captured source's.** `audio_format` forwards what that source declares. One that declares nothing gives `preferred`, and its silence follows `preferred`'s encoding.
- **`muted` is a plain attribute**, written from any thread and read once per chunk, before the chunk is handed to the listeners, so they are muted together.
- **It comes last**, after the body's own processing. The computer's echo canceller keeps hearing the real room and stays adapted while muted; a NAOqi robot's gate, which gives silence while the robot speaks, is under it and independent of it.
- **Every microphone is muted the same way**, one that reads a file included.

**The state is the session's.** `Session.mute(muted)`, from any thread, keeps it as `Session.muted` and sets it on every microphone of every body the session holds, whatever the slot: the body in use, one kept ready, one only defined. It is set again on a body's microphones once the body is entered, when its devices can no longer change and before anything reads them. So a switch lets no word through, and what comes on later is muted without being told. `Session.can_mute` says whether the body in use has a microphone, for a page to show its button. The session starts unmuted; the mute is not in the config.

**What it does not reach**: audio that does not come through the body's microphone device. A capability that opens a microphone by itself, or a robot whose own software listens on board, is not muted. A capability that listens needs the `microphone` slot, as `hearing` does.

**The agent is not told.** A muted person is, to the agent, a silent person: no World entry, no persona line. Only the microphone is muted: typed text still reaches the agent, the agent still speaks, and hand signs and the people around still wake it. What the mute does to a sentence or a dictation in progress is in [asr-bridge.md](asr-bridge.md), "While muted"; the button is in [app.md](app.md), "The mute button".

### A speaker plays a stream

`SpeakerDevice.play_stream(chunks, rate)` plays audio already made, 16-bit mono PCM at *rate*, as it arrives, and returns once it has been heard; cancelling the call cuts the sound. It feeds what `stream_sink(rate)` gives, off the loop: in pieces of 20 ms, since what is being written cannot be taken back, or each chunk whole to a sink with a `discard()` (the computer's two, the echo canceller's and its own player), which drops what it has queued at a cut, so that a busy loop is not heard; what was cut is over before the call ends, so the next one starts on a silent speaker.

- **`stream_sink(rate)`** is, in the base class, the device's `sink` after `bind_rate(rate)`, so that the computer's echo canceller hears what is played. A speaker with no sink raises `NotImplementedError` there, saying it cannot play a stream: the core opens no audio device itself. The computer's gives a player of its own on `output_device` ([computer-embodiment.md](computer-embodiment.md), "The devices").
- **A body that plays sound its own way overrides `play_stream`**: the Reachy Mini's speaker hands the audio to its bridge ([reachy-embodiment.md](reachy-embodiment.md), "The speaker").
- Its first user is the realtime agent with audio replies ([realtime-agent.md](realtime-agent.md)).

### A camera that is read, as a feed

A robot's bridge publishes its camera's newest frame, which is what a `CameraFeed` is. A webcam is read instead, frame after frame. **`StreamFeed(source)`** is the thread between the two, for any body: it reads `source` and publishes each image as a `Frame`, numbered from 1, stamped when it was read, not mirrored. `open()` opens the source and starts the thread, `close()` stops both; `latest()` is the newest frame, `published_count` how many were published, `capture_error` the source's.

What it asks of a source, a `CameraSource`, is `open()`, `read()`, `close()` and `capture_error`, with three rules: a source paces itself; a missing frame is not the end (only `close()` makes `read()` return `None`); a read that fails is recorded and tried again. Until 2026-12-25 `StreamFeed` wrapped vision-modules' provider, so that the core needed that library.

### One camera, several readers

Reading a feed was shared already: `latest()` takes nothing from another reader. Opening it was not. **`SharedFeed(source)`** shares a `CameraSource` between readers, for any body whose camera is read: `reader(fps=…)` gives each a `CameraFeed` of its own, over one `StreamFeed`.

- **The first reader to open opens the camera, the last to close closes it.** `open()` and `close()` are a reader's own: calling one twice counts once, and one reader's `close()` never stops another.
- **The camera runs at the fastest rate its open readers asked for**, set again when one opens or closes, through the source's `set_fps(fps)`; a source without one runs at its own rate. So a reader may be given frames faster than it asked, as from a robot's camera, and samples at its own pace.
- **`latest()`, `published_count` and `capture_error`** are the one feed's, the same for every reader, and for the page through the device's `latest()`.
- **`open()` and `close()` may be called from any thread**, one at a time.

The computer's camera uses it. A robot's does not need it: its bridge owns the camera and shares it, and its feed's `open()` and `close()` do nothing.

## The embodiment

```python
# src/wica_interaction/embodiment.py
class Embodiment:
    type_name: ClassVar[str | None] = None  # set by a body a config can define
    fills: ClassVar[Mapping[str, type[Device]]] = {}  # the devices it has, by slot
    # its capabilities, by name, with their classes
    catalogue: ClassVar[Mapping[str, type[Capability]]] = {}

    def __init__(self, display_name: str) -> None: ...

    display_name: str
    missing: list[str]

    def add_device(self, slot: str, device: Device) -> None: ...
    def remove_device(self, slot: str) -> Device: ...
    @property
    def devices(self) -> Mapping[str, Device]: ...
    def device(self, slot: str, kind: type[D]) -> D: ...

    async def enter(self) -> None: ...
    async def exit(self) -> None: ...
    async def connect(self) -> None: ...  # a subclass's own; a raise is "no embodiment"
    async def disconnect(self) -> None: ...

    def add_capability(self, capability: Capability) -> None: ...
    def capabilities(self) -> Sequence[Capability]: ...  # what it holds; () by default
    def view(self) -> EmbodimentView: ...

    @classmethod
    def parse(
        cls, name: str, config: Mapping[str, Any], *, capabilities, path
    ) -> BodyConfig: ...
    @classmethod
    def from_config(cls, config: BodyConfig) -> Self: ...
```

- **`Embodiment("workbench")` is an empty body**: no device, no capability. A client assembles a rig on it in code.
- **A body declares its devices when it is constructed, unopened.** Construction still does no I/O. `ComputerEmbodiment(config)` holds, from then on, the devices its config activates.
- **`add_device(slot, device)`** fills a slot. A slot already filled is refused with a `ValueError` naming it: replacing a device is `remove_device` then `add_device`, so it is never done by accident. **`remove_device(slot)`** empties one and returns the device; an empty slot is a `KeyError`. Both are refused once the body is entered: changing the devices of a running body comes with the body switch ("Later").
- **`device(slot, kind)`** returns the slot's device when it is an instance of `kind`. Otherwise it raises a `LookupError` saying what is missing: `no microphone` for an empty slot, the kind found and the kind asked for when they differ.
- **`enter()` is the base class's**: `connect()`, then each device's `open()` in the order the slots were filled. **`exit()`** closes the devices in reverse, then `disconnect()`. A subclass writes `connect` and `disconnect` (the robot's bridge started and stopped) and builds its capabilities there. `enter()` still raises only when the body itself is unavailable ([embodiment.md](embodiment.md), "Degradation is per component").
- **`add_capability(capability)`** binds a capability to the body, as `add_device` fills a slot: the body's own way to add what it provides, and anyone's to add theirs. `capabilities()` lists what it holds ([capability.md](capability.md), "Capabilities bound to a body"). Unlike a device, a capability is added during `connect()` or once the body is entered, since most are built over the connected body.
- **`view()`** shows, by default, the `camera` slot's newest frame through `display_frame`, mirrored, and an empty view without one. The robot overrides it ([reachy-embodiment.md](reachy-embodiment.md), "The page view").
- **`mic`, `mic_error` and `camera(fps=…)` are gone.** Each is a device.

### Bodies a config can define

A definition's `type` under `embodiments` names an `Embodiment` subclass that sets `type_name` and implements two classmethods, found by entry point: `[project.entry-points."wica_interaction.embodiments"]`, each entry naming its class. The app declares its own two there, and the registry is where a name finds its class ([session.md](session.md), "The registry").

- **`parse(name, config, *, devices, capabilities, path)` runs when the file loads**, with the devices and the capabilities of the body the file activates, and returns the body's config: an object with its `name`, its activated `capabilities`, and `slots`, the slots this body will fill and their kinds (`{"microphone": MicrophoneDevice, …}`): its activated devices. It refuses an activated capability its config cannot serve, as today.
- **`fills` is the devices the body type has**, by slot, with their kinds: what `activated.embodiment.devices` may name, as the catalogue's names are what `activated.embodiment.capabilities` may. A name outside it refuses the file, listing the ones the type has.
- **`from_config(config)`** constructs the body, with no I/O. `WicaInteractionConfig.embodiment()` calls it for the body a loaded config describes, which is what the app's entry point and `Session.from_config` use ([app.md](app.md), "Wiring and lifecycle"; [session.md](session.md)).
- **Required of a class that sets `type_name`**, checked where the class is defined, as for a capability class.
- **The catalogue is `catalogue`**, each capability the body can provide by name with its class. What one gives and which others it needs are its class's own `description` and `requires` (the robot's `TrackingCapability.requires` is `("people",)`), so a capability's facts have one home, read without building it: by the check, by the loader's rule that a capability's requirement is activated with it, and by the agent's catalog once built.
- **A body whose package cannot be imported** is blocked, and the rest of the file runs ([setup.md](setup.md), "The check at launch"); the reason names the extra to install when its entry gives one (`reachy = "wica_interaction.embodiments.reachy:ReachyEmbodiment [reachy]"`).
- **An unknown type** refuses the file, naming the installed ones. `Body`, `BODIES` and `body_named` leave `config.py`.

### The computer

```json
"laptop": {
  "type": "computer",
  "config": {
    "microphone": {
      "type": "input-device",
      "device": null
    },
    "speaker": {
      "device": null
    },
    "camera": {
      "device": 0
    },
    "audio_processing": {
      "echo_cancellation": {
        "enabled": true,
        "stream_delay_ms": 50
      }
    }
  }
}
```

- **Three devices**, each described by its block, an absent block being the device at its defaults, and each on when `activated.embodiment.devices` lists it.
- **`microphone`** is an input device or a sound file, **`speaker`** holds `device`, the output device, which was `tts.player.device`, and **`camera`** the webcam ([computer-embodiment.md](computer-embodiment.md), "Configuration"). The body needs the `computer` extra, which its entry point names.
- **`audio_processing` stays the computer's**: it couples this body's microphone and speaker. With a feature on, the microphone gives the coordinator's source in place of its plain capture, and the speaker's `sink` is the coordinator's far-end tap, which `stream_sink` then uses. It is no longer tied to a voice being configured: with nothing played, the sink is never bound, no stream is opened, and the canceller subtracts silence. The rule that it needs `hearing` activated goes: a microphone nobody reads is never started.
- **`mic` and `tts` are refused**, each with a message naming the new place (`microphone`; a `speech` definition).
- **Its catalogue is empty.**

### The robot

`ReachyEmbodiment` has `microphone` (a device over a `StreamSource` of the bridge's feed) and `camera` (one over `RobotCameraFeed`), each filled when the file activates it, constructed over the bridge and opened once it is started. Its config stays the bridge's, untouched, and its catalogue is unchanged: `speech`, `robot_control`, `people`, `tracking`.

## Needs

```python
class Capability:
    needs: ClassVar[Mapping[str, type[Device]]] = {}  # slot → kind


@dataclass(frozen=True)
class BuildContext:
    embodiment: Embodiment
    loop: asyncio.AbstractEventLoop
    latency: LatencyCollector | None
    base_dir: str

    def device(self, slot: str, kind: type[D]) -> D: ...  # the body's, checked
    def embodiment_of(self, kind: type[E]) -> E: ...  # for a bound capability
```

| Capability | Needs |
|---|---|
| `hearing` | `{"microphone": MicrophoneDevice}` |
| `hand_signs` | `{"camera": CameraDevice}` |
| `speech` | `{"speaker": SpeakerDevice}` |

- **Checked when the file loads.** For each activated definition, each needed slot must be among the body's `slots`, with a kind that is a subclass of the one needed. Otherwise the file is refused: `capability 'hand_signs' needs a camera; embodiment 'laptop' fills no such slot`.
- **Given at build.** `from_definition` asks `context.device("microphone", MicrophoneDevice)` and passes the device to the constructor. A slot left empty by a device that failed to open raises there, which costs that capability only, with its banner line.
- **From code, the constructor takes the device**: `HearingCapability(engine_config, microphone=body.device("microphone", MicrophoneDevice))`, `HandSignsCapability(camera_device, settings)`. `mic_error` is no longer an argument: it is the device's `error`.
- **`ParseContext.body` keeps `name` and gains `slots`; `audio_source` goes.** `hearing`'s settings are still asr-engine's block without `audio_source`, refused there since the microphone is the body's; nothing is added to them at load.
- **A capability that can do without a device** declares no need for it and looks it up itself, `context.embodiment.devices.get("plotter")`.
- **A capability written for a body type needs the body, not a slot.** Its class declares `embodiment`, it takes the body with `context.embodiment_of(kind)`, and it is added to that body ([capability.md](capability.md), "Capabilities bound to a body"). It may declare slots as well.

**An external agent needs slots too**, read from its settings (`needs`), and does the job of capability types (`stands_for`): checked when the file loads the same way ([external-agent.md](external-agent.md), "The config").

## `speech`

```json
"speech": {
  "type": "speech",
  "config": {
    "module": {
      "type": "phonon",
      "voice": "Miles"
    }
  }
}
```

- **Its `config` is tts-engine's `engine` block, verbatim, without `player`**, which is refused there: the speaker is the body's, as the microphone is for `hearing`.
- **`SpeechCapability(engine_config, *, speaker, name="speech")`** builds the `TTSEngine` over the speaker: with `speaker.sink` when the device has one, then `speaker.bind_rate(engine.sample_rate)`; else on `speaker.output_device`. Its `output` is its `say`, which streams the `<say>` tag's cleaned body to the engine ([embodiment.md](embodiment.md), "The voice is the `speech` capability's `output`", unchanged). Its instructions are "How you speak", saying `speaker.played`. Its effect is its first sound: through the engine's own player, the moment it started the device plus the latency the device reports; through the speaker's sink, the first audio queued there plus `speaker.output_latency`. It keeps the engine as `engine` and takes an `engine_factory`, which a test replaces.
- **An engine that cannot be built costs `speech` only**, like any definition: one banner line, `speech: <why>`. The page then provides its text-only `say`, so the tag is still taught and the replies are read on the page ([capability.md](capability.md), "`page`"). The same holds for a robot's own `speech` ([embodiment.md](embodiment.md)).
- **The robot's `speech` is `RobotSpeechCapability`**, in the `reachy` package, over the bridge's `say`. A NAOqi robot's is its own too, over NAOqi's text-to-speech ([naoqi-embodiment.md](naoqi-embodiment.md), "The voice"). All share `speaking_prompt_section(played)`.
- **Declared by entry point** next to `hearing` and `hand_signs`.

A computer that speaks then activates nothing of its body and three definitions:

```json
"activated": {
  "embodiment": {
    "name": "laptop",
    "devices": [
      "microphone",
      "speaker",
      "camera"
    ],
    "capabilities": []
  },
  "capabilities": [
    "speech",
    "hearing",
    "hand_signs"
  ]
}
```

A file with `wica` alone is still the computer with nothing activated: no device, no capability.

## What is active

Three rules, applied when the file loads, to the activated body, and again at each activation while the app runs ([activation.md](activation.md)):

1. **A capability whose needed slot the body does not fill is refused** ("Needs"), when it is activated: with one body per file, activating it is a mistake, so the file says so. Not activated, it is **unavailable**, with the reason.
2. **One capability of a kind.** A definition whose `type` is the name of a capability the body's own list activates is **set aside** at start: checked and built, held ready, and the body's own is the one on. So a file that defines `speech` and activates it next to the robot's own `speech` runs the robot's, and the defined one can be turned on once the robot's is off. The loader keeps the names set aside (`WicaInteractionConfig.set_aside`), and the app logs them. At most one activated definition per type at start; at runtime, activating a second of a kind is refused with a sentence.

3. **A capability written for another body type is refused** when it is activated, unavailable otherwise: `capability 'faces' is for a reachy embodiment; embodiment 'laptop' is a computer` ([capability.md](capability.md), "Capabilities bound to a body").

Rule 3 is applied first, before the definition is parsed, since such a capability's `parse` reads the body's config. Rule 2 is applied before rule 1: a definition set aside is not checked for its needs at start.

Why these now, with one body per run: they are what makes a body switch free of conflicts ("Later"), and they shape what a config and a capability may assume.

## What changes in the other specs

Each of these is edited with this spec and set to `Updated`; one plan builds them all.

| Spec | Change |
|---|---|
| [embodiment.md](embodiment.md) | The `Protocol` becomes the base class above. `mic`, `mic_error`, `camera` leave the member table; devices, `connect` and `disconnect` enter it. A voice that failed to build is unavailable, on any body |
| [capability.md](capability.md) | `needs` on the unit; `BuildContext.device`; `ParseContext.body` without `audio_source`; `speech` moves from each body to the app's capabilities; the embodiment's member table |
| [configuration.md](configuration.md) | Body types by entry point; the computer's config and catalogue; the `speech` type; the rules of "What is active"; the `audio_processing` rule removed; `set_aside` |
| [computer-embodiment.md](computer-embodiment.md) | Devices only: its config, its three device classes, no `say`, no "Without a voice" |
| [audio-processing.md](audio-processing.md) | The coordinator behind the microphone and speaker devices; echo cancellation no longer switched off without a voice |
| [reachy-embodiment.md](reachy-embodiment.md) | Its two devices; `RobotSpeechCapability`; `connect` and `disconnect` |
| [asr-bridge.md](asr-bridge.md) | `hearing` over a `MicrophoneDevice`; the microphone opened by its device at the recognizer's format |
| [gesture-input.md](gesture-input.md) | `hand_signs` over a `CameraDevice` |
| [session.md](session.md) | The table of constructors; the example of an app on the session |
| [app.md](app.md), [project.md](project.md), [testing.md](testing.md), [e2e.md](e2e.md) | The entry point building the body through its class; the embodiments entry-point group, the `speech` entry and the `computer` extra removed; `FakeEmbodiment` as a subclass with fake devices; the end-to-end configs in the new shape |

The docs follow the specs: the configuration reference, the computer guide, and the library guide, which gains "your own device kind" and "your own body".

## Later

Recorded so that nothing here has to be undone.

- ~~**The body switch.**~~ Built: [embodiment-switch.md](embodiment-switch.md); "What is active" now gives a state per body: activated, or suspended with its reason. As it was planned: on a switch, each slot the old body filled is refilled from the new one, and the capabilities bound to it are rebound: `hearing` restarts on the new microphone, `hand_signs` on the new camera, their Commands, entries and prompt sections untouched. The three rules then act at runtime: a capability whose slot the new body leaves empty is suspended and comes back with a body that fills it, the agent told by a one-shot entry; a definition set aside by the new body's own capability is suspended the same way; what the old body holds (`capabilities()`: its own and what was added to it) is deactivated with it and activated with it again, never suspended. The file's checks then run for every body it defines.
- **Devices on a running body**: `add_device` and `remove_device` after `enter()`, with the same rebind.
- **Standalone devices**: a `devices` section in the config, each a `{type, config}` definition of a device type found by entry point, filling a slot of its own name and kept across a body switch. A capability's definition then names the slot a need binds to when it is not the default (`"devices": {"camera": "desk_webcam"}`), which also serves a body with two devices of a kind. The computer's microphone, speaker and webcam are the first candidates: each takes its own block and works without the body, and would then move out of the computer's package.
- **A voice through the computer's own player.** `speech` could always play through the device (`stream_sink`), so that tts-engine opens no audio device and `output_device` goes. Not done: the voice's own player is what was tuned and measured.
- **`speech` on the robot, if a config should give the robot another voice.** The bridge can already play a voice built outside it: `say_stream` takes a synthesizer for each call, and the bridge ships `TTSEngineSynthesizer`, over a tts-engine config. So a speaker device could build the playing side of a voice, `SpeakerDevice.voice(engine_config)`: through the engine's own player or a sink on the computer, as a synthesizer handed to the bridge on the robot, each speaker declaring its own latency measure. The robot would then fill `speaker`, and a `speech` definition would run in it, the robot's own winning when its list activates it (rule 2 of "What is active"). Not checked yet: that a synthesizer handed to `say_stream` keeps the bridge's own behaviour (one utterance at a time, cancellation, the spans the latency view reads), and that voices can be swapped while the robot runs, which the body switch would want.
- **The robot's motors are not a device.** The bridge runs one motion loop that arbitrates between everything moving the robot: presence, breathing and wobbling while it speaks, head tracking, an emotion's recorded move. A motors device handed to a capability would command the motors outside that loop, and the two would fight over the head. So the motors stay behind the robot's own capabilities, `robot_control` and `tracking`. A device becomes worth it when a capability could be written once and run on several bodies: emotions cannot (a library of this robot's own), following a person with the head could, once a second body with a head exists. The kind would then be what such a capability asks of the hardware, a `HeadDevice` with something like `look_at(direction)`, not raw motors, and the robot would implement it through its bridge's motion loop, so the arbitration stays with the body. The same level as the drawing arm's `PlotterDevice`.
- **Devices of two bodies together**: the robot's microphone with the laptop's speaker, say. The computer's echo canceller subtracts what the computer's own speaker plays from the computer's own microphone, and leaves with that body; a mix across bodies has no reference to cancel with. To settle with standalone devices and the switch.
- **Several bodies at once.** One device per slot is the precise form of "one activated body": two bodies filling different slots would not conflict. Not planned.
- **Several implementations of one ability: a reflection, not a design.** A recognizer changed inside `hearing` is a setting, and is covered. A different class that also gives the agent hearing (another pipeline, an engine that hears and speaks by itself) has a type name of its own, so "one capability of a type" does not see that the two give the same thing; today only the World entry they would both register stops the second. One way would be for a capability to say what it provides, apart from its type, the rules and `requires` then comparing that. Whether that is the right notion, or whether something else describes it better, is left open until a second implementation exists.
- **A slot as a World stream.** When capabilities run in their own process, a slot's name becomes the key of a stream and its kind the stream's type; a capability written against a slot changes only where its context gets the device from.

## Testing

- **`tests/test_device.py`**: a device opens and closes to nothing and is healthy.
- **Sharing a microphone** (`tests/test_microphone_device.py`), over a captured source that counts its starts and stops: two listeners each get every chunk, in order, from one start; the first to leave changes nothing for the other, the last stops the capture; one that joins gets what follows; a stalled listener keeps its newest 5 s while the other loses nothing; the second to ask is given the first's format, before either starts; a start that raises leaves the next one able to start; after a body's exit, a new source captures again. `StreamSource`: chunks in order, a stop closing the stream, a stream that raises or ends as `capture_error`, cleared by a restart.
- **Sharing a camera** (`tests/test_camera_device.py`), over a scripted source: two readers, one open; one closing leaves the other its frames, the last closes the source; the rate follows the fastest open reader; a double `close()` counts once.
- **`tests/test_microphone_device.py`**: a microphone leaves its capture to its device. `AudioFormat` refusing an unknown encoding and a rate or a count that is not positive. The mute, over a captured source fed chunk by chunk: chunks pass unchanged; muted, each comes out as silence of the same length, for `linear16` and for `mulaw`, declared by the source or taken from `preferred`; unmuting passes the next chunk; two sources of one device are muted together; a stop then a start feeds again; the declared format is forwarded; a subclass that overrides `source` is refused.
- **`tests/test_camera_device.py`**: a camera has shown nothing by default and leaves its feed to its device. `StreamFeed` over a scripted source: numbered frames published between `open` and `close`, a source with nothing to read never ending it, the source's error forwarded, a feed opened again counting on.
- **`tests/test_speaker_device.py`**: a speaker has no sink by default and refuses to play a stream. `play_stream` over a sink: fed what is given, in order, at its rate, then drained. The cut is in `tests/agents/realtime/test_speaker_cut.py`.
- **`tests/test_layout.py`**: the import rules, `device.py` knowing no kind and a kind no other among them, with the libraries each area may name ([project.md](project.md), "Layout"), and the core, the realtime agent and an empty `Embodiment` imported in a process where asr-engine, tts-engine, vision-modules, `sounddevice`, `soundfile` and `cv2` cannot be.
- **`tests/test_embodiment.py`**: a body's capabilities added and listed in order, a name held twice and a capability written for another body type refused; its slots filled, added and removed; a filled slot refused, an empty one a `KeyError`, both refused once entered; `device(slot, kind)` returning the device, and saying what is missing for an empty slot and for another kind; a client's own kind added and read back; `enter` connects, then opens the devices in order; `exit` closes them in reverse, then disconnects; a device whose `open` raises empties its slot with a `missing` line, the rest up; a `connect` that raises is "no embodiment" and opens nothing; an empty `Embodiment` enters and exits; the default `view()` is the camera's newest frame, mirrored, and empty without a camera.
- **`tests/test_config.py`**: a definition written for another body type refused, naming both types, and one written for the activated type loaded; body types found by entry point, an unknown one refused with the installed ones, one that fails to import refused naming its extra; a need the body does not fill refused, a device not activated included; a device the body type does not have, or named twice, refused; a definition of the type of an activated body capability set aside and not checked for its needs; the computer's old `mic` and `tts` keys refused, each naming the new place.
- **The session's mute** (`tests/test_after_a_switch.py`): with a capability that listens and knows nothing of the mute, muting silences it; muted with one body, what the next one hears is silence from its first chunk, a body kept ready included; a microphone a body adds as it connects is muted; `can_mute` follows the body in use.
- **`tests/app/test_system.py`, `tests/test_session.py`**: the lifecycle over a `FakeEmbodiment` subclass with fake devices: `hearing` reads the microphone device's source, `hand_signs` the camera device's feed, `speech` plays through the speaker device and is the output; a device that failed to open costs the capability that needs it, with its line, and the page's text-only `say` takes over from a `speech` that could not be built.
- Each body's own tests pin its devices against its fakes; each capability's tests build it over a fake device, from code and from a definition.

## Open questions

1. **Muting a microphone that reads a file.** The mute applied only to a live device, since the recognizer read a file itself. With every microphone a device, the mute applies to all of them. Harmless; said here because it changes the page for a file.
2. **The muted source's queue is unbounded.** Settled on 2026-12-25: each listener's queue is bounded ("One capture, several listeners").
3. **Starting muted.** A config key to start the app muted, for a noisy room, is not there; to add if wanted.
