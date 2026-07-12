"""Per-agent memory -- the second tier of ion_act's two-tier memory model.

Tier 1 is the shared, omniscient `world.events` log + `world.story` +
`world.beat_history`, consulted by beat preconditions -- the drama
manager's job is to see everything (Facade thesis Ch. 8's "story
memory"). Tier 2, here, is what an individual character (or the
"narrator" pseudo-character) has personally *witnessed*: a filtered
subset of in-world events, populated once per turn by a `Sensor` policy --
matching Facade's per-agent "working memory" (WMEs), populated by that
agent's own sensors (Ch. 5-6). See docs/03-memory-model.md for the full
design rationale, including why this isn't actually from Sobral's thesis.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ion_act.world import Event, WorldState


@dataclass
class AgentMemory:
    """One agent's own witnessed history. Distinct from `world.events`
    (everything, always, tier 1) -- only events a `Sensor` decided this
    agent could perceive end up here (see `Cast.witness_turn`)."""

    events: list[Event] = field(default_factory=list)

    def remember(self, event: Event) -> None:
        self.events.append(event)

    def recall(self, verb: str | None = None, **filters: Any) -> list[Event]:
        """Domain actions this agent witnessed, optionally filtered by
        verb and/or payload fields -- mirrors `WorldState.has_event`'s
        filter pattern, but over this agent's own history, not everything,
        and across the whole game, not just the current turn."""
        matches = []
        for event in self.events:
            if event.kind != "domain_action":
                continue
            if verb is not None and event.payload.get("verb") != verb:
                continue
            if not all(event.payload.get(k) == v for k, v in filters.items()):
                continue
            matches.append(event)
        return matches

    def count(self, verb: str | None = None, **filters: Any) -> int:
        return len(self.recall(verb, **filters))

    def last(self, verb: str | None = None, **filters: Any) -> Event | None:
        matches = self.recall(verb, **filters)
        return matches[-1] if matches else None


Sensor = Callable[[Event, WorldState], bool]


def same_location_sensor(agent_id: str) -> Sensor:
    """The default sensor: an agent perceives an event if it's in the same
    location as the event's actor (matches the room-based model both
    example stories use). An agent is always co-located with itself, so
    this also covers "an agent remembers its own actions" for free."""

    def sensor(event: Event, world: WorldState) -> bool:
        if event.entity_id is None:
            return False
        agent_entity = world.entities.get(agent_id)
        actor_entity = world.entities.get(event.entity_id)
        if agent_entity is None or actor_entity is None:
            return False
        return agent_entity.location == actor_entity.location

    return sensor


def omniscient_sensor() -> Sensor:
    """Perceives everything -- for authorial/stage-manager agents (e.g.
    the auto-added "narrator" pseudo-character) that aren't embodied
    characters with a physical location to be scoped by."""

    def sensor(event: Event, world: WorldState) -> bool:
        return True

    return sensor
