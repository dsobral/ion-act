"""Loads LLM system prompts from a story's own content -- kept as story
content (per-story, hand-editable without touching code), not baked into
`llm_narrator.py`/`llm_discourse.py` (docs/04-llm-plugin.md). Only ever
read when `--llm` is actually enabled (`main.py::_enable_llm`), so
`content.load_story()` itself stays exactly as LLM-agnostic as before.

A story's optional `prompts/` directory:
    prompts/narrator.md      -- the general narration system prompt (the
                                 "narrative guide": tone, style,
                                 constraints). Falls back to
                                 DEFAULT_NARRATOR_PROMPT if missing.
    prompts/discourse.md     -- the input-classification system prompt.
                                 Falls back to DEFAULT_DISCOURSE_PROMPT.
    prompts/<entity_id>.md   -- a per-character voice/persona snippet,
                                 appended to the narrator prompt when
                                 narrating that specific character. Purely
                                 additive -- a story with no character
                                 files still works, just without
                                 character-specific voice guidance.

Files use `$name`-style placeholders (`string.Template`, not `str.format`)
specifically so a literal JSON example -- like the one
DEFAULT_DISCOURSE_PROMPT shows the model -- can appear in a prompt file
without every `{`/`}` needing to be escaped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from string import Template

DEFAULT_NARRATOR_PROMPT = Template(
    "You write a single line of in-character narration or dialogue for a "
    "text-based interactive story. Output ONLY the line itself -- no "
    "quotation marks, no stage directions, no explanation, no character "
    "name prefix. Keep it under $max_words words."
)

DEFAULT_DISCOURSE_PROMPT = Template(
    "You classify a player's typed input into exactly one action for a "
    "text-based interactive story. "
    "Valid kinds: $kinds. If the input doesn't clearly match one of "
    'these, use "none" -- do not guess. '
    "Valid targets (if any apply): $targets. "
    "Respond with JSON only, no other text: "
    '{"kind": <one of the valid kinds>, "target": <a valid target id, or null>, '
    '"confidence": <0.0 to 1.0>}.'
)

_RESERVED_STEMS = {"narrator", "discourse"}


@dataclass
class PromptSet:
    narrator: Template = field(default_factory=lambda: DEFAULT_NARRATOR_PROMPT)
    discourse: Template = field(default_factory=lambda: DEFAULT_DISCOURSE_PROMPT)
    characters: dict[str, str] = field(default_factory=dict)


def load_prompts(content_dir: str | Path) -> PromptSet:
    """Loads a story's prompts/ directory, if present. Every piece is
    independently optional -- a story can override just one character's
    voice and nothing else, or nothing at all."""
    prompts_dir = Path(content_dir) / "prompts"
    if not prompts_dir.exists():
        return PromptSet()

    narrator = _load_template(prompts_dir / "narrator.md", DEFAULT_NARRATOR_PROMPT)
    discourse = _load_template(prompts_dir / "discourse.md", DEFAULT_DISCOURSE_PROMPT)

    characters: dict[str, str] = {}
    for path in sorted(prompts_dir.glob("*.md")):
        if path.stem in _RESERVED_STEMS:
            continue
        text = path.read_text(encoding="utf-8").strip()
        if text:
            characters[path.stem] = text

    return PromptSet(narrator=narrator, discourse=discourse, characters=characters)


def _load_template(path: Path, default: Template) -> Template:
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    return Template(text) if text else default
