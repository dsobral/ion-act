"""Action legality -- location connectivity, gated exits, target visibility
(docs/07-action-legality.md). Exercises `content._load_locations` and the
enforcement logic in `main.apply_discourse_act` directly, against small
hand-built worlds -- not Tea for Three's real content, so these don't
depend on (or risk) its authored critical path.
"""

from ion_act.content import _build_precondition_env, _compile_precondition, _load_locations
from ion_act.discourse import ActSpec, DiscourseAct
from ion_act.world import Entity, WorldState
from main import apply_discourse_act


def _act_table(**kwargs):
    return {"go": ActSpec(special="move"), "examine": ActSpec(domain_verb="Examine", arg="object", **kwargs)}


def test_load_locations_returns_none_when_the_key_is_absent(tmp_path):
    (tmp_path / "entities.yaml").write_text("player: p\nentities: []\n", encoding="utf-8")

    assert _load_locations(tmp_path) is None


def test_load_locations_parses_bare_string_and_gated_dict_exits(tmp_path):
    (tmp_path / "entities.yaml").write_text(
        "player: p\n"
        "entities: []\n"
        "locations:\n"
        "  a:\n"
        "    exits: [b]\n"
        "  b:\n"
        "    exits:\n"
        "      - a\n"
        "      - {to: c, requires: \"story('flag') >= 1\"}\n",
        encoding="utf-8",
    )

    graph = _load_locations(tmp_path)

    assert graph["a"] == [("b", None)]
    dest, gate = graph["b"][1]
    assert dest == "c"
    assert gate is not None
    world = WorldState()
    assert gate(world) is False
    world.story.apply({"flag": 1})
    assert gate(world) is True


def _world_with_player(location: str) -> WorldState:
    world = WorldState()
    world.add_entity(Entity(id="p", type="character", location=location))
    return world


def test_move_to_an_adjacent_location_succeeds():
    world = _world_with_player("a")
    graph = {"a": [("b", None)], "b": [("a", None)]}

    handled = apply_discourse_act(
        DiscourseAct(kind="go", target="b"), world, "p", _act_table(),
        valid_locations={"a", "b"}, location_graph=graph,
    )

    assert handled is True
    assert world.entity("p").location == "b"


def test_move_to_a_non_adjacent_but_real_location_is_blocked():
    world = _world_with_player("a")
    graph = {"a": [("b", None)], "b": [("a", None), ("c", None)], "c": [("b", None)]}

    handled = apply_discourse_act(
        DiscourseAct(kind="go", target="c"), world, "p", _act_table(),
        valid_locations={"a", "b", "c"}, location_graph=graph,
    )

    assert handled is True  # recognized attempt, just blocked
    assert world.entity("p").location == "a"  # didn't move
    assert world.has_event("domain_action", verb="BlockedMove", target="c")


def test_move_to_the_current_location_is_always_allowed():
    world = _world_with_player("a")
    graph = {"a": [("b", None)]}  # note: "a" is not its own exit

    handled = apply_discourse_act(
        DiscourseAct(kind="go", target="a"), world, "p", _act_table(),
        valid_locations={"a", "b"}, location_graph=graph,
    )

    assert handled is True
    assert world.entity("p").location == "a"
    assert not world.has_event("domain_action", verb="BlockedMove")


def test_gated_exit_blocks_until_its_precondition_holds():
    world = _world_with_player("a")
    gate = lambda w: w.story.get("unlocked") >= 1
    graph = {"a": [("b", gate)], "b": [("a", None)]}
    act_table = _act_table()

    blocked = apply_discourse_act(
        DiscourseAct(kind="go", target="b"), world, "p", act_table,
        valid_locations={"a", "b"}, location_graph=graph,
    )
    assert blocked is True
    assert world.entity("p").location == "a"
    assert world.has_event("domain_action", verb="BlockedMove", target="b", reason="blocked")

    world.story.apply({"unlocked": 1})
    allowed = apply_discourse_act(
        DiscourseAct(kind="go", target="b"), world, "p", act_table,
        valid_locations={"a", "b"}, location_graph=graph,
    )
    assert allowed is True
    assert world.entity("p").location == "b"


def test_no_graph_defined_preserves_full_legacy_connectivity():
    world = _world_with_player("a")

    handled = apply_discourse_act(
        DiscourseAct(kind="go", target="z"), world, "p", _act_table(),
        valid_locations={"a", "z"}, location_graph=None,
    )

    assert handled is True
    assert world.entity("p").location == "z"


