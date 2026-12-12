# Using WICA Interaction as a library

WICA Interaction is an app, and also a library: another program can take its bodies and its capabilities, put them around a WICA agent, and show its own page. This page is for whoever writes such a program. The design, with every guarantee, is [specs/session.md](../../specs/session.md).

## The pieces

| Piece | What it is | Where |
|---|---|---|
| A body | `ComputerEmbodiment` or `ReachyEmbodiment`, built from its config: the mic, the camera, what the page shows of it, and the capabilities it provides (its voice; on the robot, its emotions, the people it sees, following them) | `wica_interaction.computer`, `wica_interaction.reachy` |
| A capability | One package of what the agent needs for one thing: World entries, Commands, the instructions that teach them, a producer that feeds the entries | `wica_interaction.capability.Capability` |
| `build_hearing` | Speech in: the recognizer over a mic, `speech_input`, the dictation Commands | `wica_interaction.hearing` |
| `build_hand_signs` | The hand signs a camera sees, one entry per hand | `wica_interaction.hand_signs` |
| `build_page` | Typed text as `typed_input`, and a text-only `say` when nothing else has a voice | `wica_interaction.page` |
| `Session` | The assembly: a body, the capabilities added to it and the agent, on one loop it owns | `wica_interaction.session` |

The session imports no UI. Your program builds its own page and reads what it needs from the session.

## A program in a few lines

```python
from asr_engine.config import ASREngineConfig
from wica.config import WicaConfig

from wica_interaction.computer.config import from_definition
from wica_interaction.computer.embodiment import ComputerEmbodiment
from wica_interaction.hearing import HearingState, build_hearing
from wica_interaction.page import TypedText, build_page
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
session.add(
    build_hearing(
        ASREngineConfig.from_dict(
            {
                "module": {"type": "deepgram"},
                "audio_source": dict(body_config.audio_source),
            }
        ),
        mic=body.mic,
    )
)
session.add(build_page(has_output=session.output is not None))
session.start()
# … your page: session.state(HearingState), session.state(TypedText).submit(text),
#   body.view(), session.wica (its events, its World) …
session.close()
```

- **Order.** Enter the body, build the agent, then add the capabilities. A capability that needs another (`tracking` needs `people`) is added after it.
- **Your own capability.** Write a `Capability` with your entries, Commands and instructions. Build it once the session holds what it needs, such as `session.wica.world` or a Command of the robot's emotions.
- **An entry the model does not need.** Declare it with `include_in_prompt=False`: it is a World entry your parts read and write, and it never reaches the prompt.
- **What can fail.** A body that cannot be entered, an agent whose key is unset, a capability whose Command name is already taken: each is one line in `session.missing`, and the rest comes up. Show those lines on your page.
- **Hand signs.** Call `preload_mediapipe()` and `preload_transformers()` from `wica_interaction.gesture_input` before entering a robot, as the app does.

## Changing what the agent has while it runs

`add` works on a running session too: a capability added after `start()` is in the agent's next step. Taking one away is not offered yet.
