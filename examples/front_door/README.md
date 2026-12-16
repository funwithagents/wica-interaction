# The front door: a capability of your own

One file, [front_door.py](front_door.py): a capability with every part a capability can have, and a few lines that add it to a session.

| Part | In the example | What it does |
|---|---|---|
| a state | `door_state` | open or closed, in every prompt: the agent always knows it |
| an event | `door_event` | the bell: a change wakes the agent |
| Commands | `open_door`, `close_door` | what the agent can do; each updates the state |
| instructions | "The front door" | the section of the prompt that ties them |
| a producer | `start`, `watch_bell`, `stop` | the capability's own perception, running while the agent runs |

## Run it

```
uv run python examples/front_door/front_door.py
```

It uses [../configs/computer.json](../configs/computer.json): this computer's microphone and speakers, with the key that file needs ([../configs/README.md](../configs/README.md)). Pass another config file as the first argument.

Press Enter to ring. The agent speaks first: someone is at the door, should it open? Answer aloud. It opens only on a yes, and knows the door is open when you later ask it to close it. Ctrl-C quits.

The keyboard stands in for the bell's driver: `FrontDoorCapability(wait_for_ring=…)` takes any function that blocks until the bell rings.

[docs/guides/extending/capability.md](../../docs/guides/extending/capability.md) walks through the file.
