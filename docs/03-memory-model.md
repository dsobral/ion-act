# Addendum: Two-Tier Memory

*Extends `01-beat-concept-and-literature.md` and `02-implementation-plan.md`. Documents a real design evolution made after the original MVP (docs 01/02) was implemented and playtested — not part of the original plan, but built the same way: grounded in the source material, then verified against actual play.*

## 1. Where this idea actually comes from

While discussing why a repeated character reaction (Colonel Whitfield's `deflect` line, `content/tea_for_three/cast.py`) produced literal, verbatim-repeated text, the question came up: doesn't ION-Act's proposal say character agents (and the narrator) should keep their own memory of events, which beats could query?

That's worth checking rather than assuming, since it changes the design. **Sobral's thesis never uses the word "memory."** What it describes (§3.2, the World Model/sensors section) is a generic sensor/effector *event-distribution* mechanism — each agent has sensors that get notified of relevant world changes — but no persistent, queryable per-agent history is specified.

What was actually being described is **Façade's** architecture (Mateas thesis, Ch. 5-6 and Ch. 8): every ABL believable agent (Grace, Trip) maintains its own **working memory** — a store of WMEs (working memory elements), populated by that agent's own sensors — kept separate from the **shared story memory** the drama manager's beats primarily consult. Crucially, Façade's beat tests "match against **any publicly registered** working memory," not only the shared one — a beat precondition *can* reach into a specific character's own memory if the author wants that. `ion_act` now has exactly this two-tier structure.

## 2. The two tiers

**Tier 1 — shared, omniscient.** `world.events` (the full event log), `world.story` (aggregated story values), and `world.beat_history` (every beat id ever selected, in order — new, mirrored by `BeatSequencer.select()` the same way `beat_count`/`beats_used` already were). This is what beat preconditions see — the drama manager's job is to have full visibility over the plot, matching Façade's own shared story memory.

**Tier 2 — per-agent, scoped.** Each `CharacterAgent` (`ion_act/agents.py`) now carries its own `AgentMemory` (`ion_act/memory.py`) — a filtered history of events it has actually *witnessed*. Populated once per turn by `Cast.witness_turn(events, world)` (called from `main.py::_resolve_one_beat`, right after `cast.perform_goals`), which applies each agent's `Sensor` — a policy function `(Event, WorldState) -> bool` deciding whether that agent perceived a given event.

- **Default sensor**: `same_location_sensor(agent_id)` — an agent perceives an event if it's in the same location as the event's actor. Matches the room-based model both example stories already use; an agent is always co-located with itself, so this covers "an agent remembers its own actions" for free.
- **`"narrator"` gets `omniscient_sensor()`** by loader convention (`content.py::_load_cast`) — it's an authorial/stage-manager construct, not an embodied character with a location to be scoped by.
- Only in-world event kinds (`domain_action`, `moved`) propagate to tier 2. Drama-manager bookkeeping (`beat_start`/`beat_succeed`/`beat_abort`) stays tier-1-only — it isn't something a character could plausibly witness.

`world.agent_memories: dict[str, AgentMemory]` holds the **same objects** as each agent's `.memory` (registered once by `load_story()`, a shared reference, not a copy) — this is what lets tier 1 (beat preconditions) reach into tier 2 (a specific agent's witnessed history), mirroring Façade's "any publicly registered working memory" rule.

## 3. New precondition vocabulary

Two additions to `content.py::_build_precondition_env`, both returning counts so boolean and threshold checks work the same way:

- `times(beat_id)` — tier 1: how many times has this beat fired, total (vs. `used(beat_id)`, which only answers "ever, yes/no").
- `remembers(agent_id, verb, **filters)` — tier 2: how many times has a specific agent personally witnessed a domain action matching `verb`/filters. Returns 0 for an unknown `agent_id` rather than erroring.

## 4. Reactive rules are now memory-aware

`agents.py`'s `GoalAction`/`GoalTest` signatures extended from `(world, goal)` to `(world, goal, memory)`, where `memory` is the acting agent's own `AgentMemory`. `content/tea_for_three/cast.py`'s `_whitfield_deflect`/`_delacroix_deflect` use this directly: each "mood" (calm/irritated, still chosen from `suspicion_*`, unchanged) now has a small pool of phrasings, indexed by `memory.count("Say", mood=mood)` — so a second same-mood deflection doesn't repeat the first verbatim.

Worth noting honestly: Tea for Three's own `b_whitfield_deflects` precondition (`suspicion_whitfield < 2`, effect `+1`) caps that beat at exactly two firings ever (one calm, one irritated) — so the pool only ever gets to show its second variant in a handful of specific playthroughs, not a dramatic "5th repeat" scenario. The mechanism is still real and tested directly (`tests/test_tea_for_three.py::test_whitfield_deflect_lines_vary_within_the_same_mood_not_just_between_moods` exercises it independent of whether a natural playthrough reaches that state), and the same `memory.count(...)` pattern is available to any future beat/character that fires more freely — `b_wrongful_accusation`, for instance, is `repeatable` with no self-limiting precondition, and doesn't yet use this mechanism (a natural follow-up, not done here).

This is also the intended seam for an eventual `LLMNarrator`/LLM-backed reactive rule: it would read the same agent's `memory` to generate fresh, history-aware prose instead of picking from a fixed pool. Neither the beat layer nor the drama manager needs to change either way — this was built specifically to be usable "independently of it being LLM or not."

## 5. Explicitly out of scope (for now)

- Building `LLMNarrator`/`LLMDiscourseParser` themselves — this addendum is LLM-agnostic infrastructure only.
- Memory pruning/eviction — unbounded growth is acceptable at this scale (Façade's own WME/episodic memory isn't bounded either).
- Sensing richer than same-location (line-of-sight, overhearing through doors, eavesdropping) — same-location is the deliberate, simple default; extensible later via a custom `Sensor` if a story needs it (`CharacterAgent(..., sensor=my_sensor)`).
- Dynamic `priority_test`/`weight_test` expressions on beats — unrelated to this change; priority/weight remain static floats in the YAML schema.
