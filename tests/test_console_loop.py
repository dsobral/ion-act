"""Phase 3 deliverable: a fully playable console loop, exercised here with
a trivial 2-beat placeholder story (no real content authored yet -- that's
Phase 4) and a scripted `input_fn` standing in for stdin.
"""

from ion_act.agents import Cast, CharacterAgent
from ion_act.beats import Beat, BeatGoal, BeatSequencer
from ion_act.console_view import ConsoleView
from ion_act.discourse import KeywordDiscourseParser
from ion_act.story import Story
from ion_act.template_narrator import TemplateNarrator
from ion_act.world import Entity, WorldState
from main import apply_discourse_act, run_story
from ion_act.discourse import DiscourseAct


def build_trivial_story() -> Story:
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="start"))

    opening = Beat(
        id="opening",
        precondition=lambda w: True,
        priority=10.0,
        goals=[BeatGoal(kind="narrate", action={"verb": "Announce", "line": "Welcome."})],
    )
    farewell = Beat(
        id="farewell",
        precondition=lambda w: w.has_event("domain_action", verb="Comfort"),
        priority=5.0,
        goals=[BeatGoal(kind="narrate", action={"verb": "Announce", "line": "Goodbye."})],
        on_succeed=lambda w: w.end_story("comforted"),
    )
    sequencer = BeatSequencer([opening, farewell])
    cast = Cast([CharacterAgent("narrator_npc")])
    narrator = TemplateNarrator({"Announce": "{line}"})

    return Story(
        world=world,
        sequencer=sequencer,
        cast=cast,
        narrator=narrator,
        intro="A trivial placeholder story.",
    )


def scripted_input(lines):
    it = iter(lines)

    def _input():
        return next(it, "quit")

    return _input


def test_console_loop_plays_a_trivial_story_end_to_end(capsys):
    story = build_trivial_story()

    run_story(
        story,
        console=ConsoleView(),
        parser=KeywordDiscourseParser(),
        input_fn=scripted_input(["comfort"]),
    )

    out = capsys.readouterr().out
    assert "A trivial placeholder story." in out
    assert "Welcome." in out
    assert "Goodbye." in out
    assert "THE END" in out
    assert story.world.ended is True
    assert story.world.ending == "comforted"


def test_console_loop_handles_unrecognized_input_gracefully(capsys):
    story = build_trivial_story()

    run_story(
        story,
        console=ConsoleView(),
        parser=KeywordDiscourseParser(),
        input_fn=scripted_input(["blah blah blah", "comfort"]),
    )

    out = capsys.readouterr().out
    assert "I don't understand that." in out
    assert "THE END" in out  # story still reaches its end after the bad input


def test_console_loop_rejects_a_go_to_a_nonexistent_location_instead_of_softlocking(capsys):
    """Regression test: a parser (standing in for LLMDiscourseParser) that
    names a location outside the story's real set -- exactly what an LLM
    can do if it isn't told the actual vocabulary of places, e.g. "go
    inside" -> target="inside" -- must not be allowed to move the player
    there. Without validation the player would be silently stranded at a
    location no beat's precondition can ever match again: a permanent,
    silent softlock with no further output. run_story() must instead
    report it the same as any other unrecognized input and leave the
    player where they were."""
    story = build_trivial_story()
    story.location_descriptions = {"start": "The beginning."}

    class HallucinatingParser:
        def parse(self, text):
            return DiscourseAct(kind="go", target="inside")

    run_story(
        story,
        console=ConsoleView(),
        parser=HallucinatingParser(),
        input_fn=scripted_input(["go inside", "quit"]),
    )

    out = capsys.readouterr().out
    assert "I don't understand that." in out
    assert story.world.entity("detective").location == "start"


def test_console_loop_stops_on_quit_without_ending_the_story(capsys):
    story = build_trivial_story()

    run_story(
        story,
        console=ConsoleView(),
        parser=KeywordDiscourseParser(),
        input_fn=scripted_input(["quit"]),
    )

    assert story.world.ended is False


def test_apply_discourse_act_go_moves_the_player():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))

    apply_discourse_act(DiscourseAct(kind="go", target="drawing_room"), world, "detective")

    assert world.entity("detective").location == "drawing_room"


def test_apply_discourse_act_examine_emits_a_domain_action_with_the_object_arg():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="drawing_room"))

    apply_discourse_act(DiscourseAct(kind="examine", target="sugar_bowl"), world, "detective")

    assert world.has_event("domain_action", verb="Examine", object="sugar_bowl")


def test_apply_discourse_act_returns_true_when_it_changes_world_state():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))

    assert apply_discourse_act(DiscourseAct(kind="go", target="drawing_room"), world, "detective") is True


def test_apply_discourse_act_rejects_a_go_target_that_isnt_a_real_location():
    """An LLM-classified `go` act can name a target that was never a real
    location (e.g. "go inside" -> target="inside"); world.move() itself
    does no validation, so without this check the player would be
    silently stranded somewhere no beat's precondition can ever match
    again -- a permanent, silent softlock. See apply_discourse_act()'s
    docstring."""
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))

    handled = apply_discourse_act(
        DiscourseAct(kind="go", target="inside"),
        world,
        "detective",
        valid_locations={"garden", "drawing_room", "study"},
    )

    assert handled is False
    assert world.entity("detective").location == "garden"


def test_apply_discourse_act_without_valid_locations_arg_moves_unconditionally():
    """Backward-compatible default: omitting `valid_locations` keeps the
    old, unchecked behavior (used by callers that don't have a location
    list handy, e.g. some direct-unit-test call sites)."""
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))

    handled = apply_discourse_act(DiscourseAct(kind="go", target="nowhere_real"), world, "detective")

    assert handled is True
    assert world.entity("detective").location == "nowhere_real"
