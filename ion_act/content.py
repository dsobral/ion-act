"""Loads a `Story` (entities + beats + view actions + vocabulary + cast)
from a content directory of YAML files -- docs/02-implementation-plan.md
Sec. 3 and Sec. 7. This is where the domain/view separation from doc 1
Sec. 3.2 becomes concrete: everything in beats.yaml is pure plot data,
everything in view_actions.yaml is pure presentation data, and neither
references the other's internals.

A content directory is:
    entities.yaml       -- required: entities, story values, `player:` id
    beats.yaml           -- required: story_arcs, beats
    view_actions.yaml     -- required: intro, location_descriptions, templates
    discourse.yaml         -- required: this story's own verb vocabulary
                              (see ion_act/discourse.py). There is no
                              implicit fallback -- every story, including
                              Tea for Three, defines its own; nothing
                              about the engine is coupled to any one
                              story's vocabulary.
    cast.py                  -- optional: exposes build_cast(world, player_id)
                              -> Cast for characters whose autonomy genuinely
                              needs Python (see agents.ReactiveRule,
                              docs/05-cast-yaml.md for exactly what that is
                              and isn't). Takes priority over cast.yaml if
                              a story somehow has both.
    cast.yaml                -- optional: a declarative alternative to cast.py
                              covering the common "conditioned, non-repeating
                              dialogue pool" pattern (ion_act/variant_rules.py),
                              with the actual dialogue text living in plain
                              lines_file references, not YAML strings (see
                              docs/05-cast-yaml.md on why). content/tea_for_three
                              uses this instead of a cast.py.
                              Any character entity neither mechanism covers --
                              and any story with neither file -- gets a
                              generic CharacterAgent that just performs
                              whatever a beat's goal literally specifies
                              (ION-Act's "stage manager" escape hatch, doc 1
                              Sec. 3.1.3). A "narrator" agent always exists.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, Callable

import yaml

from ion_act.agents import Cast, CharacterAgent
from ion_act.beats import Beat, BeatGoal, BeatSequencer, Intervention, StoryArc
from ion_act.beats import arc_drift as beats_arc_drift
from ion_act.beats import stalled as beats_stalled
from ion_act.controllers import AutonomousController, has_ambient_rules
from ion_act.discourse import ActSpec, KeywordDiscourseParser
from ion_act.variant_rules import VariantGroup, load_lines_file, make_variant_reactive_rule
from ion_act.memory import omniscient_sensor
from ion_act.story import Story
from ion_act.template_narrator import TemplateNarrator
from ion_act.world import WorldState, load_entities


def location_is_reachable(world: WorldState, from_location: str, to_location: str) -> bool:
    """Multi-hop location connectivity (docs/08-formal-logic-for-beats.md
    §4): is `to_location` reachable from `from_location` via zero or more
    of `world.location_graph`'s exits, only following exits whose
    `requires` gate (if any) currently holds? A plain BFS -- the one
    concrete capability gap identified in that doc versus a full logic
    engine (recursive/derived facts), closed here in the existing
    mini-language rather than by adopting one.

    No graph authored at all (`world.location_graph is None`) means full
    legacy connectivity (docs/07-action-legality.md) -- every location is
    reachable from every other, matching what apply_discourse_act already
    assumes in that case.

    Module-level (not nested in `_build_precondition_env`) specifically so
    `tools/verify_story.py` can reuse this exact traversal for its
    location-reachability check instead of a second implementation.
    """
    if world.location_graph is None:
        return True
    if from_location == to_location:
        return True
    visited = {from_location}
    frontier = [from_location]
    while frontier:
        current = frontier.pop()
        for dest, gate in world.location_graph.get(current, []):
            if gate is not None and not gate(world):
                continue
            if dest == to_location:
                return True
            if dest not in visited:
                visited.add(dest)
                frontier.append(dest)
    return False


def _build_precondition_env(world: WorldState) -> dict[str, Any]:
    def story(name: str, default: float = 0.0) -> float:
        return world.story.get(name, default)

    def at(entity_id: str, location: str) -> bool:
        entity = world.entities.get(entity_id)
        return entity is not None and entity.location == location

    def prop(entity_id: str, name: str, default: Any = None) -> Any:
        entity = world.entities.get(entity_id)
        return entity.get(name, default) if entity is not None else default

    def did(verb: str, **filters: Any) -> bool:
        return world.has_event("domain_action", verb=verb, **filters)

    def used(beat_id: str) -> bool:
        return beat_id in world.beats_used

    def times(beat_id: str) -> int:
        """Tier 1: how many times has this beat fired, total (not just
        "has it ever fired," which `used()` already answers)."""
        return world.beat_history.count(beat_id)

    def remembers(agent_id: str, verb: str, **filters: Any) -> int:
        """Tier 2: how many times has `agent_id` personally witnessed a
        domain action with this verb (+ optional payload filters) --
        reaches into a specific agent's own AgentMemory, mirroring
        Facade's beats matching against "any publicly registered working
        memory," not just the shared one. 0 if the agent doesn't exist
        (e.g. a typo in content) rather than an error."""
        memory = world.agent_memories.get(agent_id)
        return memory.count(verb, **filters) if memory else 0

    def reachable(from_location: str, to_location: str) -> bool:
        return location_is_reachable(world, from_location, to_location)

    def arc_drift(name: str) -> float:
        """docs/10-agent-autonomy-and-narrative-intervention.md: how far
        story value `name` currently sits from its authored arc's ideal
        trajectory right now -- the declarative building block for an
        intervention precondition ("the tension arc has drifted too far,
        inject a complication"). See ion_act.beats.arc_drift."""
        return beats_arc_drift(world, name)

    def stalled(name: str, turns: int) -> bool:
        """docs/10-agent-autonomy-and-narrative-intervention.md: has
        nothing affected story value `name` in the last `turns` beats
        (regular or intervention)? See ion_act.beats.stalled."""
        return beats_stalled(world, name, turns)

    def intervention_used(intervention_id: str) -> bool:
        """Has this intervention ever fired? Mirrors used(beat_id) but
        over world.interventions_used, a separate namespace from beat ids
        (docs/10-agent-autonomy-and-narrative-intervention.md §5) -- lets
        one intervention's precondition coordinate against another's (or
        its own, for repeatable ones) firing history."""
        return intervention_id in world.interventions_used

    def intervention_times(intervention_id: str) -> int:
        """Mirrors times(beat_id) but over world.intervention_history."""
        return world.intervention_history.count(intervention_id)

    return {
        "__builtins__": {},
        "story": story,
        "at": at,
        "prop": prop,
        "did": did,
        "used": used,
        "times": times,
        "remembers": remembers,
        "reachable": reachable,
        "arc_drift": arc_drift,
        "stalled": stalled,
        "intervention_used": intervention_used,
        "intervention_times": intervention_times,
        "beats_played": world.beat_count,
        "always": True,
    }


def _compile_precondition(expr: str) -> Callable[[WorldState], bool]:
    """Compiles a beats.yaml precondition string into a callable.

    `eval` runs with no builtins, against the fixed, read-only helper
    namespace above -- content authors write small boolean expressions
    (e.g. "at('detective','study') and story('clue_ledger') < 1"), never
    arbitrary code. This is content authored by the developer, not
    untrusted player input; it plays the same role Jess rules played in
    ION-Act (doc 1 Sec. 2.4.1's argument for keeping narrative knowledge
    in a simple, rule-based form) and Facade's WME tests played in beats.
    """
    code = compile(expr, f"<precondition: {expr}>", "eval")

    def test(world: WorldState) -> bool:
        return bool(eval(code, _build_precondition_env(world)))  # noqa: S307 - see docstring

    return test


def _parse_beat_list(raw_list: list[dict]) -> list[Beat]:
    beats: list[Beat] = []
    for raw in raw_list:
        goals = [
            BeatGoal(kind=g["kind"], actor=g.get("actor"), action=dict(g.get("action", {})))
            for g in raw.get("goals", [])
        ]

        on_succeed = None
        ending = raw.get("ends_story")
        if ending:
            def _end(world: WorldState, ending: str = ending) -> None:
                world.end_story(ending)

            on_succeed = _end

        beats.append(
            Beat(
                id=raw["id"],
                precondition=_compile_precondition(raw["precondition"]),
                effects=dict(raw.get("effects", {})),
                priority=float(raw.get("priority", 0.0)),
                weight=float(raw.get("weight", 1.0)),
                goals=goals,
                location=raw.get("location"),
                must_follow=raw.get("must_follow"),
                must_follow_location=raw.get("must_follow_location"),
                repeatable=bool(raw.get("repeatable", False)),
                on_succeed=on_succeed,
            )
        )
    return beats


def _parse_intervention_list(raw_list: list[dict]) -> list[Intervention]:
    """The optional `interventions:` section (docs/10-agent-autonomy-and-
    narrative-intervention.md) -- deliberately a much smaller shape than
    `beats:`: just `id`/`precondition`/`effects`/`repeatable`, no `goals`/
    `priority`/`must_follow`/`ends_story`. An intervention isn't a
    narrative event of its own; it's the Narrative Manager nudging world
    state so an *ordinary* beat's precondition becomes newly satisfiable."""
    return [
        Intervention(
            id=raw["id"],
            precondition=_compile_precondition(raw["precondition"]),
            effects=dict(raw.get("effects", {})),
            repeatable=bool(raw.get("repeatable", False)),
        )
        for raw in raw_list
    ]


def _load_interventions_py(content_dir: Path, world: WorldState) -> list[Intervention]:
    """Optional `interventions.py`, exposing `build_interventions(world)
    -> list[Intervention]` -- the Python escape hatch for intervention
    logic the declarative `interventions:` YAML shape can't express
    (a dynamically computed `apply` instead of a fixed `effects` dict, a
    precondition aggregating multiple agents' memories, ...), mirroring
    `cast.py`'s role for character behavior (`docs/05-cast-yaml.md`).

    Unlike `cast.py`/`cast.yaml` (where `cast.py` wins outright if a story
    has both), this is *additive*: interventions from `interventions.py`
    and `interventions:` YAML are simply combined into one list
    (`load_story()`). There's no "which one wins" question here the way
    there is for character behavior -- interventions are independent,
    non-competing nudges (`BeatSequencer.apply_interventions` already
    fires every satisfied one each turn), not a single coherent policy
    a story picks one implementation of. `id`s must be unique across both
    sources; a collision is resolved by ordinary dict semantics (whichever
    is loaded second wins silently -- YAML first, then interventions.py)."""
    path = content_dir / "interventions.py"
    if not path.exists():
        return []
    spec = importlib.util.spec_from_file_location(
        f"ion_act_content_interventions__{content_dir.name}", path
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return list(module.build_interventions(world))


def _load_beats(path: Path) -> tuple[list[Beat], list[StoryArc], list[Intervention]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    arcs = [
        StoryArc(
            name=a["name"],
            initial=a["initial"],
            avg_target=a["avg_target"],
            beat_max=a["beat_max"],
        )
        for a in data.get("story_arcs", [])
    ]

    beats = _parse_beat_list(data.get("beats", []))
    # Optional (docs/10-agent-autonomy-and-narrative-intervention.md): the
    # Narrative Manager's own world-state nudges. Absent entirely -> [] ->
    # BeatSequencer.apply_interventions() is a no-op -> zero behavior
    # change for a story that doesn't author this section (both existing
    # example stories don't).
    interventions = _parse_intervention_list(data.get("interventions", []))

    return beats, arcs, interventions


def _load_view_actions(path: Path) -> tuple[dict[str, str], dict[str, str], str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    templates = dict(data.get("templates", {}))
    location_descriptions = dict(data.get("location_descriptions", {}))
    intro = str(data.get("intro", "")).strip()
    return templates, location_descriptions, intro


def _load_discourse(content_dir: Path) -> tuple[KeywordDiscourseParser, dict[str, ActSpec]]:
    """Loads a story's own vocabulary from its required discourse.yaml:

        verbs:
          - {phrase: "offer", kind: offer}
          - {phrase: "haggle", kind: haggle}
        acts:
          offer: {domain_verb: Offer, arg: topic}
          haggle: {domain_verb: Haggle}
          go: {special: move}

    There is no implicit fallback here -- every story defines its own
    vocabulary explicitly, including Tea for Three
    (content/tea_for_three/discourse.yaml). This is deliberate: the engine
    itself must not be coupled to any one story's verbs (see
    ion_act/discourse.py's module docstring for the internal-only
    placeholder used solely by hand-built, non-loaded Story objects).
    """
    path = content_dir / "discourse.yaml"
    if not path.exists():
        raise FileNotFoundError(
            f"{content_dir} is missing discourse.yaml -- every story must define its "
            "own vocabulary (a `verbs` list and an `acts` map). See "
            "content/tea_for_three/discourse.yaml or content/the_handshake/discourse.yaml "
            "for examples."
        )

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    verbs = {v["phrase"]: v["kind"] for v in data.get("verbs", [])}
    act_table = {
        kind: ActSpec(
            domain_verb=spec.get("domain_verb"),
            arg=spec.get("arg"),
            special=spec.get("special"),
            target_kind=spec.get("target_kind"),
        )
        for kind, spec in data.get("acts", {}).items()
    }
    return KeywordDiscourseParser(verbs), act_table


def _load_locations(content_dir: Path) -> dict[str, list[tuple[str, Callable[[WorldState], bool] | None]]] | None:
    """Loads the optional `locations:` key from entities.yaml -- a location
    connectivity graph (docs/07-action-legality.md), parsed independently
    of `world.load_entities` (matching how `_load_beats`/`_load_discourse`
    each do their own parse of their own file, rather than threading a
    shared parse through world.py):

        locations:
          garden:
            exits: [drawing_room]
          drawing_room:
            exits:
              - garden
              - {to: study, requires: "story('door_unlocked') >= 1"}

    An exit is either a bare location id (always open) or a
    `{to, requires}` mapping, where `requires` is compiled through the
    *exact same* precondition mini-language beats.yaml/cast.yaml already
    use -- no new grammar. Returns `None` if the key is absent entirely,
    meaning "no graph defined" -- `main.apply_discourse_act` treats that
    as full legacy connectivity (every known location reachable from
    anywhere), so a story that doesn't care about spatial gating (The
    Handshake, single-location) needs no changes at all.
    """
    path = content_dir / "entities.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw = data.get("locations")
    if raw is None:
        return None

    graph: dict[str, list[tuple[str, Callable[[WorldState], bool] | None]]] = {}
    for location_id, spec in (raw or {}).items():
        exits: list[tuple[str, Callable[[WorldState], bool] | None]] = []
        for exit_spec in (spec or {}).get("exits", []):
            if isinstance(exit_spec, str):
                exits.append((exit_spec, None))
            else:
                requires = exit_spec.get("requires")
                exits.append((exit_spec["to"], _compile_precondition(requires) if requires else None))
        graph[location_id] = exits
    return graph


def _load_location_images(content_dir: Path) -> dict[str, str]:
    """Loads the optional `image:` hint per location from entities.yaml's
    `locations:` block (docs/12-web-view-design.md §1/§4.6, docs/13-web-
    view-implementation.md) -- a purely additive presentation hint, ignored
    entirely by ConsoleView or any other medium that doesn't care about it.
    A story with no `locations:` block at all, or no `image:` key on a
    given location, simply gets no entry for it here; the web view falls
    back to a placeholder in that case. Its own small, independent parse
    (mirroring `_load_locations` immediately above) rather than piggy-
    backing on that function's return shape, since connectivity and
    presentation hints are unrelated concerns that happen to live in the
    same YAML block.
    """
    path = content_dir / "entities.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw = data.get("locations") or {}
    return {
        location_id: spec["image"]
        for location_id, spec in raw.items()
        if isinstance(spec, dict) and spec.get("image")
    }


def _load_cast_yaml(content_dir: Path) -> Cast | None:
    """Loads content/<story>/cast.yaml if present: a purely declarative
    alternative to cast.py for the common "conditioned, non-repeating
    dialogue pool" pattern (ion_act/variant_rules.py, docs/05-cast-yaml.md).
    Anything that pattern can't express still needs cast.py, which takes
    priority over this if a story has both (see _load_cast below).

    Format:
        <entity_id>:
          - goal_kind: <str>
            verb: <str, default "Say">
            variants:
              - condition: "<precondition expression, see _compile_precondition>"
                mood: <str, a free-form tag -- not a special engine concept,
                       just what memory.count() groups repeats by>
                lines_file: <path relative to content_dir>
    """
    path = content_dir / "cast.yaml"
    if not path.exists():
        return None

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cast = Cast()
    for entity_id, rules in data.items():
        reactive_rules = []
        for rule in rules:
            groups = [
                VariantGroup(
                    condition=_compile_precondition(variant["condition"]),
                    mood=variant.get("mood", ""),
                    lines=load_lines_file(content_dir / variant["lines_file"]),
                )
                for variant in rule["variants"]
            ]
            reactive_rules.append(
                make_variant_reactive_rule(
                    entity_id=entity_id,
                    goal_kind=rule["goal_kind"],
                    verb=rule.get("verb", "Say"),
                    groups=groups,
                )
            )
        cast.add(CharacterAgent(entity_id, rules=reactive_rules))
    return cast


def _load_cast(content_dir: Path, world: WorldState, player_id: str) -> Cast:
    """Three tiers, most to least specific: an optional cast.py's
    `build_cast(world, player_id) -> Cast` (full Python, for anything the
    declarative pattern below can't express, docs/05-cast-yaml.md); an
    optional cast.yaml (ion_act/variant_rules.py's "conditioned dialogue
    pool" pattern, no Python needed); or nothing, in which case every
    character gets a fully generic agent. Any character entity neither
    mechanism covers, and the "narrator" pseudo-character, are filled in
    generically regardless."""
    cast_path = content_dir / "cast.py"
    if cast_path.exists():
        spec = importlib.util.spec_from_file_location(
            f"ion_act_content_cast__{content_dir.name}", cast_path
        )
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        cast = module.build_cast(world, player_id)
    else:
        cast = _load_cast_yaml(content_dir) or Cast()

    for entity in world.entities.values():
        if entity.type == "character" and entity.id != player_id and entity.id not in cast.agents:
            cast.add(CharacterAgent(entity.id))
    if "narrator" not in cast.agents:
        # "narrator" is an authorial/stage-manager construct, not an
        # embodied character with a physical location -- it perceives
        # everything (docs/03-memory-model.md), unlike the default
        # same-location sensor every other CharacterAgent gets.
        cast.add(CharacterAgent("narrator", sensor=omniscient_sensor()))

    return cast


def load_story(content_dir: str | Path, player_id: str | None = None, max_turns: int = 40) -> Story:
    """Loads a complete Story from `content_dir`. `player_id` overrides
    entities.yaml's `player:` key if given; if neither is present, falls
    back to the literal id "player"."""
    content_dir = Path(content_dir)

    world = load_entities(content_dir / "entities.yaml")
    resolved_player_id = player_id or world.player_id or "player"

    beats, arcs, interventions = _load_beats(content_dir / "beats.yaml")
    templates, location_descriptions, intro = _load_view_actions(content_dir / "view_actions.yaml")
    discourse_parser, act_table = _load_discourse(content_dir)
    location_graph = _load_locations(content_dir)
    location_images = _load_location_images(content_dir)
    # Mirrored onto world (not just Story) so the reachable() precondition
    # helper below can see it -- preconditions only ever receive `world`.
    world.location_graph = location_graph
    cast = _load_cast(content_dir, world, resolved_player_id)
    # Register each agent's own AgentMemory (tier 2) onto the world (a
    # shared reference, not a copy) so beat preconditions can query it via
    # remembers(agent_id, ...) -- see _build_precondition_env above.
    for agent in cast.agents.values():
        world.agent_memories[agent.entity_id] = agent.memory

    # Additive with the YAML-declared interventions above, not "wins if
    # present" (docs/10-agent-autonomy-and-narrative-intervention.md,
    # _load_interventions_py's own docstring for why). Called after
    # agent_memories is populated so a Python-authored build_interventions
    # can inspect it if it wants to, though its closures would see it live
    # either way (`world` is the same mutable object throughout).
    interventions = interventions + _load_interventions_py(content_dir, world)

    sequencer = BeatSequencer(beats, arcs=arcs, interventions=interventions)
    # Mirrored onto world for the same reason as location_graph above --
    # backs the arc_drift()/stalled() precondition helpers
    # (docs/10-agent-autonomy-and-narrative-intervention.md), which must
    # not need the sequencer itself.
    world.story_arcs = dict(sequencer.arcs)
    # Real beats only -- interventions no longer participate in
    # beat_history at all (docs/10-agent-autonomy-and-narrative-
    # intervention.md), so stalled() correctly only considers whether an
    # *ordinary* beat affected a value, not a nudge itself.
    world.beat_effects = {b.id: b.scoring_effects() for b in beats}
    narrator = TemplateNarrator(templates)

    # Any cast agent with rules registered under AMBIENT_GOAL_KIND gets an
    # AutonomousController -- an independent, every-turn opportunity to
    # act, entirely separate from beat-goal dispatch (docs/10-agent-
    # autonomy-and-narrative-intervention.md). Opt-in purely by the
    # presence of such rules; neither example story authors any, so this
    # is empty for both, same as before this feature existed. The player
    # is deliberately excluded -- it always gets a HumanController
    # instead, built by main.py::run_story (needs a real input_fn, only
    # known at that point, not at load time).
    controllers = {
        agent.entity_id: AutonomousController(agent)
        for agent in cast.agents.values()
        if agent.entity_id != resolved_player_id and has_ambient_rules(agent)
    }

    return Story(
        world=world,
        sequencer=sequencer,
        cast=cast,
        narrator=narrator,
        location_descriptions=location_descriptions,
        intro=intro,
        player_id=resolved_player_id,
        max_turns=max_turns,
        discourse_parser=discourse_parser,
        act_table=act_table,
        location_graph=location_graph,
        location_images=location_images,
        controllers=controllers,
    )
