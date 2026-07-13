"""BeatSequencer's second, separate candidate pool
(docs/10-agent-autonomy-and-narrative-intervention.md): interventions,
arc_drift(), and stalled(). Additive -- must never compete with, or
change the bookkeeping of, normal beat selection.
"""

from ion_act.beats import Beat, BeatGoal, BeatSequencer, StoryArc, arc_drift, stalled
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


# -- BeatSequencer.next_intervention -----------------------------------------


def _beat(id, precondition, **kwargs):
    return Beat(id=id, precondition=precondition, goals=[BeatGoal(kind="react", actor="narrator")], **kwargs)


def test_next_intervention_is_none_with_no_interventions_authored():
    sequencer = BeatSequencer([_beat("b1", lambda w: True)])  # a normal beat only
    assert sequencer.next_intervention(_world()) is None


def test_next_intervention_fires_when_its_precondition_holds():
    intervention = _beat("nudge", lambda w: True, priority=1000)
    sequencer = BeatSequencer([], interventions=[intervention])

    assert sequencer.next_intervention(_world()) is intervention


def test_next_intervention_does_not_fire_when_unsatisfied():
    intervention = _beat("nudge", lambda w: False)
    sequencer = BeatSequencer([], interventions=[intervention])

    assert sequencer.next_intervention(_world()) is None


def test_intervention_lifecycle_uses_its_own_history_not_beats_played():
    world = _world()
    intervention = _beat("nudge", lambda w: True, effects={"tension": 2})
    sequencer = BeatSequencer([], interventions=[intervention])

    sequencer.select_intervention(intervention, world)
    sequencer.succeed_intervention(intervention, world)

    assert sequencer.intervention_history == ["nudge"]
    assert world.beat_history == []  # untouched -- beats_played must not shift meaning
    assert world.beat_count == 0
    assert world.story.get("tension") == 2  # effects still applied


def test_a_non_repeatable_intervention_only_fires_once():
    world = _world()
    intervention = _beat("nudge", lambda w: True)
    sequencer = BeatSequencer([], interventions=[intervention])

    sequencer.select_intervention(intervention, world)
    assert sequencer.next_intervention(world) is None  # already used, not repeatable


def test_a_repeatable_intervention_can_fire_again():
    world = _world()
    intervention = _beat("nudge", lambda w: True, repeatable=True)
    sequencer = BeatSequencer([], interventions=[intervention])

    sequencer.select_intervention(intervention, world)
    assert sequencer.next_intervention(world) is intervention


def test_next_intervention_never_returns_a_normal_beat_or_vice_versa():
    """The two pools are genuinely separate: next_beat() only ever draws
    from `beats`, next_intervention() only from `interventions`, even if
    both are trivially satisfied."""
    normal = _beat("normal", lambda w: True, priority=1000)
    intervention = _beat("nudge", lambda w: True, priority=1000)
    sequencer = BeatSequencer([normal], interventions=[intervention])
    world = _world()

    assert sequencer.next_beat(world) is normal
    assert sequencer.next_intervention(world) is intervention
