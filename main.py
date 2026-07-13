"""Console entry point: wires World + BeatSequencer + Cast + ViewManager +
ConsoleView into a playable loop (docs/02-implementation-plan.md Sec. 2,
Phase 3). Story content itself (Phase 4) is loaded from a content
directory via `ion_act.content.load_story`.

Turn model: within one loop iteration, the player's input is applied to
the world *before* the next beat is sequenced, so beat preconditions that
check "did the player just do X" (`world.has_event(...)`) see it. The
turn counter only advances at the end of the iteration -- see
`ion_act.world.WorldState.has_event` and `Beat` preconditions in
`content/tea_for_three/beats.yaml`.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Callable, Iterable

from ion_act.console_view import ConsoleView
from ion_act.controllers import HumanController, PlayerQuit
from ion_act.discourse import ActSpec, DEFAULT_ACT_TABLE, DiscourseAct, DiscourseParser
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


def _resolve_one_beat(story: Story, view_manager: ViewManager, console: ConsoleView) -> bool:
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


def _resolve_intervention(story: Story, view_manager: ViewManager, console: ConsoleView) -> bool:
    """A second, separate, optional pass (docs/10-agent-autonomy-and-
    narrative-intervention.md): the Narrative Manager's own corrective/
    steering beats, run *after* normal beat resolution each turn --
    additive, never competing for the same turn's beat slot. A no-op
    (returns True immediately) if the story defines no `interventions:` at
    all, so this is invisible to every story that doesn't opt in.

    Renders/witnesses only events emitted *during this call* (an explicit
    event-count marker, not `events_this_turn()`) -- `_resolve_one_beat`
    already rendered/witnessed everything up to this point this turn;
    reusing `events_this_turn()` here would re-render and double-witness
    that same batch.
    """
    intervention = story.sequencer.next_intervention(story.world)
    if intervention is None:
        return True

    story.sequencer.select_intervention(intervention, story.world)
    start = len(story.world.events)
    unsatisfied = story.cast.perform_goals(intervention.goals, story.world)
    new_events = story.world.events[start:]
    story.cast.witness_turn(new_events, story.world)
    console.render(view_manager.render_events(new_events, story.world))

    if unsatisfied:
        story.sequencer.abort_intervention(intervention, story.world)
    else:
        story.sequencer.succeed_intervention(intervention, story.world)

    if story.world.ended:
        console.render([ViewAction("end_story", {"ending": story.world.ending})])
        return False

    return True


def _run_controllers(story: Story, console: ConsoleView, controllers: dict) -> bool:
    """Give every controllable character a chance to decide an action this
    turn, *before* beat selection (docs/10-agent-autonomy-and-narrative-
    intervention.md) -- so an autonomous decision is did()-visible to beat
    preconditions checked immediately afterward, the same turn, not just
    next turn via effects/memory.

    `controllers` (built once by run_story(): the player's HumanController
    first, then whatever AutonomousControllers content.load_story()
    registered, in their original order) is passed in explicitly rather
    than stored on Story -- the player's controller needs this call's real
    `input_fn`/`parser` (which tests override), only known at run_story()
    time. Every decided action funnels through the same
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


def run_story(
    story: Story,
    console: ConsoleView | None = None,
    parser: DiscourseParser | None = None,
    input_fn: Callable[[], str] | None = None,
) -> None:
    """The Phase 3 engine loop, extended (docs/10-agent-autonomy-and-
    narrative-intervention.md) to run every controllable character's
    Controller each turn, not just read the player's input directly.
    `input_fn` is injectable so tests can drive a scripted playthrough
    without real stdin (see tests/test_console_loop.py and
    tests/test_tea_for_three.py). `parser` defaults to the story's own
    `discourse_parser` (set by content.load_story() from an optional
    discourse.yaml); pass one explicitly to override it, e.g. in tests."""
    console = console or ConsoleView()
    parser = parser or story.discourse_parser
    input_fn = input_fn or console.prompt
    view_manager = ViewManager(story.narrator, story.location_descriptions, player_id=story.player_id)
    # Player's HumanController first (built here, not stored on Story: needs
    # this call's real input_fn/parser, which tests override), then whatever
    # AutonomousControllers content.load_story() registered, in their
    # original order (docs/10-agent-autonomy-and-narrative-intervention.md).
    controllers = {story.player_id: HumanController(input_fn, parser)}
    for entity_id, controller in story.controllers.items():
        if entity_id != story.player_id:
            controllers[entity_id] = controller

    if story.intro:
        print(story.intro)

    # Opening: resolve whatever beat(s) fire before anyone has done
    # anything (e.g. the story's inciting incident, doc 2 Sec. 7.4's
    # b_collapse). If the very first beat already ends the story, stop.
    # The turn is advanced immediately afterwards -- every _resolve_one_beat
    # call must run in its own turn number, or the next call's
    # events_this_turn() would still see (and re-render) this call's
    # events too, since has_event()/events_this_turn() scope by equality
    # against world.turn, not by "since the last call".
    if not _resolve_one_beat(story, view_manager, console):
        return
    if not _resolve_intervention(story, view_manager, console):
        return
    story.world.advance_turn()

    for _ in range(story.max_turns):
        if not _run_controllers(story, console, controllers):
            break

        if not _resolve_one_beat(story, view_manager, console):
            break
        if not _resolve_intervention(story, view_manager, console):
            break

        story.world.advance_turn()


