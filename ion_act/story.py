"""Story -- the bundle of everything one playthrough needs.

Kept as plain data so `main.py`'s console loop (Phase 3) and
`content.py`'s YAML loader (Phase 4) can be developed and tested
independently: Phase 3 tests build a `Story` by hand; Phase 4 builds one
from a content directory's YAML files.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ion_act.agents import Cast
from ion_act.beats import BeatSequencer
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
    # Overridden by content.load_story() from entities.yaml's `player:` key
    # (see docs update: player_id is content data, not an engine default).
    player_id: str = "player"
    max_turns: int = 40
    # A story's own vocabulary (see ion_act/discourse.py). Defaulted here so
    # hand-built Story objects (tests, Phase 3) keep working unchanged;
    # content.load_story() sets these from an optional discourse.yaml.
    discourse_parser: DiscourseParser = field(default_factory=KeywordDiscourseParser)
    act_table: dict[str, ActSpec] = field(default_factory=lambda: dict(DEFAULT_ACT_TABLE))
