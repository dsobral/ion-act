"""ion_act/variant_rules.py: the generic "conditioned, non-repeating
dialogue pool" reactive-rule pattern -- load_lines_file's quote-free
parsing and make_variant_reactive_rule's condition/cycling logic."""

from ion_act.beats import BeatGoal
from ion_act.memory import AgentMemory
from ion_act.variant_rules import VariantGroup, load_lines_file, make_variant_reactive_rule
from ion_act.world import Entity, WorldState


def test_load_lines_file_splits_on_the_delimiter_with_no_escaping_needed(tmp_path):
    path = tmp_path / "lines.txt"
    path.write_text(
        'He says, "I\'ve never seen it before." She isn\'t convinced.\n'
        "---\n"
        "A simple line with no quotes at all.\n",
        encoding="utf-8",
    )

    lines = load_lines_file(path)

    assert lines == [
        'He says, "I\'ve never seen it before." She isn\'t convinced.',
        "A simple line with no quotes at all.",
    ]


def test_load_lines_file_tolerates_blank_lines_around_delimiters(tmp_path):
    path = tmp_path / "lines.txt"
    path.write_text("first line\n\n---\n\nsecond line\n\n---\n\nthird line\n", encoding="utf-8")

    assert load_lines_file(path) == ["first line", "second line", "third line"]


def test_load_lines_file_drops_empty_blocks(tmp_path):
    path = tmp_path / "lines.txt"
    path.write_text("only line\n---\n---\n", encoding="utf-8")

    assert load_lines_file(path) == ["only line"]


def test_load_lines_file_preserves_internal_multiline_blocks(tmp_path):
    path = tmp_path / "lines.txt"
    path.write_text("line one\nstill line one\n---\nline two\n", encoding="utf-8")

    lines = load_lines_file(path)

    assert lines == ["line one\nstill line one", "line two"]


def make_world():
    world = WorldState()
    world.add_entity(Entity(id="colonel_whitfield", type="character", location="drawing_room"))
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    return world


def test_the_first_matching_group_wins():
    groups = [
        VariantGroup(condition=lambda w: w.story.get("suspicion") < 1, mood="calm", lines=["calm line"]),
        VariantGroup(condition=lambda w: True, mood="irritated", lines=["irritated line"]),
    ]
    rule = make_variant_reactive_rule("colonel_whitfield", "deflect", "Say", groups)
    world = make_world()
    goal = BeatGoal(kind="deflect", actor="colonel_whitfield")

    rule.action(world, goal, world.agent_memories["colonel_whitfield"])

    assert world.events[-1].payload["text"] == "calm line"


def test_declines_when_no_group_matches():
    groups = [VariantGroup(condition=lambda w: False, mood="calm", lines=["never said"])]
    rule = make_variant_reactive_rule("colonel_whitfield", "deflect", "Say", groups)
    world = make_world()
    goal = BeatGoal(kind="deflect", actor="colonel_whitfield")

    assert rule.matches(world, goal, world.agent_memories["colonel_whitfield"]) is False


def test_cycles_through_variants_within_a_group_without_repeating():
    groups = [VariantGroup(condition=lambda w: True, mood="calm", lines=["first", "second", "third"])]
    rule = make_variant_reactive_rule("colonel_whitfield", "deflect", "Say", groups)
    world = make_world()
    memory = world.agent_memories["colonel_whitfield"]
    goal = BeatGoal(kind="deflect", actor="colonel_whitfield")

    seen = []
    for _ in range(4):  # one more than the pool size, to see it wrap around
        rule.action(world, goal, memory)
        seen.append(world.events[-1].payload["text"])
        memory.remember(world.events[-1])

    assert seen == ["first", "second", "third", "first"]


def test_cycling_is_scoped_per_group_not_global():
    """Switching moods shouldn't perturb where the *other* mood's cycle
    resumes if the story swings back to it later."""
    calm = VariantGroup(condition=lambda w: w.story.get("suspicion") < 1, mood="calm", lines=["calm a", "calm b"])
    irritated = VariantGroup(condition=lambda w: w.story.get("suspicion") >= 1, mood="irritated", lines=["angry a"])
    rule = make_variant_reactive_rule("colonel_whitfield", "deflect", "Say", [calm, irritated])
    world = make_world()
    memory = world.agent_memories["colonel_whitfield"]
    goal = BeatGoal(kind="deflect", actor="colonel_whitfield")

    rule.action(world, goal, memory)  # calm a
    memory.remember(world.events[-1])
    world.story.apply({"suspicion": 1})
    rule.action(world, goal, memory)  # angry a (only variant, mood switched)
    memory.remember(world.events[-1])
    world.story.apply({"suspicion": -1})
    rule.action(world, goal, memory)  # back to calm -- should be "calm b", not reset to "calm a"

    assert world.events[-1].payload["text"] == "calm b"
