"""Per-turn engine mechanics shared by every driver of a Story: the console
loop (`main.py::run_story`) and any externally-steppable driver (e.g.
`ion_act.session.StorySession`, the web view). Moved out of `main.py`
(docs/13-web-view-implementation.md) once a second caller needed them --
`main.py` still owns the console-specific entry point (`run_story`, `main`),
this module owns the reusable turn mechanics themselves.

Every function here is duck-typed against a `console`/`view_manager`
argument that only ever needs a `.render(actions)` (see `ion_act.view.
Presentation`) or `.render_events(...)` method -- this is exactly what
makes it safe to drive these functions from a non-printing collector
instead of a real `ConsoleView`, with no changes to their bodies at all.
"""

from __future__ import annotations

from typing import Callable, Iterable

from ion_act.controllers import PlayerQuit
from ion_act.discourse import ActSpec, DEFAULT_ACT_TABLE, DiscourseAct
from ion_act.story import Story
from ion_act.view import ViewAction, ViewManager


def apply_discourse_act(
    act: DiscourseAct,
    world,
    actor_id: str,
    act_table: dict[str, ActSpec] | None = None,
    valid_locations: Iterable[str] | None = None,
    location_graph: dict[str, list[tuple[str, Callable[[object], bool] | None]]] | None = None,
) -> bool:
    """Turns a parsed DiscourseAct into a change to the world: either the
    "move" special case (the `go` act moves `actor_id`) or a plain
    `world.domain_action(...)` that beat preconditions can react to via
    `world.has_event(...)`. `act_table` is a story's own vocabulary (see
    ion_act/discourse.py); omit it to get Tea for Three's original one.

    `actor_id` is deliberately generic, not "the player" (docs/10-agent-
    autonomy-and-narrative-intervention.md): this is the one shared
    action-legality layer every Controller's decided action funnels
    through -- a HumanController's parsed input and an Autonomous
    controller's ambient decision are validated identically, so an
    autonomous character can't move somewhere illegal or act on something
    out of reach any more than a human player already couldn't.

    Action legality (docs/07-action-legality.md):
    - `location_graph`, if given, restricts `go` to the current location's
      authored exits (moving to the actor's *current* location is always
      allowed regardless -- a harmless no-op, and preserves the existing
      "go study" repeated-turn idiom used to let a second beat fire on a
      later turn). An exit whose `requires` gate currently evaluates false
      blocks the move the same way a missing exit does. `None` (no graph
      authored) preserves full legacy connectivity. Either kind of block
      emits `world.domain_action("BlockedMove", actor_id, target=...,
      reason=...)` instead of moving the actor, and returns True: this is
      a recognized, legitimate `go` attempt that a story can narrate via an
      ordinary reaction beat, exactly like a premature `Accuse` already is
      -- not lumped in with "the parser didn't understand you."
    - `spec.target_kind == "entity"` requires the target to be a real
      entity currently at the actor's own location; otherwise emits
      `world.domain_action("NotVisible", actor_id, target=...)` instead of
      the act's real domain verb, and also returns True for the same
      reason.

    Returns True if the act actually changed world state *or* was a
    recognized-but-blocked attempt narrated via BlockedMove/NotVisible
    above. Returns False only when the act/target isn't recognized at all
    -- an unknown act kind, or (when `valid_locations` is given) a `go`
    naming a location that doesn't exist anywhere in the story. That last
    case matters specifically for LLM-classified input: an LLM can name a
    target that was never a real location (e.g. "go inside" ->
    target="inside"), and `world.move()` itself performs no validation --
    without this check the actor would be silently stranded at a
    nonexistent location where no beat's precondition can ever match
    again, permanently softlocking the story with no error and no further
    output. Callers should treat a False return the same as
    `parser.parse()` returning None (see run_story()).
    """
    act_table = act_table if act_table is not None else DEFAULT_ACT_TABLE
    spec = act_table.get(act.kind)
    if spec is None:
        return False

    if spec.special == "move":
        if not act.target:
            return False
        if valid_locations is not None and act.target not in valid_locations:
            return False

        current = world.entity(actor_id).location
        if act.target == current or location_graph is None:
            world.move(actor_id, act.target)
            return True

        exits = location_graph.get(current, [])
        match = next((e for e in exits if e[0] == act.target), None)
        if match is None:
            world.domain_action("BlockedMove", actor_id, target=act.target, reason="no_path")
            return True
        _dest, gate = match
        if gate is not None and not gate(world):
            world.domain_action("BlockedMove", actor_id, target=act.target, reason="blocked")
            return True

        world.move(actor_id, act.target)
        return True

    if spec.domain_verb is None:
        return False

    if spec.target_kind == "entity" and act.target:
        target_entity = world.entities.get(act.target)
        actor_location = world.entity(actor_id).location
        if target_entity is None or target_entity.location != actor_location:
            world.domain_action("NotVisible", actor_id, target=act.target)
            return True

    args = {spec.arg: act.target} if spec.arg else {}
    world.domain_action(spec.domain_verb, actor_id, **args)
    return True


