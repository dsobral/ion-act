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

from ion_act.discourse import DiscourseAct, DiscourseParser
from ion_act.llm_client import LLMConfig, chat
from ion_act.llm_prompts import PromptSet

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
    ) -> None:
        self.config = config
        self.fallback = fallback
        self.valid_kinds = list(valid_kinds)
        self.valid_targets = list(valid_targets or [])
        self.prompts = prompts or PromptSet()
        self.confidence_threshold = (
            confidence_threshold if confidence_threshold is not None else config.confidence_threshold
        )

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

    def _build_messages(self, text: str) -> list[dict[str, str]]:
        kinds = ", ".join(sorted(self.valid_kinds) + ["none"])
        targets = ", ".join(sorted(self.valid_targets)) if self.valid_targets else "(none)"
        system = self.prompts.discourse.safe_substitute(kinds=kinds, targets=targets)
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
