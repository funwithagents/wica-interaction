# Architecture: how the pieces fit

WICA Interaction is made of four kinds of pieces: an **agent**, a **body** (an embodiment), the body's **devices**, and **capabilities**. This page shows what each is, how they connect, and how the three bodies and the capabilities written for the robots fit the same picture. It describes what is built. The design, with every guarantee and its rationale, is in the [specs](../specs/_index.md); to write a program on these pieces, read [guides/library.md](guides/library.md).

## The four pieces

| Piece | What it is | Examples |
|---|---|---|
| **Agent** | What reads the World, decides and calls Commands. One per run: WICA's own (a language model called from the app) or an external one | WICA's agent, the `realtime` agent |
| **Embodiment** | The body the agent is in. It owns hardware, fills named device slots, and brings the capabilities only it can provide | `computer`, `reachy`, `naoqi` |
| **Device** | One piece of hardware of a declared kind, in a slot of the body | `microphone`, `camera`, `speaker` |
| **Capability** | Everything the agent needs for one thing, as one package: World entries, Commands, instructions, and what feeds the entries | `hearing`, `speech`, `hand_signs`, `people`, `robot_control`, `page` |

Two rules hold the design together:

- **A capability knows devices, not bodies.** `hearing` asks for a microphone device and works over any body that fills the `microphone` slot. That is why the same recognizer, voice and hand-sign pipeline run on a laptop and in a robot.
- **Everything the agent perceives and does goes through the World and Commands.** A capability writes World entries and offers Commands. It never calls the model, and it knows no other capability.

## The whole picture

A person on one side, the agent on the other. The body's devices carry sound and images. Capabilities turn them into World entries on the way in, and Commands into sound and movement on the way out.

```mermaid
flowchart LR
    person(["A person"])

    subgraph body["Embodiment: the body"]
        mic["microphone device"]
        cam["camera device"]
        spk["speaker device"]
        own["what only this body has:<br/>motors, face detection, touch sensors"]
    end

    subgraph caps["Capabilities"]
        hearing["hearing"]
        signs["hand_signs"]
        speech["speech"]
        bodycaps["the body's own:<br/>robot_control, people, tracking, touch"]
        page["page"]
    end

    subgraph agent["Agent"]
        world[("World")]
        model["the model"]
        commands["Commands"]
    end

    person -- "voice" --> mic --> hearing -- "speech_input" --> world
    person -- "hands" --> cam --> signs -- "hand_gesture_n" --> world
    own <--> bodycaps
    bodycaps -- "person_event, touch_event" --> world
    person -- "typed text" --> page -- "typed_input" --> world
    world -- "a change wakes it" --> model --> commands
    commands -- "say" --> speech --> spk -- "sound" --> person
    commands -- "play_emotion, start_tracking" --> bodycaps
```

What the agent hears, sees and can do is the sum of the capabilities activated for the run, and nothing else. A capability that is not activated brings no entry, no Command and no line of the prompt ([reference/agent.md](reference/agent.md)).

## What a capability packages

A capability is one object. When it is added to the session, each of its parts goes to one place. When it is refused (a name already taken, a device missing), all of them are undone and the rest of the app still comes up.

```mermaid
flowchart LR
    subgraph cap["One capability"]
        entries["World entries"]
        cmds["Commands"]
        output["an output Command: the voice"]
        instr["instructions"]
        guards["response guards"]
        effects["effects"]
        producer["a producer"]
    end

    world[("World")]
    tools["the agent's Commands"]
    out["the agent's output: say"]
    prompt["a section of the system prompt"]
    checks["checks on each response"]
    latency["the latency view"]
    devices["a device, or the body"]

    entries -- "registered in" --> world
    cmds -- "registered as" --> tools
    output -- "set as" --> out
    instr -- "added as" --> prompt
    guards -- "added to" --> checks
    effects -- "declared to" --> latency
    devices -- "read by" --> producer -- "writes its own entries" --> world
```

