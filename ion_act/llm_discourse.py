"""LLM-backed DiscourseParser -- optional, behind the same `DiscourseParser`
protocol as `KeywordDiscourseParser` (docs/04-llm-plugin.md).

By default *escalating*, not a straight replacement: `fallback.parse(text)`
(the story's own `KeywordDiscourseParser`, already loaded from its
discourse.yaml) is tried first. If it matches, that's returned immediately
-- zero LLM calls for anything the deterministic parser already
understands, which is most input in practice. This matters more against a
small local model than a hosted one: local inference has real latency,
and a free, instant, perfectly-reliable match shouldn't pay for a model
call it doesn't need. Set `config.always_classify = True` (env:
`ION_ACT_LLM_ALWAYS_CLASSIFY=true`) to invert this once the model is
capable/fast enough that the extra round-trip isn't the bottleneck --
worthwhile with a strong cloud model that can pick up nuance the keyword
parser would miss even on otherwise-matchable text.

Either way, a confidence threshold biases toward under-triggering: a
wrong-but-confident act (e.g. an accidental `accuse`) is worse than an
honest miss, since it can silently corrupt story state. Any LLM failure --
unavailable, malformed JSON, unknown kind, low confidence -- always has a
deterministic-parser safety net available (tried second in the default
order, or as a fallback in `always_classify` mode); only if *both* fail
does `parse()` return None.
"""

from __future__ import annotations

import json
from typing import Callable, Iterable, TYPE_CHECKING

from ion_act.discourse import DiscourseAct, DiscourseParser
from ion_act.llm_client import LLMConfig, chat
from ion_act.llm_prompts import PromptSet

if TYPE_CHECKING:
    from ion_act.world import WorldState  # avoids a runtime import cycle

# Classification is a short JSON reply, not prose -- capped independently
# of config.max_response_tokens, which is tuned for LLMNarrator's output.
_CLASSIFICATION_MAX_TOKENS = 100

# Sentinel distinguishing "the LLM was unreachable/unreliable" (worth a
# fallback attempt) from "the LLM confidently said this doesn't apply"
# (a real answer -- None -- that shouldn't be second-guessed by the cheap
# parser).
_UNAVAILABLE = object()


class LLMDiscourseParser:
    def __init__(
        self,
        config: LLMConfig,
        fallback: DiscourseParser,
        valid_kinds: list[str],
        valid_targets: list[str] | None = None,
        prompts: PromptSet | None = None,
        confidence_threshold: float | None = None,
        world: "WorldState | None" = None,
        player_id: str | None = None,
        location_graph: dict[str, list[tuple[str, Callable[["WorldState"], bool] | None]]] | None = None,
        all_locations: Iterable[str] | None = None,
    ) -> None:
        self.config = config
        self.fallback = fallback
        self.valid_kinds = list(valid_kinds)
        # Static fallback vocabulary -- used only if world/player_id aren't
        # given (e.g. direct unit-test construction, docs/04-llm-plugin.md's
        # original design). When they are given (main.py::_enable_llm always
        # provides them), _current_targets() below recomputes a fresh,
        # per-turn scoped vocabulary instead -- see docs/07-action-legality.md
        # §"LLM vocabulary scoping".
        self.valid_targets = list(valid_targets or [])
        self.prompts = prompts or PromptSet()
        self.confidence_threshold = (
            confidence_threshold if confidence_threshold is not None else config.confidence_threshold
        )
        self.world = world
        self.player_id = player_id
        self.location_graph = location_graph
        self.all_locations = set(all_locations) if all_locations is not None else set()

    def parse(self, text: str) -> DiscourseAct | None:
        if self.config.always_classify:
            result = self._classify_with_llm(text)
            return self.fallback.parse(text) if result is _UNAVAILABLE else result

        act = self.fallback.parse(text)
        if act is not None:
            return act
        result = self._classify_with_llm(text)
        return None if result is _UNAVAILABLE else result

    # -- the LLM call + its own defensive parsing --------------------------

    def _classify_with_llm(self, text: str):
        try:
            messages = self._build_messages(text)
            raw = chat(
                self.config,
                messages,
                max_tokens=_CLASSIFICATION_MAX_TOKENS,
                temperature=0.0,
                json_mode=True,
            )
            if not raw:
                return _UNAVAILABLE
            return self._parse_response(raw)
        except Exception:  # deliberately broad -- must never break input handling
            return _UNAVAILABLE

    # -- prompt assembly (pure, unit-testable without any network) --------

    def _current_targets(self) -> tuple[str | None, list[str], list[str]]:
        """Returns (current_location, reachable_locations, visible_entities),
        scoped to *this turn* -- not, e.g., every location the story has
        ever defined (docs/07-action-legality.md's "LLM vocabulary
        scoping"). `current_location` is None when `world`/`player_id`
        weren't given at construction time, signaling callers to fall back
        to the static `self.valid_targets` list instead (backward
        compatible with direct/test construction)."""
        if self.world is None or self.player_id is None:
            return None, [], []

        current = self.world.entity(self.player_id).location
        if self.location_graph is not None:
            exits = self.location_graph.get(current, [])
            reachable = sorted(dest for dest, gate in exits if gate is None or gate(self.world))
        else:
            # No graph authored for this story -- legacy full connectivity
            # (docs/07-action-legality.md), so every known location is a
            # valid `go` target from anywhere.
            reachable = sorted(self.all_locations)

        visible = sorted(e.id for e in self.world.entities_at(current) if e.id != self.player_id)
        return current, reachable, visible

    def _build_messages(self, text: str) -> list[dict[str, str]]:
        kinds = ", ".join(sorted(self.valid_kinds) + ["none"])
        current, reachable, visible = self._current_targets()

        if current is None:
            targets = ", ".join(sorted(self.valid_targets)) if self.valid_targets else "(none)"
            location_context = ""
        else:
            combined = reachable + visible
            targets = ", ".join(combined) if combined else "(none)"
            # This context sentence -- not a $placeholder in the template
            # file -- is what lets a capable model map a vague phrase like
            # "go inside" to the one place actually reachable from here,
            # rather than just being denied a bad guess after the fact
            # (docs/07-action-legality.md). It's engine behavior, not
            # authored prompt content, so a story's custom discourse.md
            # gets it automatically without needing to know about it.
            location_context = f"The player is currently at: {current}. "

        system = location_context + self.prompts.discourse.safe_substitute(kinds=kinds, targets=targets)
        user = f'Player typed: "{text}"'
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    # -- response parsing ----------------------------------------------------

    def _parse_response(self, raw: str):
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return _UNAVAILABLE

        kind = data.get("kind")
        if kind is None or kind == "none":
            return None  # a confident, legitimate "doesn't apply" -- not unreliability
        if kind not in self.valid_kinds:
            return _UNAVAILABLE  # a hallucinated kind -- worth trying the safety net

        confidence = data.get("confidence", 1.0)
        try:
            if float(confidence) < self.confidence_threshold:
                return _UNAVAILABLE  # low confidence -- worth trying the safety net too
        except (TypeError, ValueError):
            return _UNAVAILABLE

        target = data.get("target")
        return DiscourseAct(kind=kind, target=str(target) if target else None)
