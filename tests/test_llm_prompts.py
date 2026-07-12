"""ion_act/llm_prompts.py: loading a story's optional prompts/ directory,
falling back to the built-in defaults for anything missing."""

from ion_act.llm_prompts import DEFAULT_DISCOURSE_PROMPT, DEFAULT_NARRATOR_PROMPT, load_prompts


def test_a_story_with_no_prompts_directory_gets_the_built_in_defaults():
    prompts = load_prompts("content/the_handshake")

    assert prompts.narrator.template == DEFAULT_NARRATOR_PROMPT.template
    assert prompts.discourse.template == DEFAULT_DISCOURSE_PROMPT.template
    assert prompts.characters == {}


def test_a_story_with_a_prompts_directory_loads_its_own_narrator_and_characters():
    prompts = load_prompts("content/tea_for_three")

    assert "Tea for Three" in prompts.narrator.template
    assert set(prompts.characters) == {"colonel_whitfield", "miss_delacroix"}
    assert "blustery" in prompts.characters["colonel_whitfield"]


def test_missing_discourse_md_falls_back_to_the_default_even_when_narrator_md_exists():
    """Tea for Three deliberately has no prompts/discourse.md -- proves
    each piece falls back independently, not all-or-nothing."""
    prompts = load_prompts("content/tea_for_three")

    assert prompts.discourse.template == DEFAULT_DISCOURSE_PROMPT.template


def test_narrator_template_substitutes_max_words():
    prompts = load_prompts("content/tea_for_three")

    rendered = prompts.narrator.safe_substitute(max_words=42)

    assert "42" in rendered


def test_discourse_default_template_contains_literal_json_braces_unescaped():
    """string.Template (not str.format) is used specifically so a prompt
    file can show the model a literal JSON example without every brace
    needing to be doubled -- this is the built-in default doing exactly
    that."""
    rendered = DEFAULT_DISCOURSE_PROMPT.safe_substitute(kinds="accuse, examine", targets="(none)")

    assert '{"kind"' in rendered