| Part | Example in `hearing` | Example in the Reachy Mini's `people` |
|---|---|---|
| World entries | `speech_input` | `person_event`, `people_in_view`, `personal_space`, `tracked_person` |
| Commands | `start_dictation`, `stop_dictation` | none |
| Instructions | the "Dictation" section | the "The people around you" section |
| Producer | the recognizer reading the microphone | the bridge's face detection |
| Needs | the `microphone` slot | the Reachy Mini itself |

Every part is optional except a name and a one-line description. A capability with only a Command is valid, and so is one with only instructions.

## Bodies, devices and capabilities

A body fills slots with devices and brings its own capabilities. The capabilities of the app are built over the slots, whatever the body.

| | the computer | the Reachy Mini | a Nao or a Pepper |
|---|---|---|---|
| **`microphone` slot** | the local microphone, optionally echo-cancelled | the robot's, echo-cancelled in hardware | the robot's, silent to the recognizer while the robot speaks |
| **`camera` slot** | a webcam | the robot's camera | the robot's top camera |
| **`speaker` slot** | the local speakers | the robot's speaker | none |
| **Its own capabilities** | none | `speech`, `robot_control`, `people`, `tracking` | `speech`, `robot_control`, `people`, `tracking`, `touch` |
| **Driven through** | the operating system | one `ReachyMiniBridge` | one `NaoqiBridge` |

| Capability | Kind | Needs | Runs on |
|---|---|---|---|
| `hearing` | defined in the config | the `microphone` slot | every body |
| `hand_signs` | defined in the config | the `camera` slot | every body |
| `speech` | defined in the config | the `speaker` slot | the computer (a robot uses its own voice) |
| `page` | always added by the app | nothing | every body |
| a robot's `speech`, `robot_control`, `people`, `tracking`, `touch` | the body's own | that robot | that robot |

