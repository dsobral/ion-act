"""Controller -- the unifying abstraction for "who decides an action for
this character, this turn" (docs/10-agent-autonomy-and-narrative-intervention.md).

Two implementations:
  - `HumanController` -- exactly today's mechanism (read input, parse via
    the story's DiscourseParser), extracted from main.py's turn loop
    rather than redesigned.
  - `AutonomousController` -- a character's own reactive rules deciding
    whether to act *without* being handed a goal by a beat, the "ambient
    opportunity" this doc's design discussion calls for. Reuses
    `ReactiveRule`/`CharacterAgent` as-is; the only new thing is a second
    dispatch trigger (every turn, unconditionally) alongside the existing
    beat-goal one (`Cast.perform_goals`, only when a beat names the agent).

Deliberately *not* a change to `CharacterAgent.act_on` or beat-goal
dispatch at all -- those keep their exact existing contract (a rule's
`action` mutates `world` directly and its return value is ignored).
Ambient rules follow a *different*, new convention instead, specifically
so an autonomous decision can be validated the same way a human's is
before it touches the world: an ambient `ReactiveRule.action` must
*return* a `DiscourseAct` (or `None`, meaning "decided not to act") rather
than call `world.domain_action(...)` itself. The two conventions never
collide in practice, since a rule is only ever looked up under the goal
kind it was registered for, and `AMBIENT_GOAL_KIND` is reserved -- no
beat ever authors a real goal with that kind.
"""

from __future__ import annotations

from typing import Callable, Protocol

from ion_act.agents import CharacterAgent
from ion_act.beats import BeatGoal
from ion_act.discourse import DiscourseAct, DiscourseParser
from ion_act.world import WorldState

# Reserved goal_kind for ambient/autonomous opportunities -- never a real
# beat-authored goal kind, so it can never collide with beat-goal dispatch
# (Cast.perform_goals never looks up rules under this kind; only
# AutonomousController does).
AMBIENT_GOAL_KIND = "__ambient__"


class PlayerQuit(Exception):
    """Raised by HumanController.decide() when the player types quit/exit
    -- lets every Controller share the same `decide(world) -> DiscourseAct
    | None` signature without a magic sentinel value for "stop the game"."""


class Controller(Protocol):
    def decide(self, world: WorldState) -> DiscourseAct | None: ...


class HumanController:
    """Exactly today's mechanism: read `input_fn()`, parse via the story's
    DiscourseParser. `main.py`'s turn loop used to inline this; now it's
    the same logic, just callable uniformly alongside AutonomousController."""

    QUIT_WORDS = {"quit", "exit"}

    def __init__(self, input_fn: Callable[[], str], parser: DiscourseParser) -> None:
        self.input_fn = input_fn
        self.parser = parser

    def decide(self, world: WorldState) -> DiscourseAct | None:
        text = self.input_fn()
        if text.strip().lower() in self.QUIT_WORDS:
            raise PlayerQuit()
        return self.parser.parse(text)


class AutonomousController:
    """Gives one CharacterAgent an independent, every-turn opportunity to
    act, entirely separate from whether any beat assigned it a goal this
    turn. Tries the agent's own rules registered under AMBIENT_GOAL_KIND;
    if none match (or the agent has none), decides to do nothing -- the
    same "no candidate is normal, not an error" philosophy `next_beat()`
    already uses, not a fallback to any literal action (there isn't one:
    nobody authored this moment, the character is deciding for itself).

    Opt-in per character: a `CharacterAgent` only gets one of these if its
    rules include at least one under AMBIENT_GOAL_KIND (wired by
    `content.py::load_story`); everyone else is unaffected, exactly
    matching how `cast.yaml`/`locations:`/`target_kind` are all opt-in by
    the mere presence of authored content, not a story-level flag.
    """

    def __init__(self, agent: CharacterAgent) -> None:
        self.agent = agent

    def decide(self, world: WorldState) -> DiscourseAct | None:
        goal = BeatGoal(kind=AMBIENT_GOAL_KIND, actor=self.agent.entity_id)
        for rule in self.agent.rules:
            if rule.matches(world, goal, self.agent.memory):
                return rule.action(world, goal, self.agent.memory)  # ambient convention: returns an intent
        return None


def has_ambient_rules(agent: CharacterAgent) -> bool:
    return any(rule.goal_kind == AMBIENT_GOAL_KIND for rule in agent.rules)
