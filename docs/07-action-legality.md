# Addendum: Action Legality — Connectivity, Gated Exits, Target Visibility

*Extends `docs/02-implementation-plan.md`'s domain/view separation and reuses the precondition mini-language `beats.yaml`/`cast.yaml` already established (`docs/05-cast-yaml.md`). Documents the new optional `locations:` key in `entities.yaml`, `ActSpec.target_kind`, and the enforcement in `main.py::apply_discourse_act`.*

## 1. What was missing

Before this change, any location id the engine had ever heard of was reachable from anywhere in a single `go` (a target merely had to be *some* real location — `docs/04-llm-plugin.md`-era fix from the previous session), and every domain action fired regardless of where its target actually was. `examine ledger` from the garden "succeeded" mechanically even though the ledger lives in the study — no beat happened to react, so nothing visible occurred, but nothing *rejected* it either. There was no way for a story to say "you can't get there directly" or "you can't act on that from here."

## 2. Design: reuse, don't invent

Three concerns, three small additions, all built on machinery this engine already has:

**Connectivity** — a new optional `locations:` key in `entities.yaml` (domain data, not view data — doc 1's domain/view separation puts connectivity in the world model, not `view_actions.yaml`'s `location_descriptions`):

```yaml
locations:
  garden:
    exits: [drawing_room]
  drawing_room:
    exits: [garden, study]
  study:
    exits: [drawing_room]
```

An exit is a bare location id (always open) or `{to: <location>, requires: "<expression>"}` for a gated one — `requires` is compiled through the *exact same* `_compile_precondition` beats.yaml and cast.yaml already use. No new grammar to learn, and a lock/discovery condition is authored exactly like a beat precondition (`story('key_found') >= 1`, `prop(...)`, etc.).

**Missing `locations:` entirely → `None` → full legacy connectivity.** The Handshake (single location) and any hand-built `Story` in tests need zero changes.

**Target visibility** — a new optional `target_kind: entity` field on an act in `discourse.yaml`'s `acts:` map. Tea for Three sets it on `examine`, `accuse`, `comfort` — not on `ask_about`, whose `topic` is free text, not an entity id. When set, the target must be a real entity currently at the player's own location.

**Rejections narrate through the existing pipeline, not a new one.** A blocked move emits `world.domain_action("BlockedMove", player_id, target=..., reason=...)`; a non-visible target emits `world.domain_action("NotVisible", player_id, target=...)`. Both are *ordinary* domain_action events — a story authors an *ordinary* reaction beat for them (`did('BlockedMove')` / `did('NotVisible')`) with an *ordinary* template, exactly the same mechanism already narrating a premature `Accuse` via `b_wrongful_accusation`/`AccuseWrongfully`. No new feedback channel, no new `ViewAction` kind.

## 3. Why these count as "handled," not "unrecognized"

`apply_discourse_act` returns `True` for a blocked move or an invisible target — the same return value as a fully successful action. This is deliberate: a `go` to a real-but-unreachable location, or an `examine` of a real-but-distant object, is a *recognized, legitimate attempt* the story should narrate specifically, not lump in with the generic `(I don't understand that.)` line reserved for genuinely unrecognized input (a target that isn't a known location/entity at all). This mirrors `b_wrongful_accusation`'s existing precedent exactly: a premature `Accuse` is a real, fully-fired domain action with its own narrated reaction, not a parser failure.

One consequence worth naming: **a story that adds `locations:`/`target_kind` and forgets to author `BlockedMove`/`NotVisible` reaction beats gets total silence** on a blocked action (the event fires, but nothing narrates it) — the same class of authoring-convention risk as the already-documented `beats_played` ambient-beat requirement (`README.md`'s "Writing a new story" section). Both are called out there together now.

## 4. Two deliberate non-risks

- **The self-move shortcut.** Moving to the player's *current* location is always allowed, regardless of the graph. This isn't just a nicety — Tea for Three's existing test walkthrough types `go study` twice in a row on purpose (to let a second study-clue beat fire on a later turn, since only one beat resolves per turn). Without this shortcut, a location graph would break that existing idiom, since a room typically isn't listed as its own exit.
- **No lock on Tea for Three's actual critical path.** The `requires`-gated exit mechanism is fully implemented and covered by `tests/test_locations.py` against small synthetic worlds, but Tea for Three's own `locations:` graph is deliberately *ungated* (topology only). Wiring a real lock into the only path to the study risks softlocking the tested solve path on an authoring mistake, for a demo-only payoff — the mechanism is proven without gambling with the story that has a real, asserted-reachable ending.

## 5. LLM vocabulary scoping (added after this doc's first pass)

The observation that closed the gap above: excluding `study` from the model's offered vocabulary from the garden stops it *emitting* `target="study"`, but doesn't by itself give it grounds to *infer* what a vague phrase like "go inside" should map to instead. Two changes to `ion_act/llm_discourse.py::LLMDiscourseParser`, both in code (not something a content author could achieve by editing YAML, since `DiscourseParser.parse(text)` never received `world`/current-location at all before this):

- **Per-turn scoping, not a static list built once.** `LLMDiscourseParser` now optionally takes `world`, `player_id`, `location_graph`, and `all_locations` at construction (`main.py::_enable_llm` always supplies them). `_current_targets()` recomputes, fresh on every call, the *actually reachable* locations from the player's *current* location (walking `location_graph`'s exits, respecting `requires` gates, exactly like `apply_discourse_act` does) and the entities *actually at* that location — not every location/entity the story has ever defined. From the garden, `study` and `colonel_whitfield` (in the drawing room) are never even mentioned. Omitting `world`/`player_id` (as every pre-existing test still does) falls back to the old static `valid_targets` list unchanged — fully backward compatible.
- **An explicit "you are currently at: X" sentence**, prepended in code rather than baked into the prompt *template* — so it applies automatically to a story's custom `prompts/discourse.md` too, without that file needing to know about it. This is the piece that actually gives a capable model a shot at inferring "inside" → the one place reachable from here, since it now knows both where it is and what's nearby, not just an abstract list of names.

Ceiling, stated honestly: this improves the *odds* a capable model resolves vague phrasing correctly; it doesn't guarantee it, and a small/weak local model may still miss. That's fine — `apply_discourse_act`'s validation (§3) remains the actual correctness backstop regardless of what any model guesses, scoped or not. This is a precision/UX layer on top of already-solid mechanical correctness, not a replacement for it. Covered by `tests/test_llm_discourse.py`'s dynamic-scoping tests (exclusion of unreachable locations/distant entities, gated-exit exclusion until unlocked, the location-context sentence, and the no-graph and no-world fallback paths).
