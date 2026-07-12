"""Narrator -- the LLM-optionality boundary (doc 2 Sec. 2.4).

Everything downstream of this module (ViewManager, ConsoleView) only ever
sees the `Narrator` Protocol, never a concrete implementation. The default,
`TemplateNarrator` (template_narrator.py), is deterministic and offline.
An optional `LLMNarrator` (llm_narrator.py, Phase 5 / future work) can be
swapped in behind the same interface without touching anything else.
"""

from __future__ import annotations

from typing import Protocol

from ion_act.world import Event, WorldState


class Narrator(Protocol):
    def realize(self, event: Event, world: WorldState) -> str | None:
        """Turn a domain event into a line of text, or None if this event
        isn't meant to be narrated (e.g. a purely internal bookkeeping
        event)."""
        ...
