"""ion_act/llm_discourse.py: the escalating fallback-first design and
defensive JSON parsing, all via mocking `ion_act.llm_discourse.chat` --
no real LLM/server required (docs/04-llm-plugin.md)."""

from unittest.mock import patch

from ion_act.discourse import KeywordDiscourseParser
from ion_act.llm_client import LLMConfig
from ion_act.llm_discourse import LLMDiscourseParser
from ion_act.world import Entity, WorldState


def make_parser(confidence_threshold=0.5, always_classify=False):
    fallback = KeywordDiscourseParser({"accuse": "accuse", "examine": "examine"})
    config = LLMConfig(base_url="http://x", model="m", always_classify=always_classify)
    return LLMDiscourseParser(
        config,
        fallback=fallback,
        valid_kinds=["accuse", "examine"],
        valid_targets=["colonel_whitfield", "sugar_bowl"],
        confidence_threshold=confidence_threshold,
    )


def test_a_keyword_match_short_circuits_without_calling_the_llm():
    parser = make_parser()

    with patch("ion_act.llm_discourse.chat") as mock_chat:
        result = parser.parse("accuse colonel_whitfield")

    assert mock_chat.called is False
    assert result.kind == "accuse"
    assert result.target == "colonel_whitfield"


def test_a_genuine_miss_escalates_to_the_llm():
    parser = make_parser()

    response = '{"kind": "accuse", "target": "colonel_whitfield", "confidence": 0.9}'
    with patch("ion_act.llm_discourse.chat", return_value=response) as mock_chat:
        result = parser.parse("i bet it was him, given the letter")

    assert mock_chat.called is True
    assert result.kind == "accuse"
    assert result.target == "colonel_whitfield"


def test_explicit_none_kind_from_the_llm_returns_none():
    parser = make_parser()

    response = '{"kind": "none", "target": null, "confidence": 0.95}'
    with patch("ion_act.llm_discourse.chat", return_value=response):
        assert parser.parse("what a nice day") is None


def test_low_confidence_is_treated_as_no_match():
    parser = make_parser(confidence_threshold=0.5)

    response = '{"kind": "accuse", "target": "colonel_whitfield", "confidence": 0.2}'
    with patch("ion_act.llm_discourse.chat", return_value=response):
        assert parser.parse("maybe possibly not sure") is None


def test_a_kind_outside_the_stories_vocabulary_is_rejected():
    parser = make_parser()

    response = '{"kind": "launch_missiles", "confidence": 0.99}'
    with patch("ion_act.llm_discourse.chat", return_value=response):
        assert parser.parse("do something wild") is None


def test_malformed_json_degrades_to_none_without_raising():
    parser = make_parser()

    with patch("ion_act.llm_discourse.chat", return_value="not json at all"):
        assert parser.parse("gibberish input") is None


def test_an_unparseable_confidence_value_degrades_to_none():
    parser = make_parser()

    response = '{"kind": "accuse", "target": "colonel_whitfield", "confidence": "very sure"}'
    with patch("ion_act.llm_discourse.chat", return_value=response):
        assert parser.parse("something ambiguous") is None


def test_llm_unavailable_degrades_to_none_not_a_second_fallback_attempt():
    parser = make_parser()

    with patch("ion_act.llm_discourse.chat", return_value=None) as mock_chat:
        result = parser.parse("something the keyword parser can't handle")

    assert mock_chat.called is True
    assert result is None


def test_chat_raising_degrades_to_none_without_propagating():
    parser = make_parser()

    with patch("ion_act.llm_discourse.chat", side_effect=RuntimeError("boom")):
        assert parser.parse("anything at all") is None


def test_confidence_threshold_defaults_from_config_when_not_overridden():
    config = LLMConfig(base_url="http://x", model="m", confidence_threshold=0.9)
    parser = LLMDiscourseParser(config, fallback=KeywordDiscourseParser({}), valid_kinds=["accuse"])

    assert parser.confidence_threshold == 0.9


# -- always_classify: the LLM is asked first, not just on a keyword miss --


def test_always_classify_asks_the_llm_even_for_input_the_keyword_parser_would_match():
    parser = make_parser(always_classify=True)

    response = '{"kind": "accuse", "target": "colonel_whitfield", "confidence": 0.9}'
    with patch("ion_act.llm_discourse.chat", return_value=response) as mock_chat:
        result = parser.parse("accuse colonel_whitfield")

    assert mock_chat.called is True  # inverted order: LLM tried first, not last
    assert result.kind == "accuse"


def test_always_classify_does_not_second_guess_a_confident_llm_none():
    parser = make_parser(always_classify=True)

    response = '{"kind": "none", "confidence": 0.95}'
    with patch("ion_act.llm_discourse.chat", return_value=response):
        with patch.object(parser.fallback, "parse") as mock_fallback:
            result = parser.parse("accuse colonel_whitfield")  # keyword parser *would* match this

    assert result is None
    assert mock_fallback.called is False  # the LLM's confident "none" is a real answer


