"""ion_act/llm_narrator.py: prompt-budget assembly (pure, no network) and
the transparent-fallback contract, all via mocking `ion_act.llm_narrator.chat`
-- no real LLM/server required (docs/04-llm-plugin.md)."""

from unittest.mock import patch

from ion_act.llm_client import LLMConfig
from ion_act.llm_narrator import LLMNarrator
from ion_act.llm_prompts import PromptSet
from ion_act.memory import AgentMemory
from ion_act.template_narrator import TemplateNarrator
from ion_act.world import Entity, Event, WorldState


def make_world():
    world = WorldState()
    world.add_entity(
        Entity(id="colonel_whitfield", type="character", location="drawing_room", properties={"name": "Colonel Whitfield"})
    )
    return world


def say_event(turn, text, **payload):
    return Event(turn=turn, kind="domain_action", entity_id="colonel_whitfield", payload={"verb": "Say", "text": text, **payload})


def test_build_messages_includes_recent_history_in_chronological_order():
    world = make_world()
    memory = AgentMemory()
    memory.remember(say_event(0, "first line"))
    memory.remember(say_event(1, "second line"))
    world.agent_memories["colonel_whitfield"] = memory

    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator())
    event = say_event(2, "third line, in progress")

    messages = narrator._build_messages(event, world)
    user_content = messages[1]["content"]

    assert "Colonel Whitfield" in user_content
    assert user_content.index("first line") < user_content.index("second line")
    assert "does not repeat those verbatim" in user_content


def test_build_messages_omits_history_section_when_memory_is_empty():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()

    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator())
    event = say_event(0, "opening line")

    messages = narrator._build_messages(event, world)

    assert "recently said" not in messages[1]["content"]


def test_history_is_capped_by_max_history_events_even_if_tokens_would_allow_more():
    world = make_world()
    memory = AgentMemory()
    for i in range(10):
        memory.remember(say_event(i, f"line number {i}"))
    world.agent_memories["colonel_whitfield"] = memory

    config = LLMConfig(base_url="http://x", model="m", context_window=100_000, max_history_events=2)
    narrator = LLMNarrator(config, fallback=TemplateNarrator())

    lines = narrator._recent_history_lines(memory)

    assert len(lines) == 2
    assert lines == ["line number 8", "line number 9"]  # most recent two, chronological order


def test_history_is_capped_by_token_budget_even_under_the_event_count_cap():
    world = make_world()
    memory = AgentMemory()
    long_line = "word " * 500  # comfortably exceeds a tiny budget
    memory.remember(say_event(0, long_line))
    memory.remember(say_event(1, "short"))
    world.agent_memories["colonel_whitfield"] = memory

    # a tiny context window leaves almost no budget after max_response_tokens + overhead
    config = LLMConfig(base_url="http://x", model="m", context_window=350, max_response_tokens=10, max_history_events=10)
    narrator = LLMNarrator(config, fallback=TemplateNarrator())

    lines = narrator._recent_history_lines(memory)

    assert long_line not in lines  # didn't fit
    assert lines == ["short"] or lines == []  # only what fits, if anything


def test_realize_returns_the_llm_line_on_success():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator())
    event = say_event(0, "fallback text")

    with patch("ion_act.llm_narrator.chat", return_value='"A fresh generated line."'):
        result = narrator.realize(event, world)

    assert result == "A fresh generated line."  # surrounding quotes stripped


def test_realize_falls_back_when_chat_returns_none():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    fallback = TemplateNarrator({"Say": "{text}"})
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=fallback)
    event = say_event(0, "fallback text")

    with patch("ion_act.llm_narrator.chat", return_value=None):
        result = narrator.realize(event, world)

    assert result == "fallback text"


def test_realize_falls_back_when_chat_returns_an_empty_or_whitespace_string():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    fallback = TemplateNarrator({"Say": "{text}"})
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=fallback)
    event = say_event(0, "fallback text")

    with patch("ion_act.llm_narrator.chat", return_value="   "):
        result = narrator.realize(event, world)

    assert result == "fallback text"


def test_realize_falls_back_when_chat_raises():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    fallback = TemplateNarrator({"Say": "{text}"})
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=fallback)
    event = say_event(0, "fallback text")

    with patch("ion_act.llm_narrator.chat", side_effect=RuntimeError("boom")):
        result = narrator.realize(event, world)

    assert result == "fallback text"


