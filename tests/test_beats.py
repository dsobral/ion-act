"""Phase 1 deliverable: the beat sequencer against hand-computed cases,
matching Facade's 6-step algorithm and story-value-arc scoring formula
(Mateas thesis Ch. 8; docs/01-beat-concept-and-literature.md Sec. 2.2-2.3).
"""

import math
import random

import pytest

from ion_act.beats import Beat, BeatSequencer, StoryArc
from ion_act.world import WorldState


def make_world() -> WorldState:
    return WorldState()


# ---------------------------------------------------------------------
# Step 2-3: preconditions and priority tiers
# ---------------------------------------------------------------------


def test_unsatisfied_preconditions_are_excluded():
    beats = [
        Beat(id="a", precondition=lambda w: False),
        Beat(id="b", precondition=lambda w: True),
    ]
    seq = BeatSequencer(beats)
    world = make_world()

    chosen = seq.next_beat(world)
    assert chosen.id == "b"


def test_empty_candidate_set_is_an_authoring_signal_not_a_crash():
    """doc 1 Sec. 2.3: an empty candidate set means the beat collection
    isn't rich enough for the current state -- next_beat must return None,
    not raise."""
    beats = [Beat(id="a", precondition=lambda w: False)]
    seq = BeatSequencer(beats)

    result = seq.next_beat(make_world())

    assert result is None
    assert seq.last_distribution == []


def test_only_the_highest_priority_tier_is_considered():
    beats = [
        Beat(id="low", precondition=lambda w: True, priority=1.0, weight=1000.0),
        Beat(id="high", precondition=lambda w: True, priority=5.0, weight=0.001),
    ]
    seq = BeatSequencer(beats)

    # "high" has a tiny weight but is in the only-considered top tier;
    # "low" is never even scored despite its huge weight.
    chosen = seq.next_beat(make_world())
    assert chosen.id == "high"


# ---------------------------------------------------------------------
# Step 4: story-value-arc scoring, hand-computed against the formula
# ---------------------------------------------------------------------


def test_scoring_matches_hand_computed_formula():
    # arc: tension goes 0 -> 10 over 5 beats. At beat 0:
    # slope = (10 - 0) / (5 - 0) = 2.0
    arc = StoryArc(name="tension", initial=0.0, avg_target=10.0, beat_max=5)
    beat_on_arc = Beat(id="on_arc", precondition=lambda w: True, effects={"tension": 2.0})
    beat_off_arc = Beat(id="off_arc", precondition=lambda w: True, effects={"tension": 0.0})
    seq = BeatSequencer([beat_on_arc, beat_off_arc], arcs=[arc])

    seq.next_beat(make_world())

    scores = dict(seq.last_distribution)
    expected_on_arc = 1.0 / math.exp(abs(2.0 - 2.0))  # == 1.0
    expected_off_arc = 1.0 / math.exp(abs(2.0 - 0.0))
    assert scores["on_arc"] == pytest.approx(expected_on_arc)
    assert scores["off_arc"] == pytest.approx(expected_off_arc)
    assert scores["on_arc"] > scores["off_arc"]


def test_no_arc_configured_gives_a_flat_distribution():
    beats = [
        Beat(id="a", precondition=lambda w: True, effects={"tension": 5.0}),
        Beat(id="b", precondition=lambda w: True, effects={"tension": -5.0}),
    ]
    seq = BeatSequencer(beats)  # no arcs passed

    seq.next_beat(make_world())

    scores = dict(seq.last_distribution)
    assert scores["a"] == pytest.approx(1.0)
    assert scores["b"] == pytest.approx(1.0)


def test_weighted_random_draw_is_deterministic_under_a_fixed_seed():
    arc = StoryArc(name="tension", initial=0.0, avg_target=10.0, beat_max=5)
    beat_a = Beat(id="a", precondition=lambda w: True, effects={"tension": 2.0})  # score 1.0
    beat_b = Beat(id="b", precondition=lambda w: True, effects={"tension": 0.0})  # score ~0.135
    seq = BeatSequencer([beat_a, beat_b], arcs=[arc])

    random.seed(1234)
    picks = [seq.next_beat(make_world()).id for _ in range(200)]

    # "a" scores far higher than "b" and should be picked far more often,
    # but "b" must still be reachable (it's not filtered out, just unlikely).
    assert picks.count("a") > picks.count("b") * 3
    assert "b" in picks


