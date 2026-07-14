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
from ion_act.controllers import HumanController
from ion_act.discourse import DiscourseParser
from ion_act.engine import apply_discourse_act, apply_interventions, resolve_one_beat, run_controllers
from ion_act.story import Story
from ion_act.view import ViewAction, ViewManager

__all__ = ["apply_discourse_act", "run_story", "main"]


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
        # Routed through console.render (not a raw print()) so a non-printing
        # Presentation (e.g. ion_act.session.StorySession's collector) sees
        # the intro too, not just a real ConsoleView (docs/13-web-view-
        # implementation.md) -- behavior-identical for ConsoleView itself,
        # whose print_line branch prints exactly this text either way.
        console.render([ViewAction("print_line", {"text": story.intro})])

    # Opening: apply any Narrative Manager nudges, then resolve whatever
    # beat(s) fire before anyone has done anything (e.g. the story's
    # inciting incident, doc 2 Sec. 7.4's b_collapse) -- interventions
    # apply *before* next_beat() so a nudge is visible to this same
    # resolution, not just a later one (docs/10-agent-autonomy-and-
    # narrative-intervention.md). If the very first beat already ends the
    # story, stop. The turn is advanced immediately afterwards -- every
    # resolve_one_beat call must run in its own turn number, or the next
    # call's events_this_turn() would still see (and re-render) this
    # call's events too, since has_event()/events_this_turn() scope by
    # equality against world.turn, not by "since the last call".
    apply_interventions(story)
    if not resolve_one_beat(story, view_manager, console):
        return
    story.world.advance_turn()

    for _ in range(story.max_turns):
        if not run_controllers(story, console, controllers):
            break

        apply_interventions(story)
        if not resolve_one_beat(story, view_manager, console):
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
