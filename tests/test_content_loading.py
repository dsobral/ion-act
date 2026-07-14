"""Direct tests of the generalized content loader (ion_act/content.py):
per-story discourse vocabulary, per-story cast, and player_id resolution
-- the mechanics that let a second story (content/the_handshake/) exist
alongside Tea for Three without either affecting the other.
"""

import pytest

from ion_act.content import _compile_precondition, _load_discourse, load_story
from ion_act.memory import omniscient_sensor


def test_every_story_loads_its_own_explicit_discourse_yaml():
    """No implicit engine-level default: Tea for Three and The Handshake
    each define their own vocabulary, and they're genuinely different --
    the engine isn't coupled to either one (see ion_act/discourse.py's
    module docstring)."""
    tea = load_story("content/tea_for_three")
    handshake = load_story("content/the_handshake")

    assert "accuse" in tea.act_table
    assert "haggle" in handshake.act_table
    assert tea.discourse_parser.verbs != handshake.discourse_parser.verbs
    assert tea.act_table != handshake.act_table


def test_loading_a_story_without_discourse_yaml_raises_a_clear_error(tmp_path):
    (tmp_path / "entities.yaml").write_text("player: someone\nentities: []\n", encoding="utf-8")
    (tmp_path / "beats.yaml").write_text("beats: []\n", encoding="utf-8")
    (tmp_path / "view_actions.yaml").write_text("intro: hi\n", encoding="utf-8")
    # deliberately no discourse.yaml

    with pytest.raises(FileNotFoundError, match="discourse.yaml"):
        _load_discourse(tmp_path)


def test_a_story_with_cast_yaml_uses_it_for_the_characters_it_covers():
    """Tea for Three has no cast.py -- its custom deflect behavior comes
    entirely from cast.yaml + ion_act/variant_rules.py now
    (docs/05-cast-yaml.md)."""
    story = load_story("content/tea_for_three")

    whitfield = story.cast.agents["colonel_whitfield"]
    delacroix = story.cast.agents["miss_delacroix"]
    assert len(whitfield.rules) == 1
    assert len(delacroix.rules) == 1


def test_a_story_with_cast_yaml_still_gets_generic_agents_for_the_rest():
    """mrs_abernathy is never a goal's actor in Tea for Three's beats, and
    isn't mentioned in cast.yaml either -- she should still get a plain
    (rule-less) fallback agent, and "narrator" must always exist."""
    story = load_story("content/tea_for_three")

    assert "mrs_abernathy" in story.cast.agents
    assert story.cast.agents["mrs_abernathy"].rules == []
    assert "narrator" in story.cast.agents


def test_a_story_with_neither_cast_file_gets_fully_generic_agents():
    story = load_story("content/the_handshake")

    assert "rhoswen" in story.cast.agents
    assert story.cast.agents["rhoswen"].rules == []
    assert "narrator" in story.cast.agents


def test_cast_py_takes_priority_over_cast_yaml_when_a_story_has_both(tmp_path):
    _write_minimal_story(tmp_path)
    (tmp_path / "cast.yaml").write_text(
        "someone:\n  - goal_kind: greet\n    variants:\n      - condition: 'always'\n"
        "        mood: neutral\n        lines_file: greet.txt\n",
        encoding="utf-8",
    )
    (tmp_path / "greet.txt").write_text("from cast.yaml\n", encoding="utf-8")
    (tmp_path / "cast.py").write_text(
        "from ion_act.agents import Cast, CharacterAgent\n"
        "def build_cast(world, player_id):\n"
        "    return Cast([CharacterAgent('someone')])\n",
        encoding="utf-8",
    )

    story = load_story(tmp_path, player_id="player")

    # cast.py's agent has zero rules (it builds a bare CharacterAgent); if
    # cast.yaml had won instead, "someone" would have one rule from the
    # greet goal_kind above.
    assert story.cast.agents["someone"].rules == []


