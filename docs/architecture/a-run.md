# A run, from the config file to a reaction

How the four elements come to life: what each block of the config file becomes, the order things start in, and one reaction step by step.

[Back to the four elements](../architecture.md).

## From the file to a session

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../diagrams/config-dark.png">
  <img src="../diagrams/config.png" alt="Each block of the config file and what it becomes: persona_file starts the system prompt; wica is WICA's own agent; agent, optional, is an external agent instead; embodiments is the body with its devices and own capabilities; capabilities are the capabilities; activated picks what is built for the run.">
</picture>

The **registry** turns each `type` into a class, from what the installed packages declare. A type of yours is found the same way ([the library guide](../guides/library.md#the-registry-your-types-in-a-config)). Every field of the file is in [the configuration reference](../reference/configuration.md).

## Start-up, in order

1. **The file is loaded and checked**: every type is found, every needed slot is filled, one capability per type.
2. **The embodiment is entered, then started**: it connects and opens its devices, then starts running (a robot's bridge, its streams and behaviours).
3. **The agent is built** with the persona and an empty World.
4. **Each capability is added**: the embodiment's own, then the file's, then the page. Its entries, Commands, prompt section and voice are wired at once.
5. **The session starts**: the agent, then each capability's producer.

Anything that fails costs one line in the page's banner, and what does not depend on it still comes up ([troubleshooting](../guides/troubleshooting.md)).

## One reaction, end to end

The person asks a Reachy Mini to show it is happy. Nothing in this path is specific to the robot except `robot_control`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../diagrams/reaction-dark.png">
  <img src="../diagrams/reaction.png" alt="One reaction in eleven steps: the person speaks, the microphone gives audio to hearing, hearing writes speech_input into the World once the sentence ends, the change wakes the model, the model calls play_emotion, the move plays, the Command completes, the completion wakes the model again, it calls say, the voice plays, and the person sees the move then hears the reply.">
</picture>

The latency view measures this path, from the end of the person's input to the first sound or the first movement ([latency](../guides/latency.md)). The same reaction with the realtime agent is on [the agents page](agents.md#the-realtime-agent).
