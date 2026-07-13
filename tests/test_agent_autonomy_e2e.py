"""End-to-end proof (docs/10-agent-autonomy-and-narrative-intervention.md):
a synthetic story exercising ambient NPC autonomy and Narrative Manager
intervention together through the real content loader + run_story(), not
just isolated unit tests. Specifically proves the generalized
action-legality layer applies to an autonomous character's own decision
exactly like a player's -- the consistency gap named in the design.
"""

from ion_act.console_view import ConsoleView
from ion_act.content import load_story
from main import run_story


def _write_story(content_dir):
    (content_dir / "entities.yaml").write_text(
        "player: p\n"
        "locations:\n"
        "  a:\n    exits: [b]\n"
        "  b:\n    exits: [a]\n"
        "story_values:\n"
        "  tension: 0\n"
        "entities:\n"
        "  - id: p\n    type: character\n    location: a\n"
        "  - id: n\n    type: character\n    location: a\n    properties: {name: 'N'}\n",
        encoding="utf-8",
    )
    (content_dir / "beats.yaml").write_text(
        "story_arcs:\n"
        "  - name: tension\n    initial: 0\n    avg_target: 10\n    beat_max: 20\n"
        "beats:\n"
        "  - id: b_idle\n    precondition: 'always'\n    priority: -10\n    repeatable: true\n"
        "    goals: []\n"
        "  - id: b_reveal\n"
        "    precondition: \"story('tension') >= 1\"\n"
        "    priority: 500\n"
        "    goals:\n"
        "      - kind: react\n        actor: narrator\n        action: {verb: Reveal}\n"
        "interventions:\n"
        "  - id: i_nudge\n"
        "    precondition: \"stalled('tension', 2)\"\n"
        "    effects: {tension: 1}\n"
        "    repeatable: true\n",
        encoding="utf-8",
    )
    (content_dir / "view_actions.yaml").write_text(
        "intro: hi\n"
        "location_descriptions: {a: 'Room A', b: 'Room B'}\n"
        "templates:\n  Reveal: 'A door creaks open somewhere in the house.'\n  BlockedMove: 'N tries the door, but it leads nowhere.'\n",
        encoding="utf-8",
    )
    (content_dir / "discourse.yaml").write_text(
        "verbs:\n  - {phrase: go, kind: go}\n"
        "acts:\n  go: {special: move}\n",
        encoding="utf-8",
    )
    (content_dir / "cast.py").write_text(
        "from ion_act.agents import Cast, CharacterAgent, ReactiveRule\n"
        "from ion_act.controllers import AMBIENT_GOAL_KIND\n"
        "from ion_act.discourse import DiscourseAct\n"
        "\n"
        "def _wander(world, goal, memory):\n"
        "    return DiscourseAct(kind='go', target='nonexistent_room')\n"
        "\n"
        "def build_cast(world, player_id):\n"
        "    agent = CharacterAgent('n', rules=[ReactiveRule(goal_kind=AMBIENT_GOAL_KIND, action=_wander)])\n"
        "    return Cast([agent])\n",
        encoding="utf-8",
    )


def _scripted(*lines):
    it = iter(lines)
    return lambda: next(it, "quit")


def test_autonomous_characters_illegal_ambient_move_is_rejected_like_a_players(tmp_path, capsys):
    """N's ambient rule always tries to go somewhere that doesn't exist.
    If the generalized legality layer applies uniformly (not just to the
    player), N must never actually move there, and no BlockedMove/crash
    should leak -- an unrecognized-location target returns False from
    apply_discourse_act (same as a player's would), silently, since N has
    no controller-level "I don't understand" feedback channel (that's
    player-only UI, see main.py::_run_controllers)."""
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")

    run_story(story, console=ConsoleView(), input_fn=_scripted("wait", "wait", "quit"))

    assert story.world.entity("n").location == "a"  # never moved
    assert not any(
        e.kind == "domain_action" and e.payload.get("verb") == "BlockedMove" for e in story.world.events
    )  # "nonexistent_room" isn't a known location at all -- an unrecognized target, not a blocked one


def test_intervention_nudges_tension_and_the_real_beat_it_enables_fires_the_same_turn(tmp_path, capsys):
    """The redesign's central claim, end to end: once `stalled('tension', 2)`
    goes true, the intervention nudges `tension` to 1 *before* next_beat()
    runs that same turn, immediately making `b_reveal` (which was
    unsatisfiable until now) win over the ever-present `b_idle`. The
    player only ever sees `b_reveal`'s own authored line -- there is no
    intervention-authored text at all anymore, since Intervention has no
    `goals`/narration of its own."""
    _write_story(tmp_path)
    story = load_story(tmp_path, player_id="p")

    run_story(story, console=ConsoleView(), input_fn=_scripted("wait", "wait", "wait", "quit"))

    out = capsys.readouterr().out
    assert "A door creaks open somewhere in the house." in out  # b_reveal's own text
    assert story.world.story.get("tension") >= 1  # the intervention's effect applied
    assert story.sequencer.intervention_history  # recorded separately (repeatable, may fire more than once)
    assert set(story.sequencer.intervention_history) == {"i_nudge"}
    assert "b_reveal" in story.world.beat_history  # the real beat it enabled did fire
    # beats_played reflects only b_idle/b_reveal firing, never the intervention itself:
    assert all(bid in ("b_idle", "b_reveal") for bid in story.world.beat_history)


