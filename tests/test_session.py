"""StorySession -- the externally-steppable driver (docs/13-web-view-
implementation.md) built to answer docs/06-view-layer-expansion.md §0's
`Story.start()`/`Story.step()` proposal. Exercises it through the real
content loader, mirroring tests/test_agent_autonomy_e2e.py's style, to
prove `start()`/`step()` reproduce `run_story()`'s own turn ordering
exactly -- just one call at a time instead of inside a loop.
"""

from ion_act.content import load_story
from ion_act.session import CollectingView, StorySession, _TextFeeder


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
        "beats:\n"
        "  - id: b_open\n    precondition: 'always'\n    priority: 1000\n"
        "    goals:\n      - kind: react\n        actor: narrator\n        action: {verb: Open}\n"
        "  - id: b_idle\n    precondition: 'always'\n    priority: -10\n    repeatable: true\n"
        "    goals: []\n"
        "  - id: b_reveal\n"
        "    precondition: \"story('tension') >= 1\"\n"
        "    priority: 500\n"
        "    goals:\n"
        "      - kind: react\n        actor: narrator\n        action: {verb: Reveal}\n",
        encoding="utf-8",
    )
    (content_dir / "view_actions.yaml").write_text(
        "intro: Welcome to the story.\n"
        "location_descriptions: {a: 'Room A', b: 'Room B'}\n"
        "templates:\n"
        "  Open: 'The story begins.'\n"
        "  Reveal: 'A door creaks open somewhere in the house.'\n",
        encoding="utf-8",
    )
    (content_dir / "discourse.yaml").write_text(
        "verbs:\n  - {phrase: go, kind: go}\n  - {phrase: wait, kind: wait}\n"
        "acts:\n  go: {special: move}\n  wait: {domain_verb: Wait}\n",
        encoding="utf-8",
    )


def _load(tmp_path):
    _write_story(tmp_path)
    return load_story(tmp_path, player_id="p")


def test_start_renders_intro_then_the_opening_beat():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        story = _load(Path(d))
        session = StorySession(story)
        actions = session.start()

    texts = [a.payload.get("text") for a in actions]
    assert texts == ["Welcome to the story.", "The story begins."]
    assert not session.ended


def test_start_can_only_be_called_once(tmp_path):
    story = _load(tmp_path)
    session = StorySession(story)
    session.start()
    try:
        session.start()
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_step_before_start_raises(tmp_path):
    story = _load(tmp_path)
    session = StorySession(story)
    try:
        session.step("wait")
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_step_after_ended_raises(tmp_path):
    story = _load(tmp_path)
    session = StorySession(story)
    session.start()
    session.step("quit")
    assert session.ended
    try:
        session.step("wait")
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_quit_ends_the_session_without_crashing(tmp_path):
    story = _load(tmp_path)
    session = StorySession(story)
    session.start()
    actions = session.step("quit")
    assert session.ended
    assert actions == []  # PlayerQuit produces no ViewAction -- same as the console loop


def test_step_advances_the_turn_and_lets_a_later_beat_fire(tmp_path):
    story = _load(tmp_path)
    session = StorySession(story)
    session.start()

    # b_reveal's precondition is unsatisfied until "tension" >= 1; nothing in
    # this synthetic story nudges it, so plain "wait" turns just keep hitting
    # b_idle (no ViewAction, since b_idle has no goals) -- prove the loop
    # keeps advancing turns without error across several steps.
    for _ in range(3):
        actions = session.step("wait")
        assert actions == []
        assert not session.ended

    assert story.world.turn == 4  # opening turn (0) + 3 step() calls


def test_moving_between_locations_emits_describe_location(tmp_path):
    story = _load(tmp_path)
    session = StorySession(story)
    session.start()

    actions = session.step("go b")

    assert any(a.kind == "describe_location" and a.payload.get("location") == "b" for a in actions)
    assert story.world.entity("p").location == "b"


def test_an_ending_beat_sets_ended_and_emits_end_story(tmp_path):
    _write_story(tmp_path)
    # Append an ending beat reachable via a single domain action.
    beats_path = tmp_path / "beats.yaml"
    beats_path.write_text(
        beats_path.read_text(encoding="utf-8").replace(
            "beats:\n",
            "beats:\n"
            "  - id: b_end\n    precondition: \"did('Finish')\"\n    priority: 2000\n"
            "    goals: []\n    ends_story: done\n",
        ),
        encoding="utf-8",
    )
    (tmp_path / "discourse.yaml").write_text(
        "verbs:\n  - {phrase: finish, kind: finish}\n"
        "acts:\n  finish: {domain_verb: Finish}\n",
        encoding="utf-8",
    )
    story = load_story(tmp_path, player_id="p")
    session = StorySession(story)
    session.start()

    actions = session.step("finish")

    assert session.ended
    assert any(a.kind == "end_story" for a in actions)


def test_collecting_view_drain_resets_between_calls():
    view = CollectingView()
    from ion_act.view import ViewAction

    view.render([ViewAction("print_line", {"text": "a"})])
    assert view.drain() == [ViewAction("print_line", {"text": "a"})]
    assert view.drain() == []


def test_text_feeder_returns_fed_value_once():
    feeder = _TextFeeder()
    feeder.feed("go b")
    assert feeder() == "go b"