def test_cast_py_still_works_as_a_pure_python_escape_hatch(tmp_path):
    """No example story uses cast.py any more (Tea for Three moved to
    cast.yaml), so this exercises the loading path directly -- for
    something cast.yaml's declarative pattern genuinely can't express: a
    reaction with a side effect beyond picking one line (here, also
    bumping a story value), see docs/05-cast-yaml.md."""
    _write_minimal_story(tmp_path)
    (tmp_path / "cast.py").write_text(
        "from ion_act.agents import Cast, CharacterAgent, ReactiveRule\n"
        "def _greet(world, goal, memory):\n"
        "    world.story.apply({'greeted_count': 1})\n"
        "    world.domain_action('Say', 'someone', text='Hello there.')\n"
        "def build_cast(world, player_id):\n"
        "    agent = CharacterAgent('someone', rules=[ReactiveRule(goal_kind='greet', action=_greet)])\n"
        "    return Cast([agent])\n",
        encoding="utf-8",
    )

    story = load_story(tmp_path, player_id="player")
    agent = story.cast.agents["someone"]
    from ion_act.beats import BeatGoal

    agent.act_on(BeatGoal(kind="greet", actor="someone"), story.world)

    assert story.world.story.get("greeted_count") == 1
    assert story.world.events[-1].payload["text"] == "Hello there."


def test_load_story_wires_the_optional_location_graph_onto_story(tmp_path):
    """docs/07-action-legality.md: entities.yaml's optional `locations:`
    key ends up on Story.location_graph, and target_kind on an act ends up
    on its ActSpec -- both via the normal load_story() path, not just the
    lower-level loader functions (already covered directly in
    tests/test_locations.py)."""
    (tmp_path / "entities.yaml").write_text(
        "player: player\n"
        "entities:\n"
        "  - id: player\n    type: character\n    location: room_a\n"
        "  - id: thing\n    type: object\n    location: room_b\n"
        "locations:\n"
        "  room_a:\n    exits: [room_b]\n"
        "  room_b:\n    exits: [room_a]\n",
        encoding="utf-8",
    )
    (tmp_path / "beats.yaml").write_text("beats: []\n", encoding="utf-8")
    (tmp_path / "view_actions.yaml").write_text("intro: hi\n", encoding="utf-8")
    (tmp_path / "discourse.yaml").write_text(
        "verbs:\n  - {phrase: examine, kind: examine}\n"
        "acts:\n  examine: {domain_verb: Examine, arg: object, target_kind: entity}\n",
        encoding="utf-8",
    )

    story = load_story(tmp_path, player_id="player")

    assert story.location_graph == {"room_a": [("room_b", None)], "room_b": [("room_a", None)]}
    assert story.act_table["examine"].target_kind == "entity"


def test_load_story_leaves_location_graph_none_when_locations_key_is_absent():
    tea = load_story("content/tea_for_three")
    # Tea for Three now authors a locations: graph (docs/07-action-legality.md);
    # The Handshake still doesn't, and must keep working unaffected.
    handshake = load_story("content/the_handshake")

    assert tea.location_graph is not None
    assert handshake.location_graph is None


def test_load_story_wires_the_optional_location_image_hint(tmp_path):
    """docs/12-web-view-design.md §1/§4.6: an optional `image:` key on a
    location ends up on Story.location_images, purely additive and ignored
    by anything (like ConsoleView) that doesn't care about it."""
    (tmp_path / "entities.yaml").write_text(
        "player: player\n"
        "entities:\n  - id: player\n    type: character\n    location: room_a\n"
        "locations:\n"
        "  room_a:\n    exits: [room_b]\n    image: room_a.png\n"
        "  room_b:\n    exits: [room_a]\n",
        encoding="utf-8",
    )
    (tmp_path / "beats.yaml").write_text("beats: []\n", encoding="utf-8")
    (tmp_path / "view_actions.yaml").write_text("intro: hi\n", encoding="utf-8")
    (tmp_path / "discourse.yaml").write_text("verbs: []\nacts: {}\n", encoding="utf-8")

    story = load_story(tmp_path, player_id="player")

    assert story.location_images == {"room_a": "room_a.png"}


def test_load_story_leaves_location_images_empty_when_no_image_hints_authored():
    tea = load_story("content/tea_for_three")  # authors locations: but no image: hints
    handshake = load_story("content/the_handshake")  # no locations: block at all

    assert tea.location_images == {}
    assert handshake.location_images == {}


