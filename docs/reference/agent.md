# The agent's surface

What the model sees and can do: the World entries it reads, the Commands it can call, the text its persona is given at startup, and how each shows in the page's transcript. This is the page for whoever edits a persona ([../guides/personas.md](../guides/personas.md)) or reads a transcript. The design is [specs/app.md](../../specs/app.md) ("World, Commands, persona") and the embodiment specs it links.

WICA's model is that you do not thread a conversation: you maintain **World state**, and every reasoning step renders the relevant state into the prompt. This app keeps that World deliberately tiny. Everything below comes from a **capability** the config activates ([configuration.md](configuration.md#activated-what-runs)): `hearing`, `hand_signs`, the page's typed text, the body's `speech`, and on the robot `robot_control`, `people` and `tracking`. A capability not activated brings none of its entries, Commands or persona section; turned on while the app runs, it brings them from the agent's next step, and turned off, takes them away ([../guides/turning-capabilities-on-and-off.md](../guides/turning-capabilities-on-and-off.md)). [../architecture.md](../architecture.md) shows how the capabilities, the bodies and the agent fit together.

This page describes WICA's own agent, the default. With the realtime agent the entries, the Commands and the sections are the same ones, given to the server's model in its own way ([below](#with-the-realtime-agent)).

## The World

| Entry | Registered | Holds | Rendered in the prompt as |
|---|---|---|---|
| `speech_input` | with `hearing` ([configuration.md](configuration.md#hearing-speech-in)) | what was just heard: a closed speech segment, written verbatim, an empty passage included | `You hear someone say: "<text>"`; a passage that closed a dictation: `Dictation is over. You heard this complete dictated passage: "<text>"` |
| `typed_input` | always (the page) | a line typed in the page's box; an empty line is ignored | `Someone typed: "<text>"` |
| `hand_gesture_1` … `hand_gesture_<max_hands>` | with `hand_signs` ([configuration.md](configuration.md#hand_signs-hand-signs)) | the gesture just detected on hand `n`: one of `stop`, `like`, `dislike`, `ok`, `one`, `two`, `three`, `four`, `five`, or `None` | `Hand gesture detected on hand {n}: "{sign}".` |
| `person_event` | robot only, with `people` ([../guides/embodiments/reachy-mini.md](../guides/embodiments/reachy-mini.md#the-people-in-front-of-the-robot)) | what just happened to the robot's people, one line per event: a person came into view, or left it. Events a moment apart are written together | `A person came into view: person 3, about 0.7 m away, in front of you.` · the person the head followed, `Person 3, whom your head was following, left your view.` · at start-up, `A person is in view as you start: person 3, …` |
| `people_in_view` | robot only, with `people` | who is in view now, and where. Omitted while detection is not running | `In view: person 3 (about 0.7 m away, in front of you), person 5 (about 1.5 m away, to your left; out of your sight right now).` · `Nobody is in view.` |
| `personal_space` | robot only, with `people`; judged only while the head follows someone, omitted otherwise | which person, if any, is very close, inside the personal space; for 2 s after a change, what just changed | `Person 3 just came into your personal space: they are very close to you (about 0.3 m away).` · `Person 3 just stepped back out of your personal space; nobody is in it now.` · then, settled, `Person 3 is in your personal space, …` · `Nobody is in your personal space.` |
| `tracked_person` | robot only, with `people` | whom the head follows, or that it follows nobody | `Your head is following person 3, as you chose.` · `Your head is following person 3.` · `You chose to follow person 3, who is not in view; your head is waiting for them.` · `You are not following anyone with your head.` |
| `person_event`, `people_in_view`, `tracked_person` | a Nao or a Pepper, with `people` ([../guides/embodiments/naoqi-robot.md](../guides/embodiments/naoqi-robot.md#the-people-in-front-of-the-robot)) | the same three entries as the Reachy Mini's, from NAOqi's people perception and basic awareness; no `personal_space` | `A person came into view: person 3, about 1 m away, in front of you.` · `In view: person 3 (about 1 m away, in front of you).` · `Your head is following person 3, as you chose.` |
| `touch_event` | a Nao or a Pepper, with `touch` | where the robot's head was just touched; presses a moment apart are one touch, and a hand laid on the head (its three sensors down together) is a touch of its own. Wakes the agent | `Someone touched the front of your head.` · `Someone laid a hand on your head, over all three of its sensors at once.` |
| `capability_change` | with `self_setup` ([configuration.md](configuration.md#self_setup-the-agent-turns-its-abilities-on-and-off)) | a capability the person or the app turned on or off; not one the agent turned itself. Wakes the agent | `The person turned hand_signs on.` · `hand_signs was turned off.` |
| `embodiment_change` | with `self_setup`, when the run has several bodies ([../guides/switching-bodies.md](../guides/switching-bodies.md)) | a switch of body the person or the app made; not one the agent made itself. Wakes the agent | `The person switched your body to reachy. Your body is now reachy. On: …` |
| `agent:command:<call_id>` | automatic, one per Command in flight | the Command's state: `running`, then `complete`, `failed` or `cancelled`, with its result | WICA's own rendering of a tracked action |

`speech_input` and `typed_input` trigger a reasoning step on every write, the same text twice included. A hand entry triggers only when a sign is **shown** (`None → stop`, or a direct switch `two → three`); a hand relaxing updates the entry silently. Hand numbers are slots in the order the hands appeared, not left and right ([../guides/hand-signs.md](../guides/hand-signs.md)). `person_event` triggers only on whom the robot attends to: a person arriving (or in view at start-up) while the head follows nobody, and the person the head follows (or the agent pinned) leaving. Every other arrival and departure is not an event at all: it changes only `people_in_view`, so a step woken by something else does not read it as news; a person who was not seen leaving (not looked at for 20 s, or detection stopping) changes only `people_in_view`. `people_in_view`, `personal_space` and `tracked_person` never trigger. A person's number is a track, not an identity: the same person coming back after a break gets a new one. No other embodiment state is mirrored into the World: the robot's motors, its head's pose, the camera frame itself are not entries; the people' state entries are the exception, there so the agent knows whom it may follow in the step where it decides. The robot's entries hold objects (`PersonChange`, `PersonInView`, `PersonalSpace`, `TrackedPerson`): the **World state** panel shows those, the prompt the wording above.

## Inputs are transient

The inputs are **one-shot perceptions**, not standing state: the person *said* or *typed* something, a hand *showed* a sign, a person *came into view*. Two World mechanisms make each observed once and then gone:

- **A TTL on each entry.** `speech_input` and `typed_input` reset to `None` **5 s** after the write that set them, `person_event` **2 s** after, each hand entry **3 s** after its sign landed. That is also how long an input that arrives while the agent is thinking waits to be answered: the agent answers it once it is free, unless the reset came first. The reset never triggers a step; the step the input triggered observes it well within the window.
- **`None` renders nothing.** An entry holding `None` is omitted from the prompt entirely, envelope included. There is no "the person has not said anything" line and no "hand 1 shows no sign" line: a step carries a `speech_input` block only in the step the utterance triggered, and a hand block only while that hand's sign is live.

History keeps what was observed, as each step's own snapshot, so the model still sees earlier utterances and signs in context, just not as current. Two consequences are accepted by design: an utterance that arrives while a step is in flight is answered by the step after only if that step starts within 5 s, and a sign the person keeps holding reads as no sign after 3 s, until the hand changes ([../guides/limits.md](../guides/limits.md)).

## The Commands

Every Command is non-raising: it returns a readable string, success or failure, so the model always learns what happened.

The voice, `say`, is WICA's **output Command**, and the model does not call it: it writes what it wants heard inside a `<say>…</say>` tag in its response, and WICA hands the tag's text to the voice as it is written, so speech starts on the first words, once WICA has checked the first 80 characters for garbled text. Text outside the tag is private reasoning, never heard. A response with no tag at all is spoken whole. Each tag is tracked like a Command (`running` while it plays), and a response that speaks cuts off speech still playing from an earlier one. The end of the speech does not wake the agent unless the model left a `<next>` note in the same response. To do nothing, the model writes `<noop/>`.

**Every body** (the voice is `speech`'s: the one a config defines on the computer, the robot's own; the dictation pair is `hearing`'s):

| Command | What the model reads | Replies |
|---|---|---|
| `<say>…</say>` (the output Command) | computer: *"Your voice: spoken aloud to the person, through the computer's speakers."* Robot: *"Your voice: spoken aloud to the person, out of the robot's speaker."* Without `speech`, the page's: *"Your replies to the user: shown as text on their screen. Nothing is spoken aloud."* In WICA's primer, which teaches the tag | `"OK"` once the utterance has finished playing, so the output stays `running` for the real duration of the speech (at once, on the page); `"TTS error: text must not be empty"` for an empty tag; `"TTS error: <why>"` when the voice failed to build or to synthesize |
| `start_dictation(segmentation_mode=None)` | *"Switch speech capture to dictation mode for one longer passage. … The reply tells you what ends the passage (a pause, or a word the user says). Dictation ends automatically after that one passage."* | `"Dictation started (<mode> mode): <how it ends>"`, naming the config's trigger words in `trigger_word` mode; `"Could not start dictation: <why>"` when the engine refuses (not running, already dictating, unknown mode). Only registered when `hearing` built ([../guides/dictation.md](../guides/dictation.md)) |
| `stop_dictation()` | revert to conversation without waiting for the passage to close | a readable string either way; the page's **Stop dictation** button calls the same thing |
| `cancel_command(call_id)` | WICA's own: cancel a running Command or speech by the id of its World entry | a cancelled `say` stops the speech; a cancelled move stops being commanded. Its own completion wakes the agent, which is where the confirmation after a stop is spoken |

**With `self_setup`** (any body):

| Command | What the model reads | Replies |
|---|---|---|
| `activate_capability(name)` | turn on one of your abilities, by its name in the list "Off, ready to turn on" | `"<name> is on: <what it gives>."`; or why not, in one sentence: `"tracking needs people; turn people on first"`, `"speech is on and is a speech too; turn it off first"`, `"<name> is not available: <why>"`, `"<name> is not yours to turn on or off; the person does it on the page"` for a `locked` one |
| `deactivate_capability(name)` | turn off one of your abilities, by its name in the list "On, and you can turn them off" | `"<name> is off"`; or why not: `"page cannot be turned off"`, `"tracking needs people; turn tracking off first"`, `"a dictation is in progress; stop it first"` |
| `switch_embodiment(name)`, with several bodies | switch to another body, by its name in the list "You can switch to"; it lasts as long as the body takes to get ready | `"Your body is now reachy. On: reachy.speech, …, hearing. Suspended: speech (needs a speaker; reachy has none)."`; or why not: `"could not start reachy: <why>"`, `"cannot switch to reachy now: still running: say"`, `"cannot switch to reachy: <problem>"`, `"<name> is not yours to switch to; the person does it on the page"` |

A Command of a capability turned off is gone from the next step; one of its calls still running is cancelled.

**The robot adds**, with `robot_control` the first three and with `tracking` the last two ([specs/reachy-embodiment.md](../../specs/reachy-embodiment.md), "`RobotControl`"):

| Command | What the model reads | Replies |
|---|---|---|
| `play_emotion(name)` | play a short recorded motion; when the emotion library was read at startup, the description lists the valid names | a short confirmation; `"Can't do that: the motors are off. Call set_motors_state('enabled') first."` when the motors are not enabled; `"play_emotion failed: <why>"` followed by `Valid names: …` for an unknown name |
| `get_motors_state()` | report `enabled`, `disabled` or `gravity_compensation`; the description says to assume enabled and read back only after a move reported them off | the state |
| `set_motors_state(state)` | set `"enabled"`, `"disabled"` or `"gravity_compensation"`; the description says to call it only to recover after a move reported the motors off, or to rest | the state read back; `"set_motors_state failed: <why>"` for an unknown state |
| `start_tracking(person=None)` | follow a person with the head, to show whom the robot pays attention to; a number from `people_in_view` follows that person only, none follows whoever is in front | `"OK — your head now follows person <n>."` or `"… whoever is in front of you."`; `"Can't follow person <n>: they are not in view."` when they left meanwhile |
| `stop_tracking()` | stop following; the head goes back to its idle movement | `"OK — your head no longer follows anyone."` |

**A Nao or a Pepper adds**, with `robot_control` all but the last row and with `tracking` the last ([specs/naoqi-embodiment.md](../../specs/naoqi-embodiment.md), "`RobotControl`"):

| Command | What the model reads | Replies |
|---|---|---|
| `wake_up()`, `rest()` | turn the motors on (they are off at start), or settle into a crouch and turn them off | a short confirmation |
| `stand_up()`, `sit_down()` | change posture; the motors must be on. `sit_down` only on a robot that has a sitting posture: a Nao, not a Pepper | a short confirmation; `"Can't do that: the motors are off. Call wake_up first."`; `"<verb> failed: <why>"` |
| `set_eyes_color(color)` | white, red, green, blue, yellow, magenta or cyan; no motors needed | a confirmation, or the valid colours |
| `play_reaction(name)`, `dance(name)`, `body_action(name)`, `run_app(name)` | each registered only when the robot has some installed, its description listing the valid names; an app takes the robot over until it ends or is cancelled | a confirmation once played to its end; the motors message; the valid names for an unknown one; `"Can't do that now: <what plays> … Cancel what runs with cancel_command, or try again in a later turn, once it has ended."` while something plays alone |
| `start_tracking(person=None)`, `stop_tracking()` | follow a person with the head through NAOqi's basic awareness; a number from `people_in_view` holds the head on that person | `"OK — your head now follows person <n>."`; `"Can't follow person <n>: they are not in view."` |

Its voice is the robot's own, its `speech` capability: *"Your voice: spoken aloud to the person, in the robot's own voice."* While something plays alone it answers `"Not said: <what plays> is playing and runs alone. …"`, and nothing is spoken.

**Playing alone.** The catalog items the body's `bridge.exclusive` block names (an app, say) play alone: while one plays, every Command that speaks or moves answers why it cannot, without reaching the robot, and the microphone hears nothing; the agent can only wait for it or cancel it with `cancel_command`. Started while the robot speaks or moves, the item itself is refused the same way. "What you can play" marks such items `(plays alone)`. Nothing plays alone by default ([guides/embodiments/naoqi-robot.md](../guides/embodiments/naoqi-robot.md#what-plays-alone)).

The computer registers no action Command: it has nothing to act with beyond speaking. There is no `list_emotions`: the names are given to the model up front, in `robot_control`'s section and in the tool description. Presence, breathing and wobbling are the bridge's, not the agent's; no Command touches them. Following a person is the agent's choice of *whom*; where the head aims while it follows is the bridge's. The tracking pair collides with nothing: it may go in one turn with speech or an emotion.

## The persona: what is appended at startup

The system prompt the model reads is composed once, before the agent starts, in this order:

1. **The persona file** named by `persona_file` ([configuration.md](configuration.md#persona_file-who-the-agent-is)), verbatim: `prompts/computer.md`, `prompts/reachy.md` or `prompts/naoqi.md`.
2. **Each activated capability's section**, the body's first, in the order of `activated` ([configuration.md](configuration.md#activated-what-runs)); the templates give, on the robot in this order, and on the computer with "How you speak" first since its `speech` is the first definition activated:
   - **"How you speak"** (`speech`): what is said is heard, not read, played through the computer's speakers or out of the robot's speaker; short replies in plain spoken language, numbers spelled out. It does not name the `<say>` tag: WICA's primer (4, below) teaches that.
   - **"How you move"** (the robot's `robot_control`): emotions kept for a real moment, the motors assumed on, no narrating; then **"Your emotions"**, every emotion the robot's library holds, read once from the bridge when the session opened. When the library could not be read, "Your emotions" is absent and the banner says `Robot: emotions unavailable`.
   - **"The people around you"** (`people`): what the four people entries say, that a number is never said aloud, that arrivals and departures may be met or let pass.
   - **"Following a person"** (`tracking`): how to follow someone with `start_tracking` and `stop_tracking`, whom, and when to stop.
   - **On a Nao or a Pepper**, the body's sections are its own: **"How you speak"** (`speech`) adds that the robot hears nothing while it speaks, when its microphone is the one listening; `robot_control` gives **"Your body"** (which robot this is, read from the robot; absent when it does not say), **"How you move"** (the motors off at start, the postures, when to play something) and **"What you can play"** (the reactions, dances, movements and apps the robot has installed, by name, those that play alone marked); `people` and `tracking` give the same two headings as above; **"Touch"** (`touch`) says what it feels on its head. What a touch means is in the persona file, `prompts/naoqi.md`: a hand laid on the head usually means stop, read in context.
   - **"Dictation"** (`hearing`): when to call `start_dictation`, that its reply says how the passage ends, and what an empty passage means.
   - **"Hand signs"** (`hand_signs`): a camera detects hand gestures, the nine signs, that a sign state says a gesture was *just detected*, not by whom, and disappears a moment later, that hand numbers are not left and right, and the one instruction the vocabulary carries: on `stop`, cancel every running Command and start nothing new, then confirm out loud in the next turn. What `like`, `ok` or a count means is left to the agent on purpose.
3. **The page's sections**, last: **"Typed text"** (a person may type instead of speaking), and, while no `speech` is on, **"Your replies are shown as text"**, which comes and goes with the voice.

With `self_setup` activated, its section **"What you can turn on and off"** sits in the order of `activated` like the others: the rule (turn one on when the person asks for what it gives, do not turn one off unless asked), then what is on and what is ready, by name and description. It is rewritten after each change; a capability turned on adds its section after the others, one turned off takes its section away.
4. **WICA's runtime primer**, appended by the framework: how to read the observations, that Commands run asynchronously and all the calls of one response run at once, that the person is addressed by writing a `<say>` tag (with the voice's description) and that text outside it is private, that `<noop/>` declines to react, and that a `<next>` note asks for another turn once the speech has been heard.

Two and three come with the capabilities rather than the file, so a persona never describes a voice it does not have, hands it cannot see, people it cannot see, emotions it cannot play or a dictation it cannot take, and the same file serves with and without them. The dictation reply plays the same role for how a passage ends: the mode is the config's, so `start_dictation`'s reply tells the model, not the section ([../guides/personas.md](../guides/personas.md#what-not-to-write)).

## With the realtime agent

When the config names the `realtime` agent ([../guides/realtime-agent.md](../guides/realtime-agent.md)), the model is the server's and the same surface reaches it differently:

| | WICA's own agent | The realtime agent |
|---|---|---|
| The persona and the capabilities' sections | the system prompt | the session's instructions |
| The World | rendered into the prompt of each step | the standing entries in the instructions, a change sent as an event |
| What the person says | `speech_input`, from `hearing` | heard by the server from the body's microphone; written to `speech_input` for the page, out of the prompt |
| Commands | called by the model as tools | the session's tools |
| Speaking | a `<say>` tag, handed to the voice | the server's reply: its audio on the body's speaker, or its text handed to the voice |
| Dictation | `hearing`'s Commands | not available: `hearing` is not activated |

## What the transcript shows

The **Conversation** panel is WICA's transcript component, with one app-owned hook that names things the way a person reads them. The same hook labels the **Reaction** panel, so transcript items and reaction labels agree.

| In the prompt | In the transcript |
|---|---|
| a `speech_input` write | an input item `🗣️ "<text>"` |
| a `typed_input` write | an input item `⌨️ "<text>"` |
| a `hand_gesture_<n>` sign | an input item `✋ hand <n>: <sign>` |
| a `person_event` | an input item `👤 <the event>` |
| a `personal_space` change | an input item `📏 <who is in the personal space>` |
| a reaction whose prompt carried `people_in_view` or `tracked_person` | labelled `👥 <who is in view>` or `🎯 <whom the head follows>` in the Reaction panel |
| a reasoning step | a collapsible **💬 reaction** holding the step's outputs, labelled by channel |
| a `<say>` tag | **🗣️ say**, with the spoken text as the body: what the person heard |
| the model's text outside the tag | **💭 private text**: private reasoning, never heard |
| any other Command | **🦾** with its name and arguments |
| a `<noop/>` response | **🚫 noop** |

Every Command item shows its **execution state live**: a spinner while it runs, then ✅ complete, ❌ failed or ⏹ cancelled, with its result and duration. A `say` is therefore visibly in flight for the real duration of the speech, which is how the one-step-at-a-time rule reads on the page: a new utterance that arrives while a reaction is still spinning is the one that gets dropped ([../guides/limits.md](../guides/limits.md#one-reasoning-step-at-a-time)). The **World state** and **Reaction** panels, behind the **Show debug panels** toggle, show the raw entries and the exact prompt of every step.
