"""tools/verify_story.py -- the optional, author-time static verification
tool (docs/09-static-verification.md, docs/08-formal-logic-for-beats.md
§4). Never imported by ion_act/main.py; these tests exercise it purely as
a consumer of an already-loaded Story, same as the CLI does.
"""

from ion_act.content import load_story
from tools.verify_story import (
    check_ambient_progression,
    check_locations_reachable,
    check_must_follow_targets_exist,
    check_precondition_bounds,
    main,
    verify_story,
)


def _write_story(
    content_dir,
    beats_yaml,
    *,
    locations_yaml="",
    story_values_yaml="x: 0\n",
    entities_yaml_extra="",
    location_descriptions="a: A",
):
    (content_dir / "entities.yaml").write_text(
        "player: p\n"
        f"{locations_yaml}"
        "story_values:\n"
        f"  {story_values_yaml}"
        "entities:\n"
        "  - id: p\n    type: character\n    location: a\n"
        f"{entities_yaml_extra}",
        encoding="utf-8",
    )
    (content_dir / "beats.yaml").write_text(beats_yaml, encoding="utf-8")
    (content_dir / "view_actions.yaml").write_text(
        f"intro: hi\nlocation_descriptions: {{{location_descriptions}}}\n", encoding="utf-8"
    )
    (content_dir / "discourse.yaml").write_text("verbs: []\nacts: {}\n", encoding="utf-8")


def _load(content_dir, max_turns=40):
    return load_story(content_dir, player_id="p", max_turns=max_turns)


# -- regression guard: both real stories must never produce a FAIL --------


def test_both_real_stories_have_no_fail_level_findings():
    for content_dir in ("content/tea_for_three", "content/the_handshake"):
        findings = verify_story(content_dir)
        failures = [f for f in findings if f.level == "FAIL"]
        assert failures == [], f"{content_dir}: unexpected FAIL findings: {failures}"


# -- check_locations_reachable ---------------------------------------------


def test_flags_a_location_never_reachable_from_the_start(tmp_path):
    _write_story(
        tmp_path,
        "beats: []\n",
        locations_yaml="locations:\n  a:\n    exits: [b]\n  b:\n    exits: [a]\n  c:\n    exits: []\n",
        location_descriptions="a: A, b: B, c: C",
    )
    story = _load(tmp_path)

    findings = check_locations_reachable(tmp_path, story)

    assert any(f.level == "FAIL" and "'c'" in f.message for f in findings)


def test_passes_when_every_location_is_reachable(tmp_path):
    _write_story(
        tmp_path,
        "beats: []\n",
        locations_yaml="locations:\n  a:\n    exits: [b]\n  b:\n    exits: [a]\n",
        location_descriptions="a: A, b: B",
    )
    story = _load(tmp_path)

    findings = check_locations_reachable(tmp_path, story)

    assert not any(f.level == "FAIL" for f in findings)


def test_skips_the_check_entirely_when_no_graph_is_authored(tmp_path):
    _write_story(tmp_path, "beats: []\n")
    story = _load(tmp_path)

    findings = check_locations_reachable(tmp_path, story)

    assert len(findings) == 1 and findings[0].level == "INFO"


# -- check_must_follow_targets_exist ----------------------------------------


def test_flags_a_dangling_must_follow_beat_reference(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: 'always'\n    must_follow: no_such_beat\n",
    )
    story = _load(tmp_path)

    findings = check_must_follow_targets_exist(tmp_path, story)

    assert any(f.level == "FAIL" and "no_such_beat" in f.message for f in findings)


def test_flags_a_dangling_must_follow_location_reference(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: 'always'\n    must_follow_location: nowhere\n",
    )
    story = _load(tmp_path)

    findings = check_must_follow_targets_exist(tmp_path, story)

    assert any(f.level == "FAIL" and "nowhere" in f.message for f in findings)


def test_passes_for_valid_must_follow_references(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: 'always'\n"
        "  - id: b2\n    precondition: 'always'\n    must_follow: b1\n    must_follow_location: a\n",
    )
    story = _load(tmp_path)

    findings = check_must_follow_targets_exist(tmp_path, story)

    assert not any(f.level == "FAIL" for f in findings)


# -- check_precondition_bounds ----------------------------------------------


def test_flags_a_threshold_no_beats_effects_could_ever_reach(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: \"always\"\n    effects: {x: 1}\n"
        "  - id: b2\n    precondition: \"story('x') >= 5\"\n",
    )
    story = _load(tmp_path, max_turns=10)

    findings = check_precondition_bounds(tmp_path, story)

    assert any(f.level == "FAIL" and "b2" in f.message and "'x'" in f.message for f in findings)


def test_a_repeatable_beats_effect_is_multiplied_by_max_turns_not_applied_once(tmp_path):
    """The core correctness fix: a repeatable beat can fire many times, so
    its contribution must scale with max_turns, not count once -- treating
    it as a single application would falsely FAIL real, working content
    (this is exactly what The Handshake's b_haggle exposed during
    development)."""
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: \"always\"\n    repeatable: true\n    effects: {x: 1}\n"
        "  - id: b2\n    precondition: \"story('x') >= 3\"\n",
    )
    story = _load(tmp_path, max_turns=10)  # 1 * (10+1) = 11 >= 3, comfortably reachable

    findings = check_precondition_bounds(tmp_path, story)

    assert not any(f.level == "FAIL" for f in findings)


def test_skips_preconditions_containing_or_or_not(tmp_path):
    """Conservative by design: an unconditionally-required conjunct proves
    the whole expression impossible, but a conjunct hidden behind `or` (or
    negated by `not`) doesn't -- rather than reason about that, these are
    skipped entirely, so no FAIL is produced even for a wildly unreachable
    number inside an `or`."""
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: \"always\"\n    effects: {x: 1}\n"
        "  - id: b2\n    precondition: \"story('x') >= 999 or always\"\n",
    )
    story = _load(tmp_path, max_turns=10)

    findings = check_precondition_bounds(tmp_path, story)

    assert not any(f.level == "FAIL" for f in findings)
    assert any("skipped" in f.message for f in findings)


# -- check_ambient_progression -----------------------------------------------


def test_warns_when_a_location_has_no_repeatable_ambient_beat(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: \"at('p', 'a')\"\n    repeatable: true\n",
        locations_yaml="locations:\n  a:\n    exits: [b]\n  b:\n    exits: [a]\n",
        location_descriptions="a: A, b: B",
    )
    story = _load(tmp_path)

    findings = check_ambient_progression(tmp_path, story)

    assert any(f.level == "WARN" and "'b'" in f.message for f in findings)


def test_main_exit_code_is_zero_for_clean_content():
    assert main(["content/tea_for_three"]) == 0


def test_main_exit_code_is_nonzero_when_a_fail_finding_exists(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n"
        "  - id: b1\n    precondition: 'always'\n    must_follow: no_such_beat\n",
    )

    assert main([str(tmp_path)]) == 1


def test_passes_with_a_universal_always_ambient_beat(tmp_path):
    _write_story(
        tmp_path,
        "beats:\n  - id: b1\n    precondition: \"always\"\n    repeatable: true\n",
        locations_yaml="locations:\n  a:\n    exits: [b]\n  b:\n    exits: [a]\n",
        location_descriptions="a: A, b: B",
    )
    story = _load(tmp_path)

    findings = check_ambient_progression(tmp_path, story)

    assert not any(f.level == "WARN" for f in findings)
