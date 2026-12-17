# Devices

A device is one piece of hardware of the embodiment that a capability reads or drives. It has a **kind**, which says what it gives, and sits in a **slot**, which is its name in the embodiment.

[Back to the four elements](../architecture.md).

## The three kinds shipped here

A kind is a class, and a slot is a name: an embodiment of yours can add both. These three are what the shipped capabilities ask for.

| Slot | Kind | What it gives | Used by |
|---|---|---|---|
| `microphone` | `MicrophoneDevice` | an audio source | `hearing`, the realtime agent |
| `camera` | `CameraDevice` | the latest frame | `hand_signs` |
| `speaker` | `SpeakerDevice` | somewhere to play sound | `speech`, the realtime agent's audio replies |

## Who fills which slot

| Slot | `computer` | `reachy` | `naoqi` |
|---|---|---|---|
| `microphone` | the local microphone, optionally echo-cancelled | the robot's, echo-cancelled in hardware | the robot's, silent to the recognizer while the robot speaks |
| `camera` | a webcam | the robot's camera | the robot's top camera |
| `speaker` | the local speakers | the robot's speaker | none |

## Why devices exist

A capability asks for a slot and a kind, never for an embodiment. `hand_signs` declares that it needs a `CameraDevice` in the `camera` slot. It gets the webcam on the computer and the robot's camera in a robot, and its code is the same.

That gives one rule, checked when the config file loads: **a capability whose slot the embodiment does not fill is refused**, with a message that names the slot. A `speech` capability from the config is refused on a Nao, which has no `speaker` slot; the robot's own voice is used.

## In the config

A device is on when the `activated` block lists its slot:

```json
"activated": {
  "embodiment": {
    "name": "computer",
    "devices": ["microphone", "speaker", "camera"]
  }
}
```

A slot that is not listed is not opened, and nothing can use it ([reference](../reference/configuration.md#activated-what-runs)).

## A device of your own

A new kind is a subclass of `Device`; an embodiment of yours puts it in a slot, and a capability of yours asks for it ([an embodiment of your own](../guides/extending/embodiment.md#a-kind-of-device-of-your-own)).
