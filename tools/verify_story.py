"""Optional, author-time static verification for story content
(docs/09-static-verification.md, docs/08-formal-logic-for-beats.md §4).

Never imported by `ion_act`/`main.py` -- the dependency direction is
strictly one-way (this imports the engine to *read* an already-loaded
`Story`, the engine never imports this back), so running or not running
this tool can never affect actual play. Run it by hand:

    python tools/verify_story.py content/tea_for_three

Reuses `ion_act.content.load_story` (the exact loader the real engine
uses, so this can't drift from actual game behavior) for everything
except beat precondition *text* -- `Beat.precondition` is a compiled
callable with no accessible source, so the one thing this module parses
independently is `beats.yaml`'s raw `precondition` strings, via `ast`
(read-only inspection, never `eval`, mirroring how `_compile_precondition`
itself only ever evaluates against a fixed, read-only namespace).
"""

from __future__ import annotations

import argparse
import ast
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

# Running this script directly (`python tools/verify_story.py ...`) puts
# only `tools/` itself on sys.path, not the repo root where `ion_act`
# lives -- `python -m tools.verify_story` wouldn't need this, but the
# direct form is the documented/expected usage (docs/09), so make that
# work too.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ion_act.beats import Beat
from ion_act.content import load_story, location_is_reachable
from ion_act.story import Story

Level = Literal["FAIL", "WARN", "INFO"]


@dataclass(frozen=True)
class Finding:
    level: Level
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.message}"


def _load_raw_preconditions(content_dir: Path) -> dict[str, str]:
    """The one piece of story content this tool can't get from the
    already-compiled `Story`: each beat's original precondition *text*,
    needed for the AST-based analysis in check_precondition_bounds and
    check_ambient_progression. Independent parse, mirroring
    `content.py::_load_locations`'s own independent re-parse pattern."""
    data = yaml.safe_load((content_dir / "beats.yaml").read_text(encoding="utf-8")) or {}
    return {b["id"]: b["precondition"] for b in data.get("beats", []) if "precondition" in b}


def _known_locations(story: Story) -> set[str]:
    """Every location mentioned anywhere in the story -- the graph, its
    own exit destinations, view_actions' descriptions, and every entity's
    placement -- used as the universe checked against for reachability."""
    known: set[str] = set(story.location_descriptions)
    known.update(e.location for e in story.world.entities.values() if e.location)
    if story.world.location_graph is not None:
        known.update(story.world.location_graph)
        for exits in story.world.location_graph.values():
            known.update(dest for dest, _gate in exits)
    return known


# -- Check 1: location reachability -----------------------------------------


def check_locations_reachable(content_dir: Path, story: Story) -> list[Finding]:
    if story.world.location_graph is None:
        return [Finding("INFO", "no locations: graph authored -- full legacy connectivity, nothing to check")]

    findings: list[Finding] = []
    start = story.world.entity(story.player_id).location
    for location in sorted(_known_locations(story)):
        if not location_is_reachable(story.world, start, location):
            findings.append(Finding("FAIL", f"location '{location}' is never reachable from the start ('{start}')"))
    if not findings:
        findings.append(Finding("INFO", f"every known location is reachable from the start ('{start}')"))
    return findings


# -- Check 2: must_follow / must_follow_location referential integrity ------


def check_must_follow_targets_exist(content_dir: Path, story: Story) -> list[Finding]:
    findings: list[Finding] = []
    known_locations = _known_locations(story)
    for beat in story.sequencer.beats.values():
        if beat.must_follow is not None and beat.must_follow not in story.sequencer.beats:
            findings.append(
                Finding("FAIL", f"beat '{beat.id}' has must_follow: '{beat.must_follow}', which isn't a real beat id")
            )
        if beat.must_follow_location is not None and beat.must_follow_location not in known_locations:
            findings.append(
                Finding(
                    "FAIL",
                    f"beat '{beat.id}' has must_follow_location: '{beat.must_follow_location}', "
                    "which isn't a known location",
                )
            )
    if not findings:
        findings.append(Finding("INFO", "every must_follow/must_follow_location target is a real beat/location"))
    return findings


# -- Check 3: beat-precondition satisfiability bound (best-effort) ----------


