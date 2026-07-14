"""View Manager -- maps domain events to view-actions (doc 2 Sec. 2.5).

Keeps the domain-language/view-language separation real even though the
MVP's only Presentation is a text console: a future graphical or web view
swaps in a different ViewManager mapping table (or a different Presentation
entirely), not a different beat/agent layer. This is the direct analogue
of ION-Act's View agent (Sobral thesis Sec. 3.3) and the AESOP problem it
was built to avoid (doc 1 Sec. 3.2): character/domain actions never leak
presentation-medium specifics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ion_act.narrator import Narrator
from ion_act.world import Event, WorldState


@dataclass(frozen=True)
class ViewAction:
    kind: str  # "print_line" | "describe_location" | "end_story"
    payload: dict[str, Any] = field(default_factory=dict)


class Presentation(Protocol):
    """What any driver of a Story's turn loop needs from a presentation
    layer (docs/06-view-layer-expansion.md §0, formalized in docs/13-web-
    view-implementation.md once a second implementation existed to justify
    it): just somewhere to send a batch of ViewActions. `ConsoleView`
    already satisfies this structurally, unchanged; `ion_act.session.
    StorySession`'s non-printing collector is the second implementation."""

    def render(self, actions: list["ViewAction"]) -> None: ...


class ViewManager:
    def __init__(
        self,
        narrator: Narrator,
        location_descriptions: dict[str, str] | None = None,
        *,
        player_id: str,
    ) -> None:
        self.narrator = narrator
        self.location_descriptions = dict(location_descriptions or {})
        self.player_id = player_id

    def on_event(self, event: Event, world: WorldState) -> list[ViewAction]:
        if event.kind == "domain_action":
            # The player's own raw discourse-triggered actions (Examine,
            # Accuse, ...) are signals for beat preconditions, not prose to
            # narrate -- the console already echoed what they typed, and
            # any dramatic reaction is the *beat's* narration, not a
            # restatement of the input. Only autonomous characters'/the
            # narrator's actions get auto-narrated here.
            if event.entity_id == self.player_id:
                return []
            line = self.narrator.realize(event, world)
            return [ViewAction("print_line", {"text": line})] if line else []

        if event.kind == "moved" and event.entity_id == self.player_id:
            location = event.payload.get("new")
            if not location:
                return []
            description = self.location_descriptions.get(location, "")
            return [ViewAction("describe_location", {"location": location, "text": description})]

        return []

    def render_events(self, events: list[Event], world: WorldState) -> list[ViewAction]:
        actions: list[ViewAction] = []
        for event in events:
            actions.extend(self.on_event(event, world))
        return actions
