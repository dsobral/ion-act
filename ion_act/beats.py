"""The Beat Layer -- the drama manager.

A faithful, testable port of Facade's formal beat definition language and
6-step beat sequencing algorithm (Mateas PhD thesis, Ch. 8 "The Facade
Drama Manager"; summarized in docs/01-beat-concept-and-literature.md
Sec. 2.2-2.3, planned in docs/02-implementation-plan.md Sec. 2.2).

Deliberate, documented simplifications vs. the original:
  - `effects` are always a relative delta (see world.StoryMemory docstring).
  - No separate `init_action`; beat-scope state that would live there is
    expected to live in `WorldState`/`StoryMemory` instead, since the MVP
    has no per-beat-instance mutable variables (Facade's "beat-scope
    variables", Ch. 8) to initialize.
  - `must_follow` / `must_follow_location` are additive knobs borrowed from
    the Nelson & Mateas Anchorhead follow-up (doc 1 Sec. 4), off by default.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Union

from ion_act.world import WorldState

Test = Callable[[WorldState], bool]
NumberOrTest = Union[float, Callable[[WorldState], float]]


@dataclass
class BeatGoal:
    """What this beat makes available to character agents while it's
    active (doc 2 Sec. 2.3) -- the MVP's much smaller stand-in for
    Facade's 5 beat-goal types (transition-in / body / mix-in /
    wait-with-timeout / transition-out; doc 1 Sec. 2.4). `kind` is
    free-form domain vocabulary (e.g. "deflect", "confront", "resolve");
    `actor` is the character entity id expected to perform it.
    """

    kind: str
    actor: str | None = None
    action: dict[str, Any] = field(default_factory=dict)


@dataclass
class Beat:
    id: str
    precondition: Test
    effects: dict[str, float] = field(default_factory=dict)
    priority: NumberOrTest = 0.0
    weight: NumberOrTest = 1.0
    goals: list[BeatGoal] = field(default_factory=list)
    location: str | None = None
    must_follow: str | None = None
    must_follow_location: str | None = None
    repeatable: bool = False
    # Polyvalent beats (Ch. 8): the beat's actual effect on story values is
    # uncertain until it resolves (e.g. it depends on how the player
    # reacts). `effect_variants` lists the possible outcomes; `effects`
    # above is ignored for scoring/succeed when variants are present.
    # `variant_resolver` picks which variant actually happened at
    # succeed()-time; if omitted, one is drawn uniformly at random.
    effect_variants: Optional[list[dict[str, float]]] = None
    variant_resolver: Optional[Callable[[WorldState], dict[str, float]]] = None
    on_select: Optional[Callable[[WorldState], None]] = None
    on_succeed: Optional[Callable[[WorldState], None]] = None
    on_abort: Optional[Callable[[WorldState], None]] = None

    def resolved_priority(self, world: WorldState) -> float:
        return self.priority(world) if callable(self.priority) else self.priority

    def resolved_weight(self, world: WorldState) -> float:
        return self.weight(world) if callable(self.weight) else self.weight

    def scoring_effects(self) -> dict[str, float]:
        """The delta used for *scoring* (step 4). For a polyvalent beat
        this is each story value's delta averaged across variants (Ch. 8:
        "An obvious combination function is to average the individual
        deltas"). For a monovalent beat it's just `effects`."""
        if not self.effect_variants:
            return self.effects
        names = {name for variant in self.effect_variants for name in variant}
        n = len(self.effect_variants)
        return {
            name: sum(variant.get(name, 0.0) for variant in self.effect_variants) / n
            for name in names
        }

    def resolve_effects(self, world: WorldState) -> dict[str, float]:
        """The delta actually *applied* at succeed()-time."""
        if not self.effect_variants:
            return self.effects
        if self.variant_resolver:
            return self.variant_resolver(world)
        return random.choice(self.effect_variants)


