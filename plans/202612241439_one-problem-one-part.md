# One problem turns off one part, whichever step finds it

**Status:** Done

The check at launch ([202612201811_setup-review-fixes.md](202612201811_setup-review-fixes.md)) blocked too much in places and too little in others: a robot's voice with no key blocked the whole robot, a blocked body could refuse the file, an agent's provider nothing knows stopped the app, and a body that failed to start could not be started again properly. This plan applies one rule everywhere ([specs/setup.md](../specs/setup.md), "Decided"): a problem turns off the smallest named part that cannot work without the thing at fault.

## Scope

- `setup.py`: `check_config` before `check_setup`; a `config` that is no object blocks its part; `Member` and `MEMBERS`, a body's own capability checked as a part.
- `embodiments/reachy/`: `speech` a member over the `tts` block; a voice that fails to build at start makes `speech` unavailable.
- `config.py`: a blocked part never refuses the file: what needed it is suspended or unavailable with its reason; a blocked agent's block is not read; `blocked_off`.
- `session.py`, `embodiment_switch.py`: a blocked starting body not held; what the file turns on remembered until a body can run it; what belongs to no body kept on when there is no body to leave; a body's line taken off once it starts; any error in the agent's build caught; a capability whose start fails turned off with what requires it, and able to be turned on again; `agent_down`.
- `app/`: the banner read at each tick, as groups (the agent, the body, the capabilities, the app) over `Session.problems()`, what is not on folded under it; the bodies' section shown for a body that did not start; `--prepare` printing its progress as it comes.
- After a review, what the banner lost or kept too long, and what went off without need:
  - a body that connects and does not start keeps its line, with the last reason; one made ready and not used says so; what a body could not give goes at its next entry;
  - an external agent that failed to start is started when a switch builds it again, with the capabilities left on; its earlier line goes;
  - a start that fails at a switch turns off only what needs that capability, and leaves it off, not paused, with or without `rebind`; a pinned one asks for a restart; a removed one takes its line along; a fallback's prompt section goes with it;
  - a requirement is absent only when nothing on provides it, and a blocked external agent never refuses the file for the job it did; a blocked body does not bring back its blocked voice, and has no line when it is not the starting one;
  - a reason is never empty, and is one line on the page, its Markdown escaped.
- After a second review: an external agent built again is started at every switch, not only the first; the line on an unused second voice goes with a refusal; a body made ready then stopped does not repeat the launch's reason; a paused capability whose start fails when ticked is off; what a caller blocks beside the config is kept.
- After a third review: a capability that could not be built with one body, and is with the next, takes its line off; a persona file that is not UTF-8 text costs the agent (a body's part: that part), in the check and at start, and `check` prints that note; a blocked starting body keeps its own name in the page's heading and the log's first line; three passages of the specs that no longer said what the code does.
- `tests/app/test_problem_table.py`, `tests/test_session.py`, `tests/test_external_agent.py`; specs and docs.

Left out: other launch modes (refusing to start unless everything, or everything turned on, works), an unknown `type` costing only its part, a part that fails after it started (a recognizer retrying a server that rejects its key) showing as not working, and the agent preparing or installing what is missing.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: clean.
- In a browser, on a file with no agent, two capabilities and two parts not turned on wrong: the groups, and the fold staying open across the refreshes.
- The table's rows fail on the code before this plan where it broke the rule.
- `wica-interaction check` on each template.