def test_examine_a_co_located_entity_succeeds():
    world = _world_with_player("study")
    world.add_entity(Entity(id="ledger", type="object", location="study"))

    handled = apply_discourse_act(
        DiscourseAct(kind="examine", target="ledger"), world, "p", _act_table(target_kind="entity"),
    )

    assert handled is True
    assert world.has_event("domain_action", verb="Examine", object="ledger")


def test_examine_a_real_but_distant_entity_is_rejected_as_not_visible():
    world = _world_with_player("garden")
    world.add_entity(Entity(id="ledger", type="object", location="study"))

    handled = apply_discourse_act(
        DiscourseAct(kind="examine", target="ledger"), world, "p", _act_table(target_kind="entity"),
    )

    assert handled is True  # recognized attempt, just rejected
    assert not world.has_event("domain_action", verb="Examine")
    assert world.has_event("domain_action", verb="NotVisible", target="ledger")


def test_examine_a_nonexistent_entity_is_also_rejected_as_not_visible():
    world = _world_with_player("garden")

    handled = apply_discourse_act(
        DiscourseAct(kind="examine", target="nothing_by_this_name"), world, "p", _act_table(target_kind="entity"),
    )

    assert handled is True
    assert not world.has_event("domain_action", verb="Examine")
    assert world.has_event("domain_action", verb="NotVisible", target="nothing_by_this_name")


def test_examine_without_target_kind_is_unaffected_by_visibility():
    """Backward compatibility: an act with no target_kind (the default)
    keeps firing regardless of location, exactly as before this feature."""
    world = _world_with_player("garden")
    world.add_entity(Entity(id="ledger", type="object", location="study"))

    handled = apply_discourse_act(
        DiscourseAct(kind="examine", target="ledger"), world, "p", _act_table(),  # no target_kind
    )

    assert handled is True
    assert world.has_event("domain_action", verb="Examine", object="ledger")


# -- reachable() precondition helper (docs/08-formal-logic-for-beats.md §4) --


def test_reachable_is_true_for_a_direct_exit():
    world = WorldState()
    world.location_graph = {"garden": [("drawing_room", None)], "drawing_room": [("garden", None)]}

    assert _build_precondition_env(world)["reachable"]("garden", "drawing_room") is True


def test_reachable_is_true_transitively_across_multiple_hops():
    """The actual point of this helper: garden -> study isn't a direct
    exit anywhere, only garden -> drawing_room -> study -- something the
    one-hop lookups apply_discourse_act/LLMDiscourseParser each do on
    their own can't answer, but a multi-hop BFS can."""
    world = WorldState()
    world.location_graph = {
        "garden": [("drawing_room", None)],
        "drawing_room": [("garden", None), ("study", None)],
        "study": [("drawing_room", None)],
    }

    assert _build_precondition_env(world)["reachable"]("garden", "study") is True


def test_reachable_is_false_when_no_path_exists():
    world = WorldState()
    world.location_graph = {"a": [("b", None)], "b": [("a", None)], "c": []}

    assert _build_precondition_env(world)["reachable"]("a", "c") is False


def test_reachable_is_true_for_the_same_location():
    world = WorldState()
    world.location_graph = {"a": []}

    assert _build_precondition_env(world)["reachable"]("a", "a") is True


def test_reachable_respects_a_gated_exit():
    world = WorldState()
    world.location_graph = {
        "a": [("b", lambda w: w.story.get("unlocked") >= 1)],
        "b": [("a", None)],
    }

    assert _build_precondition_env(world)["reachable"]("a", "b") is False

    world.story.apply({"unlocked": 1})
    assert _build_precondition_env(world)["reachable"]("a", "b") is True


def test_reachable_defaults_to_true_everywhere_when_no_graph_is_authored():
    """docs/07-action-legality.md's legacy-connectivity default applies
    here too: a story with no locations: graph gets full connectivity in
    reachable() as well, not just in apply_discourse_act."""
    world = WorldState()
    assert world.location_graph is None

    assert _build_precondition_env(world)["reachable"]("anywhere", "elsewhere") is True


def test_reachable_is_usable_from_an_actual_beats_yaml_style_precondition():
    world = WorldState()
    world.location_graph = {
        "garden": [("drawing_room", None)],
        "drawing_room": [("garden", None), ("study", None)],
        "study": [("drawing_room", None)],
    }

    test = _compile_precondition("reachable('garden', 'study') and not reachable('garden', 'cellar')")

    assert test(world) is True
