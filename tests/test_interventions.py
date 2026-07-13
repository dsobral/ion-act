"""BeatSequencer's Narrative Manager nudge mechanism
(docs/10-agent-autonomy-and-narrative-intervention.md): Intervention,
apply_interventions(), arc_drift(), and stalled(). An intervention is
*not* a second narrative track -- it's the Manager reaching directly into
world state so an ordinary beat's own precondition becomes newly
satisfiable, applied *before* next_beat() runs. Additive and silent: it
must never compete with, narrate independently of, or change the
bookkeeping of, normal beat selection.
"""

from ion_act.beats import Beat, BeatGoal, BeatSequencer, Intervention, StoryArc, arc_drift, stalled
from ion_act.world import WorldState


def _world() -> WorldState:
    return WorldState()


# -- arc_drift / stalled (plain functions over WorldState) ------------------


def test_arc_drift_is_zero_with_no_authored_arc():
    world = _world()
    assert arc_drift(world, "tension") == 0.0


def test_arc_drift_measures_distance_from_the_ideal_trajectory():
    world = _world()
    world.story_arcs = {"tension": StoryArc(name="tension", initial=0, avg_target=10, beat_max=10)}
    world.beat_count = 5  # halfway: ideal should be 5
    world.story.apply({"tension": 0})  # actual stayed at 0 -- drifted by 5

    assert arc_drift(world, "tension") == 5.0


def test_stalled_is_false_before_enough_beats_have_played():
    world = _world()
    world.beat_count = 2
    world.beat_history = ["b1", "b2"]
    assert stalled(world, "tension", turns=5) is False


def test_stalled_is_true_when_nothing_recent_affected_the_value():
    world = _world()
    world.beat_count = 3
    world.beat_history = ["b1", "b2", "b3"]
    world.beat_effects = {"b1": {"clue": 1}, "b2": {"clue": 1}, "b3": {}}
    assert stalled(world, "tension", turns=3) is True


def test_stalled_is_false_when_a_recent_beat_did_affect_the_value():
    world = _world()
    world.beat_count = 3
    world.beat_history = ["b1", "b2", "b3"]
    world.beat_effects = {"b1": {}, "b2": {"tension": 1}, "b3": {}}
    assert stalled(world, "tension", turns=3) is False


def test_stalled_ignores_an_interventions_own_effect():
    """An intervention firing doesn't itself "un-stall" a value -- only an
    *ordinary* beat's effect does (world.beat_effects only ever covers
    beats, not interventions -- content.load_story() deliberately builds
    it that way)."""
    world = _world()
    world.beat_count = 3
    world.beat_history = ["b1", "b2", "b3"]  # interventions never appear in beat_history at all
    world.beat_effects = {"b1": {}, "b2": {}, "b3": {}}
    world.story.apply({"tension": 5})  # as if an intervention had just nudged it

    assert stalled(world, "tension", turns=3) is True


# -- Intervention / apply_interventions --------------------------------------


def _intervention(id, precondition, **kwargs) -> Intervention:
    return Intervention(id=id, precondition=precondition, **kwargs)


def test_apply_interventions_is_a_no_op_with_none_authored():
    sequencer = BeatSequencer([Beat(id="b1", precondition=lambda w: True, goals=[BeatGoal(kind="x")])])
    assert sequencer.apply_interventions(_world()) == []


def test_a_satisfied_intervention_applies_its_effect_directly():
    world = _world()
    intervention = _intervention("nudge", lambda w: True, effects={"tension": 2})
    sequencer = BeatSequencer([], interventions=[intervention])

    fired = sequencer.apply_interventions(world)

    assert fired == ["nudge"]
    assert world.story.get("tension") == 2


def test_an_unsatisfied_intervention_does_not_fire():
    world = _world()
    intervention = _intervention("nudge", lambda w: False, effects={"tension": 2})
    sequencer = BeatSequencer([], interventions=[intervention])

    assert sequencer.apply_interventions(world) == []
    assert world.story.get("tension") == 0.0