def main() -> None:
    from ion_act.content import load_story  # local import: Phase 4 module

    argp = argparse.ArgumentParser(description="ion_act text-console beat engine")
    argp.add_argument("--content", default="content/tea_for_three")
    argp.add_argument(
        "--llm",
        action="store_true",
        help=(
            "Enable LLM-backed narration/parsing (docs/04-llm-plugin.md). "
            "Requires ION_ACT_LLM_BASE_URL and ION_ACT_LLM_MODEL to be set "
            "(e.g. for Ollama: http://localhost:11434/v1 and a pulled model "
            "name). Falls back to the deterministic default, with a warning, "
            "if those aren't set or the server is unreachable."
        ),
    )
    argp.add_argument(
        "--llm-env",
        default=".env",
        help=(
            "Path to a KEY=VALUE file of ION_ACT_LLM_* variables, loaded "
            "before checking the environment (default: .env in the current "
            "directory; a real environment variable always takes priority "
            "over the file). See docs/04-llm-plugin.md."
        ),
    )
    args = argp.parse_args()

    content_dir = Path(args.content)
    story = load_story(content_dir)

    if args.llm:
        _enable_llm(story, content_dir, Path(args.llm_env))

    run_story(story)


def _enable_llm(story: Story, content_dir: Path, env_path: Path) -> None:
    """Wraps `story.narrator`/`story.discourse_parser` with their LLM-backed
    equivalents, using the already-loaded deterministic ones as fallback
    (docs/04-llm-plugin.md) -- a decorator, not a replacement, so
    `content.load_story()` itself never needs to know LLM mode exists.
    Prompts (docs/04-llm-plugin.md) are loaded from the story's own
    content directory, also only here -- same reasoning."""
    import sys

    from ion_act.dotenv import load_env_file
    from ion_act.llm_client import LLMConfig
    from ion_act.llm_discourse import LLMDiscourseParser
    from ion_act.llm_narrator import LLMNarrator
    from ion_act.llm_prompts import load_prompts

    load_env_file(env_path)
    config = LLMConfig.from_env()
    if config is None:
        print(
            "ion_act: --llm was passed but ION_ACT_LLM_BASE_URL/ION_ACT_LLM_MODEL "
            "aren't both set; continuing in template/keyword mode. See "
            "docs/04-llm-plugin.md for the env vars.",
            file=sys.stderr,
        )
        return

    prompts = load_prompts(content_dir)
    story.narrator = LLMNarrator(config, fallback=story.narrator, prompts=prompts)
    story.discourse_parser = LLMDiscourseParser(
        config,
        fallback=story.discourse_parser,
        valid_kinds=list(story.act_table),
        # Static fallback only (used if world/player_id were somehow absent
        # below) -- the real, per-turn vocabulary the model actually sees
        # is computed fresh each call by LLMDiscourseParser._current_targets,
        # scoped to what's currently reachable/visible, not every location
        # and entity in the whole story (docs/07-action-legality.md's "LLM
        # vocabulary scoping" -- this replaces the previous static list,
        # which offered e.g. "study" as a target even from the garden).
        valid_targets=sorted(set(story.world.entities) | set(story.location_descriptions)),
        prompts=prompts,
        world=story.world,
        player_id=story.player_id,
        location_graph=story.location_graph,
        all_locations=story.location_descriptions.keys(),
    )


if __name__ == "__main__":
    main()
