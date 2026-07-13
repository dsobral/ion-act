# Addendum: Generalized Agent Control + Narrative-Manager Intervention

*Built on the `agent-autonomy` branch, after extended discussion of the general model this engine is meant to express: a world of characters/locations/objects; a story unfolding through events over time; a Narrative Manager watching those events and trying to chain a "favorable" sequence of beats into a satisfactory story; some characters human-controlled, some autonomous. What was on `main` before this branch is the degenerate special case of that model — exactly one human-controlled character, everyone else acting only as a consequence of whichever beat the Narrative Manager selects. This doc documents the generalization: `ion_act/controllers.py`, the `interventions:` pool in `ion_act/beats.py`, and their wiring.*

## 1. The risk this was designed against

If the player's control path (`main.py`'s discourse-parsing → `apply_discourse_act`) stayed hardcoded as structurally different from how NPCs act (`CharacterAgent.act_on`, only ever invoked when a beat assigns a goal), every future step toward "any character can be human- or agent-controlled" would first have to undo that special-casing. Concretely, it also meant `docs/07-action-legality.md`'s location reachability and target-visibility checks only ever applied to the player — an NPC's reactive rule already bypassed them entirely, a real gap, not a hypothetical one.

The fix: introduce the general abstraction now, while keeping what's actually *exercised* narrow and low-risk (still one human, driven by the console's one input stream; NPCs autonomous only where a story opts them in). This doesn't build real simultaneous multi-human support — nothing here needs a second input stream — but it removes the structural reason the player was special, so a second `HumanController` later is additive, not a rearchitecture.

## 2. `Controller` — the unifying abstraction (`ion_act/controllers.py`)

```python
class Controller(Protocol):
    def decide(self, world: WorldState) -> DiscourseAct | None: ...
```

**`HumanController`** is exactly today's mechanism, extracted rather than redesigned: read `input_fn()`, check for `quit`/`exit` (raising `PlayerQuit` — a dedicated exception rather than a magic sentinel value, so every `Controller` implementation shares one clean signature), otherwise parse via the story's `DiscourseParser`.

**`AutonomousController`** gives one `CharacterAgent` an independent, every-turn opportunity to act, entirely separate from whether any beat assigned it a goal this turn. It tries the agent's own `ReactiveRule`s registered under a new reserved goal kind, `AMBIENT_GOAL_KIND` (`"__ambient__"`); if none match, it decides to do nothing — the same "no candidate is normal, not an error" philosophy `BeatSequencer.next_beat()` already uses, not a fallback to any literal action (there isn't one — nobody authored this moment, the character is deciding for itself).

**A deliberately different rule contract, not a change to the existing one.** Ordinary beat-goal `ReactiveRule`s mutate `world` directly (`rule.action(world, goal, memory) -> None`, unchanged) — `CharacterAgent.act_on()` and `Cast.perform_goals()` are untouched by this feature entirely. An `AMBIENT_GOAL_KIND` rule follows a different convention instead: its `action` *returns* a `DiscourseAct` (or `None`) rather than mutating anything. This is what lets an autonomous decision be validated through the same legality layer as a human's (§3) before it touches the world — something an already-committed `world.domain_action(...)` call inside a beat-goal rule could never be retrofitted to do without breaking every existing `cast.py`/`cast.yaml` rule already written. The two conventions never collide in practice: a rule is only ever looked up under the goal kind it was registered for, and no beat ever authors a real goal with the reserved `__ambient__` kind.

