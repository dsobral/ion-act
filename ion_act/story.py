"""Story -- the bundle of everything one playthrough needs.

Kept as plain data so `main.py`'s console loop (Phase 3) and
`content.py`'s YAML loader (Phase 4) can be developed and tested
independently: Phase 3 tests build a `Story` by hand; Phase 4 builds one
from a content directory's YAML files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ion_act.agents import Cast
from ion_act.beats import BeatSequencer
from ion_act.controllers import Controller
from ion_act.discourse import ActSpec, DEFAULT_ACT_TABLE, DiscourseParser, KeywordDiscourseParser
from ion_act.narrator import Narrator
from ion_act.world import WorldState


@dataclass
class Story:
    world: WorldState
    sequencer: BeatSequencer
    cast: Cast
    narrator: Narrator
    location_descriptions: dict[str, str] = field(default_factory=dict)
    intro: str = ""
    # Optional location connectivity graph (docs/07-action-legality.md):
    # location id -> list of (destination id, optional gate precondition).
    # None means no graph was authored -- every known location is reachable
    # from anywhere, the pre-existing/legacy behavior. Only content.load_story()
    # populates this from entities.yaml's optional `locations:` key; hand-built
    # Story objects (tests) default to None, unaffected.
    location_graph: dict[str, list[tuple[str, Callable[[WorldState], bool] | None]]] | None = None
    # Optional per-location image hint (docs/12-web-view-design.md §1/§4.6):
    # location id -> an author-supplied image path/URL. Empty by default so
    # hand-built Story objects (tests) and stories that never author an
    # `image:` key are unaffected; ConsoleView (and any other medium that
    # doesn't care) simply never looks at this field. Populated by
    # content.load_story() from entities.yaml's `locations:` block.
    location_images: dict[str, str] = field(default_factory=dict)
    # Overridden by content.load_story() from entities.yaml's `player:` key
    # (see docs update: player_id is content data, not an engine default).
    player_id: str = "player"
    max_turns: int = 40
    # A story's own vocabulary (see ion_act/discourse.py). Defaulted here so
    # hand-built Story objects (tests, Phase 3) keep working unchanged;
    # content.load_story() sets these from an optional discourse.yaml.
    discourse_parser: DiscourseParser = field(default_factory=KeywordDiscourseParser)
    act_table: dict[str, ActSpec] = field(default_factory=lambda: dict(DEFAULT_ACT_TABLE))
    # docs/10-agent-autonomy-and-narrative-intervention.md: AUTONOMOUS
    # NPC controllers only, keyed by entity id -- the player's own
    # HumanController is deliberately *not* stored here, since it needs a
    # real input_fn that only exists at run_story() time, not at
    # content.load_story() time; run_story() constructs it itself and
    # always resolves the player's turn first, before this dict's entries.
    # Populated by content.load_story(): any cast agent with
    # AMBIENT_GOAL_KIND rules gets an AutonomousController; everyone else
    # (today's status quo) gets none. Empty by default so hand-built Story
    # objects (tests, Phase 3) keep working unchanged -- an empty dict
    # means no NPC has an independent per-turn opportunity, exactly like
    # before this feature.
    controllers: dict[str, Controller] = field(default_factory=dict)