@dataclass
class StoryArc:
    """A single linear-segment target arc for one story value (Facade
    thesis Ch. 8, "Beat Scoring Using Effects and Story Value Arcs";
    doc 1 Sec. 2.3). One segment is enough for Tea for Three's `tension`
    arc; piecewise-linear arcs are noted as a future extension there.
    """

    name: str
    initial: float
    avg_target: float
    beat_max: int

    def slope(self, current_value: float, beats_so_far: int) -> float:
        """slope_(n+1) = (X_avg - X_n) / (beat_max - n), redrawn from the
        *current* value each time (doc 1 Sec. 2.3) to avoid the "spiky"
        overcorrection a naive re-target-to-ideal approach would cause."""
        remaining = self.beat_max - beats_so_far
        if remaining <= 0:
            remaining = 1
        return (self.avg_target - current_value) / remaining

    def ideal_value_at(self, beat_index: int) -> float:
        """Value on the *original* straight line from initial to
        avg_target over beat_max beats -- used only for the cumulative
        error metric (Ch. 8 footnote: errorn = sqrt(sum (Ai - Ai_opt)^2))."""
        if self.beat_max <= 0:
            return self.avg_target
        t = min(beat_index, self.beat_max) / self.beat_max
        return self.initial + t * (self.avg_target - self.initial)


@dataclass
class Intervention:
    """A Narrative Manager nudge (docs/10-agent-autonomy-and-narrative-
    intervention.md) -- deliberately much smaller than `Beat`. No
    priority/weight/goals/must_follow/ends_story: an intervention isn't a
    narrative event competing for a turn's spotlight, it's the Manager
    reaching directly into world state so some *ordinary* beat's own
    precondition becomes newly satisfiable and gets selected, narrated,
    and recorded by next_beat() exactly as always. Ending the story is a
    dramatically significant, narratable act -- deliberately left to a
    real, authored beat the nudge makes reachable, not to invisible
    causal machinery.

    `effects` is the declarative, common case (a fixed delta dict, exactly
    like `Beat.effects`) -- authored via `interventions:` in `beats.yaml`.
    `apply`, if given, *replaces* `effects` entirely and is called instead
    (mirroring how `Beat.variant_resolver` replaces a fixed `effects` dict
    when a beat's actual outcome needs computing at fire-time, not just
    picking among a few fixed variants): full Python, for logic the
    precondition mini-language and a flat effects dict can't express --
    a dynamically computed magnitude, a custom side effect beyond a story
    value delta, aggregating multiple agents' memories. The escape hatch
    for this is an optional `interventions.py` (`content.py::
    _load_interventions_py`), mirroring `cast.py`'s role for character
    behavior (`docs/05-cast-yaml.md`)."""

    id: str
    precondition: Test
    effects: dict[str, float] = field(default_factory=dict)
    repeatable: bool = False
    apply: Optional[Callable[[WorldState], None]] = None


