"""A generic, story-agnostic reactive-rule pattern: "match a condition,
pick a non-repeating line from that condition's pool, say it" -- covers
what `content/tea_for_three/cast.py` originally needed hand-written
Python for. See `docs/05-cast-yaml.md` for the full design rationale,
including a precise account of what this pattern deliberately can't
express (and so still needs a real `cast.py` for).

Loaded from a story's optional `cast.yaml` (see
`content.py::_load_cast_yaml`) instead of Python, reusing the *exact*
same precondition mini-language `beats.yaml` already uses
(`content.py::_compile_precondition`) for each variant group's
`condition`. Dialogue text itself never lives in YAML -- see
`load_lines_file`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ion_act.agents import ReactiveRule
from ion_act.beats import BeatGoal
from ion_act.memory import AgentMemory
from ion_act.world import WorldState

_DELIMITER = "---"


@dataclass
class VariantGroup:
    condition: Callable[[WorldState], bool]
    mood: str
    lines: list[str]


def load_lines_file(path: str | Path) -> list[str]:
    """Parses a plain-text file of dialogue variants, one per block,
    separated by a line containing only `---`. No quoting or escaping of
    any kind is needed -- a line of dialogue is just its own literal
    text, which is the entire point (docs/05-cast-yaml.md's answer to
    "is YAML the right syntax for this").
    """
    text = Path(path).read_text(encoding="utf-8")
    blocks: list[list[str]] = [[]]
    for raw_line in text.splitlines():
        if raw_line.strip() == _DELIMITER:
            blocks.append([])
        else:
            blocks[-1].append(raw_line)
    lines = ["\n".join(block).strip() for block in blocks]
    return [line for line in lines if line]


def make_variant_reactive_rule(
    entity_id: str,
    goal_kind: str,
    verb: str,
    groups: list[VariantGroup],
) -> ReactiveRule:
    """Builds a ReactiveRule that: finds the first `VariantGroup` whose
    condition currently holds, picks a line from it indexed by how many
    times this agent has already used a line from *that specific group*
    (`memory.count(verb, mood=group.mood) % len(group.lines)` -- the same
    non-repeating-phrasing mechanism `cast.py` originally hand-wrote in
    Python), and emits it as a domain_action. Declines (so
    `CharacterAgent.act_on` can fall through to another rule or the
    literal-action fallback) if no group's condition holds.
    """

    def precondition(world: WorldState, goal: BeatGoal, memory: AgentMemory) -> bool:
        return any(group.condition(world) for group in groups)

    def action(world: WorldState, goal: BeatGoal, memory: AgentMemory) -> None:
        for group in groups:
            if not group.condition(world):
                continue
            index = memory.count(verb, mood=group.mood) % len(group.lines)
            # `goal_kind` (e.g. "deflect") rides along as `goal` in the
            # payload -- the *why* behind this line, not just its mood.
            # LLMNarrator surfaces it as situational context for
            # character-dialogue generation (docs/04-llm-plugin.md).
            world.domain_action(verb, entity_id, text=group.lines[index], mood=group.mood, goal=goal_kind)
            return

    return ReactiveRule(goal_kind=goal_kind, action=action, precondition=precondition)