def _effect_bounds(beats: dict[str, Beat], max_turns: int) -> dict[str, tuple[float, float]]:
    """Per story value, the most optimistic possible cumulative delta in
    each direction across *all* beats -- ignores ordering, must_follow
    sequencing, and mutual exclusivity between alternative-branch beats
    entirely (deliberately: see check_precondition_bounds's docstring for
    why this asymmetry is safe for FAIL but not for PASS).

    A `repeatable` beat can fire many times, not once -- treating its
    effect as applying only once would be *unsound* (a real false-FAIL
    risk against genuinely working content: The Handshake's `b_haggle` is
    repeatable and is the only source of `trust`, so `trust` legitimately
    reaches well above what a single firing would suggest). Treating it
    as literally unbounded would make the check useless instead (every
    finite threshold becomes "satisfiable"). The honest middle ground:
    `run_story()`'s loop calls `_resolve_one_beat` at most `max_turns + 1`
    times total (the opening resolve plus the turn loop), and each call
    selects at most one beat -- so no single beat can ever fire more than
    `max_turns + 1` times across an entire playthrough, repeatable or not.
    That's a real, structural cap, not a guess.
    """
    names: set[str] = set()
    for beat in beats.values():
        names.update(beat.effects)
        if beat.effect_variants:
            names.update(k for variant in beat.effect_variants for k in variant)

    bounds: dict[str, tuple[float, float]] = {}
    for name in names:
        pos = 0.0
        neg = 0.0
        for beat in beats.values():
            if beat.effect_variants:
                deltas = [v.get(name, 0.0) for v in beat.effect_variants]
                d_pos = max(0.0, max(deltas))
                d_neg = min(0.0, min(deltas))
            else:
                delta = beat.effects.get(name, 0.0)
                d_pos = max(0.0, delta)
                d_neg = min(0.0, delta)
            multiplier = (max_turns + 1) if beat.repeatable else 1
            pos += d_pos * multiplier
            neg += d_neg * multiplier
        bounds[name] = (neg, pos)
    return bounds


def _story_comparisons(expr: str):
    """Yields (story_value_name, op, threshold) for every `story('name')
    OP constant` comparison in `expr`, but ONLY if `expr` is built purely
    from `and`/comparisons -- no `or`, no `not` anywhere. Those are
    skipped entirely (yielding nothing) rather than risked: an individual
    conjunct's impossibility only proves the *whole* expression impossible
    when there's no `or` for it to hide behind, and `not` would need
    sign-flipped bound logic this first pass deliberately doesn't attempt.
    """
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return

    for node in ast.walk(tree):
        if isinstance(node, (ast.BoolOp, ast.UnaryOp)) and (
            isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) or isinstance(node.op, ast.Or)
        ):
            return  # contains or/not somewhere -- bail out, yield nothing at all

    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            continue
        left, op, right = node.left, node.ops[0], node.comparators[0]
        story_call_is_left = isinstance(left, ast.Call)
        call, other = (left, right) if story_call_is_left else (right, left)
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "story"):
            continue
        if not call.args or not isinstance(call.args[0], ast.Constant):
            continue
        if not isinstance(other, ast.Constant) or not isinstance(other.value, (int, float)):
            continue
        yield call.args[0].value, type(op), float(other.value), story_call_is_left


