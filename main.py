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
from typing import Callable

from ion_act.console_view import ConsoleView
from ion_act.discourse import ActSpec, DEFAULT_ACT_TABLE, DiscourseAct, DiscourseParser
from ion_act.story import Story
from ion_act.view import ViewAction, ViewManager


def apply_discourse_act(
    act: DiscourseAct,
    world,
    player_id: str,
    act_table: dict[str, ActSpec] | None = None,
) -> None:
    """Turns a parsed DiscourseAct into a change to the world: either the
    "move" special case (the `go` act moves the player entity) or a plain
    `world.domain_action(...)` that beat preconditions can react to via
    `world.has_event(...)`. `act_table` is a story's own vocabulary (see
    ion_act/discourse.py); omit it to get Tea for Three's original one.
    """
    act_table = act_table if act_table is not None else DEFAULT_ACT_TABLE
    spec = act_table.get(act.kind)
    if spec is None:
        return

    if spec.special == "move":
        if act.target:
            world.move(player_id, act.target)
        return

    if spec.domain_verb is None:
        return
    args = {spec.arg: act.target} if spec.arg else {}
    world.domain_action(spec.domain_verb, player_id, **args)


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


def run_story(
    story: Story,
    console: ConsoleView | None = None,
    parser: DiscourseParser | None = None,
    input_fn: Callable[[], str] | None = None,
) -> None:
    """The Phase 3 engine loop. `input_fn` is injectable so tests can drive
    a scripted playthrough without real stdin (see tests/test_console_loop.py
    and tests/test_tea_for_three.py). `parser` defaults to the story's own
    `discourse_parser` (set by content.load_story() from an optional
    discourse.yaml); pass one explicitly to override it, e.g. in tests."""
    console = console or ConsoleView()
    parser = parser or story.discourse_parser
    input_fn = input_fn or console.prompt
    view_manager = ViewManager(story.narrator, story.location_descriptions, player_id=story.player_id)

    if story.intro:
        print(story.intro)

    # Opening: resolve whatever beat(s) fire before the player has done
    # anything (e.g. the story's inciting incident, doc 2 Sec. 7.4's
    # b_collapse). If the very first beat already ends the story, stop.
    # The turn is advanced immediately afterwards -- every _resolve_one_beat
    # call must run in its own turn number, or the next call's
    # events_this_turn() would still see (and re-render) this call's
    # events too, since has_event()/events_this_turn() scope by equality
    # against world.turn, not by "since the last call".
    if not _resolve_one_beat(story, view_manager, console):
        return
    story.world.advance_turn()

    for _ in range(story.max_turns):
        text = input_fn()
        if text.strip().lower() in {"quit", "exit"}:
            break

        act = parser.parse(text)
        if act is None:
            console.render([ViewAction("print_line", {"text": "(I don't understand that.)"})])
        else:
            apply_discourse_act(act, story.world, story.player_id, story.act_table)

        if not _resolve_one_beat(story, view_manager, console):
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
    args = argp.parse_args()

    content_dir = Path(args.content)
    story = load_story(content_dir)

    if args.llm:
        _enable_llm(story, content_dir)

    run_story(story)


def _enable_llm(story: Story, content_dir: Path) -> None:
    """Wraps `story.narrator`/`story.discourse_parser` with their LLM-backed
    equivalents, using the already-loaded deterministic ones as fallback
    (docs/04-llm-plugin.md) -- a decorator, not a replacement, so
    `content.load_story()` itself never needs to know LLM mode exists.
    Prompts (docs/04-llm-plugin.md) are loaded from the story's own
    content directory, also only here -- same reasoning."""
    import sys

    from ion_act.llm_client import LLMConfig
    from ion_act.llm_discourse import LLMDiscourseParser
    from ion_act.llm_narrator import LLMNarrator
    from ion_act.llm_prompts import load_prompts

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
        valid_targets=list(story.world.entities),
        prompts=prompts,
    )


if __name__ == "__main__":
    main()
