# Using WICA Interaction as a library

WICA Interaction is an app, and also a library: another program can take its bodies and its capabilities, put them around a WICA agent, and show its own page. This page is for whoever writes such a program. The design, with every guarantee, is [specs/session.md](../../specs/session.md).

## The pieces

| Piece | What it is | Import |
|---|---|---|
| A body | `ComputerEmbodiment` or `ReachyEmbodiment`, built from its config: the mic, the camera, what the page shows of it, and the capabilities it provides (its voice; on the robot, its emotions, the people it sees, following them), returned by `capabilities()` | `wica_interaction.embodiments.computer.embodiment`, `wica_interaction.embodiments.reachy.embodiment` |
| `Capability` | One package of what the agent needs for one thing: World entries, Commands, the instructions that teach them, a producer that feeds the entries. Use it directly for a simple one, or subclass it | `wica_interaction.capability` |
| `HearingCapability` | Speech in: the recognizer over a mic, `speech_input`, the dictation Commands; its `bridge` and `mic` for your page | `wica_interaction.capabilities.hearing.capability` |
| `HandSignsCapability` | The hand signs a camera sees, one entry per hand; its `gesture` for your page | `wica_interaction.capabilities.hand_signs.capability` |
| `PageCapability` | Typed text as `typed_input` (`submit`), and a text-only `say` when nothing else has a voice | `wica_interaction.capabilities.page.capability` |
| `Session` | The assembly: a body, the capabilities added to it and the agent, on one loop it owns | `wica_interaction.session` |

Every capability is an object of a `Capability` class: you build one with its constructor, keep it, and read its attributes. The session imports no UI. Your program builds its own page and reads what it needs from the capabilities it holds.

## A program in a few lines

```python
from asr_engine.config import ASREngineConfig
from wica.config import WicaConfig

from wica_interaction.capabilities.hearing.capability import HearingCapability
from wica_interaction.capabilities.page.capability import PageCapability
from wica_interaction.embodiments.computer.config import from_definition
from wica_interaction.embodiments.computer.embodiment import ComputerEmbodiment
from wica_interaction.session import Session

body_config = from_definition(
    "laptop",
    {"tts": {"module": {"type": "phonon", "voice": "Miles"}}},
    capabilities=("speech",),
    path="my-app",
)
body = ComputerEmbodiment(body_config)
session = Session()
session.enter(body)  # False, and a line in session.missing, when it cannot be entered
session.init_agent(WicaConfig.from_dict({...}), persona="You are a friendly host.")
for capability in body.capabilities():
    session.add(capability)
hearing = HearingCapability(
    ASREngineConfig.from_dict(
        {"module": {"type": "deepgram"}, "audio_source": dict(body_config.audio_source)}
    ),
    mic=body.mic,
)
session.add(hearing)
page = PageCapability(has_output=session.output is not None)
session.add(page)
session.start()
# … your page: hearing.bridge.display_text, hearing.mic (the mute), page.submit(text),
#   body.view(), session.wica (its events, its World) …
session.close()
```

- **Order.** Enter the body, build the agent, then add the capabilities. A capability that needs another (`tracking` needs `people`) is added after it.
- **Your own capability.** Subclass `Capability`: build your parts in the constructor, keep them as attributes, and pass your entries, Commands and instructions to `super().__init__`. Build it once the session holds what it needs, such as `session.wica.world` or a Command of the robot's emotions. Name it `…Capability`.
- **Your capability in a config file.** Set `type_name` and implement the classmethods `parse` (check the settings) and `from_definition` (build from them, ending in your constructor), and `prepare` if something must happen on the main thread before the body is entered, then declare the class under the `wica_interaction.capabilities` entry point: WICA Interaction's app can then list it in its config ([../reference/configuration.md](../reference/configuration.md)).
- **A config file.** `WicaInteractionConfig` loads a WICA Interaction config like every config of the family: `from_json_file(path)`, `from_json(text)` or `from_dict(data, base_dir=…)`, from `wica_interaction.config`. If your program has a config of its own, hold this one whole under a `wica_interaction` section next to yours, read your file with `read_config_file`, and load the section with `WicaInteractionConfig.from_dict(document["wica_interaction"], base_dir=<your file's folder>, source="<your file>: wica_interaction")`. It is checked by WICA Interaction's rules and documented by [../reference/configuration.md](../reference/configuration.md).
- **An entry the model does not need.** Declare it with `include_in_prompt=False`: it is a World entry your parts read and write, and it never reaches the prompt.
- **A capability you did not build.** `session.find(PeopleCapability)` returns the first one of that class, such as the robot's people, built by the body.
- **What can fail.** A body that cannot be entered, an agent whose key is unset, a capability whose Command name is already taken: each is one line in `session.missing`, and the rest comes up. Show those lines on your page.
- **Hand signs.** Call `HandSignsCapability.prepare()` before entering a robot, as the app does: it imports the hand models' libraries on the main thread, where they load cleanly.

## Changing what the agent has while it runs

`add` works on a running session too: a capability added after `start()` is in the agent's next step. Taking one away is not offered yet.
