# A followed person who left is no longer followed

**Status:** Done

Implements "A person who left is no longer followed" in [specs/naoqi-embodiment.md](../specs/naoqi-embodiment.md) ("People: `PeopleInput`"). On a Pepper, NAOqi went on naming a person it had dropped as the one awareness tracks; the app then took every later arrival for one during a following, and never woke the agent again. Leaves out the engagement mode, which stays `FullyEngaged` once a person the agent chose has left, and the page's head line, which shows what awareness says.

## Scope

- `src/wica_interaction/embodiments/naoqi/people.py`: who is tracked, the order of a report's changes, the `tracked_person` entry
- `tests/embodiments/naoqi/test_people.py`: the cases below
- `specs/naoqi-embodiment.md`: the rule, and its tests

## Steps

1. `_note_tracked` keeps of awareness's people only those present, and those whose departure is not judged yet. `start()` begins with nobody tracked.
2. `_on_people` judges a report's departures before its arrivals.
3. `tracked_person` takes the people report, and names nobody when the one awareness tracks is not in it; with people perception off, it takes awareness at its word.

## Verification

An arrival after the followed person left wakes the agent, awareness still naming them or clearing it late; a departure and an arrival on one report are one event; the standing entry names nobody; a departure missed while stopped silences nothing. Each fails without its change. Then lint, format, type check and the fast tier.
