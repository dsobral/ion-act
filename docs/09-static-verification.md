# Addendum: Optional Static Verification for Story Content

*The second, narrower recommendation from `docs/08-formal-logic-for-beats.md` §4 (the first, a `reachable()` precondition helper, is documented there directly). Documents `tools/verify_story.py`.*

## 1. What this is, and what it deliberately isn't

`tools/verify_story.py` is a standalone script that reads an already-authored story (via `ion_act.content.load_story` — the exact loader the real engine uses) and reports content bugs it can prove statically, without playing the story. It is **never imported by `ion_act/` or `main.py`** — the dependency direction is strictly one-way (`tools/` imports the engine to read a `Story`; nothing in the engine imports `tools/` back), so running or not running it can never affect actual play, add a dependency to the core, or introduce a new failure mode during a real playthrough. This was the explicit design constraint from `docs/08`'s recommendation, kept structural rather than just a comment.

Run it by hand:
```
python tools/verify_story.py content/tea_for_three
```
It prints one line per finding (`[FAIL]`/`[WARN]`/`[INFO]`) and exits `1` if any `FAIL`-level finding exists, `0` otherwise — the exit code is what would let this be wired into CI later, though that wiring itself isn't done here.

## 2. The concrete motivation

This project already hit, by hand, exactly the class of bug this tool targets:
- `b_delacroix_confesses`'s off-by-one threshold (needed `>= 3`, was authored as `>= 4`) — found only after 20 seeds of manual playtesting.
- The Handshake's unreachable-`beats_played`-ambient-beat gap (no beat ever fired under passive play until `b_idle` was added) — found only by manual playtesting.
- `study` never being reachable before `docs/07-action-legality.md`'s connectivity graph existed.

Each of these is now (at least partially) mechanically checkable.

## 3. The four checks

**Check 1 — location reachability (exact).** Skipped with a single `INFO` if `story.world.location_graph is None` (no `locations:` graph authored — `docs/07`'s legacy-full-connectivity case, nothing to verify). Otherwise, BFS from the player's starting location — reusing `ion_act.content.location_is_reachable` directly, the same traversal `beats.yaml`'s `reachable()` precondition helper uses, not a second implementation — against every location mentioned anywhere (the graph's own keys and exit destinations, `view_actions.yaml`'s `location_descriptions`, every entity's placement). Any location not reachable from the start, or any exit pointing at a location that doesn't exist at all, is a `FAIL`.

**Check 2 — `must_follow`/`must_follow_location` referential integrity (exact).** For every beat, if `must_follow` is set, it must name a real beat id; if `must_follow_location` is set, it must name a known location. Both fields are plain data on the already-compiled `Beat` object (never compiled away, unlike `precondition`), so this needs no raw re-parsing at all.

**Check 3 — beat-precondition satisfiability bound (best-effort, not a full solver).** The one check that needs the original precondition *text* (`Beat.precondition` is an opaque compiled callable with no accessible source), so this independently re-parses `beats.yaml`'s raw `precondition` strings — mirroring `content.py::_load_locations`'s own independent re-parse of `entities.yaml`. For each beat whose precondition is built purely from `and`/comparisons (no `or`, no `not` — see §4), `ast`-walks it (read-only inspection, never `eval`) for `story('name') OP constant` comparisons, and checks each against a computed reachable range for that story value: the sum, across every beat's `effects` (or the best/worst case across `effect_variants`), of positive and negative contributions — where a `repeatable` beat's contribution is multiplied by `max_turns + 1` rather than counted once, since `run_story()`'s loop calls `_resolve_one_beat` at most that many times total and each call selects at most one beat, so no beat (repeatable or not) can ever fire more often than that across an entire playthrough. That's a real structural cap, not a guess — and getting it right mattered: an earlier version of this check counted a repeatable beat's effect only once, and immediately produced a false `FAIL` against The Handshake's real, working content (`b_offer_accepted`'s `trust >= 2`, fed entirely by the repeatable `b_haggle`).

**A genuine asymmetry, stated plainly, not glossed over:** because the bound is the most optimistic case (every contributing beat assumed to have fired as often as structurally possible), a `FAIL` here is an unconditional guarantee — that beat's precondition can never be true, full stop. A `PASS` is **not** a guarantee of reachability: the bound ignores ordering, `must_follow` sequencing, and mutual exclusivity between alternative-branch beats entirely. The real `b_delacroix_confesses` bug (`>= 3` vs. the accidentally-authored `>= 4`) would **not** have been caught by this check — both values sit comfortably inside the naive reachable range once `b_delacroix_deflects` (repeatable) is accounted for; the actual bug was about *ordering* (whether the deflect beat happened to fire before the confrontation), which this check deliberately doesn't attempt to model (`docs/08`'s named non-goal: a full model-checker over game states).

**Check 4 — ambient-progression convention (heuristic, `WARN` not `FAIL`).** Mirrors `README.md`'s documented convention directly: from the same raw precondition text, is there at least one `repeatable: true` beat whose precondition is exactly `"always"`, or a set of `repeatable: true` beats whose `at(player_id, location)` conditions (found by the same AST walk, more liberally — this half doesn't need the and/or/not caution Check 3 does, since it's just "does some beat mention this location," not proving unconditional truth) cover every known location? If neither holds, `WARN`, since a story could conceivably want a hard stop under passive play on purpose.

Running this against Tea for Three's actual content surfaced a real, previously-unnoticed finding: no repeatable beat covers the study, so a player who goes there and does nothing meaningful could stall `beats_played` indefinitely, same class of gap `b_idle` fixed for The Handshake. Left as a `WARN` for the story's author to address, not fixed by this tool.

## 4. Why `or`/`not` are skipped entirely in Check 3

An individual `story(...)` comparison's impossibility only proves the *whole* precondition impossible when nothing can route around it. Inside `A or B`, `A` being unreachable doesn't matter if `B` is fine; `not (...)` needs sign-flipped bound logic this pass doesn't attempt. Rather than reason about partial disjunctions (real, but meaningfully more complex, and easy to get subtly wrong), any precondition containing `or` or `not` anywhere is skipped entirely — reported once as a count, not per-beat noise. This keeps Check 3 **sound** (no false `FAIL`s from this cause) at the cost of coverage, the same trade-off direction as everything else in this tool.

## 5. Explicitly out of scope (per `docs/08`)

- Wiring into CI/pre-commit automatically.
- A full SMT/Z3-backed solver, or any new dependency at all — Check 3 is deliberately the cruder, dependency-free bound version.
- Order/`must_follow`-aware reachability analysis (a real model-checker over game states) — Check 3's stated limitation.
- Any change to `ion_act/`'s runtime behavior.