Three rules, checked when the config loads, say what is active ([reference/configuration.md](reference/configuration.md#activated-what-runs)):

1. A capability whose slot the body does not fill is refused.
2. One capability of a type: a `speech` definition next to a robot's own `speech` is set aside, and the robot's is used.
3. A capability written for another body type is refused.

### Example: the Reachy Mini

The robot is one body behind one bridge. `hearing` and `hand_signs` are the same objects as on the computer, built over the robot's devices. The four capabilities in the lower box exist only on this body.

```mermaid
flowchart LR
    bridge["ReachyMiniBridge:<br/>the robot or its simulator"]

    subgraph body["ReachyEmbodiment"]
        mic["microphone device"]
        cam["camera device"]
        spk["speaker device"]
        subgraph owncaps["Its own capabilities"]
            rspeech["speech:<br/>the robot's voice"]
            control["robot_control:<br/>emotions, motors"]
            people["people:<br/>who is in view"]
            tracking["tracking:<br/>whom the head follows"]
        end
    end

    subgraph shared["Capabilities from the config"]
        hearing["hearing"]
        signs["hand_signs"]
    end

    agent["Agent:<br/>World, model, Commands"]

    bridge --- mic
    bridge --- cam
    bridge --- spk
    bridge --- owncaps
    mic --> hearing
    cam --> signs
    hearing -- "speech_input" --> agent
    signs -- "hand_gesture_n" --> agent
    people -- "person_event, people_in_view" --> agent
    agent -- "say" --> rspeech
    agent -- "play_emotion, set_motors_state" --> control
    agent -- "start_tracking, stop_tracking" --> tracking
```

A Nao or a Pepper has the same shape over a `NaoqiBridge`: no `speaker` slot, a `touch` capability more, and a `robot_control` whose Commands are that robot's (wake up, stand, sit, the eyes, what the robot has installed). The computer is the same picture with the lower box empty and a `speech` capability from the config over its speaker ([guides/embodiments/](guides/embodiments/computer.md)).

### A capability written for one body

A package of yours can add a capability to a robot without changing the robot's code. The class names the body type it is written for, reads the robot through its bridge, and is held by the body next to the body's own ([guides/library.md](guides/library.md#a-capability-for-one-body)). A capability with no such binding works on any body that fills its slots.

## One agent, of two types

A run has exactly one agent. WICA always owns the World and the page's Events. What changes is who thinks, and who hears and speaks.

```mermaid
flowchart TB
    subgraph own["WICA's own agent"]
        direction LR
        mic1["microphone"] --> hearing1["hearing:<br/>a recognizer"] --> world1[("World")]
        world1 --> model1["a language model,<br/>called from the app"]
        model1 --> speech1["speech:<br/>a voice"] --> spk1["speaker"]
    end

    subgraph ext["The realtime agent, an external agent"]
        direction LR
        mic2["microphone"] --> session2["one session on a realtime speech server:<br/>it hears, thinks and may speak"]
        session2 <--> world2[("World")]
        session2 -- "audio replies" --> spk2["speaker"]
        session2 -- "text replies" --> speech2["speech, or the robot's voice"]
    end
```

| | WICA's own agent | The `realtime` agent |
|---|---|---|
| **Named in the config by** | the `wica.agent` block | the `agent` block |
| **Hears through** | the `hearing` capability | the body's `microphone` device, itself: it stands for `hearing` |
| **Speaks through** | `speech`, or the robot's own voice | the server's voice on the body's `speaker`, or `speech` reading its text replies |
| **World, Commands, other capabilities, the page** | the same | the same: the World is rendered into the session's instructions, the Commands are its tools |

An external agent says which devices it needs and which capability types it stands for, and the config is checked against that: a file that activates `hearing` next to the realtime agent is refused ([guides/realtime-agent.md](guides/realtime-agent.md)).

## From the config file to a running session

Each block of the file becomes one kind of object. The registry turns each `type` into a class, from what the installed packages declare.

```mermaid
flowchart LR
    subgraph file["The config file"]
        persona["persona_file"]
        wica["wica"]
        agentblock["agent (optional)"]
        emb["embodiments"]
        capsblock["capabilities"]
        activated["activated"]
    end

    registry["Registry:<br/>a type name to its class"]

    subgraph session["Session"]
        agentobj["the agent"]
        bodyobj["the body and its devices"]
        capobjs["the capabilities"]
        prompt["the system prompt"]
    end

    wica --> agentobj
    agentblock --> registry
    emb --> registry
    capsblock --> registry
    registry --> agentobj
    registry --> bodyobj
    registry --> capobjs
    activated -- "which devices,<br/>which capabilities" --> bodyobj
    activated --> capobjs
    persona --> prompt
    capobjs -- "one section each" --> prompt
```

Start-up, in order. Anything that fails costs one banner line, and what does not depend on it still comes up.

```mermaid
sequenceDiagram
    participant App as the app
    participant Config as config and registry
    participant Body as the body
    participant Session
    participant Agent as the agent
    participant Caps as capabilities

    App->>Config: load the file
    Config-->>App: checked: types found, slots filled, one capability per type
    App->>Body: construct the body the file describes
    App->>Session: enter the body
    Session->>Body: connect, open the devices
    App->>Session: build the agent with the persona
    Session->>Agent: create the World and the agent
    loop the body's own capabilities, then the file's, then the page
        App->>Session: add the capability
        Session->>Agent: entries, Commands, prompt section, output
    end
    App->>Session: start
    Session->>Agent: start
    Session->>Caps: start each producer
```

## One reaction, end to end

The person asks the Reachy Mini to show it is happy. Nothing in this path is specific to the robot except the last capability.

```mermaid
sequenceDiagram
    actor Person
    participant Mic as microphone device
    participant Hearing as hearing
    participant World
    participant Agent as the agent
    participant Control as robot_control
    participant Speech as the robot's speech
    participant Robot as the robot

    Person->>Mic: "Show me you are happy"
    Mic->>Hearing: audio
    Note over Hearing: partial text shows on the page, the agent is not woken
    Hearing->>World: speech_input, once the utterance closes
    World->>Agent: the change starts a reasoning step
    Agent->>Control: play_emotion
    Control->>Robot: the bridge plays the move
    Control-->>World: the Command completes
    World->>Agent: the completion starts the next step
    Agent->>Speech: say
    Speech->>Robot: the robot's speaker
    Robot-->>Person: the move, then the voice
```

The latency view measures this path, from the end of the person's input to the first sound or the first movement ([guides/latency.md](guides/latency.md)).

### The same reaction with the realtime agent

The same request, on a file that names the `realtime` agent with audio replies. No recognizer and no voice run in the app: the session hears the microphone and its audio plays on the robot's speaker. The Command, the World and the page are the ones above.

```mermaid
sequenceDiagram
    actor Person
    participant Mic as microphone device
    participant RT as the realtime agent
    participant Server as the realtime server
    participant World
    participant Control as robot_control
    participant Spk as speaker device

    Person->>Mic: "Show me you are happy"
    Mic->>RT: audio
    RT->>Server: the audio, as it comes
    Note over Server: finds the end of the turn, and answers by itself
    Server-->>RT: the transcript of the person
    RT->>World: speech_input, for the page: it wakes nothing
    Server-->>RT: a tool call, play_emotion
    RT->>Control: the Command runs
    RT->>World: agent:command:c1, running then complete
    RT->>Server: the tool's output, then a request for a reply
    Server-->>RT: the reply, as audio
    RT->>World: agent:command:c2, a running say
    RT->>Spk: the audio, played in real time
    Spk-->>Person: the server's voice
    RT->>World: the say completes when all of it was heard
```

| | What changes with the realtime agent |
|---|---|
| **Who starts a reply** | The server answers speech by itself. For anything else (a hand sign, a person arriving, a Command that ended), the agent sends what happened as an event and asks for a reply, one at a time |
| **What the model reads** | Not the World: the agent turns it into the session's instructions (the persona, the sections, the current situation, what is running) and the Commands into its tools |
| **A reply** | A running `say` in the World, like a Command's call, so it can be cancelled by its id |
| **A cut** | With `barge_in`, the person's voice cuts what is being said. What was not played is dropped, and the server is told how much was heard, so its history holds only that |
| **With text replies** | The reply's text goes to the session's `say` instead of the speaker: the `speech` capability, or the robot's own voice |

The settings and the servers are in [guides/realtime-agent.md](guides/realtime-agent.md).

## The package, by area

The code is laid out as the pieces are. The core imports none of the other areas, and a body, a capability or an external agent imports only the core, so each can be reused, replaced, or shipped by another package.

```mermaid
flowchart TB
    app["app/:<br/>the wica-interaction command and its page"]

    subgraph areas["Found by entry point"]
        direction LR
        embodiments["embodiments/:<br/>computer, reachy, naoqi"]
        capabilities["capabilities/:<br/>hearing, speech, hand_signs, page"]
        agents["agents/:<br/>realtime"]
    end

    core["the core:<br/>Session, Embodiment, Device, Capability, Registry, the config"]
    wica["WICA: the agent, the World, Commands"]

    app --> areas
    app --> core
    embodiments --> core
    capabilities --> core
    agents --> core
    core --> wica
```

| Area | Built on |
|---|---|
| the core | [wica](https://github.com/funwithagents/wica-framework) |
| `capabilities/hearing` | [asr-engine](https://github.com/funwithagents/asr-engine) |
| `capabilities/speech` | [tts-engine](https://github.com/funwithagents/tts-engine) |
| `capabilities/hand_signs` | [vision-modules](https://github.com/funwithagents/vision-modules) |
| `embodiments/reachy` | [reachy-mini-bridge](https://github.com/funwithagents/reachy-mini-bridge) |
| `embodiments/naoqi` | [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge) |

A body, a capability or an external agent of your own is a class in your package, declared as an entry point; a config can then name it by its type ([guides/library.md](guides/library.md#the-registry-your-types-in-a-config)).

## What is fixed for a run

| | Today |
|---|---|
| The body | one per config file, entered at start and left at close |
| The agent | one, chosen by the file |
| The capabilities | the ones the file activates, all at start; one more can be added to a running session from code |
| Not offered yet | taking a capability away while the agent runs, the agent turning one on by itself, moving the agent to another body |
