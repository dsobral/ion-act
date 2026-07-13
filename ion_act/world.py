"""World Model -- "ION-lite".

Entities, properties, and an append-only event log, mirroring the ION
Framework's World Model (Sobral thesis Sec. 3.2-3.3) stripped down to a
single in-process model: no network, no client-server split, no remote
agents. See docs/02-implementation-plan.md Sec. 2.1 and Phase 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import yaml

if TYPE_CHECKING:
    from ion_act.memory import AgentMemory  # avoids a runtime import cycle (memory.py imports world.py)


@dataclass
class Entity:
    id: str
    type: str
    properties: dict[str, Any] = field(default_factory=dict)
    location: str | None = None

    def get(self, prop: str, default: Any = None) -> Any:
        return self.properties.get(prop, default)

    def set(self, prop: str, value: Any) -> None:
        self.properties[prop] = value


@dataclass(frozen=True)
class Event:
    """An append-only record of something that happened in the world.

    `kind` is domain-defined; the engine itself only relies on a few
    conventional kinds: "property_changed", "moved", "domain_action"
    (a character/player performed a domain-language verb, e.g. Examine,
    Accuse), "beat_start", "beat_succeed", "beat_abort".
    """

    turn: int
    kind: str
    entity_id: str | None
    payload: dict[str, Any] = field(default_factory=dict)


class StoryMemory:
    """Named story values -- Facade's WME "story memory", minus the WMEs.

    Beats read these via preconditions/priority/weight tests and write
    them via `effects`. Effects are always a *relative delta*: the MVP
    drops Facade's absolute-vs-relative (`inc`/`dec` vs plain) distinction
    because the story-value-arc scoring formula (doc 1 Sec. 2.3) only ever
    consumes a beat's *delta*, so a delta-only model is a faithful, smaller
    surface for the same math. See docs/02-implementation-plan.md Sec. 7.4.
    """

    def __init__(self, initial: dict[str, float] | None = None) -> None:
        self._values: dict[str, float] = dict(initial or {})

    def get(self, name: str, default: float = 0.0) -> float:
        return self._values.get(name, default)

    def apply(self, deltas: dict[str, float]) -> None:
        for name, delta in deltas.items():
            self._values[name] = self._values.get(name, 0.0) + delta

    def snapshot(self) -> dict[str, float]:
        return dict(self._values)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"StoryMemory({self._values!r})"


class WorldState:
    """The full mutable state the beat sequencer, agents and view observe."""

    def __init__(self) -> None:
        self.entities: dict[str, Entity] = {}
        self.story: StoryMemory = StoryMemory()
        self.events: list[Event] = []
        self.turn: int = 0
        self.ended: bool = False
        self.ending: str | None = None
        # Kept in sync by BeatSequencer.select() so preconditions (which
        # only ever see a WorldState, per the Beat dataclass's documented
        # `Callable[[WorldState], bool]` signature) can still reference
        # "how many beats have played" / "has beat X already fired"
        # without the sequencer itself being threaded through content.
        self.beat_count: int = 0
        self.beats_used: set[str] = set()
        # Every beat id ever selected, in order (repeats included) --
        # mirrored by BeatSequencer.select(), same pattern as beat_count/
        # beats_used above. Tier 1 of the two-tier memory model (see
        # docs/03-memory-model.md): lets a precondition ask "has beat X
        # already fired N times," a plot-level question the drama manager
        # should always be able to see.
        self.beat_history: list[str] = []
        # Tier 2: the *same* AgentMemory objects as each CharacterAgent's
        # own `.memory` (registered once by content.load_story(), a shared
        # reference not a copy) -- lets beat preconditions also reach into
        # a specific agent's witnessed history, mirroring Facade's "beat
        # tests match against any publicly registered working memory."
        self.agent_memories: dict[str, "AgentMemory"] = {}
        # Set by load_entities() from entities.yaml's top-level `player:`
        # key, if present -- lets content.load_story() resolve which
        # entity is the player without hardcoding a default per story.
        self.player_id: str | None = None
        # Set by content.load_story() from entities.yaml's optional
        # `locations:` key (docs/07-action-legality.md), mirrored here (not
        # just on Story) the same way agent_memories is -- a shared
        # reference, not a copy -- so beat/cast.yaml preconditions can use
        # the reachable() helper (docs/08-formal-logic-for-beats.md §4).
        # None means no graph was authored: full legacy connectivity.
        self.location_graph: dict[str, list[tuple[str, Callable[["WorldState"], bool] | None]]] | None = None
        # Mirrored by content.load_story() after BeatSequencer is built, for
        # the same reason as everything else on this list: preconditions
        # only ever see a WorldState, never the sequencer itself.
        # `story_arcs` backs the `arc_drift()` precondition helper (how far
        # a story value has strayed from its arc's target trajectory);
        # `beat_effects` (real-beat id -> its effects dict; interventions
        # are deliberately excluded, see docs/10 §5) backs `stalled()` (has
        # anything affected a value in the last N beats). Both are
        # read-only lookups here (`docs/10-agent-autonomy-and-narrative-
        # intervention.md`); typed loosely to avoid a circular import with
        # ion_act.beats (which already imports WorldState).
        self.story_arcs: dict[str, Any] = {}
        self.beat_effects: dict[str, dict[str, float]] = {}
        # Mirrored by BeatSequencer.apply_interventions() every time an
        # intervention fires (same pattern as beat_history/beats_used
        # above) -- lets a Python-authored interventions.py precondition,
        # or the intervention_used()/intervention_times() mini-language
        # helpers, coordinate against what's already fired (e.g. "don't
        # nudge again for 5 turns"). docs/10-agent-autonomy-and-narrative-
        # intervention.md §5.
        self.intervention_history: list[str] = []
        self.interventions_used: set[str] = set()

    # -- entities ---------------------------------------------------
    def add_entity(self, entity: Entity) -> None:
        self.entities[entity.id] = entity

    def entity(self, entity_id: str) -> Entity:
        return self.entities[entity_id]

    def entities_of_type(self, type_: str) -> list[Entity]:
        return [e for e in self.entities.values() if e.type == type_]

    def entities_at(self, location: str) -> list[Entity]:
        return [e for e in self.entities.values() if e.location == location]

    # -- events -------------------------------------------------------
    def emit(self, kind: str, entity_id: str | None = None, **payload: Any) -> Event:
        event = Event(turn=self.turn, kind=kind, entity_id=entity_id, payload=payload)
        self.events.append(event)
        return event

    def events_this_turn(self) -> list[Event]:
        return [e for e in self.events if e.turn == self.turn]

    def has_event(self, kind: str, **payload_filter: Any) -> bool:
        """True if an event matching kind (+ optional payload filter) has
        happened *this turn*. Used by beat preconditions to detect
        "the player just did X" (doc 1 Sec. 2.3 / doc 2 Sec. 7.4), as
        opposed to persistent state, which lives in entity properties or
        StoryMemory instead.
        """
        for e in self.events_this_turn():
            if e.kind != kind:
                continue
            if all(e.payload.get(k) == v for k, v in payload_filter.items()):
                return True
        return False

    def domain_action(self, verb: str, actor: str, **args: Any) -> Event:
        """Record a domain-language action (Sec. 2.2 of doc 2: Accuse,
        Examine, Go, ...), performed by a character or the player."""
        return self.emit("domain_action", actor, verb=verb, **args)

    # -- properties (convenience; also emits an event) -----------------
    def set_property(self, entity_id: str, prop: str, value: Any) -> None:
        entity = self.entities[entity_id]
        old = entity.get(prop)
        entity.set(prop, value)
        self.emit("property_changed", entity_id, property=prop, old=old, new=value)

    def move(self, entity_id: str, location: str) -> None:
        entity = self.entities[entity_id]
        old = entity.location
        entity.location = location
        self.emit("moved", entity_id, old=old, new=location)

    def advance_turn(self) -> None:
        self.turn += 1

    def end_story(self, ending: str) -> None:
        self.ended = True
        self.ending = ending


def load_entities(path: str | Path) -> WorldState:
    """Load an entities.yaml file (see content/tea_for_three/entities.yaml)
    into a fresh WorldState. An optional top-level `player: <entity id>`
    key is stashed on `world.player_id` for content.load_story() to use."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    world = WorldState()
    for raw in data.get("entities", []):
        entity = Entity(
            id=raw["id"],
            type=raw["type"],
            properties=dict(raw.get("properties", {})),
            location=raw.get("location"),
        )
        world.add_entity(entity)
    world.story = StoryMemory(dict(data.get("story_values", {})))
    world.player_id = data.get("player")
    return world