def test_realize_delegates_non_say_domain_actions_straight_to_fallback():
    """The LLM is reserved for character speech (docs/04-llm-plugin.md) --
    scene narration and clue reveals carry exact, plot-critical text a
    free improvisation could drift or blur, so a domain_action with any
    verb other than "Say" must skip the LLM entirely, not just fall back
    to it on failure."""
    world = make_world()
    fallback = TemplateNarrator({"RevealLedger": "The ledger lies open."})
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=fallback)
    event = Event(turn=0, kind="domain_action", entity_id="narrator", payload={"verb": "RevealLedger"})

    with patch("ion_act.llm_narrator.chat") as mock_chat:
        result = narrator.realize(event, world)

    assert mock_chat.called is False
    assert result == "The ledger lies open."


def test_build_messages_frames_the_system_prompt_as_roleplaying_the_character():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator())

    messages = narrator._build_messages(say_event(0, "anything"), world)

    assert "roleplaying as Colonel Whitfield" in messages[0]["content"]


def test_build_messages_marks_the_pre_chosen_line_as_tone_reference_only():
    """The deterministic line a reactive rule already picked (cast.yaml's
    variant pools) must be clearly labeled as non-repeatable reference,
    not shown as unmarked situational context -- otherwise the model
    tends to just echo it back verbatim."""
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator())

    messages = narrator._build_messages(say_event(0, "I've already told you where I was."), world)

    user_content = messages[1]["content"]
    assert "tone reference only" in user_content
    assert "I've already told you where I was." in user_content


def test_build_messages_surfaces_the_triggering_goal_kind_as_context():
    """cast.yaml's variant rules now emit `goal` (the reactive rule's
    goal_kind, e.g. "deflect") alongside mood -- this is the "why" behind
    the line, not just its emotional coloring."""
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator())

    messages = narrator._build_messages(say_event(0, "anything", mood="irritated", goal="deflect"), world)

    user_content = messages[1]["content"]
    assert "mood: irritated" in user_content
    assert "goal: deflect" in user_content


def test_realize_delegates_non_domain_action_events_straight_to_fallback():
    world = make_world()
    fallback = TemplateNarrator()
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=fallback)
    event = Event(turn=0, kind="moved", entity_id="colonel_whitfield", payload={"old": "a", "new": "b"})

    with patch("ion_act.llm_narrator.chat") as mock_chat:
        result = narrator.realize(event, world)

    assert mock_chat.called is False
    assert result is None  # TemplateNarrator's own answer for a non-domain_action event


def test_clean_truncates_long_responses_regardless_of_the_length_instruction():
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m", max_response_tokens=200), fallback=TemplateNarrator(), max_chars=20)

    cleaned = narrator._clean("this response is much longer than the configured max_chars limit")

    assert len(cleaned) <= 24  # 20 + "..." margin
    assert cleaned.endswith("...")


def test_max_words_and_max_chars_default_from_config_when_not_overridden():
    config = LLMConfig(base_url="http://x", model="m", max_words=80, max_chars=1000)

    narrator = LLMNarrator(config, fallback=TemplateNarrator())

    assert narrator.max_words == 80
    assert narrator.max_chars == 1000


def test_explicit_constructor_args_override_config_values():
    config = LLMConfig(base_url="http://x", model="m", max_words=80, max_chars=1000)

    narrator = LLMNarrator(config, fallback=TemplateNarrator(), max_words=15, max_chars=100)

    assert narrator.max_words == 15
    assert narrator.max_chars == 100


def test_a_characters_own_prompt_file_is_layered_onto_the_narrator_prompt():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    prompts = PromptSet(characters={"colonel_whitfield": "Speaks in a gruff, blustery, military manner."})
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator(), prompts=prompts)

    messages = narrator._build_messages(say_event(0, "anything"), world)

    assert "gruff, blustery, military manner" in messages[0]["content"]


def test_a_character_with_no_persona_file_gets_only_the_base_narrator_prompt():
    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    prompts = PromptSet(characters={"miss_delacroix": "some other character's voice"})
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator(), prompts=prompts)

    messages = narrator._build_messages(say_event(0, "anything"), world)

    assert "some other character's voice" not in messages[0]["content"]


def test_narrator_prompt_template_placeholder_is_filled_from_max_words():
    prompts = PromptSet()  # the built-in default, which uses $max_words
    narrator = LLMNarrator(LLMConfig(base_url="http://x", model="m"), fallback=TemplateNarrator(), prompts=prompts, max_words=17)

    world = make_world()
    world.agent_memories["colonel_whitfield"] = AgentMemory()
    messages = narrator._build_messages(say_event(0, "anything"), world)

    assert "17 words" in messages[0]["content"]