def check_precondition_bounds(content_dir: Path, story: Story) -> list[Finding]:
    """FAIL is a genuine guarantee: the bound is the most optimistic case
    (every contributing beat assumed to have fired), so if a threshold
    falls outside it, that beat's precondition can never hold, full stop.
    PASS is *not* a guarantee of reachability -- it ignores ordering and
    mutual exclusivity, so a beat whose precondition is only reachable
    through one specific ordering (the real b_delacroix_confesses bug:
    `>= 3` vs the accidentally-authored `>= 4`, both "in bounds" here)
    would not be caught. Stated plainly, not glossed over."""
    raw = _load_raw_preconditions(content_dir)
    bounds = _effect_bounds(story.sequencer.beats, story.max_turns)
    initial = {name: story.world.story.get(name, 0.0) for name in bounds}

    findings: list[Finding] = []
    skipped = 0
    checked = 0
    for beat_id, expr in raw.items():
        comparisons = list(_story_comparisons(expr))
        if not comparisons and ("or" in expr or " not " in expr or expr.strip().startswith("not")):
            skipped += 1
            continue
        for name, op, threshold, story_call_is_left in comparisons:
            checked += 1
            lower, upper = bounds.get(name, (0.0, 0.0))
            lower += initial.get(name, 0.0)
            upper += initial.get(name, 0.0)
            possible = _bound_allows(op, threshold, lower, upper, story_call_is_left)
            if not possible:
                findings.append(
                    Finding(
                        "FAIL",
                        f"beat '{beat_id}': precondition requires '{name}' to satisfy a threshold of {threshold}, "
                        f"but every beat's effects together can only ever bring '{name}' into "
                        f"[{lower}, {upper}] -- this precondition can never be true",
                    )
                )
    if skipped:
        findings.append(
            Finding("INFO", f"{skipped} beat(s) had preconditions too complex for bound-analysis (or/not) -- skipped")
        )
    findings.append(Finding("INFO", f"{checked} story-value threshold(s) checked across {len(raw)} beat(s)"))
    return findings


def _bound_allows(op: type, threshold: float, lower: float, upper: float, story_call_is_left: bool) -> bool:
    # Normalize so the comparison always reads "story_value <OP> threshold".
    if not story_call_is_left:
        op = {ast.Lt: ast.Gt, ast.Gt: ast.Lt, ast.LtE: ast.GtE, ast.GtE: ast.LtE}.get(op, op)

    if op is ast.GtE:
        return threshold <= upper
    if op is ast.Gt:
        return threshold < upper
    if op is ast.LtE:
        return threshold >= lower
    if op is ast.Lt:
        return threshold > lower
    if op is ast.Eq:
        return lower <= threshold <= upper
    return True  # NotEq and anything else: not worth flagging, assume satisfiable


# -- Check 4: ambient-progression convention (heuristic, WARN not FAIL) -----


def _at_player_locations(expr: str, player_id: str) -> set[str]:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return set()

    locations: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "at"
            and len(node.args) == 2
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == player_id
            and isinstance(node.args[1], ast.Constant)
        ):
            locations.add(node.args[1].value)
    return locations


def check_ambient_progression(content_dir: Path, story: Story) -> list[Finding]:
    """Mirrors README.md's documented convention: every story needs some
    way for beats_played to advance under passive play, or a
    beats_played >= N catch-all ending can be unreachable (a real bug
    this project hit by hand with The Handshake's b_idle). Heuristic, so
    WARN rather than FAIL -- a story could conceivably want a hard stop
    under passive play on purpose."""
    raw = _load_raw_preconditions(story_content_dir := content_dir)
    covered: set[str] = set()
    has_universal = False
    for beat in story.sequencer.beats.values():
        if not beat.repeatable:
            continue
        expr = raw.get(beat.id, "").strip()
        if expr == "always":
            has_universal = True
            continue
        covered.update(_at_player_locations(expr, story.player_id))

    if has_universal:
        return [Finding("INFO", "a universal repeatable ('always') ambient beat covers every location")]

    missing = sorted(_known_locations(story) - covered)
    if missing:
        return [
            Finding(
                "WARN",
                "no repeatable ambient/nudge beat covers location(s) "
                f"{missing} -- beats_played may never advance there under passive play",
            )
        ]
    return [Finding("INFO", "every known location has a repeatable ambient/nudge beat covering it")]


CHECKS = [
    check_locations_reachable,
    check_must_follow_targets_exist,
    check_precondition_bounds,
    check_ambient_progression,
]


def verify_story(content_dir: str | Path) -> list[Finding]:
    content_dir = Path(content_dir)
    story = load_story(content_dir)
    findings: list[Finding] = []
    for check in CHECKS:
        findings.extend(check(content_dir, story))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content_dir", help="e.g. content/tea_for_three")
    args = parser.parse_args(argv)

    findings = verify_story(args.content_dir)
    for finding in findings:
        print(finding)

    failures = [f for f in findings if f.level == "FAIL"]
    if failures:
        print(f"\n{len(failures)} FAIL-level finding(s).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