**Opt-in purely by authored content**, matching how `cast.yaml`/`locations:`/`target_kind` already work: a `CharacterAgent` gets an `AutonomousController` only if `has_ambient_rules(agent)` is true (`content.py::load_story`). Neither example story authors any such rules, so `Story.controllers` is empty for both — structurally unaffected, not just incidentally passing tests. (Ambient rules are authorable via `cast.py` only for now, not `cast.yaml`'s declarative pattern — see §5.)

**The player is deliberately not in `Story.controllers`.** A `HumanController` needs a real `input_fn`, which only exists at `run_story()` time, not at `content.load_story()` time (tests override both `input_fn` and `parser`). `run_story()` builds it itself, always first in iteration order, followed by whatever `AutonomousController`s were registered.

## 3. One shared action-legality layer for every controller

`main.py::apply_discourse_act`'s parameter is now `actor_id`, not `player_id` — the same function, doing the same checks (location reachability, gated exits, target visibility, `docs/07-action-legality.md`), now called for *every* controller's decided action, not just the player's. `main.py::_run_controllers` iterates every controller each turn and funnels whatever it decides through this one call. Verified directly (`tests/test_agent_autonomy_e2e.py`): a synthetic autonomous character whose ambient rule always tries to move somewhere unreachable never actually moves, and gets the identical `BlockedMove` treatment a player's illegal `go` already got — the consistency gap named in §1 is closed. Only the player gets the `(I don't understand that.)` fallback line on a failed act; an autonomous controller's own decision failing legality is a content-authoring concern, not something to surface mid-game.

## 4. Turn ordering: controllers before beat selection, beat selection untouched

Per turn: every controller decides (human first, then autonomous, in registration order) and its action is applied → *then* `BeatSequencer.next_beat()` runs exactly as it always has, 6-step algorithm untouched → *then* (§5) `next_intervention()` runs. Running controllers first is a real, useful choice, not just plumbing: since `did()` is turn-scoped, an autonomous character's ambient action taken *this turn* is `did()`-visible to beat preconditions checked immediately afterward, in the same turn — something a beat-goal-dispatched NPC action could never do (established a few turns earlier in this same design discussion: by the time a beat's own goals run, `next_beat()` has already been called for this turn, and by next turn the event's aged out of "this turn" scope).

Beat-goal dispatch (`Cast.perform_goals`) is completely unchanged and coexists: an NPC can still act because a beat assigned it a goal, independent of whether it also has its own `AutonomousController`.

## 5. Narrative Manager intervention — a second, separate, optional pool

Reuses the `Beat` dataclass verbatim (`content.py::_parse_beat_list`, shared by both `beats:` and the new optional `interventions:` section) for `BeatSequencer`'s second candidate pool. `next_intervention(world)` is a smaller selection than `next_beat()`'s six steps — satisfied → highest priority → a plain weighted draw — with no story-arc scoring step, since an intervention's own precondition typically *is* the arc-awareness (see below). It runs through its own `select_intervention`/`succeed_intervention`/`abort_intervention` lifecycle, with its own `intervention_history`/`intervention_used` — deliberately **not** `world.beat_history`/`beats_used`/`beat_count`, so an intervention firing can never silently change the meaning of an existing `beats_played >= N` pacing threshold authored before interventions existed (verified directly: `test_intervention_lifecycle_uses_its_own_history_not_beats_played`).

**Additive, not competing** — this is the literal design ask this branch's discussion settled on ("the narrative manager still decides beats as now, but also..."), not an alternative selection mode. Every turn can produce *both* a normal beat's consequences *and* an intervention's, never a choice between them.

Two new precondition helpers (`ion_act/beats.py::arc_drift`/`stalled`, exposed via `content.py::_build_precondition_env`, so `beats.yaml`/`cast.yaml` conditions get them for free, same mini-language as everything else) expose what `BeatSequencer` already computed internally but never surfaced:
- **`arc_drift(name)`** — how far story value `name` currently sits from its authored arc's ideal trajectory *right now* (`StoryArc.ideal_value_at`, the same reference line `cumulative_error` already scores against). `0.0` if `name` has no authored arc.
- **`stalled(name, turns)`** — has nothing affected `name` in the last `turns` beats (regular or intervention)? `False` while fewer than `turns` beats have played at all yet, so it can't fire prematurely at the very start of a story.

Both read off `world.story_arcs`/`world.beat_effects`, mirrored onto `WorldState` by `content.load_story()` the same way `location_graph`/`agent_memories`/`beat_history` already are — preconditions only ever see a `WorldState`, never the sequencer itself, so anything they need has to live there.

**Opt-in identically to everything else**: no `interventions:` section authored → `_parse_beat_list` returns `[]` → `next_intervention()` always `None` → zero behavior change. Neither example story authors one.

## 6. Backward compatibility

The full existing suite (170 tests before this branch) passed unmodified throughout every step of this implementation — the strongest available proof that nothing changed for existing content. Both example stories were also manually replayed end-to-end (Tea for Three's full solve path; The Handshake's stalled-ending idle loop) with byte-identical output to `main`.

## 7. Explicitly out of scope

- **Real simultaneous multi-human input.** The abstraction doesn't foreclose it (a second `HumanController` bound to a second input source is additive), but nothing here builds it — the console still has exactly one input stream.
- **Full SBDM-style deniers/causers** (actively blocking or forcing a *specific* outcome, not just an additive corrective effect) — `docs/08-formal-logic-for-beats.md`'s already-documented non-goal, unchanged. What's built here is closer to "an additional nudge," not "veto power" over a specific action or beat.
- **Ambient rules via `cast.yaml`'s declarative pattern.** `make_variant_reactive_rule` always mutates `world` directly (the beat-goal convention); teaching it the ambient, intent-returning convention too is a natural, bounded follow-up, not attempted here — `cast.py` is the only way to author ambient rules for now, which is consistent with `docs/05-cast-yaml.md`'s existing framing of `cast.py` as the escape hatch for whatever the declarative pattern doesn't (yet) cover.
- **Any change to `BeatSequencer.next_beat()`'s own 6-step algorithm** — untouched, on purpose, throughout.