# ---------------------------------------------------------------------
# Polyvalent beats (Ch. 8): uncertain effects, averaged for scoring
# ---------------------------------------------------------------------


def test_polyvalent_beat_scores_against_the_averaged_delta():
    arc = StoryArc(name="tension", initial=0.0, avg_target=10.0, beat_max=5)
    # variants average to (4.0 + 0.0) / 2 = 2.0, matching the arc's slope
    # of 2.0 exactly, so this should score 1.0 despite no single variant
    # equalling 2.0.
    beat = Beat(
        id="poly",
        precondition=lambda w: True,
        effect_variants=[{"tension": 4.0}, {"tension": 0.0}],
    )
    seq = BeatSequencer([beat], arcs=[arc])

    seq.next_beat(make_world())

    scores = dict(seq.last_distribution)
    assert scores["poly"] == pytest.approx(1.0)


def test_polyvalent_beat_applies_the_resolved_variant_at_succeed():
    world = make_world()
    beat = Beat(
        id="poly",
        precondition=lambda w: True,
        effect_variants=[{"tension": 4.0}, {"tension": 0.0}],
        variant_resolver=lambda w: {"tension": 4.0},  # always the "high" outcome
    )
    seq = BeatSequencer([beat])

    seq.select(beat, world)
    seq.succeed(beat, world)

    assert world.story.get("tension") == 4.0


# ---------------------------------------------------------------------
# must_follow / must_follow_location and repeatability
# ---------------------------------------------------------------------


def test_must_follow_gates_a_beat_to_immediately_after_another():
    world = make_world()
    opener = Beat(id="opener", precondition=lambda w: True)
    follow_up = Beat(id="follow_up", precondition=lambda w: True, must_follow="opener")
    seq = BeatSequencer([opener, follow_up])

    # before "opener" has ever run, follow_up is not a candidate
    chosen = seq.next_beat(world)
    assert chosen.id == "opener"

    seq.select(opener, world)
    seq.succeed(opener, world)

    chosen = seq.next_beat(world)
    assert chosen.id == "follow_up"


def test_must_follow_location_gates_a_beat_to_a_prior_beats_location():
    world = make_world()
    in_drawing_room = Beat(id="in_room", precondition=lambda w: True, location="drawing_room")
    only_after_room = Beat(
        id="after_room", precondition=lambda w: True, must_follow_location="drawing_room"
    )
    seq = BeatSequencer([in_drawing_room, only_after_room])

    assert seq.last_beat_location is None
    chosen = seq.next_beat(world)
    assert chosen.id == "in_room"

    seq.select(in_drawing_room, world)
    seq.succeed(in_drawing_room, world)
    assert seq.last_beat_location == "drawing_room"

    chosen = seq.next_beat(world)
    assert chosen.id == "after_room"


def test_beats_are_not_reselected_unless_marked_repeatable():
    world = make_world()
    once = Beat(id="once", precondition=lambda w: True, priority=1.0)
    forever = Beat(id="forever", precondition=lambda w: True, priority=0.0, repeatable=True)
    seq = BeatSequencer([once, forever])

    # "once" outranks "forever" on priority, so it's picked first...
    chosen = seq.next_beat(world)
    assert chosen.id == "once"
    seq.select(once, world)
    seq.succeed(once, world)

    # ...and is gone from the candidate pool the second time around.
    chosen = seq.next_beat(world)
    assert chosen.id == "forever"


# ---------------------------------------------------------------------
# Cumulative error tracking (development-time signal, doc 1 Sec. 2.3)
# ---------------------------------------------------------------------


def test_cumulative_error_grows_when_beats_miss_the_target_arc():
    world = make_world()
    arc = StoryArc(name="tension", initial=0.0, avg_target=10.0, beat_max=2)
    on_target = Beat(id="on", precondition=lambda w: True, effects={"tension": 5.0})
    off_target = Beat(id="off", precondition=lambda w: True, effects={"tension": 0.0})
    seq = BeatSequencer([on_target], arcs=[arc])

    seq.select(on_target, world)
    seq.succeed(on_target, world)
    # after 1 beat that hit the ideal line exactly (5.0 == ideal at t=1/2)
    assert seq.cumulative_error("tension") == pytest.approx(0.0, abs=1e-9)

    world2 = make_world()
    seq2 = BeatSequencer([off_target], arcs=[arc])
    seq2.select(off_target, world2)
    seq2.succeed(off_target, world2)
    assert seq2.cumulative_error("tension") > 0.0
