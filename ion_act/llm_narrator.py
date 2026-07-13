"""LLM-backed Narrator -- optional, behind the same `Narrator` protocol as
`TemplateNarrator` (docs/04-llm-plugin.md). Generates history-aware
surface text instead of picking from a fixed template/pool, using the
acting character's own tier-2 `AgentMemory` (docs/03-memory-model.md) --
not the full omniscient `world.events` -- so what it "remembers" matches
what that character has actually witnessed.

Never load-bearing: any failure (LLM unavailable, malformed/empty
response) transparently falls back to whatever `Narrator` it wraps,
typically the story's own `TemplateNarrator`. The engine never depends on
this module being usable, and nothing here changes what happens in the
story -- only how it's described.
"""

from __future__ import annotations

from typing import Any

from ion_act.llm_client import LLMConfig, chat, estimate_tokens
from ion_act.llm_prompts import PromptSet
from ion_act.memory import AgentMemory
from ion_act.narrator import Narrator
from ion_act.world import Event, WorldState

# Fixed buffer subtracted from context_window before spending the rest on
# history, to leave room for the system prompt + situation text
# themselves (which also cost tokens but are cheap and roughly constant).
_PROMPT_OVERHEAD_TOKENS = 300


class LLMNarrator:
    def __init__(
        self,
        config: LLMConfig,
        fallback: Narrator,
        prompts: PromptSet | None = None,
        max_words: int | None = None,
        max_chars: int | None = None,
    ) -> None:
        self.config = config
        self.fallback = fallback
        self.prompts = prompts or PromptSet()
        # Explicit overrides win; otherwise these come from config, which is
        # what --llm's env-var wiring actually sets (docs/04-llm-plugin.md).
        self.max_words = max_words if max_words is not None else config.max_words
        self.max_chars = max_chars if max_chars is not None else config.max_chars

    def realize(self, event: Event, world: WorldState) -> str | None:
        if event.kind != "domain_action":
            # Nothing to narrate either way -- same rule as TemplateNarrator.
            return self.fallback.realize(event, world)

        if event.payload.get("verb") != "Say":
            # The LLM is reserved for actual character speech, not scene
            # narration/clue reveals/plot resolution (Collapse, Reveal*,
            # Confront*, Confess, Timeout, BlockedMove, NotVisible, ...).
            # Those carry exact, plot-critical text a free improvisation
            # could drift or blur -- a real risk with no matching upside,
            # since "novel but believable" is exactly what's valuable for a
            # character's own line and largely beside the point for
            # narration of an event. See docs/04-llm-plugin.md.
            return self.fallback.realize(event, world)

        try:
            messages = self._build_messages(event, world)
            raw = chat(
                self.config,
                messages,
                max_tokens=self.config.max_response_tokens,
                temperature=self.config.temperature,
            )
            line = self._clean(raw) if raw else None
            if line:
                return line
        except Exception:  # deliberately broad -- must never break the story
            pass

        return self.fallback.realize(event, world)

    # -- prompt assembly (pure, unit-testable without any network) --------

    def _build_messages(self, event: Event, world: WorldState) -> list[dict[str, str]]:
        """Called only for `Say` events (see realize()) -- this is a
        roleplay/dialogue-generation prompt, not a narration one. `event`'s
        `text` payload (the line a deterministic reactive rule, e.g.
        cast.yaml, already picked) is shown separately as tone reference
        only, explicitly marked don't-repeat -- otherwise it reads as
        generic situational context and the model tends to just echo it
        back verbatim."""
        actor_name = _display_name(event.entity_id, world)
        sample_line = event.payload.get("text")
        extra = {k: v for k, v in event.payload.items() if k not in ("verb", "text")}

        # "You are roleplaying as X" -- the goal is a sentence *from* the
        # character, not narration *about* them (docs/04-llm-plugin.md).
        system = f"You are roleplaying as {actor_name}. " + self.prompts.narrator.safe_substitute(
            max_words=self.max_words
        )
        persona = self.prompts.characters.get(event.entity_id or "")
        if persona:
            # Additive, not a replacement -- the general narrative-guide
            # prompt still applies; this layers the character's own voice
            # on top of it.
            system = f"{system}\n\n{persona}"

        situation = [f"Character: {actor_name}"]
        for key, value in extra.items():  # e.g. mood, goal (the triggering reactive rule's kind)
            situation.append(f"{key}: {_display_value(value, world)}")

        memory = world.agent_memories.get(event.entity_id)
        history = self._recent_history_lines(memory) if memory else []

        user_parts = ["\n".join(situation)]
        if sample_line:
            user_parts.append(
                f'Sample line for tone reference only, do not repeat it: "{sample_line}"'
            )
        if history:
            bullets = "\n".join(f"- {line}" for line in history)
            user_parts.append(
                f"This character has recently said/done:\n{bullets}\n"
                "Speak a new line that fits the situation and does not repeat "
                "those verbatim."
            )
        else:
            user_parts.append("Speak a line that fits the situation.")

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": "\n\n".join(user_parts)},
        ]

    def _recent_history_lines(self, memory: AgentMemory) -> list[str]:
        """Most-recent-first selection from `memory`, capped by *both*
        `config.max_history_events` and the remaining token budget
        (`context_window - max_response_tokens - overhead`) -- a small
        local model doesn't benefit from long context even when it
        technically fits, so the event-count cap is a real limit, not
        just a backstop for the token budget."""
        budget = self.config.context_window - self.config.max_response_tokens - _PROMPT_OVERHEAD_TOKENS
        lines: list[str] = []
        used = 0
        for event in reversed(memory.events):
            text = _describe_event(event)
            if not text:
                continue
            cost = estimate_tokens(text)
            if used + cost > budget:
                break
            lines.append(text)
            used += cost
            if len(lines) >= self.config.max_history_events:
                break
        lines.reverse()  # chronological order in the prompt
        return lines

    # -- response post-processing -----------------------------------------

    def _clean(self, raw: str) -> str | None:
        text = raw.strip()
        if not text:
            return None
        if len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]:
            text = text[1:-1].strip()
        if not text:
            return None
        if len(text) > self.max_chars:
            text = text[: self.max_chars].rstrip() + "..."
        return text


def _describe_event(event: Event) -> str:
    if event.kind != "domain_action":
        return ""
    verb = event.payload.get("verb", "")
    text = event.payload.get("text")
    if text:
        return str(text)
    args = {k: v for k, v in event.payload.items() if k not in ("verb", "text")}
    if args:
        return f"{verb} ({', '.join(f'{k}={v}' for k, v in args.items())})"
    return verb


def _display_name(entity_id: str | None, world: WorldState) -> str:
    if entity_id is None:
        return "Someone"
    entity = world.entities.get(entity_id)
    if entity is not None:
        return str(entity.get("name", entity_id))
    return entity_id


def _display_value(value: Any, world: WorldState) -> Any:
    if isinstance(value, str) and value in world.entities:
        return _display_name(value, world)
    return value
