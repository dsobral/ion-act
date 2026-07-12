"""Character Agents -- small, autonomous NPCs scoped by the active beat.

Deliberately *not* a port of ABL (doc 1 Sec. 2.5's "authorial complexity"
cost, doc 2 Sec. 2.3). Each agent knows the shared domain language and,
implicitly, only what the currently active beat's goals expose to it --
mirroring ION-Act's finding that autonomous characters "only needed to
know how to respond to Start and Stop" plus the domain language (Sobral
thesis Sec. 4.8), not the whole plot.

Each agent also carries its own `AgentMemory` (see ion_act/memory.py,
docs/03-memory-model.md) -- the tier-2, per-agent-scoped half of the
two-tier memory model. Reactive rules receive it as their third argument,
so an agent's *own* decision logic can vary based on what it has actually
witnessed (not the full, omniscient `world.events`), whether that logic
is a fixed Python rule today or an LLM prompt later.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from ion_act.beats import BeatGoal
from ion_act.memory import AgentMemory, Sensor, same_location_sensor
from ion_act.world import Event, WorldState

GoalTest = Callable[[WorldState, BeatGoal, AgentMemory], bool]
GoalAction = Callable[[WorldState, BeatGoal, AgentMemory], None]


@dataclass
class ReactiveRule:
    """precondition -> domain action, for one goal `kind` this agent knows
    how to satisfy. Rules are tried in order; the first whose precondition
    holds fires. This is where an agent's *autonomy* actually lives: the
    beat only says *what* dramatic goal to accomplish (its `kind`), the
    rule decides *how*, based on current world/story state and (via the
    third argument) what this specific agent remembers witnessing.
    """

    goal_kind: str
    action: GoalAction
    precondition: Optional[GoalTest] = None

    def matches(self, world: WorldState, goal: BeatGoal, memory: AgentMemory) -> bool:
        if goal.kind != self.goal_kind:
            return False
        if self.precondition is None:
            return True
        return self.precondition(world, goal, memory)


class CharacterAgent:
    """An autonomous NPC. See module docstring."""

    def __init__(
        self,
        entity_id: str,
        rules: list[ReactiveRule] | None = None,
        sensor: Sensor | None = None,
    ) -> None:
        self.entity_id = entity_id
        self.rules: list[ReactiveRule] = list(rules or [])
        self.memory = AgentMemory()
        self.sensor: Sensor = sensor or same_location_sensor(entity_id)

    def add_rule(self, rule: ReactiveRule) -> None:
        self.rules.append(rule)

    def act_on(self, goal: BeatGoal, world: WorldState) -> bool:
        """Attempt to satisfy `goal`. Returns True if something fired.

        If `goal.actor` names a different agent, this agent declines. If
        no reactive rule matches, falls back to literally performing
        `goal.action` (if it names a domain verb) -- the escape hatch for
        beats that are fully scripted and need no per-character variation,
        mirroring ION-Act's "stage manager can directly control
        characters" mode (doc 1 Sec. 3.1.3) alongside full autonomy.
        """
        if goal.actor is not None and goal.actor != self.entity_id:
            return False

        for rule in self.rules:
            if rule.matches(world, goal, self.memory):
                rule.action(world, goal, self.memory)
                return True

        verb = goal.action.get("verb")
        if verb:
            args = {k: v for k, v in goal.action.items() if k != "verb"}
            world.domain_action(verb, self.entity_id, **args)
            return True

        return False


class Cast:
    """A collection of CharacterAgents, invoked once per active beat: each
    of the beat's goals is offered to its named actor (or, if the goal
    doesn't name one, to whichever agent will take it) -- doc 2 Sec. 2.3's
    "scoped by the active beat"."""

    def __init__(self, agents: list[CharacterAgent] | None = None) -> None:
        self.agents: dict[str, CharacterAgent] = {a.entity_id: a for a in (agents or [])}

    def add(self, agent: CharacterAgent) -> None:
        self.agents[agent.entity_id] = agent

    def perform_goals(self, goals: list[BeatGoal], world: WorldState) -> list[BeatGoal]:
        """Run every goal against the cast. Returns the goals nobody
        satisfied, so a beat can decide whether that counts as an abort."""
        unsatisfied: list[BeatGoal] = []
        for goal in goals:
            handled = False
            if goal.actor is not None:
                agent = self.agents.get(goal.actor)
                handled = agent.act_on(goal, world) if agent else False
            else:
                for agent in self.agents.values():
                    if agent.act_on(goal, world):
                        handled = True
                        break
            if not handled:
                unsatisfied.append(goal)
        return unsatisfied

    def witness_turn(self, events: list[Event], world: WorldState) -> None:
        """Applies each agent's sensor to this turn's in-world events,
        appending whatever each agent perceives to its own `AgentMemory`
        (tier 2). Only "domain_action"/"moved" events are eligible --
        drama-manager bookkeeping ("beat_start"/"beat_succeed"/"beat_abort")
        stays tier-1-only, since it isn't something a character could
        plausibly witness in-world. Call once per turn (see main.py)."""
        eligible = [e for e in events if e.kind in ("domain_action", "moved")]
        for agent in self.agents.values():
            for event in eligible:
                if agent.sensor(event, world):
                    agent.memory.remember(event)