def resolve_one_beat(story: Story, view_manager: ViewManager, console) -> bool:
    """Sequence and resolve a single beat, rendering whatever it produced.

    Returns True if the story should keep going, False if the loop should
    stop. An empty candidate set (`beat is None`) is a normal, expected
    outcome of a single turn in this turn-based adaptation -- the player
    did something with no dramatic consequence yet -- so it does *not*
    stop the loop; it only becomes an authoring concern (doc 1 Sec. 2.3)
    if it happens on every turn, which a human playtester will notice.
    Only the story actually ending (`world.ended`) stops the loop here.
    """
    beat = story.sequencer.next_beat(story.world)
    if beat is None:
        return True

    story.sequencer.select(beat, story.world)
    unsatisfied = story.cast.perform_goals(beat.goals, story.world)
    # Tier 2: let every agent "witness" this turn's in-world events before
    # rendering, so an agent's reactive rules can already see (on a *later*
    # turn) what it just did/saw this turn (see ion_act/agents.py's
    # Cast.witness_turn, docs/03-memory-model.md).
    story.cast.witness_turn(story.world.events_this_turn(), story.world)
    actions = view_manager.render_events(story.world.events_this_turn(), story.world)
    console.render(actions)

    if unsatisfied:
        story.sequencer.abort(beat, story.world)
    else:
        story.sequencer.succeed(beat, story.world)

    if story.world.ended:
        console.render([ViewAction("end_story", {"ending": story.world.ending})])
        return False

    return True


def apply_interventions(story: Story) -> None:
    """The Narrative Manager reaching directly into world state (docs/10-
    agent-autonomy-and-narrative-intervention.md), *before* next_beat()
    runs each turn -- the whole point of a nudge is to be visible to that
    same turn's beat-precondition check, not next turn's. Produces no
    narratable output (no view_manager/console involved at all: an
    intervention's `world.emit("intervention_applied", ...)` is a
    non-"domain_action" event kind, invisible to ViewManager/Cast by
    construction), so there's nothing to render or witness here -- a
    no-op for any story that defines no `interventions:` at all."""
    story.sequencer.apply_interventions(story.world)


def run_controllers(story: Story, console, controllers: dict) -> bool:
    """Give every controllable character a chance to decide an action this
    turn, *before* beat selection (docs/10-agent-autonomy-and-narrative-
    intervention.md) -- so an autonomous decision is did()-visible to beat
    preconditions checked immediately afterward, the same turn, not just
    next turn via effects/memory.

    `controllers` (built once by the caller: the player's HumanController
    first, then whatever AutonomousControllers content.load_story()
    registered, in their original order) is passed in explicitly rather
    than stored on Story -- the player's controller needs the caller's real
    `input_fn`/`parser` (which tests, and `StorySession`, override), only
    known at that point. Every decided action funnels through the same
    `apply_discourse_act` legality check (§2 of the design) regardless of
    which kind of controller decided it. Only the player gets the "(I
    don't understand that.)" fallback line on an unhandled act -- an
    autonomous controller's own decision failing legality is a
    content-authoring concern, not player-facing feedback.

    Returns False if the player quit (PlayerQuit), True otherwise.
    """
    try:
        for actor_id, controller in controllers.items():
            act = controller.decide(story.world)
            handled = act is not None and apply_discourse_act(
                act, story.world, actor_id, story.act_table,
                valid_locations=story.location_descriptions.keys(),
                location_graph=story.location_graph,
            )
            if not handled and actor_id == story.player_id:
                console.render([ViewAction("print_line", {"text": "(I don't understand that.)"})])
    except PlayerQuit:
        return False

    return True
