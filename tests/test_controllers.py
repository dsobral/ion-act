"""ion_act/controllers.py -- the unifying Controller abstraction
(docs/10-agent-autonomy-and-narrative-intervention.md): HumanController
(exactly today's read-input/parse mechanism) and AutonomousController (a
character's own reactive rules deciding independent of any beat-assigned
goal).
"""

import pytest

from ion_act.agents import CharacterAgent, ReactiveRule
from ion_act.controllers import (
    AMBIENT_GOAL_KIND,
    AutonomousController,
    HumanController,
    PlayerQuit,
    has_ambient_rules,
)
from ion_act.discourse import DiscourseAct, KeywordDiscourseParser
from ion_act.world import Entity, WorldState


def _scripted(*lines):
    it = iter(lines)
    return lambda: next(it)


# -- HumanController ---------------------------------------------------


def test_human_controller_parses_input_via_the_stories_parser():
    parser = KeywordDiscourseParser({"go": "go"})
    controller = HumanController(_scripted("go drawing_room"), parser)

    act = controller.decide(WorldState())

    assert act == DiscourseAct(kind="go", target="drawing_room")


def test_human_controller_returns_none_for_unrecognized_input():
    parser = KeywordDiscourseParser({"go": "go"})
    controller = HumanController(_scripted("asdf gibberish"), parser)

    assert controller.decide(WorldState()) is None


def test_human_controller_raises_player_quit_on_quit_or_exit():
    parser = KeywordDiscourseParser({})
    for word in ("quit", "exit", "  QUIT  "):
        controller = HumanController(_scripted(word), parser)
        with pytest.raises(PlayerQuit):
            controller.decide(WorldState())


# -- AutonomousController -----------------------------------------------


def _world_with_agent_at(location: str) -> tuple[WorldState, CharacterAgent]:
    world = WorldState()
    world.add_entity(Entity(id="whitfield", type="character", location=location))
    agent = CharacterAgent("whitfield")
    return world, agent


def test_autonomous_controller_does_nothing_when_no_ambient_rule_is_registered():
    world, agent = _world_with_agent_at("drawing_room")
    controller = AutonomousController(agent)

    assert controller.decide(world) is None


def test_autonomous_controller_fires_a_matching_ambient_rule():
    world, agent = _world_with_agent_at("drawing_room")
    agent.add_rule(
        ReactiveRule(
            goal_kind=AMBIENT_GOAL_KIND,
            action=lambda world, goal, memory: DiscourseAct(kind="pace", target=None),
        )
    )
    controller = AutonomousController(agent)

    assert controller.decide(world) == DiscourseAct(kind="pace", target=None)


def test_autonomous_controller_ignores_rules_under_other_goal_kinds():
    """A beat-goal rule (e.g. "deflect") must never be mistaken for an
    ambient one -- only AMBIENT_GOAL_KIND is ever tried here."""
    world, agent = _world_with_agent_at("drawing_room")
    agent.add_rule(
        ReactiveRule(
            goal_kind="deflect",
            action=lambda world, goal, memory: DiscourseAct(kind="should_not_fire"),
        )
    )
    controller = AutonomousController(agent)

    assert controller.decide(world) is None


def test_autonomous_controller_respects_the_rules_own_precondition():
    world, agent = _world_with_agent_at("drawing_room")
    agent.add_rule(
        ReactiveRule(
            goal_kind=AMBIENT_GOAL_KIND,
            action=lambda world, goal, memory: DiscourseAct(kind="pace"),
            precondition=lambda world, goal, memory: world.story.get("tension") >= 5,
        )
    )
    controller = AutonomousController(agent)

    assert controller.decide(world) is None  # tension is 0
    world.story.apply({"tension": 5})
    assert controller.decide(world) == DiscourseAct(kind="pace")


def test_has_ambient_rules_detects_the_reserved_goal_kind():
    agent = CharacterAgent("whitfield")
    assert has_ambient_rules(agent) is False

    agent.add_rule(ReactiveRule(goal_kind=AMBIENT_GOAL_KIND, action=lambda w, g, m: None))
    assert has_ambient_rules(agent) is True
