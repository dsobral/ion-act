"""StorySession -- an externally-steppable driver of a Story, the concrete
answer to docs/06-view-layer-expansion.md §0's `Story.start()`/`Story.step()`
proposal and docs/12-web-view-design.md §4.1's "load-bearing prerequisite"
(docs/13-web-view-implementation.md).

`main.py::run_story()` is a blocking `for` loop: `HumanController.decide()`
always calls a blocking `input_fn()` internally, so there's no way to hand
in one turn's text and get back that turn's ViewActions. This module makes
that possible with no changes at all to `HumanController`, `Controller`, or
the turn-ordering functions in `ion_act.engine` -- it only supplies two
small, duck-typed collaborators those functions already accept:

- `_TextFeeder`, a callable that returns whatever text was `feed()`-ed to it
  most recently, standing in for a real blocking `input_fn`.
- `CollectingView`, a `Presentation` that appends ViewActions to a list
  instead of printing them, standing in for a real `ConsoleView`.

`StorySession.start()`/`.step(text)` simply call `ion_act.engine`'s
`apply_interventions`/`resolve_one_beat`/`run_controllers` one call at a
time, in exactly the order `run_story()`'s loop body already uses -- no new
turn-ordering logic, just the existing one made externally steppable.
"""

from __future__ import annotations

from ion_act.controllers import AutonomousController, HumanController
from ion_act.engine import apply_interventions, resolve_one_beat, run_controllers
from ion_act.story import Story
from ion_act.view import ViewAction, ViewManager


class _TextFeeder:
    """Stands in for a blocking `input_fn`: returns whatever was most
    recently `feed()`-ed, then forgets it. Calling it with nothing fed is a
    caller bug (StorySession always feeds before running controllers), not
    a condition to handle gracefully -- it surfaces as a plain TypeError
    from HumanController.decide() trying to .strip() a None."""

    def __init__(self) -> None:
        self._pending: str | None = None

    def feed(self, text: str) -> None:
        self._pending = text

    def __call__(self) -> str:
        text, self._pending = self._pending, None
        return text


class CollectingView:
    """A `Presentation` (ion_act/view.py) that collects ViewActions instead
    of printing them, so a turn's output can be returned to an external
    caller (a web request, a test) rather than written to stdout."""

    def __init__(self) -> None:
        self._actions: list[ViewAction] = []

    def render(self, actions: list[ViewAction]) -> None:
        self._actions.extend(actions)

    def drain(self) -> list[ViewAction]:
        actions, self._actions = self._actions, []
        return actions


class StorySession:
    """Wraps one `Story` for turn-by-turn external driving. One session per
    playthrough (a web request handler creates one per new session id);
    the wrapped `Story`'s `WorldState` is mutated in place exactly as
    `run_story()` would, just one turn at a time instead of in a loop this
    object owns itself.

    Mirrors `run_story()`'s own controller construction verbatim: the
    player's HumanController first (built here with the session's own
    `_TextFeeder` in place of a real input_fn), then whatever
    AutonomousControllers `content.load_story()` registered, in their
    original order -- see docs/10-agent-autonomy-and-narrative-
    intervention.md for why that order matters.
    """

    def __init__(self, story: Story) -> None:
        self.story = story
        self.view = CollectingView()
        self.view_manager = ViewManager(story.narrator, story.location_descriptions, player_id=story.player_id)
        self._feeder = _TextFeeder()
        self.controllers: dict[str, HumanController | AutonomousController] = {
            story.player_id: HumanController(self._feeder, story.discourse_parser),
        }
        for entity_id, controller in story.controllers.items():
            if entity_id != story.player_id:
                self.controllers[entity_id] = controller
        self._started = False
        self.ended = False

    def start(self) -> list[ViewAction]:
        """Renders the intro (if any) and resolves whatever beat fires
        before anyone has done anything (e.g. a story's inciting incident)
        -- the exact opening section `run_story()` runs before its own
        loop. Call exactly once, before any `step()` call."""
        if self._started:
            raise RuntimeError("StorySession.start() already called")
        self._started = True

        if self.story.intro:
            self.view.render([ViewAction("print_line", {"text": self.story.intro})])

        apply_interventions(self.story)
        if not resolve_one_beat(self.story, self.view_manager, self.view):
            self.ended = True
        else:
            self.story.world.advance_turn()

        return self.view.drain()

    def step(self, text: str) -> list[ViewAction]:
        """Feeds `text` to the player's controller, runs every controller
        (human first, then autonomous), applies any Narrative Manager
        interventions, and resolves one beat -- one full turn, mirroring
        `run_story()`'s loop body exactly. Typing "quit"/"exit" ends the
        session the same way it ends a console game, since it goes through
        the identical `HumanController`/`PlayerQuit` path."""
        if not self._started:
            raise RuntimeError("call StorySession.start() before step()")
        if self.ended:
            raise RuntimeError("StorySession has already ended")

        self._feeder.feed(text)
        if not run_controllers(self.story, self.view, self.controllers):
            self.ended = True
            return self.view.drain()

        apply_interventions(self.story)
        if not resolve_one_beat(self.story, self.view_manager, self.view):
            self.ended = True
        else:
            self.story.world.advance_turn()

        return self.view.drain()
