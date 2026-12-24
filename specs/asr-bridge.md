---
code:
  - src/wica_interaction/capabilities/hearing/asr_bridge.py
  - src/wica_interaction/capabilities/hearing/mic.py
  - src/wica_interaction/capabilities/hearing/capability.py
tests:
  - tests/capabilities/hearing/test_asr_bridge.py
  - tests/capabilities/hearing/test_mic.py
  - tests/capabilities/hearing/test_hearing.py
---

# ASR bridge

**Status:** Implemented

## Purpose

The **speech-in** half of the app: it owns the live `ASREngine` (`asr-engine/specs/engine.md`) — fed the source of the body's microphone device (the robot's echo-cancelled stream, the computer's processed or raw mic) — turns its stream of speech *segments* into WICA World updates, and exposes the **dictation** control the agent can invoke. It is the one place that knows how ASR segmentation maps onto "a thing the user said", so the rest of the app (the WICA agent, the UI) never touches the ASR engine directly. It is built as the **`hearing` capability** ([capability.md](capability.md)), which owns `speech_input`, the dictation Commands and the "Dictation" section of the persona ("The `hearing` capability", below).

Two consumers read from it:

- **The WICA World** — a *final* segment becomes the `speech_input` the agent reasons over.
- **The Gradio UI** — the *live, growing* segment text and the current ASR status are displayed as they change ([app.md](app.md), "ASR panel").

## The segment → world rule (the core decision)

The ASR engine emits a `SpeechSegment` on **every** change: interim updates while the segment grows (`is_final=False`, `end_reason=None`) and one final emission when it closes (`is_final=True`). The bridge treats the two completely differently:

| Segment | What the bridge does |
|---|---|
| **Interim** (`is_final=False`) | Updates its **live display text** to `segment.transcript`. Does **not** touch the World — the agent is not triggered. |
| **Final** (`is_final=True`) | Calls the injected **`on_final_segment(transcript)`** callback (the `hearing` capability wires it to its `deliver("speech_input", transcript)`, which triggers one reasoning step) and then **clears the live display text** back to `""`. A final that closed a dictation is passed as a **`DictatedPassage`** (below). |

So partial speech is *visible but inert* — it streams into the ASR panel character by character — and only a closed segment reaches the agent, exactly once, as one complete utterance. The World's `speech_input` entry changes once per closed segment, never on interims, so a burst of interim updates cannot wake the agent mid-utterance.

**A passage that closed a dictation is marked.** A final whose `end_reason` is anything but `utterance` (a `trigger_word`, or one of the timeouts) was closed by dictation's segmentation, and the engine has reverted to conversation. The bridge passes it as a `DictatedPassage`: a `str` subclass holding the same text, so the World, the transcript panel and every reader of the text see it unchanged, while the prompt can say the dictation is over and the passage complete ([app.md](app.md), "Inputs are transient"). Without it the passage read like one more sentence: in the end-to-end tier the model met the note with `noop` every time, and, asked what the note said, answered that it was not finished yet ([e2e.md](e2e.md)).

**Every** final fires the callback — including one whose transcript is empty or whitespace (e.g. a `timeout`-mode segment that closes on `initial_silence_timeout` with no speech). The bridge does not filter these: a closed-on-silence segment writes an empty `speech_input`, so the agent can react to the user saying *nothing* after dictation starts. What an empty utterance *means* is the consumer's decision, and the "Dictation" section tells the model.

**The person's speech, for the latency timeline.** An optional `on_speech(started_at, ended_at, partial_at)` is called with the stamps the engine put on each segment's `timing`: on an interim, the start of speech and when its partial transcript was emitted (`ended_at` `None`); on the final, the start and the end (`partial_at` `None`). A segment with no speech stamp (no VAD) reports nothing, and a failing callback is logged, never propagated ([latency-view.md](latency-view.md)).

The `on_final_segment` callback is **injected**, not the World itself, so the bridge is decoupled from WICA and can be unit-tested with a recording callback and a fake engine (no `Wica`, no model).

## The mic is the embodiment's

The `ASREngine` reads from an injected **`audio_source`** (`AudioSource`, `asr-engine/specs/audio-source.md`: a synchronous `start() -> asyncio.Queue[bytes]` / `stop()` the engine drives). The source is the one the body's **microphone device** gives ([device.md](device.md), "Devices"): `hearing` needs the `microphone` slot and asks its `MicrophoneDevice` for `source(preferred)`, `preferred` being the recognizer module's own format.

