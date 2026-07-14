"""current_targets()/available_acts() (ion_act/discourse.py, promoted from
LLMDiscourseParser._current_targets, docs/13-web-view-implementation.md):
the enumeration a point-and-click UI needs (docs/12-web-view-design.md §2),
and the exact three-way bucket confirmed against content/tea_for_three's
own discourse.yaml -- move/entity/free-text/none.
"""

from ion_act.content import load_story
from ion_act.discourse import available_acts, current_targets


def _write_story(content_dir):
    (content_dir / "entities.yaml").write_text(
        "player: p\n"
        "locations:\n"
        "  a:\n    exits: [b]\n"
        "  b:\n    exits: [a, {to: c, requires: \"story('unlocked') >= 1\"}]\n"
        "  c:\n    exits: [b]\n"
        "story_values:\n  unlocked: 0\n"
        "entities:\n"
        "  - id: p\n    type: character\n    location: a\n"
        "  - id: n\n    type: character\n    location: a\n    properties: {name: 'N'}\n",
        encoding="utf-8",
    )
    (content_dir / "beats.yaml").write_text("beats: []\n", encoding="utf-8")
    (content_dir / "view_actions.yaml").write_text(
        "intro: hi\nlocation_descriptions: {a: 'A', b: 'B', c: 'C'}\ntemplates: {}\n",
        encoding="utf-8",
    )
    (content_dir / "discourse.yaml").write_text(
        "verbs:\n"
        "  - {phrase: go, kind: go}\n"
        "  - {phrase: examine, kind: examine}\n"
        "  - {phrase: ask about, kind: ask_about}\n"
        "  - {phrase: leave, kind: leave}\n"
        "acts:\n"
        "  go: {special: move}\n"
        "  examine: {domain_verb: Examine, arg: object, target_kind: entity}\n"
        "  ask_about: {domain_verb: AskAbout, arg: topic}\n"
        "  leave: {domain_verb: Leave}\n",
        encoding="utf-8",
    )


def test_current_targets_only_lists_the_one_hop_reachable_location(tmp_path):
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")

    current, reachable, visible = current_targets(
        story.world, "p", story.location_graph, story.location_descriptions.keys()
    )

    assert current == "a"
    assert reachable == ["b"]  # not "c" -- two hops away, not a direct exit from "a"
    assert visible == ["n"]


def test_current_targets_respects_a_gate_still_closed(tmp_path):
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")
    story.world.move("p", "b")

    _current, reachable, _visible = current_targets(
        story.world, "p", story.location_graph, story.location_descriptions.keys()
    )
    assert reachable == ["a"]  # "c" gated behind unlocked >= 1, currently 0


def test_current_targets_reflects_a_gate_once_open(tmp_path):
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")
    story.world.move("p", "b")
    story.world.story.apply({"unlocked": 1})

    _current, reachable, _visible = current_targets(
        story.world, "p", story.location_graph, story.location_descriptions.keys()
    )
    assert reachable == ["a", "c"]


def test_available_acts_buckets_move_entity_freetext_and_none(tmp_path):
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")

    acts = available_acts(story, "p")

    assert acts["go"] == ["b"]           # move -> reachable locations
    assert acts["examine"] == ["n"]      # target_kind entity -> co-located entities
    assert acts["ask_about"] is None     # free-text target -- not enumerable
    assert acts["leave"] == []           # no target needed at all


def test_available_acts_tracks_the_actors_own_location_not_the_players(tmp_path):
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")
    story.world.move("n", "b")

    acts_for_n = available_acts(story, "n")
    assert acts_for_n["go"] == ["a"]  # reachable from b (c is gated)
