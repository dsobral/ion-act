"""Phase 2 deliverable: given a fixed beat, an NPC agent autonomously
picks and executes a domain action satisfying that beat's goal."""

from ion_act.agents import CharacterAgent, Cast, ReactiveRule
from ion_act.beats import BeatGoal
from ion_act.world import WorldState


def test_agent_falls_back_to_the_goals_literal_scripted_action():
    world = WorldState()
    agent = CharacterAgent("colonel_whitfield")
    goal = BeatGoal(kind="deflect", actor="colonel_whitfield", action={"verb": "Speak", "line": "alibi"})

    handled = agent.act_on(goal, world)

    assert handled is True
    assert world.events[-1].kind == "domain_action"
    assert world.events[-1].payload["verb"] == "Speak"
    assert world.events[-1].entity_id == "colonel_whitfield"


def test_agent_autonomously_chooses_between_reactive_rules_based_on_world_state():
    """The point of a reactive rule (vs. a scripted goal.action): the same
    goal *kind* can be satisfied differently depending on story state,
    without the beat itself having to know which will happen."""
    world = WorldState()
    world.story.apply({"suspicion_delacroix": 0})

    calm_alibi = ReactiveRule(
        goal_kind="deflect",
        precondition=lambda w, g, m: w.story.get("suspicion_delacroix") < 2,
        action=lambda w, g, m: w.domain_action("Speak", "miss_delacroix", line="calm_alibi"),
    )
    defensive_alibi = ReactiveRule(
        goal_kind="deflect",
        precondition=lambda w, g, m: w.story.get("suspicion_delacroix") >= 2,
        action=lambda w, g, m: w.domain_action("Speak", "miss_delacroix", line="defensive_alibi"),
    )
    agent = CharacterAgent("miss_delacroix", rules=[calm_alibi, defensive_alibi])
    goal = BeatGoal(kind="deflect", actor="miss_delacroix")

    agent.act_on(goal, world)
    assert world.events[-1].payload["line"] == "calm_alibi"

    world.story.apply({"suspicion_delacroix": 3})
    agent.act_on(goal, world)
    assert world.events[-1].payload["line"] == "defensive_alibi"


def test_agent_declines_a_goal_addressed_to_a_different_actor():
    world = WorldState()
    agent = CharacterAgent("colonel_whitfield")
    goal = BeatGoal(kind="deflect", actor="miss_delacroix", action={"verb": "Speak"})

    handled = agent.act_on(goal, world)

    assert handled is False
    assert world.events == []


def test_cast_dispatches_each_goal_to_its_named_actor_only():
    world = WorldState()
    whitfield = CharacterAgent("colonel_whitfield")
    delacroix = CharacterAgent("miss_delacroix")
    cast = Cast([whitfield, delacroix])

    goals = [
        BeatGoal(kind="deflect", actor="colonel_whitfield", action={"verb": "Speak", "line": "w"}),
        BeatGoal(kind="deflect", actor="miss_delacroix", action={"verb": "Speak", "line": "d"}),
    ]

    unsatisfied = cast.perform_goals(goals, world)

    assert unsatisfied == []
    actors = [e.entity_id for e in world.events]
    assert actors == ["colonel_whitfield", "miss_delacroix"]


def test_cast_reports_goals_nobody_could_satisfy():
    world = WorldState()
    cast = Cast([CharacterAgent("colonel_whitfield")])
    goal = BeatGoal(kind="confess", actor="miss_delacroix")  # no such agent in the cast

    unsatisfied = cast.perform_goals([goal], world)

    assert unsatisfied == [goal]
    assert world.events == []


def test_cast_offers_an_actorless_goal_to_any_agent_that_will_take_it():
    world = WorldState()
    cast = Cast([CharacterAgent("colonel_whitfield"), CharacterAgent("miss_delacroix")])
    goal = BeatGoal(kind="react", actor=None, action={"verb": "Gasp"})

    unsatisfied = cast.perform_goals([goal], world)

    assert unsatisfied == []
    assert world.events[-1].kind == "domain_action"