class BeatSequencer:
    """Selects the next beat given the current WorldState.

    Usage per turn:
        beat = sequencer.next_beat(world)   # step 2-6, pure query
        if beat is None:
            ... no satisfied beat: an authoring signal, see next_beat() ...
        sequencer.select(beat, world)       # commit: history, on_select
        ... perform beat.goals (Phase 2 character agents) ...
        sequencer.succeed(beat, world)      # or .abort(beat, world)
    """

    def __init__(
        self,
        beats: list[Beat],
        arcs: list[StoryArc] | None = None,
        interventions: list[Intervention] | None = None,
    ) -> None:
        self.beats: dict[str, Beat] = {b.id: b for b in beats}
        self.arcs: dict[str, StoryArc] = {a.name: a for a in (arcs or [])}
        self.used: set[str] = set()
        self.history: list[str] = []
        self.last_beat_location: str | None = None
        self.last_distribution: list[tuple[str, float]] = []
        self._error_terms: dict[str, list[float]] = defaultdict(list)
        # A second, separate, optional pool of Narrative Manager nudges
        # (docs/10-agent-autonomy-and-narrative-intervention.md) -- see
        # `Intervention` and `apply_interventions()`. Deliberately NOT
        # beats_played/beats_used/beat_history: a nudge firing must not
        # silently change the meaning of an existing `beats_played >= N`
        # pacing threshold authored before interventions existed.
        self.interventions: dict[str, Intervention] = {i.id: i for i in (interventions or [])}
        self.intervention_used: set[str] = set()
        self.intervention_history: list[str] = []

    @property
    def beats_played(self) -> int:
        return len(self.history)

    # -- candidate filtering (must-follow constraints) -------------------
    def _candidates(self) -> list[Beat]:
        candidates = []
        for beat in self.beats.values():
            if beat.id in self.used and not beat.repeatable:
                continue
            if beat.must_follow is not None:
                if not self.history or self.history[-1] != beat.must_follow:
                    continue
            if beat.must_follow_location is not None:
                if self.last_beat_location != beat.must_follow_location:
                    continue
            candidates.append(beat)
        return candidates

    # -- the 6-step beat sequencing decision (Ch. 8) ---------------------
    def next_beat(self, world: WorldState) -> Beat | None:
        # Step 1 (init_action) is a documented no-op -- see module docstring.

        # Step 2: preconditions -> Satisfied
        satisfied = [b for b in self._candidates() if b.precondition(world)]
        if not satisfied:
            self.last_distribution = []
            return None  # empty candidate set is an authoring signal, not a crash

        # Step 3: priority tests -> HighestPriority
        priorities = {b.id: b.resolved_priority(world) for b in satisfied}
        highest = max(priorities.values())
        highest_priority = [b for b in satisfied if priorities[b.id] == highest]

        # Step 4: score against story value arcs -> ScoredHighestPriority
        scores = {b.id: self._score(b, world) for b in highest_priority}

        # Step 5: weight tests -> WeightedScoredHighestPriority
        weighted = {b.id: scores[b.id] * b.resolved_weight(world) for b in highest_priority}
        self.last_distribution = sorted(weighted.items(), key=lambda kv: -kv[1])

        # Step 6: weighted random draw
        total = sum(weighted.values())
        if total <= 0:
            chosen_id = random.choice([b.id for b in highest_priority])
        else:
            r = random.uniform(0, total)
            upto = 0.0
            chosen_id = highest_priority[-1].id
            for b in highest_priority:
                upto += weighted[b.id]
                if upto >= r:
                    chosen_id = b.id
                    break
        return self.beats[chosen_id]

    def _score(self, beat: Beat, world: WorldState) -> float:
        """1 / e^|slope - delta|, averaged across story values the beat
        has effects on (Ch. 8's multi-value combination rule). Flat (1.0)
        if no arcs are configured or the beat has no scorable effects.
        Polyvalent beats score against their variant-averaged delta
        (`scoring_effects`), matching Ch. 8's polyvalent-beat rule."""
        effects = beat.scoring_effects()
        if not self.arcs or not effects:
            return 1.0
        value_scores = []
        for name, delta in effects.items():
            arc = self.arcs.get(name)
            if arc is None:
                continue
            current = world.story.get(name, arc.initial)
            slope = arc.slope(current, self.beats_played)
            value_scores.append(1.0 / math.exp(abs(slope - delta)))
        return sum(value_scores) / len(value_scores) if value_scores else 1.0

    # -- lifecycle ---------------------------------------------------------
    def select(self, beat: Beat, world: WorldState) -> None:
        world.emit("beat_start", None, beat_id=beat.id)
        if beat.on_select:
            beat.on_select(world)
        self.history.append(beat.id)
        self.used.add(beat.id)
        if beat.location is not None:
            self.last_beat_location = beat.location
        world.beat_count = len(self.history)
        world.beats_used = set(self.used)
        world.beat_history.append(beat.id)

    def succeed(self, beat: Beat, world: WorldState) -> None:
        world.story.apply(beat.resolve_effects(world))
        world.emit("beat_succeed", None, beat_id=beat.id)
        if beat.on_succeed:
            beat.on_succeed(world)
        self._record_error(world)

    def abort(self, beat: Beat, world: WorldState) -> None:
        world.emit("beat_abort", None, beat_id=beat.id)
        if beat.on_abort:
            beat.on_abort(world)

    def _record_error(self, world: WorldState) -> None:
        for name, arc in self.arcs.items():
            actual = world.story.get(name, arc.initial)
            ideal = arc.ideal_value_at(self.beats_played)
            self._error_terms[name].append((actual - ideal) ** 2)

    def cumulative_error(self, name: str) -> float:
        """sqrt(sum_i (Ai - Ai_opt)^2) against the *original* target line
        for story value `name` (Ch. 8 footnote). Intended as a development-
        time signal, per doc 1 Sec. 2.3 -- not a runtime failure."""
        terms = self._error_terms.get(name, [])
        return math.sqrt(sum(terms))

    # -- interventions (docs/10-agent-autonomy-and-narrative-intervention.md) --

    def apply_interventions(self, world: WorldState) -> list[str]:
        """The Narrative Manager reaching directly into world state --
        *not* a second narrative track. Every currently-satisfied,
        not-yet-used-or-repeatable intervention applies its effects
        directly (one pass, in registration order -- not a fixed-point
        loop; a nudge that would only unlock a *second* nudge waits for
        the next turn, a deliberate, simple, safe limitation). No
        priority/weight/selection: nudges aren't mutually-exclusive
        narrative choices the way beats are, so every satisfied one just
        fires.

        Deliberately produces no narratable output and no `beats_played`/
        `beat_history` entry -- the point is to make an *ordinary,
        already-authored* beat's precondition newly satisfiable (or its
        arc score better), so `next_beat()` picks it up and narrates it
        with its own authored text, exactly as always. The Manager's hand
        stays invisible. `world.emit("intervention_applied", ...)` is a
        non-"domain_action" event kind purely for tracing -- invisible to
        `ViewManager.render_events`/`Cast.witness_turn` by construction
        (both only ever handle "domain_action"/"moved"), not a new special
        case. Returns the ids that fired, for tests/tracing.

        Call this *before* next_beat() each turn (see main.py) -- the
        entire point of a nudge is to be visible to that same turn's
        precondition check, not just the next one.

        `world.intervention_history`/`world.interventions_used` are
        mirrored here (same pattern as `select()` mirroring
        `world.beat_history`/`beats_used`) so a Python-authored
        `interventions.py` precondition, or the mini-language's
        `intervention_used()`/`intervention_times()` helpers
        (ion_act/content.py), can coordinate against what's already fired
        -- e.g. "don't nudge again for 5 turns after this last fired."
        """
        fired: list[str] = []
        for intervention in self.interventions.values():
            if intervention.id in self.intervention_used and not intervention.repeatable:
                continue
            if not intervention.precondition(world):
                continue
            if intervention.apply is not None:
                intervention.apply(world)
            else:
                world.story.apply(intervention.effects)
            world.emit("intervention_applied", None, intervention_id=intervention.id)
            self.intervention_used.add(intervention.id)
            self.intervention_history.append(intervention.id)
            world.interventions_used = set(self.intervention_used)
            world.intervention_history.append(intervention.id)
            fired.append(intervention.id)
        return fired