def test_autonomous_controller_is_registered_only_for_the_ambient_rule_agent():
    story = load_story("content/tea_for_three")  # no ambient rules authored anywhere
    assert story.controllers == {}


def test_autonomous_characters_move_to_a_known_but_unreachable_location_emits_blocked_move(tmp_path):
    """Distinct from the "unrecognized target" case above: 'c' is a real,
    known location (it has a description) but isn't reachable from 'a' in
    one hop -- the same BlockedMove path a player's illegal `go` would hit
    (docs/07-action-legality.md), now proven to apply to an autonomous
    character's own ambient decision too."""
    _write_story(tmp_path)
    (tmp_path / "view_actions.yaml").write_text(
        "intro: hi\n"
        "location_descriptions: {a: 'Room A', b: 'Room B', c: 'Room C'}\n"
        "templates:\n  Nudge: 'The manager nudges the story.'\n  BlockedMove: 'N tries the door, but it leads nowhere.'\n",
        encoding="utf-8",
    )
    (tmp_path / "cast.py").write_text(
        "from ion_act.agents import Cast, CharacterAgent, ReactiveRule\n"
        "from ion_act.controllers import AMBIENT_GOAL_KIND\n"
        "from ion_act.discourse import DiscourseAct\n"
        "\n"
        "def _wander(world, goal, memory):\n"
        "    return DiscourseAct(kind='go', target='c')\n"
        "\n"
        "def build_cast(world, player_id):\n"
        "    agent = CharacterAgent('n', rules=[ReactiveRule(goal_kind=AMBIENT_GOAL_KIND, action=_wander)])\n"
        "    return Cast([agent])\n",
        encoding="utf-8",
    )
    story = load_story(tmp_path, player_id="p")

    run_story(story, console=ConsoleView(), input_fn=_scripted("wait", "quit"))

    assert story.world.entity("n").location == "a"  # never moved
    assert any(
        e.kind == "domain_action" and e.payload.get("verb") == "BlockedMove" and e.entity_id == "n"
        for e in story.world.events
    )


def test_interventions_py_escape_hatch_works_end_to_end(tmp_path, capsys):
    """The full Python escape hatch (docs/10-agent-autonomy-and-narrative-
    intervention.md §5), exercised through the real content loader and
    run_story(), not just BeatSequencer directly: a hand-written
    precondition (no mini-language) and a dynamically computed `apply`
    (no fixed effects dict) still end up making an ordinary, separately-
    authored beat fire -- narrating only that beat's own text."""
    (tmp_path / "entities.yaml").write_text(
        "player: p\nstory_values: {tension: 0}\n"
        "entities:\n  - id: p\n    type: character\n    location: a\n",
        encoding="utf-8",
    )
    (tmp_path / "beats.yaml").write_text(
        "beats:\n"
        "  - id: b_idle\n    precondition: 'always'\n    priority: -10\n    repeatable: true\n    goals: []\n"
        "  - id: b_reveal\n    precondition: \"story('tension') >= 1\"\n    priority: 500\n"
        "    goals:\n      - kind: react\n        actor: narrator\n        action: {verb: Reveal}\n",
        encoding="utf-8",
    )
    (tmp_path / "view_actions.yaml").write_text(
        "intro: hi\nlocation_descriptions: {a: 'Room A'}\n"
        "templates:\n  Reveal: 'A door creaks open somewhere in the house.'\n",
        encoding="utf-8",
    )
    (tmp_path / "discourse.yaml").write_text("verbs: []\nacts: {}\n", encoding="utf-8")
    (tmp_path / "interventions.py").write_text(
        "from ion_act.beats import Intervention\n"
        "\n"
        "def _should_fire(world):\n"
        "    return world.beat_count >= 1  # a hand-written condition, no mini-language string\n"
        "\n"
        "def _apply(world):\n"
        "    world.story.apply({'tension': world.beat_count})  # dynamic magnitude, not a fixed literal\n"
        "\n"
        "def build_interventions(world):\n"
        "    return [Intervention(id='py_nudge', precondition=_should_fire, apply=_apply)]\n",
        encoding="utf-8",
    )

    story = load_story(tmp_path, player_id="p")
    run_story(story, console=ConsoleView(), input_fn=_scripted("wait", "wait", "quit"))

    out = capsys.readouterr().out
    assert "A door creaks open somewhere in the house." in out
    assert story.world.story.get("tension") >= 1
    assert "py_nudge" in story.sequencer.intervention_history