- the Reachy Mini's device gives a `RobotMicSource` pumping the robot's echo-cancelled 16 kHz stream ([reachy-embodiment.md](reachy-embodiment.md));
- the computer's gives the audio-processing coordinator's `source` when a feature is on ([audio-processing.md](audio-processing.md)), else a capture of the configured input device at `preferred`, a field its `microphone` document sets winning ([computer-embodiment.md](computer-embodiment.md), "The devices").

**A source declares its format.** Each carries an `audio_format` attribute, which the engine takes as its source format and **converts** for an ASR module fed another one (`asr-engine/specs/format-conversion.md`): a 24 kHz module (`openai-realtime-compatible`) runs on either body, and no module has to "match the mic". A plain device is opened at the module's format, so nothing is converted there.

**The source is the body's, not the recognizer's.** The `hearing` settings are asr-engine's `engine` block without `audio_source`, which is refused there, since which microphone is read changes with the body. Nothing is added to them at load: the recognizer never opens a microphone itself, it is always handed the device's source, so the engine is always built with `audio_source.type` `"custom"`. The "no microphone object" case, in which the engine opened the computer's device itself, is gone, and with it `asr_config_for`'s choice between `"input-device"` and `"custom"`.

The `hearing` capability builds the engine over a `MutableMic` wrapping the device's source (next section) and hands the engine to `AsrBridge`. The bridge never sees the source; what it gets is a way to report the source's **capture health** — `mic_error`, a callable returning the microphone device's `error` (`None` while healthy) — because the engine can keep reporting `running` while its stream has died, and the ASR panel must show that.

## Muting the microphone

The person can mute the microphone from the page, talk to someone else in the room, and unmute: nothing said in between reaches the agent ([app.md](app.md), "What the user sees").

Muting acts on the audio, upstream of the recognizer, and touches nothing else. `capabilities/hearing/mic.py` holds a `MutableMic`: an `AudioSource` that wraps another one, and the source the engine is given whenever it listens to a microphone.

- **Unmuted**, each chunk of the wrapped source passes through unchanged.
- **Muted**, each chunk is replaced by silence of the same length, in the same format and at the same rhythm: zero bytes for `linear16`, `0xFF` for `mulaw`. The recognizer keeps receiving a continuous stream, so its connection stays up and unmuting is immediate; it hears a silent room.

The engine, the bridge and the delivery to `speech_input` are the same muted or not, and none of them knows about the mute. `muted` is a plain attribute of the mic, written from the page's thread and read once per chunk. A capability that cannot be muted costs only itself: the others are muted, and it does not start while the person has the microphone muted.

```python
class MutableMic:  # an asr-engine AudioSource
    def __init__(self, inner: AudioSource | None = None) -> None: ...
    def wrap(
        self, source: AudioSource
    ) -> None: ...  # the source to read, before start()

    muted: bool  # False at construction
    encoding: str  # of the chunks, when the wrapped source declares no format

    @property
    def audio_format(self) -> AudioFormat | None: ...  # the wrapped source's
    def start(self) -> asyncio.Queue[bytes]: ...
    def stop(self) -> None: ...
```

**What it wraps.** The microphone device's source: the robot's, the computer's processed one or its plain capture. The source is asked of the device at the recognizer module's own format, which is known only once the engine exists; so the mic is built empty, the engine built over it, and the mic then given the source (`wrap`). A source that declares another format than the engine took (a microphone with a format of its own, a file) has the engine built once more over it, so that it converts. The mute then sits after the echo cancellation, which keeps hearing the real room and stays adapted while muted. Every microphone is muted the same way, a file a test reads included: the page offers the mute whenever `hearing` is there.

**The format is the wrapped source's.** `audio_format` forwards what the wrapped source declares, so the engine converts as before. A source that declares nothing produces the engine's format, and its silence follows `encoding`, set to the engine's by whoever builds the engine.

**What the mute means:**

