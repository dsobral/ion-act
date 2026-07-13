"""Phase 4 deliverable: scripted playthroughs of the real "Tea for Three"
content, asserting (per docs/02-implementation-plan.md Sec. 5):
  (a) both documented endings are reachable,
  (b) the sequencer doesn't hit an empty-candidate-set failure on the
      "happy path" (the beat collection is rich enough for normal play),
  (c) cumulative story-value error stays bounded on the solved path.
"""

import random

import pytest

from ion_act.beats import BeatGoal
from ion_act.content import load_story
from main import run_story
from ion_act.console_view import ConsoleView


def scripted_input(lines):
    it = iter(lines)

    def _input():
        return next(it, "quit")

    return _input


SOLVE_PATH = [
    "go drawing room",
    "go study",
    "go study",
    "go drawing room",
    "examine sugar bowl",
    "accuse miss delacroix",
    "wait",  # one extra turn: lets the must-follow confession beat fire
]


def test_solved_ending_is_reachable(capsys):
    random.seed(1)
    story = load_story("content/tea_for_three")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(SOLVE_PATH))

    assert story.world.ended is True
    assert story.world.ending == "solved"
    assert "constable" in capsys.readouterr().out


def test_solved_ending_does_not_depend_on_deflect_beat_rng():
    """Regression test for a real playtesting find: the good ending must
    not silently soft-lock if b_whitfield_deflects happens to win every
    weighted draw against b_delacroix_deflects before the confrontation
    (see the comment on b_delacroix_confesses in beats.yaml)."""
    for seed in range(20):
        random.seed(seed)
        story = load_story("content/tea_for_three")
        run_story(story, console=ConsoleView(), input_fn=scripted_input(SOLVE_PATH))
        assert story.world.ending == "solved", f"failed to solve with random seed {seed}"


def test_timeout_ending_is_reachable_when_the_player_never_engages(capsys):
    random.seed(2)
    story = load_story("content/tea_for_three")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["wait"] * 30))

    assert story.world.ended is True
    assert story.world.ending == "unresolved"
    assert "THE END" in capsys.readouterr().out


def test_wrongful_accusation_is_a_soft_failure_and_the_story_recovers(capsys):
    """A premature accusation (of either suspect) must not end the story --
    it's a soft failure the player can recover from, per doc 2 Sec. 7.4's
    "avoid punishing failure harshly" note."""
    random.seed(3)
    story = load_story("content/tea_for_three")

    path = [
        "go drawing room",
        "accuse colonel whitfield",  # wrongful: no ledger clue yet
        "accuse miss delacroix",  # wrongful again: no clues yet either
    ] + SOLVE_PATH[1:]  # ... but the case can still be solved afterwards

    run_story(story, console=ConsoleView(), input_fn=scripted_input(path))

    out = capsys.readouterr().out
    assert out.count("your accusation lands nowhere") == 2
    assert story.world.ending == "solved"


def test_cannot_go_directly_from_garden_to_study(capsys):
    """docs/07-action-legality.md: the study is only reachable via the
    drawing room. Going there directly from the starting garden location
    must be rejected (with a specific line, not silently teleporting the
    player), and the story must remain fully playable afterwards."""
    random.seed(5)
    story = load_story("content/tea_for_three")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["go study", "quit"]))

    assert story.world.entity("detective").location == "garden"
    assert "can't get there directly" in capsys.readouterr().out


def test_examining_a_study_object_from_elsewhere_is_rejected(capsys):
    """docs/07-action-legality.md: examine requires the target to be at
    the player's own location -- the ledger lives in the study, not the
    garden."""
    random.seed(6)
    story = load_story("content/tea_for_three")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["examine ledger", "quit"]))

    out = capsys.readouterr().out
    assert "don't see anything like that here" in out
    # has_event() is turn-scoped (checks only "this turn"), and the turn has
    # since advanced past when "examine ledger" was typed -- check the full
    # event log instead, to actually assert Examine never fired at all.
    assert not any(
        e.kind == "domain_action" and e.payload.get("verb") == "Examine" for e in story.world.events
    )


def test_happy_path_never_hits_an_empty_candidate_set():
    """The beat collection must be rich enough to always have a satisfied
    beat on every turn of the documented solve path -- an empty candidate
    set here would mean the story stalls silently (doc 1 Sec. 2.3's
    "authoring signal" -- checked explicitly here rather than left to a
    human playtester to notice)."""
    random.seed(4)
    story = load_story("content/tea_for_three")
    world = story.world
    sequencer = story.sequencer

    from main import apply_discourse_act
    from ion_act.discourse import KeywordDiscourseParser

    parser = KeywordDiscourseParser()

    beat = sequencer.next_beat(world)
    assert beat is not None
    sequencer.select(beat, world)
    story.cast.perform_goals(beat.goals, world)
    sequencer.succeed(beat, world)
    world.advance_turn()

    for line in SOLVE_PATH:
        act = parser.parse(line)
        if act is not None:
            apply_discourse_act(act, world, story.player_id)

        beat = sequencer.next_beat(world)
        assert beat is not None, f"no satisfied beat after input {line!r}"
        sequencer.select(beat, world)
        story.cast.perform_goals(beat.goals, world)
        sequencer.succeed(beat, world)

        if world.ended:
            break
        world.advance_turn()

    assert world.ended and world.ending == "solved"


def test_cumulative_tension_error_stays_bounded_on_the_solved_path():
    random.seed(5)
    story = load_story("content/tea_for_three")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(SOLVE_PATH))

    assert story.world.ending == "solved"
    # a loose bound: the arc is a rough pacing guide, not a hard
    # constraint (doc 1 Sec. 2.3), but a solved playthrough of ~8-9 beats
    # should never drift wildly off the target tension arc.
    assert story.sequencer.cumulative_error("tension") < 15.0


def test_whitfield_deflect_lines_vary_within_the_same_mood_not_just_between_moods():
    """Direct test of the memory-driven variant selection in
    content/tea_for_three/cast.py (docs/03-memory-model.md). Tea for
    Three's own precondition design caps b_whitfield_deflects at two
    firings total (one calm, one irritated -- see suspicion_whitfield's
    effect and the beat's precondition in beats.yaml), so a real
    playthrough can never exercise a *third*, same-mood firing to show
    non-repetition in situ. This exercises the underlying mechanism
    directly instead: two "irritated" firings in a row must not produce
    the same line twice.
    """
    story = load_story("content/tea_for_three")
    story.world.story.apply({"suspicion_whitfield": 5})  # force the "irritated" mood
    whitfield = story.cast.agents["colonel_whitfield"]
    goal = BeatGoal(kind="deflect", actor="colonel_whitfield")

    whitfield.act_on(goal, story.world)
    first_line = story.world.events[-1].payload["text"]
    # simulate Cast.witness_turn having already run for that turn, the way
    # main.py's loop does between turns
    whitfield.memory.remember(story.world.events[-1])

    whitfield.act_on(goal, story.world)
    second_line = story.world.events[-1].payload["text"]

    assert first_line != second_line
