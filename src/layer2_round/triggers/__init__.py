"""Triggers (layer 2, one round at a time): the moments a play could hinge on, extracted with no test and no choice
(designs/triggers_design.md). `round_triggers(track, extras, geo)` -> (triggers, conditions) for one round;
`demo.demo_triggers(path, roster)` for a team's T and CT rounds of one demo, cached; `python -m
src.layer2_round.triggers` prints how often each fired."""
from src.layer2_round.triggers.model import CONDITIONS, SPECS, RoundExtras, Trigger
from src.layer2_round.triggers.round import first_times, round_triggers

__all__ = ["CONDITIONS", "SPECS", "RoundExtras", "Trigger", "first_times", "round_triggers"]