- **Words are discarded, not held back.** What is said while muted is never recognized; unmuting replays nothing.
- **A sentence cut by the mute ends there.** Silence closes the utterance in progress, and what was said before muting is delivered as usual.
- **A dictation stays open.** The mute does not end a dictation in progress; it only removes audio from it. In `timeout` mode the silence closes the passage as any pause does. In `trigger_word` mode no timer runs, so the passage stays open across the mute, and what is said before and after it arrives as one passage.
- **Only hearing is muted.** Typed text (`typed_input`) still reaches the agent, the agent still speaks, hand signs and the robot's people still wake it.
- **It is the app's, not a browser tab's.** Every open page shows the same state. The app starts unmuted; the mute is not in the config.
- **It is the person's, not one microphone's.** `Session.mute(muted)` keeps the state and gives it to every capability held and to the external agent, through their `mute(muted)`; `hearing` sets its `mic.muted`. While it is on, the session mutes what is turned on, rebound or built again before starting it: no switch of body lets a word through. `Capability.mute` does nothing by default: one that listens to the person implements it ([capability.md](capability.md)).
- **The agent is not told.** A muted person is, to the agent, a silent person: no World entry, no persona line.
- **The voice activity reads "no speech" while muted**, since silence is what the VAD hears. The page says the mic is muted ahead of it, so a mute never reads as a dead microphone.

### The entry is shared

The `speech_input` entry's key, time-to-live and label live in the core (`speech_input.py`), not in `hearing`: an external agent that hears by itself writes the same entry ([realtime-agent.md](realtime-agent.md), "Hearing"). `hearing` keeps its serializer, which knows a dictated passage, and its triggering.

## `AsrBridge`

```python
OnFinalSegment = Callable[[str], None]
MicError = Callable[[], str | None]


class AsrBridge:
    def __init__(
        self,
        engine: ASREngine,
        *,
        on_final_segment: OnFinalSegment,
        mic_error: MicError
        | None = None,  # the embodiment's capture health, for status()
        trigger_words: Sequence[
            str
        ] = (),  # the ASR config's, named in the dictation reply
    ) -> None: ...

    async def start(self) -> None: ...  # engine.start() in utterance mode
    async def stop(self) -> None: ...  # engine.stop()

    # Set as engine.on_speech_segment.
    async def _on_segment(self, segment: SpeechSegment) -> None: ...

    # Live view for the UI.
    @property
    def display_text(self) -> str: ...  # current interim transcript, "" after a final
    def status(
        self,
    ) -> (
        dict
    ): ...  # {"running", "dictating", "segmentation_mode", "capture_error", "vad"}

    # Dictation controls.
    async def start_dictation(self, segmentation_mode: str | None = None) -> str: ...
    async def stop_dictation(self) -> str: ...
```