def test_interventions_py_and_interventions_yaml_are_combined_additively(tmp_path):
    """Unlike cast.py/cast.yaml (cast.py wins outright), interventions.py
    and interventions: YAML are simply merged -- neither "wins"
    (docs/10-agent-autonomy-and-narrative-intervention.md,
    _load_interventions_py's own docstring for why: interventions are
    independent, non-competing nudges, not a single coherent policy)."""
    _write_minimal_story(tmp_path)
    (tmp_path / "beats.yaml").write_text(
        "beats: []\n"
        "interventions:\n"
        "  - id: from_yaml\n    precondition: 'always'\n    effects: {x: 1}\n",
        encoding="utf-8",
    )
    (tmp_path / "interventions.py").write_text(
        "from ion_act.beats import Intervention\n"
        "def build_interventions(world):\n"
        "    return [Intervention(id='from_python', precondition=lambda w: True, effects={'y': 1})]\n",
        encoding="utf-8",
    )

    story = load_story(tmp_path, player_id="player")

    assert set(story.sequencer.interventions) == {"from_yaml", "from_python"}


def test_interventions_py_is_optional(tmp_path):
    _write_minimal_story(tmp_path)  # no interventions.py at all

    story = load_story(tmp_path, player_id="player")

    assert story.sequencer.interventions == {}


def _write_minimal_story(content_dir):
    (content_dir / "entities.yaml").write_text(
        "player: player\nentities:\n  - id: someone\n    type: character\n    location: room\n",
        encoding="utf-8",
    )
    (content_dir / "beats.yaml").write_text("beats: []\n", encoding="utf-8")
    (content_dir / "view_actions.yaml").write_text("intro: hi\n", encoding="utf-8")
    (content_dir / "discourse.yaml").write_text("verbs: []\nacts: {}\n", encoding="utf-8")


def test_player_id_is_resolved_from_entities_yaml():
    tea = load_story("content/tea_for_three")
    handshake = load_story("content/the_handshake")

    assert tea.player_id == "detective"
    assert handshake.player_id == "trader"


def test_player_id_argument_overrides_entities_yaml():
    story = load_story("content/tea_for_three", player_id="someone_else")

    assert story.player_id == "someone_else"


def test_narrator_agent_gets_an_omniscient_sensor_by_loader_convention():
    story = load_story("content/tea_for_three")

    narrator = story.cast.agents["narrator"]
    assert narrator.sensor.__code__ is omniscient_sensor().__code__


def test_world_agent_memories_share_the_same_objects_as_cast_agents_memory():
    """world.agent_memories must hold the *same* AgentMemory objects as
    each CharacterAgent.memory (a shared reference), not a copy, so that
    remembers() in beat preconditions sees what an agent's own reactive
    rules have already witnessed, live -- see content.py::load_story."""
    story = load_story("content/tea_for_three")

    agent = story.cast.agents["colonel_whitfield"]
    assert story.world.agent_memories["colonel_whitfield"] is agent.memory


def test_times_precondition_helper_counts_beat_repetitions():
    story = load_story("content/tea_for_three")
    story.world.beat_history = ["b_whitfield_deflects", "b_whitfield_deflects", "b_open"]

    test = _compile_precondition("times('b_whitfield_deflects') >= 2")
    assert test(story.world) is True

    test_three = _compile_precondition("times('b_whitfield_deflects') >= 3")
    assert test_three(story.world) is False


def test_remembers_precondition_helper_counts_an_agents_witnessed_actions():
    story = load_story("content/tea_for_three")
    memory = story.world.agent_memories["colonel_whitfield"]
    memory.remember(_say_event("colonel_whitfield", mood="irritated"))
    memory.remember(_say_event("colonel_whitfield", mood="irritated"))

    test = _compile_precondition("remembers('colonel_whitfield', 'Say', mood='irritated') >= 2")
    assert test(story.world) is True

    test_delacroix = _compile_precondition("remembers('miss_delacroix', 'Say') >= 1")
    assert test_delacroix(story.world) is False  # she hasn't said anything yet


def test_remembers_precondition_helper_is_zero_for_an_unknown_agent():
    story = load_story("content/tea_for_three")

    test = _compile_precondition("remembers('nobody_by_this_name', 'Say') >= 1")
    assert test(story.world) is False


def _say_event(actor, **payload):
    from ion_act.world import Event

    return Event(turn=0, kind="domain_action", entity_id=actor, payload={"verb": "Say", **payload})