def test_interventions_produce_no_beat_history_or_beats_played():
    world = _world()
    intervention = _intervention("nudge", lambda w: True, effects={"tension": 2})
    sequencer = BeatSequencer([], interventions=[intervention])

    sequencer.apply_interventions(world)

    assert world.beat_history == []
    assert world.beat_count == 0
    assert sequencer.intervention_history == ["nudge"]  # tracked separately


def test_a_non_repeatable_intervention_only_fires_once():
    world = _world()
    intervention = _intervention("nudge", lambda w: True, effects={"tension": 1})
    sequencer = BeatSequencer([], interventions=[intervention])

    assert sequencer.apply_interventions(world) == ["nudge"]
    assert sequencer.apply_interventions(world) == []  # already used, not repeatable
    assert world.story.get("tension") == 1  # didn't apply a second time


def test_a_repeatable_intervention_can_fire_every_turn_its_condition_holds():
    world = _world()
    intervention = _intervention("nudge", lambda w: True, effects={"tension": 1}, repeatable=True)
    sequencer = BeatSequencer([], interventions=[intervention])

    sequencer.apply_interventions(world)
    sequencer.apply_interventions(world)

    assert world.story.get("tension") == 2


def test_multiple_satisfied_interventions_all_fire_in_the_same_pass():
    """Nudges aren't mutually-exclusive narrative choices the way beats
    are -- there's no weighted draw between them, every satisfied one
    just applies."""
    world = _world()
    a = _intervention("a", lambda w: True, effects={"tension": 1})
    b = _intervention("b", lambda w: True, effects={"patience": -1})
    sequencer = BeatSequencer([], interventions=[a, b])

    fired = sequencer.apply_interventions(world)

    assert set(fired) == {"a", "b"}
    assert world.story.get("tension") == 1
    assert world.story.get("patience") == -1


def test_a_denier_is_just_a_negative_effect_on_the_value_a_beat_checks():
    """No separate "denier" mechanism needed: a nudge in the direction
    that makes a beat's own precondition stop holding *is* a denier."""
    world = _world()
    world.story.apply({"trust": 3})
    beat = Beat(id="offer_accepted", precondition=lambda w: w.story.get("trust") >= 2, goals=[])
    denier = _intervention("cool_off", lambda w: True, effects={"trust": -2})
    sequencer = BeatSequencer([beat], interventions=[denier])

    assert sequencer.next_beat(world) is beat  # satisfiable before the nudge

    sequencer.apply_interventions(world)

    assert world.story.get("trust") == 1
    assert sequencer.next_beat(world) is None  # denied: no longer satisfiable


def test_interventions_have_no_ends_story_capability():
    """Deliberate: ending the story is a dramatically significant,
    narratable act, left to a real, authored beat the nudge makes
    reachable -- Intervention has no on_succeed/ends_story field at all."""
    assert not hasattr(Intervention(id="x", precondition=lambda w: True), "on_succeed")


def test_apply_interventions_does_not_affect_next_beat_selection_directly():
    """The two mechanisms are genuinely separate: next_beat() only ever
    draws from `beats`; an intervention can only influence that draw
    indirectly, via its effect on world state that a beat's own
    precondition checks -- never by being selected/returned itself."""
    normal = Beat(id="normal", precondition=lambda w: True, priority=1000, goals=[])
    intervention = _intervention("nudge", lambda w: True)
    sequencer = BeatSequencer([normal], interventions=[intervention])
    world = _world()

    sequencer.apply_interventions(world)

    assert sequencer.next_beat(world) is normal


def test_a_nudge_applied_before_next_beat_is_visible_to_that_same_selection():
    """The ordering fix this redesign was built around: a beat that
    wasn't satisfiable before the nudge must be satisfiable immediately
    after it, in the same pass -- not one turn later."""
    world = _world()
    beat = Beat(id="reveal", precondition=lambda w: w.story.get("clue") >= 1, goals=[])
    nudge = _intervention("plant_clue", lambda w: True, effects={"clue": 1})
    sequencer = BeatSequencer([beat], interventions=[nudge])

    assert sequencer.next_beat(world) is None  # not yet satisfiable

    sequencer.apply_interventions(world)

    assert sequencer.next_beat(world) is beat  # satisfiable immediately, same pass
