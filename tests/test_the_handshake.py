"""Scripted playthroughs of "The Handshake" -- the second example story,
authored specifically to exercise the generalized content loader with a
different discourse vocabulary and no custom cast.py (see
content/the_handshake/ and ion_act/content.py)."""

import random

from ion_act.content import load_story
from main import run_story
from ion_act.console_view import ConsoleView


def scripted_input(lines):
    it = iter(lines)

    def _input():
        return next(it, "quit")

    return _input


def test_deal_struck_is_reachable_via_the_stories_own_verbs(capsys):
    random.seed(1)
    story = load_story("content/the_handshake")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["haggle", "haggle", "offer fair_price"]))

    assert story.world.ended is True
    assert story.world.ending == "deal_struck"
    assert "spits in her palm" in capsys.readouterr().out


def test_deal_collapses_when_threats_drain_patience(capsys):
    random.seed(2)
    story = load_story("content/the_handshake")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["threaten", "threaten", "wait"]))

    assert story.world.ended is True
    assert story.world.ending == "deal_collapsed"


def test_player_can_walk_away(capsys):
    random.seed(3)
    story = load_story("content/the_handshake")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["leave"]))

    assert story.world.ended is True
    assert story.world.ending == "walked_away"


def test_passive_play_reaches_the_stalled_ending():
    """Regression test for a real playtesting find: without the ambient
    b_idle beat, `beats_played` never advances on turns where nothing else
    is satisfied, so the "stalled" catch-all could never fire (see the
    comment on b_idle in beats.yaml)."""
    random.seed(4)
    story = load_story("content/the_handshake")

    run_story(story, console=ConsoleView(), input_fn=scripted_input(["wait"] * 15))

    assert story.world.ended is True
    assert story.world.ending == "stalled"


def test_the_stories_own_vocabulary_is_actually_used_not_tea_for_threes():
    """"offer"/"haggle"/"threaten" aren't in Tea for Three's vocabulary --
    if the loader mixed the two stories' discourse.yaml files up somehow,
    these inputs would be unrecognized (or Tea for Three's verbs would
    leak in, asserted below)."""
    story = load_story("content/the_handshake")

    assert story.discourse_parser.parse("haggle") is not None
    assert story.discourse_parser.parse("threaten") is not None
    assert story.discourse_parser.parse("offer a_fair_price").target == "a_fair_price"
    # and Tea for Three's vocabulary should NOT leak into this story:
    assert story.discourse_parser.parse("accuse rhoswen") is None


def test_rhoswen_is_a_generic_agent_with_no_custom_python():
    """No content/the_handshake/cast.py exists -- Rhoswen's reactions must
    come entirely from the generic fallback agent the loader builds."""
    story = load_story("content/the_handshake")

    rhoswen = story.cast.agents["rhoswen"]
    assert rhoswen.rules == []
