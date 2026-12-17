# The front door: a capability and an embodiment of your own

A front door the agent keeps: it knows whether the door is open, is woken when someone rings, and can open and close it. It runs in the terminal, with no microphone, speaker or camera.

```
uv run python examples/front_door/main.py
```

Press Enter to ring the bell. The agent speaks first: someone is at the door, should it open? Type your answer. It opens only on a yes, and knows the door is open when you later ask it to close it. Ctrl-C quits.

| File | What it holds |
|---|---|
| [capability.py](capability.py) | The capability: a state the agent always knows, an event that wakes it, two Commands, instructions, and a producer that watches the bell |
| [embodiment.py](embodiment.py) | The embodiment: one device of a kind of its own (the bell), and the capability above, which it brings itself, built over that bell |
| [main.py](main.py) | The run: a session with the door as its body, and the terminal to talk through |
| [config.json](config.json) | The agent. It needs `WICA_HF_TOKEN`, as [the templates](../configs/README.md) do. Pass another config file as the first argument |
| [persona.md](persona.md) | The persona the config names |

## The capability

| Part | In the example | What it does |
|---|---|---|
| a state | `door_state` | open or closed, in every prompt: the agent always knows it |
| an event | `door_event` | the bell: a change wakes the agent |
| Commands | `open_door`, `close_door` | what the agent can do; each updates the state |
| instructions | "The front door" | the section of the prompt that ties them |
| a producer | `start`, `watch_bell`, `stop` | the capability's own perception, running while the agent runs |

`FrontDoorCapability(wait_for_ring=…)` takes the bell's driver: any function that blocks until the bell rings.

## The embodiment

The door brings the capability itself, built over its own bell device: whoever runs this embodiment gets the door with it. The capability takes the bell, not the door, so it would run in any other embodiment that has one.

## Read more

- [docs/guides/extending/capability.md](../../docs/guides/extending/capability.md) walks through the capability.
- [docs/guides/extending/embodiment.md](../../docs/guides/extending/embodiment.md) walks through the embodiment and its devices.
- `tests/examples/` runs it on a scripted agent, and `tests-e2e/test_front_door.py` runs the embodiment with a real model.