def arc_drift(world: WorldState, name: str) -> float:
    """How far story value `name` currently sits from its authored arc's
    ideal trajectory *right now* (`StoryArc.ideal_value_at`, the same
    reference line `cumulative_error` already scores against) -- the
    declarative building block for an intervention precondition like "the
    tension arc has drifted too far, inject a complication."  Reads
    `world.story_arcs`/`world.beat_count`, mirrored there by
    content.load_story() specifically so this (and the precondition
    mini-language's `arc_drift()` helper, ion_act/content.py) never needs
    the BeatSequencer itself -- preconditions only ever see a WorldState.
    0.0 if `name` has no authored arc (nothing to drift from)."""
    arc = world.story_arcs.get(name)
    if arc is None:
        return 0.0
    current = world.story.get(name, arc.initial)
    ideal = arc.ideal_value_at(world.beat_count)
    return abs(current - ideal)


def stalled(world: WorldState, name: str, turns: int) -> bool:
    """Has nothing affected story value `name` in the last `turns` beats
    (regular or intervention)? Reads `world.beat_history`/`world.
    beat_effects` (also mirrored by content.load_story() for the same
    reason as arc_drift above). False while fewer than `turns` beats have
    played at all yet -- "stalled" shouldn't fire prematurely at the very
    start of a story."""
    if turns <= 0 or world.beat_count < turns:
        return False
    for beat_id in world.beat_history[-turns:]:
        if world.beat_effects.get(beat_id, {}).get(name, 0.0) != 0.0:
            return False
    return True
