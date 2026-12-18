# Embodiments

An embodiment is the agent's body: the thing it lives in. The agent has one at a time; a file may hold several, and the agent can be switched from one to another while it talks ([switching bodies](../guides/switching-bodies.md)). It does three things:

- it **holds devices**: a microphone, a camera, a speaker, each in a named slot ([devices](devices.md));
- it **brings its own capabilities**, the ones only this body can provide: a robot's moves, the people it sees ([capabilities](capabilities.md));
- it **connects and disconnects** the hardware, and **starts and stops** running while it is the agent's body: a body made ready for a switch is connected, not started.

[Back to the four elements](../architecture.md).

## The three embodiments shipped here

An embodiment is a class any package can provide. These three are the reference ones.

| | `computer` | `reachy` | `naoqi` |
|---|---|---|---|
| **What it is** | the machine the app runs on | a Reachy Mini, real or simulated | a Nao or a Pepper, real or simulated |
| **Devices** | microphone, camera, speaker | microphone, camera, speaker | microphone, camera |
| **Its own capabilities** | none | `speech`, `robot_control`, `people`, `tracking` | `speech`, `robot_control`, `people`, `tracking`, `touch` |
| **Driven through** | the operating system | one `ReachyMiniBridge` | one `NaoqiBridge` |
| **Guide** | [the computer](../guides/embodiments/computer.md) | [the Reachy Mini](../guides/embodiments/reachy-mini.md) | [the Nao and the Pepper](../guides/embodiments/naoqi-robot.md) |

`hearing` and `hand_signs` are not in this table: they come from the config and run in all three, over the embodiment's microphone and camera.

## Example: the Reachy Mini

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../diagrams/reachy-dark.png">
  <img src="../diagrams/reachy.png" alt="The Reachy Mini as an embodiment: one bridge behind it; its microphone and camera devices feed hearing and hand signs from the config; its speaker plays only the realtime agent's audio replies; its own capabilities speech, robot_control, people and tracking bring the say Command, the emotion and motor Commands, the people entries and the tracking Commands.">
</picture>

The top half is the same as on the computer: `hearing` and `hand_signs` are the same objects, built over the robot's devices instead of the laptop's. The bottom half exists only in this embodiment.

- **The robot speaks with its own voice.** Its `speech` capability is the robot's, so a `speech` defined in the config is held ready, off, while the robot's is on.
- **Its speaker device plays one thing:** the [realtime agent](agents.md)'s audio replies.
- **A Nao or a Pepper has the same shape** over a `NaoqiBridge`: no `speaker` slot, a `touch` capability more, and a `robot_control` whose Commands are that robot's (wake up, stand, sit, the eyes, what the robot has installed).
- **The computer is the top half alone**, with a `speech` capability from the config over its speaker.

## In the config

```json
"embodiments": {
  "reachy": {
    "type": "reachy",
    "config": { }
  }
}
```

The `config` is the embodiment's own document; a robot's is its bridge's config, untouched. The `activated` block then says which of its devices and of its own capabilities are on ([reference](../reference/configuration.md#activated-what-runs)).

## An embodiment of your own

Subclass `Embodiment`, add your devices in its constructor, and open the hardware in `connect`: [an embodiment of your own](../guides/extending/embodiment.md) has a whole example.
