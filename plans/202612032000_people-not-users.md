# People, not users

**Status:** Done

Implements the vocabulary in [specs/reachy-embodiment.md](../specs/reachy-embodiment.md) ("People: `PeopleInput`", "The page view", "Persona"), [specs/e2e.md](../specs/e2e.md) (scenarios 4 and 5), [specs/latency-view.md](../specs/latency-view.md) (the `person event` trigger kind), [specs/app.md](../specs/app.md) and [specs/embodiment.md](../specs/embodiment.md): reachy-mini-bridge `55c9373` renamed the confirmed tracks in front of the robot from *users* to **people** (`bridge.people`, `PeopleReport`, `Person`, `PersonDeparture`, the report's `identified` in place of `recognised`), keeping *user* for an identity that would persist across visits. This app named its input with the bridge's word, so it follows: the robot's users become its people, in the code, the World entries the agent reads, the persona, the page and the docs. Nothing changes in behaviour. Leaves every *user* that means someone using the app (the page's "What the user sees", dictation, the voice's docstrings) as it is, and the earlier plans as they were written.

| Before | After |
|---|---|
| `reachy/users.py`, `UsersInput` | `reachy/people.py`, `PeopleInput` |
| `user_event`, `users_in_view`, `tracked_user` (`personal_space` unchanged) | `person_event`, `people_in_view`, `tracked_person` |
| `UserChange`, `UserInView`, `TrackedUser`, their `user` field | `PersonChange`, `PersonInView`, `TrackedPerson`, `person` |
| `start_tracking(user)`, "user 3" in every line | `start_tracking(person)`, "person 3" |
| "## The users around you", the page's "Users" table, `missing` line `Users: …` | "## The people around you", "People", `People: …` |
| the latency trigger kind `user event` | `person event` |

## Scope

- `uv.lock` — reachy-mini-bridge pinned to `55c9373`
- `src/wica_interaction/reachy/people.py` (was `users.py`) — the input, its values, wordings and persona section in the new words, over `bridge.people`
- `src/wica_interaction/reachy/view.py`, `robot_control.py`, `embodiment.py` — `PeopleReport`, the people table, `start_tracking(person)`, the people input
- `src/wica_interaction/latency.py`, `latency_view.py`, `system.py`, `app_ui.py` — the trigger kind and the comments naming the robot's users
- `prompts/reachy.md` — following a person, "The people around you"
- `tests/reachy/` (`test_people.py`, was `test_users.py`; `test_view.py`, `test_robot_control.py`, `test_embodiment.py`, `fakes.py`), `tests/test_latency.py` — the new names
- `tests-e2e/` (`conftest.py`, `scenarios.py`, `test_reachy.py`) — the entries read back, the people scenarios
- `specs/`, `docs/`, `README.md`, `AGENTS.md` — the new words, the project map's row, the spec frontmatter, the bridge's spec renamed to `specs/vision/perception.md`

## Steps

1. `uv lock --upgrade-package reachy-mini-bridge`, `uv sync --dev`.
2. Rename the module and its test (`git mv`), then the names in the robot's code, its tests and the end-to-end tier.
3. Reword the prose of the specs, docs and persona, sweeping the remaining `user` matches by hand and keeping those that mean someone using the app.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`; `git grep -n -i -w -E 'users?'` outside `plans/` and `analysis/` returns only the meanings kept on purpose. The robot's end-to-end job (`uv run pytest tests-e2e/test_reachy.py -rs`, or the CI's dispatch) runs the people scenarios under their new names; it ran green locally in the sim with the viewer (14 passed).