def test_always_classify_falls_back_to_the_keyword_parser_when_the_llm_is_unavailable():
    parser = make_parser(always_classify=True)

    with patch("ion_act.llm_discourse.chat", return_value=None):
        result = parser.parse("accuse colonel_whitfield")

    assert result.kind == "accuse"  # rescued by the deterministic parser as a safety net
    assert result.target == "colonel_whitfield"


def test_always_classify_falls_back_to_the_keyword_parser_on_low_confidence():
    parser = make_parser(always_classify=True, confidence_threshold=0.9)

    response = '{"kind": "accuse", "target": "colonel_whitfield", "confidence": 0.3}'
    with patch("ion_act.llm_discourse.chat", return_value=response):
        result = parser.parse("accuse colonel_whitfield")

    assert result.kind == "accuse"  # the keyword parser still recognizes this input


def test_always_classify_falls_back_and_still_returns_none_if_neither_matches():
    parser = make_parser(always_classify=True)

    with patch("ion_act.llm_discourse.chat", return_value=None):
        assert parser.parse("completely unmatchable gibberish") is None


def test_build_messages_lists_the_stories_own_vocabulary_and_targets():
    parser = make_parser()

    messages = parser._build_messages("some free text")

    system = messages[0]["content"]
    assert "accuse" in system and "examine" in system and "none" in system
    assert "colonel_whitfield" in system and "sugar_bowl" in system
    assert messages[1]["content"] == 'Player typed: "some free text"'


# -- dynamic, per-turn vocabulary scoping (docs/07-action-legality.md) --


def _world_with_graph():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))
    world.add_entity(Entity(id="colonel_whitfield", type="character", location="drawing_room"))
    world.add_entity(Entity(id="ledger", type="object", location="study"))
    graph = {
        "garden": [("drawing_room", None)],
        "drawing_room": [("garden", None), ("study", None)],
        "study": [("drawing_room", None)],
    }
    return world, graph


def make_dynamic_parser(**overrides):
    world, graph = _world_with_graph()
    fallback = KeywordDiscourseParser({"accuse": "accuse", "examine": "examine", "go": "go"})
    config = LLMConfig(base_url="http://x", model="m")
    kwargs = dict(
        config=config,
        fallback=fallback,
        valid_kinds=["accuse", "examine", "go"],
        world=world,
        player_id="detective",
        location_graph=graph,
        all_locations=["garden", "drawing_room", "study"],
    )
    kwargs.update(overrides)
    return LLMDiscourseParser(**kwargs), world


def test_dynamic_targets_exclude_a_location_not_reachable_from_here():
    """From the garden, the study (only reachable via the drawing room)
    must not be offered to the model at all -- the core ask: don't even
    present study as an option when it isn't directly reachable."""
    parser, _world = make_dynamic_parser()

    messages = parser._build_messages("go somewhere")

    system = messages[0]["content"]
    assert "drawing_room" in system
    assert "study" not in system


def test_dynamic_targets_include_only_entities_at_the_players_own_location():
    parser, _world = make_dynamic_parser()

    messages = parser._build_messages("examine something")

    system = messages[0]["content"]
    assert "colonel_whitfield" not in system  # in the drawing room, not the garden
    assert "ledger" not in system  # in the study


def test_dynamic_targets_update_as_the_player_moves():
    parser, world = make_dynamic_parser()
    world.move("detective", "drawing_room")

    messages = parser._build_messages("go somewhere")

    system = messages[0]["content"]
    assert "study" in system  # now reachable
    assert "garden" in system
    assert "colonel_whitfield" in system  # now co-located


def test_dynamic_mode_states_the_players_current_location_for_context():
    """The context sentence -- not just a narrower list -- is what gives a
    capable model a shot at mapping vague phrasing ("go inside") to the
    one place actually reachable from here (docs/07-action-legality.md)."""
    parser, _world = make_dynamic_parser()

    messages = parser._build_messages("go inside")

    assert "currently at: garden" in messages[0]["content"]


def test_a_gated_exit_is_excluded_until_its_precondition_holds():
    world, graph = _world_with_graph()
    graph["drawing_room"] = [("garden", None), ("study", lambda w: w.story.get("unlocked") >= 1)]
    world.move("detective", "drawing_room")
    parser, _ = make_dynamic_parser(world=world, location_graph=graph)

    messages = parser._build_messages("go somewhere")
    assert "study" not in messages[0]["content"]

    world.story.apply({"unlocked": 1})
    messages = parser._build_messages("go somewhere")
    assert "study" in messages[0]["content"]


def test_no_location_graph_falls_back_to_all_known_locations():
    """A story with no locations: graph authored (e.g. The Handshake) still
    gets full legacy connectivity in the LLM's vocabulary too, not just in
    apply_discourse_act's enforcement."""
    parser, _world = make_dynamic_parser(location_graph=None)

    messages = parser._build_messages("go somewhere")

    system = messages[0]["content"]
    assert "study" in system and "drawing_room" in system


def test_without_world_or_player_id_falls_back_to_the_static_valid_targets():
    """Backward compatible: direct construction without world/player_id
    (as every other test in this file does) keeps the old static-list
    behavior, with no "currently at" sentence."""
    parser = make_parser()

    messages = parser._build_messages("some free text")

    assert "currently at" not in messages[0]["content"]