- The constructor wires `engine.on_speech_segment = self._on_segment`. The engine is built from the `hearing` settings and the embodiment's mic by the `hearing` capability and injected here.
- `start()` starts the engine in its default **`utterance`** mode (the engine always begins there; the app does **not** auto-start dictation — normal conversation is one segment per utterance). The ASR config's `auto_start` / `auto_start_dictation` signals are not honored: this app always starts the engine itself and stays in conversation mode until the agent asks otherwise.
- `status()["vad"]` is the engine's voice activity, read from `engine.vad_state` (asr-engine's VAD gate, "meant to be polled, e.g. by a UI"): `"speech"` while the gate lets audio through to the recognizer, `"silence"` while it holds it back, `"failed_open"` when the VAD failed and everything passes ungated, `None` with no VAD configured — a module that ends utterances itself (a cloud recognizer's own endpointing), so there is no local speech detection to show. Before the first start and once stopped, `"silence"`.
- `display_text` and `status()` are cheap reads the Gradio timer polls; `_on_segment` only mutates in-memory state and calls the callback, so it never blocks the ASR loop.

## Dictation — the agent's command

Dictation lets the user speak a **longer, free-form passage** that shouldn't be chopped into a turn per sentence. It is entered by the agent, on request (e.g. "let me dictate something"), via a WICA Command of the `hearing` capability:

```python
async def start_dictation(segmentation_mode: str | None = None) -> str:
    """Switch speech capture to dictation mode for one longer passage.

    Use when the user wants to dictate free-form text rather than converse in short
    turns. Speech keeps flowing to you as usual, but it is delivered as one passage
    instead of after every sentence. The reply tells you what ends the passage (a pause,
    or a word the user says). Dictation ends automatically after that one passage.
    """
```

Semantics (a thin wrapper over the ASR engine's dictation — `asr-engine/specs/engine.md`, "Dictation"):

- Calls `engine.start_dictation(end_on_final_segment=True, segmentation_mode=segmentation_mode)`. The hard-wired **`end_on_final_segment=True`** is the "reset on segment end" behaviour: the mode swaps to `dictation_default_segmentation_mode` (typically `timeout` or `trigger_word`) for exactly one passage, then the engine reverts to `utterance` once that passage's final segment closes. The agent need not remember to turn it off.
- **Dictation does not change where speech goes.** Segments still flow through `_on_segment`: interims still stream into the ASR panel, and the closed segment still becomes `speech_input`. The *only* difference is segmentation — how long the app waits before closing a segment — so a dictated passage arrives as one big `speech_input`. The agent is still fed and still replies.
- **The reply says how the passage ends** — `"Dictation started (<mode> mode): <how it ends>"`, `<mode>` read back from `engine.segmentation_mode` after the call:

  | Mode | How it ends, as told to the model |
  |---|---|
  | `timeout` | the passage is delivered once the person stops speaking for a few seconds |
  | `trigger_word` | the passage is delivered when the person says one of these words: `"submit"`, `"send"`, … — a pause does **not** end it |
  | `utterance` | the passage is delivered after the person's next sentence |

  This is the one fact the "Dictation" section cannot carry: the mode is the config's `dictation_default_segmentation_mode` (or the call's argument), and the two differ in a way the model must not get wrong — the engine's `trigger_word` mode runs **no timer at all**, so a prompt saying "delivered when they pause" (as the robot persona did, against a `trigger_word` config) describes a passage that never closes that way. Conversation (`utterance`, the always-on mode) is unaffected; only a dictated passage depends on it. The trigger words are the ASR config's `segmentation.trigger_words`, which the engine keeps private: the app passes them to the bridge (`trigger_words=`), and with none given the reply says "the trigger word". **The reply is for the model, not for the person**: neither it nor the "Dictation" section asks the agent to announce how the passage ends — an extra spoken turn before every dictation would break the flow, and the person who chose the mode knows their trigger words. It is there so the model's picture matches the config: what it answers if asked, and what it makes of the passage it then receives (an empty one included).
- **Never raises.** The engine raises `ValueError` on misuse (not running, already dictating, unknown mode); the command catches it and returns `"Could not start dictation: <msg>"`. The same non-raising Command contract `say` follows ([embodiment.md](embodiment.md)).

`stop_dictation()` (`engine.stop_dictation()`, revert to `utterance`) backs the **UI stop button** — a manual hatch to leave dictation without waiting for the passage to close. It is a valid agent command too, but with `end_on_final_segment=True` the common path needs no explicit stop. It catches the engine's `ValueError` (no dictation in progress) and returns a readable string.

## The `hearing` capability

`capabilities/hearing/capability.py` holds `HearingCapability`, the capability a config defines with type `hearing` ([capability.md](capability.md), "Capabilities a config can define"), declared under the `wica_interaction.capabilities` entry point. It is what turns this module's pieces into one capability.

- **`needs`**: `{"microphone": MicrophoneDevice}`, checked against the body's slots when the file loads ([device.md](device.md), "Needs").
- **`parse(settings, context)`**: refuses an `audio_source` key (it is the body's, named in the message) and hands the block to `ASREngineConfig.from_dict`. Errors are asr-engine's `ValueError`s, unchanged.
- **The constructor, `HearingCapability(engine_config, *, microphone, latency=None, engine_factory=…, name="hearing")`**: builds the engine through `engine_factory` over an empty `MutableMic`, asks the `MicrophoneDevice` for its source at the module's format and gives it to the mic, building the engine again when that source declares another format (the real `ASREngine` by default, a fake in tests), and the `AsrBridge` over the engine with the device's `error` as `mic_error`, the configured trigger words and the latency collector's `speech` as `on_speech`; it keeps the bridge as `bridge` and the mutable mic as `mic`. `from_definition(name, settings, context)` calls it with `context.device("microphone", MicrophoneDevice)` and the context's collector; the engine is the real one (a test fakes it with a subclass whose constructor passes its own `engine_factory`). An engine that fails to build (`ValueError`, `ImportError`: a key unset, a module's extra missing) raises, which costs `hearing` only: the banner reads `hearing: <why>`.
- **The capability**:
  - `entries`: `speech_input`, `str`, triggering, `ttl` `SPEECH_INPUT_TTL` (5 s), rendered `You hear someone say: "<text>"`, or the dictated-passage wording for a `DictatedPassage`, and nothing for `None` ([app.md](app.md), "Inputs are transient"); shown in the transcript as `🗣️ "<text>"`;
  - `commands`: `start_dictation`, `stop_dictation`;
  - `instructions`: the "Dictation" section, moved verbatim from the two persona files;
  - `producer`: starts the bridge, whose finals are delivered as `speech_input`, and stops it;
  - its `bridge` and `mic`, which the page's ASR panel and mute button read ([app.md](app.md), "What the user sees");
  - `refuses_deactivation()`: while a dictation runs, `"a dictation is in progress; stop it first"`, so turning hearing off never loses a passage ([activation.md](activation.md), "What `Capability` gains"). Turned off, its producer stops the engine; turned on again, it starts it again.
- **Without a body** there is no microphone, so `hearing` is not built, and nothing else is said: the banner already names the body's failure. A microphone device that failed to open leaves its slot empty: `hearing` is not built either, with its own banner line.

### Changing body

`HearingCapability.rebind` asks the new body's microphone for a source at the recognizer's format and gives it to the same mutable mic, the mute kept; when the source declares another format, the engine is built again behind the same `AsrBridge` (`replace_engine`), whose dictation Commands stay the same ([embodiment-switch.md](embodiment-switch.md), "Rebinding a capability").

## Status for the UI

`status()` composes the engine's own accessors — `engine.status()["running"]`, `engine.dictating`, `engine.segmentation_mode` — plus `capture_error` (the `mic_error()` result, or `None` when the bridge was given no callable) into one dict the ASR panel renders, so a user sees at a glance whether ASR is live, whether it is in dictation mode, and whether capture has stalled even though the engine still says `running` ([app.md](app.md)).

## Testing

Drive `AsrBridge` against a fake `ASREngine` (no audio, no network) that lets a test push `SpeechSegment`s through `_on_segment`:

- An interim segment updates `display_text` and does **not** call `on_final_segment`.
- A final segment calls `on_final_segment` once with its `transcript`, then `display_text` is `""`; an empty final still fires.
- A final closed by dictation (`trigger_word`, a timeout) arrives as a `DictatedPassage` with the same text; a conversational final stays a plain string.
- A sequence interim→interim→final yields exactly one `on_final_segment` call, with the final text.
- `start_dictation()` calls the engine with `end_on_final_segment=True` and the resolved mode; `status()` reflects `dictating` / `segmentation_mode` from the (fake) engine.
- The reply per mode: `timeout` speaks of the person stopping and asks for no word; `trigger_word` names the injected words and rules out a pause; with no mode passed it describes the mode the engine resolved.
- `status()["capture_error"]` is whatever the injected `mic_error` returns at that moment, and `None` without one.

`MutableMic` is driven over a fake source fed chunk by chunk (`tests/capabilities/hearing/test_mic.py`): chunks pass through unchanged; muted, each comes out as silence of the same length, for `linear16` and for `mulaw`; unmuting passes the next chunk through; a stop then a start feeds again; the wrapped source's declared format is forwarded; a file's source is muted like a device's.

The `hearing` type (`tests/capabilities/hearing/test_hearing.py`): `parse` refuses an `audio_source`; `from_definition` over a `FakeEmbodiment` asks its microphone device for a source at the module's format and hands the engine factory a `MutableMic` over it, the engine told `custom`; an empty `microphone` slot raises; a final reaches `speech_input` once the producer started, with the dictated-passage wording when dictation closed it; the instructions are the "Dictation" section; an engine factory that raises raises from `build`.

The mic sources themselves are tested with their embodiments ([reachy-embodiment.md](reachy-embodiment.md), [audio-processing.md](audio-processing.md)).

## Open questions

1. **Barge-in while the agent is speaking.** *Echo* is handled per embodiment — the XVF3800 on the robot, the audio-processing coordinator on the computer — so this module adds none. What remains deferred is *barge-in*: acting on speech that arrives mid-`say`, which the agent's one-call-at-a-time model drops ([app.md](app.md)).
2. **Choosing the dictation segmentation mode.** Whether the agent should be able to pass `segmentation_mode` (e.g. pick `trigger_word` vs `timeout`) or always use the configured default is left open; the signature allows it, the system prompt can constrain it. Either way the reply describes the mode actually in force, so the choice no longer has to match any prompt text.
3. **Starting muted.** A config key to start the app muted, for a noisy room, is not there; to add if wanted.
4. **The mutable mic's queue is unbounded.** The robot's mic source bounds its queue and drops its oldest chunk when the engine stalls. The mutable mic drains that queue into its own, which has no bound, so a stalled engine now accumulates audio there. The engine drains continuously, reconnects included, so this is a deferral: give the mutable mic the same bound if a stall is ever observed.
