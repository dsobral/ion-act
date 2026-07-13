"""LLM client boundary -- the single, mockable seam every LLM-backed
Narrator/DiscourseParser calls through (docs/04-llm-plugin.md).

Targets a local OpenAI-compatible server (Ollama, LM Studio) running a
small model, not a hosted frontier API -- see LLMConfig's defaults and
docs/04-llm-plugin.md for why that changes the design (small context
windows, weaker instruction-following, slower inference).

`openai` is imported lazily, only inside `chat()`, so importing this
module -- or anything else in ion_act -- never requires it installed.
See requirements-llm.txt.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any


@dataclass
class LLMConfig:
    """Everything needed to reach one OpenAI-compatible endpoint.

    Defaults are chosen for a small (7-9B) local model, not a hosted
    frontier one: a conservative context_window, a hard response-length
    cap (small models ramble without one), and a generous timeout (local
    CPU inference can be slow).
    """

    base_url: str
    model: str
    api_key: str = "not-needed"  # Ollama/LM Studio ignore this; a real key works for hosted endpoints too
    context_window: int = 4096
    max_response_tokens: int = 200
    temperature: float = 0.7
    timeout: float = 30.0
    max_history_events: int = 6
    # How much to trust/lean on the model -- all still small-model-safe by
    # default, but every one of these is meant to be turned up together
    # when pointing at a larger/hosted model (docs/04-llm-plugin.md has a
    # worked "small local" vs "large cloud" comparison).
    max_words: int = 30  # narration line length instruction
    max_chars: int = 400  # hard truncation safety net, regardless of max_words
    confidence_threshold: float = 0.5  # discourse classification: below this, treated as no-match
    always_classify: bool = False  # if True, LLMDiscourseParser asks the LLM first instead of
    # only escalating to it after the deterministic keyword parser misses -- worth enabling once
    # the model is reliable enough that the extra round-trip isn't the bottleneck.
    suppress_thinking: bool = False  # some local "reasoning" models (e.g. Qwen3-style) spend their
    # entire max_tokens budget on a hidden <think> block and never reach visible content, even
    # with max_response_tokens raised substantially. No standard API param disables this reliably
    # across servers; the one workaround that reliably works on llama.cpp-based servers (LM
    # Studio, etc.) is seeding a fake, already-closed assistant turn (see chat()) so the server
    # continues straight into content instead of opening a new <think> block. Off by default: it
    # relies on that continuation quirk and could confuse a model/server that doesn't have it.

    @classmethod
    def from_env(cls, prefix: str = "ION_ACT_LLM_") -> "LLMConfig | None":
        """Builds a config from environment variables, or returns None if
        the required ones (BASE_URL, MODEL) aren't set -- lets callers
        (main.py's --llm flag) decide whether LLM mode is even attemptable
        without raising. See docs/04-llm-plugin.md for the full var list
        and worked Ollama/LM Studio/cloud examples."""
        base_url = os.environ.get(f"{prefix}BASE_URL")
        model = os.environ.get(f"{prefix}MODEL")
        if not base_url or not model:
            return None
        return cls(
            base_url=base_url,
            model=model,
            api_key=os.environ.get(f"{prefix}API_KEY", "not-needed"),
            context_window=int(os.environ.get(f"{prefix}CONTEXT_WINDOW", "4096")),
            max_response_tokens=int(os.environ.get(f"{prefix}MAX_RESPONSE_TOKENS", "200")),
            temperature=float(os.environ.get(f"{prefix}TEMPERATURE", "0.7")),
            timeout=float(os.environ.get(f"{prefix}TIMEOUT", "30.0")),
            max_history_events=int(os.environ.get(f"{prefix}MAX_HISTORY_EVENTS", "6")),
            max_words=int(os.environ.get(f"{prefix}MAX_WORDS", "30")),
            max_chars=int(os.environ.get(f"{prefix}MAX_CHARS", "400")),
            confidence_threshold=float(os.environ.get(f"{prefix}CONFIDENCE_THRESHOLD", "0.5")),
            always_classify=_parse_bool(os.environ.get(f"{prefix}ALWAYS_CLASSIFY", "false")),
            suppress_thinking=_parse_bool(os.environ.get(f"{prefix}SUPPRESS_THINKING", "false")),
        )


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def estimate_tokens(text: str) -> int:
    """A cheap `len(text) // 4` heuristic (the standard rough
    approximation for English text) -- used for prompt *budgeting*, not
    billing accuracy, so no tokenizer dependency is worth adding here."""
    return max(1, len(text) // 4)


def chat(
    config: LLMConfig,
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
    json_mode: bool = False,
) -> str | None:
    """Sends one chat-completion request. Returns the response text, or
    None on *any* failure (missing `openai` package, connection refused,
    timeout, malformed response, empty content, ...) -- this function
    must never raise into the game loop. Every caller (LLMNarrator,
    LLMDiscourseParser) depends on that contract to fall back safely to
    the deterministic default (docs/04-llm-plugin.md).
    """
    try:
        from openai import OpenAI
    except ImportError:
        print(
            "ion_act: --llm was requested but the `openai` package isn't installed "
            "(pip install -r requirements-llm.txt). Falling back to the deterministic default.",
            file=sys.stderr,
        )
        return None

    if config.suppress_thinking:
        # Seed a fake, already-closed assistant turn -- llama.cpp-based
        # servers (LM Studio, etc.) treat a trailing assistant message as
        # something to continue from, so the model picks up straight in
        # content instead of opening a fresh <think> block. Doesn't mutate
        # the caller's list.
        messages = [*messages, {"role": "assistant", "content": "<think>\n\n</think>\n\n"}]

    try:
        client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=config.timeout)
        kwargs: dict[str, Any] = {
            "model": config.model,
            "messages": messages,
            "max_tokens": max_tokens if max_tokens is not None else config.max_response_tokens,
            "temperature": temperature if temperature is not None else config.temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        response = client.chat.completions.create(**kwargs)
    except Exception as exc:
        if not json_mode:
            print(f"ion_act: LLM request to {config.base_url} failed ({exc}); falling back.", file=sys.stderr)
            return None
        # Some OpenAI-compatible servers (e.g. LM Studio's llama.cpp backend)
        # reject `response_format: json_object` outright rather than ignoring
        # it. Callers already parse the raw text as JSON defensively (see
        # llm_discourse.py::_parse_response), so the field was only ever a
        # hint -- retry once without it before giving up.
        kwargs.pop("response_format", None)
        try:
            response = client.chat.completions.create(**kwargs)
        except Exception as exc2:
            print(f"ion_act: LLM request to {config.base_url} failed ({exc2}); falling back.", file=sys.stderr)
            return None

    text = response.choices[0].message.content
    return text if text else None
