# Addendum: Expanding the View Layer (Web, Web+Inform, Ren'Py-style 2D, Unity/Godot)

*Extends `02-implementation-plan.md` (the original `View Manager`/`Presentation` split) and `05-cast-yaml.md` (whose `mood` tag turns out to be reusable here too). Documentation only — no code in this pass. Every claim below traces to either a specific line of the current codebase (re-read this session, not recalled) or an external fact checked this session (not stated from stale memory).*

**Revisited on the `view-layer-expansion` branch, given `docs/07-action-legality.md` and `docs/10-agent-autonomy-and-narrative-intervention.md`** (both merged to `main` after this document was first written). Updates are called out explicitly, in place, rather than silently folded in — the original findings and rankings mostly still hold; what's changed is called out precisely, mirroring how `docs/10` §5 itself marks its own revision ("Revised from this doc's first version") rather than pretending the analysis always accounted for it.

## 0. Why this is even plausible: the thesis said so first

Sobral's own thesis (`docs/01-beat-concept-and-literature.md` §3.2) built **two different 3D view implementations** — a Java-applet web engine and a native C# engine — against the *same* domain language, specifically to prove narrative logic and presentation medium could vary independently. `ion_act/view.py`'s docstring restates that intent almost verbatim: "a future graphical or web view swaps in a different ViewManager mapping table... not a different beat/agent layer." Nothing has tested that claim yet — Tea for Three and The Handshake have only ever been played through `ConsoleView`. This document stress-tests it against four real targets, concretely, before any of it gets built.

## 1. Current architecture, audited precisely

Re-read this session: `ion_act/view.py`, `console_view.py`, `story.py`, `discourse.py`, `main.py`'s `run_story`/`_resolve_one_beat`, and both stories' `entities.yaml`/`view_actions.yaml`.

**Finding 1 — no formal `Presentation` protocol.** Unlike `Narrator`/`DiscourseParser` (both real `typing.Protocol`s), `ConsoleView` is just a concrete class. `run_story()` hardcodes `console = console or ConsoleView()` (`main.py:102`), and `main()` has no `--view` flag. Swapping presentation today only works by calling `run_story(story, console=MyView())` directly — duck-typed (Python won't stop you), but not formalized or CLI-reachable.

**Finding 2 — the loop is already *almost* step-able, and now does more per step than it used to.** `_resolve_one_beat(story, view_manager, console)` (`main.py`) is still a clean, self-contained "resolve one beat, render it" function with no hidden globals — genuinely good news, most of a step-API refactor already exists by accident. What's missing: (a) `ViewManager` construction currently lives inside `run_story()`'s local scope, not on `Story`, so every external driver would rebuild it from scratch; (b) there's no `Story.step(text) -> list[ViewAction]` entry point independent of the blocking `for` loop and its direct `input_fn()` call.

**Updated (docs/10-agent-autonomy-and-narrative-intervention.md):** a turn is no longer just "parse text, apply, resolve one beat." `run_story()`'s loop now runs three phases per turn — `_run_controllers` (every registered `Controller` decides: the human first, via whatever text arrived, then any autonomous NPCs independently of that text at all), `_apply_interventions` (the Narrative Manager's own silent world-state nudges), then `_resolve_one_beat` exactly as before. This is good news for the step-API proposal below, not a complication of it: all three phases are already encapsulated inside one turn of `run_story()`, so a future `Story.step(text)` just needs to wrap that same three-phase sequence — the *external contract* ("hand in text, get a list of `ViewAction`s back") doesn't get any more complex than originally proposed, even though what happens inside one call now does more. A driver never needs to know or care that an autonomous NPC also acted this turn, or that the Manager nudged a story value — it all surfaces as more `ViewAction`s in the same list.

**Finding 3 — `ViewAction` has exactly three kinds**, all text: `print_line`, `describe_location`, `end_story`. `ConsoleView.render()`'s `elif` chain silently no-ops on an unrecognized kind — a genuinely good forward-compatible property (new kinds are additive and safe), but confirms zero visual/audio/animation vocabulary exists yet.

**Finding 4 — `entities.yaml` carries zero presentation metadata.** Direct inspection of `content/tea_for_three/entities.yaml`: every entity has only `name` in `properties`. No sprite, portrait, model, or color reference anywhere.

**Finding 5 — discourse parsing is purely reactive.** `DiscourseParser.parse(text) -> DiscourseAct | None` — there's no "what could the player currently say or do" enumeration. Free-text mediums (console, web) never needed one; menu/point-and-click mediums (VN, game engine) do.

**Updated (docs/07-action-legality.md):** this is now partially, concretely answered, as a side effect of work done for a different reason. `LLMDiscourseParser._current_targets()` computes, fresh every single turn, exactly the ingredients a menu medium needs: the locations actually reachable from the player's current position (`story.location_graph`, gated exits' `requires` conditions evaluated live) and the entities actually co-located with them (for any act with `target_kind: entity`). That's not an accident of naming — it's the same "what's currently legal" question, just originally solved to keep an LLM from hallucinating an illegal target rather than to drive a menu. Not a full solution: it's a per-turn snapshot, not a first-class "enumerate available acts" API, and `ask_about`'s free-text `topic` still isn't enumerable by nature. But where this document previously stated plainly that there was no clean answer beyond hand-curating a menu, there's now a genuine, reusable computation to build one from for the `go`/`examine`/`accuse`/`comfort`-shaped acts — worth extracting into a real helper (not duplicating `_current_targets()`'s logic a second time) if §C or §D is ever actually built.

**Finding 6 — `WorldState`/`Beat`/`CharacterAgent` hold live Python closures.** Compiled preconditions (`_compile_precondition`), `Sensor` closures, `ReactiveRule.action` callables — none of this is JSON-serializable. Anything needing multi-session persistence (chiefly the web target) needs a save/restore layer that captures only *mutable state*, never the compiled program.

**Updated (docs/10-agent-autonomy-and-narrative-intervention.md):** more dynamic state exists now, and it sorts cleanly into the same two categories this finding already established. Genuinely new *mutable* state needing a future `snapshot()` to capture: `world.intervention_history`/`world.interventions_used` and `sequencer.intervention_history`/`sequencer.intervention_used` (exactly the same category as the already-listed `beat_history`/`beats_used`, mutated turn by turn). Everything else new is *compiled/static from content*, needing no new handling at all: `Story.controllers` (an `AutonomousController` is a thin wrapper around a `CharacterAgent`, itself already excluded here; only that agent's `.memory` is dynamic, and it's already captured), `world.location_graph`/`story_arcs`/`beat_effects` (all populated once by `content.load_story()` and never mutated afterward). Worth stating explicitly rather than leaving as an omission: the new agent-autonomy machinery didn't expand the *hard* part of this problem, only added one small, same-shaped item to the easy list.

## 2. Shared prerequisite work (do this once, regardless of which target comes first)

- **Formalize a `Presentation` Protocol** (`render(actions: list[ViewAction]) -> None`, `prompt() -> str`), mirroring `Narrator`. `ConsoleView` becomes the first of several implementations, not "the" implementation.
- **Hoist `ViewManager` onto `Story`** (built once by `content.load_story()`, alongside `narrator`/`discourse_parser`), so every driver — console, web handler, Ren'Py screen callback, game-engine bridge — gets it for free instead of reconstructing it.
- **Split `run_story()` into `Story.start() -> list[ViewAction]`** (the opening-beat resolve) **and `Story.step(text) -> list[ViewAction]`** (one turn: parse, apply, resolve, return what happened). `run_story()` becomes a thin console-specific driver calling those two in a loop with `input()`/`print()` — everything else calls the same two methods from wherever *their* input arrives. **Updated:** "one turn" now means all three of `_run_controllers`/`_apply_interventions`/`_resolve_one_beat` (docs/10) — `Story.step(text)` wraps that whole sequence, not just a parse-apply-resolve. The external signature is unchanged; only what it does internally grew, and it grew in exactly the place designed to absorb that (behind the one `step()` call, invisible to every driver).
- **Add `world.snapshot() -> dict` / `world.restore(dict)`.** Captures exactly: entity properties/locations, `world.story` values, `world.events`, `world.beat_history`, `sequencer.history`/`used`, each `AgentMemory.events`, **and now also `world.intervention_history`/`interventions_used` and `sequencer.intervention_history`/`intervention_used`** (docs/10 — the same dynamic category as `beat_history`/`beats_used`, just a second, separate history). Deliberately *excludes* anything compiled (beats, preconditions, sensors, reactive rules, `Story.controllers`, `location_graph`, `story_arcs`, `beat_effects`) — those get re-derived instantly and deterministically from `content.load_story()` every time, so a session only ever needs to persist the small, genuinely dynamic slice.
- **Extend `ViewAction` additively** as each target needs new kinds (`show_actor`, `set_expression`, `play_sound`, `show_background`, ...) — safe by Finding 3's existing no-op behavior.
- **Extend `entities.yaml`'s `properties` with *optional* presentation hints** (`sprite`, `portrait_calm`, `portrait_irritated`, `model`, `color`...) that only medium-aware `ViewManager`s read; text-only stories simply don't declare them. This composes directly with `variant_rules.py`'s existing `mood` tag (`docs/05-cast-yaml.md`) — the same string already used to pick which *line* Whitfield says could just as well pick which *portrait* to show.
- **Enumerating "available acts" — no longer a total gap, still not fully solved.** For `KeywordDiscourseParser` this was always mechanical (it has a fixed phrase→kind table to walk). For `LLMDiscourseParser`, this document originally found no clean answer beyond hand-curating a small subset per beat/scene. **Updated (docs/07):** `LLMDiscourseParser._current_targets()` now computes exactly the reachable-locations/co-located-entities data a menu needs, fresh every turn (Finding 5, above) — a real recipe exists for `go`/`examine`/`accuse`/`comfort`-shaped acts specifically. Free-text acts like `ask_about` remain fundamentally open-ended regardless; menu-driven targets (§C, §D) still either lean on the keyword vocabulary for their menus or accept a hand-authored, narrower-than-free-text menu list for anything free-text stays free-text for.
- **New open question (docs/10): distinguishing an ambient/autonomous action from an ordinary beat-driven one, visually.** Both flow through the identical `ViewAction` pipeline today, with no "source" tag — invisible and fine for text/web (it just reads as more narrative variety), but a VN or game engine (§C, §D) might reasonably want different visual treatment for "background NPC chatter" vs. "the main scripted moment." No answer proposed here, just named as a real design question that didn't exist when this document was first written, since ambient NPC autonomy didn't exist yet either. (Narrative Manager interventions don't raise this question at all — they're silent by design, docs/10 §5, and produce no `ViewAction`.)

## 3. §A — Web page

**Recommended first target.**

**Architecture.** A small Flask/FastAPI backend; one `Story` per session (in-memory dict keyed by session id for a demo-scale deployment, or backed by §2's `snapshot()`/`restore()` for anything that needs to survive a server restart or scale past one process); a `WebView` implementing the new `Presentation` protocol that *collects* `ViewAction`s into a JSON list instead of printing them; a minimal HTML/JS frontend — a scrollback `<div>` and a text `<input>`, one `fetch()`/WebSocket round trip per turn.

**Concrete — Tea for Three, "examine sugar bowl":**
```
POST /session/abc123/turn   {"text": "examine sugar bowl"}
→ 200 OK
{
  "actions": [
    {"kind": "print_line", "payload": {"text": "You look closely at the sugar bowl. The porcelain doesn't quite match..."}}
  ],
  "ended": false
}
```

**Concrete — The Handshake, "haggle":**
```
POST /session/xyz789/turn   {"text": "haggle"}
→ 200 OK
{
  "actions": [
    {"kind": "print_line", "payload": {"text": "Rhoswen's mouth twitches -- almost a smile. \"Now we're talking. Go on, then.\""}}
  ],
  "ended": false
}
```
Same endpoint, same frontend JS, zero story-specific code on either side — the entire difference between the two is which `--content` directory the session was created against. This is the concrete "practicality" proof the plan asked for: nothing about the web layer needs to know which story it's serving.

**Concrete — a turn with an ambient NPC action alongside the player's own (docs/10; synthetic, since neither real story authors ambient rules yet).** The response shape needs no change at all — it's still just a longer `actions` list, since both sources render through the identical `ViewAction` pipeline:
```
POST /session/def456/turn   {"text": "wait"}
→ 200 OK
{
  "actions": [
    {"kind": "print_line", "payload": {"text": "(nothing from the player's own turn)"}},
    {"kind": "print_line", "payload": {"text": "N mutters something and edges toward the door."}}
  ],
  "ended": false
}
```
The second line is `N`'s own `AutonomousController` deciding to act independently of the player's "wait" — the web layer doesn't need to know or care that it came from a different source than the first.

**Effort: low-medium.** Almost everything reuses existing code unchanged; the real cost is §2's step-API refactor, which benefits every other target too.

**Ceiling: full fidelity.** Unlike every other target, nothing is lost going to a browser — it's still fundamentally text. This is the only target where "minimal" and "complete" are nearly the same thing.

## 4. §B — Web page integrated with Inform

"Integrated with Inform" has three genuinely different readings, worth separating before picking one:

**(i) Inform as the input parser.** Not pursued. Inform isn't a standalone parser library — it's a compiler+runtime that expects to own the *entire* simulation (its own object model, its own action grammar). There's no "just use its parser" mode to plug into ion_act's own world model.

**(ii) Parchment-style UI chrome, ion_act underneath.** A web page styled like a classic Z-machine interpreter (scrollback transcript, monospace font, the visual conventions Parchment/Quixe made familiar), but actually powered by `ion_act`'s own engine — mechanically this is just §A with different CSS. Cheap, but honestly: this isn't "integrated with Inform" in any real sense, just visually reminiscent of it. Worth naming so it isn't confused with (iii).

**(iii) A real exporter: `ion_act` content → compiled Inform 7 source**, playable in *any* standard interpreter (Parchment, Lectrote, Gargoyle, phone apps) — not a custom frontend at all. This is the interesting one, and the only reading that's actually "integrated with Inform" rather than adjacent to it.

*Verified this session:* Parchment switched its underlying interpreters in January 2025 (no longer Quixe/ZVM — now RemGlk-rs-based Glulxe/Bocfel, plus sound support). It plays *compiled story files*; there's no library-embedding path, which confirms (iii) is the only route to genuine integration.

**The mapping, concretely:**

| ion_act | Inform 7 |
|---|---|
| `entities.yaml` (type `character`/`object`, `location`) | `Kind`/room/thing declarations |
| `story_values` | `A number called ...` global variables |
| `discourse.yaml`'s verb vocabulary | `Understand "..." as ...` grammar lines |
| `beats.yaml`'s `effects` | changes to those globals in a rule's body |

The vocabulary mapping is genuinely *good* — arguably better than our own `KeywordDiscourseParser`, since natural-language parsing is Inform's whole reason for existing.

**The real mismatch, named precisely.** Inform's world model is authored *statically*; `BeatSequencer` makes *runtime* decisions — a weighted random draw scored against a story-value arc (`docs/01-beat-concept-and-literature.md` §2.3's `1/e^|slope−delta|` formula). Inform 7 has well-known community idioms for conditional/randomized rules ("if a random chance of 1 in 3 succeeds," rule ordering via `Instead`/`First`/`Last`) — verified this session — but **no native drama-manager or scoring concept**. A transpiler would need to *generate* Inform rules that approximate (not faithfully port) `BeatSequencer`'s scoring, and separately solve a harder problem: translating an arbitrary `eval`'d Python precondition string (`story('suspicion_whitfield') < 1 and did('Examine', object='sugar_bowl')`) into Inform 7's own condition grammar. That's a real, nontrivial mini-compiler in its own right, not a syntax transform.

**A worked skeleton** (illustrative, not literal Inform 7 syntax — the point is the shape of the problem):
```
b_collapse   → a scene, "Collapse begins when play begins."
b_examine_sugar_bowl → an Instead rule on examining the sugar bowl,
                        with a printed response and "now clue-sugar-bowl is 1."
b_delacroix_confesses → the hard one: needs "if suspicion-delacroix >= 3" (easy,
                        direct translation) AND to have been reached via a
                        weighted-random process across several *other*
                        candidate rules (no direct Inform equivalent --
                        approximate with priority-ordered Instead rules plus
                        an occasional "random chance" idiom, accepting this
                        is closer in spirit than in mechanism to the real
                        BeatSequencer algorithm).
```

**Explicitly out:** `AgentMemory`/tier-2 memory and the LLM plugin have no Inform equivalent at all — a compiled Inform story is a separate, static artifact. Exporting to it means accepting the exported experience is a simplified sibling, not a live view of the same running engine (unlike §A/§C/§D, all three of which keep `ion_act` itself as the live, authoritative brain).

**Updated (docs/10):** the mismatch compounds, it doesn't ease. Ambient autonomous NPC actions and Narrative Manager interventions have no more of an Inform equivalent than `BeatSequencer`'s scoring already didn't — both would need the same kind of approximation-not-port treatment as the existing precondition-translation problem, on top of it, not instead of it. This reinforces the existing ranking rather than changing it.

**Effort: high.** Recommend treating this as a research spike or stretch goal, not a near-term milestone — the hard 20% (precondition translation, scoring approximation) dominates the cost, and the payoff is qualitatively different from the other three targets (a portable, standalone artifact vs. a richer view of the same live system).

## 5. §C — Ren'Py-style 2D visual novel

**Architecture.** `ion_act` imported as a plain Python package inside a Ren'Py project (Ren'Py officially supports this — `game/python-packages/`, used from `init python` blocks, verified this session). A `RenpyView` implements `Presentation`, translating `ViewAction`s into `Character.say`/`scene`/`show` calls. A custom Ren'Py input screen (`renpy.input()` for free text, or a button menu) feeds text back into `Story.step()`.

**The finding worth leading with, because it's real and non-obvious:** Ren'Py's own documentation states that Python objects created outside `.rpy` files — exactly what an imported `ion_act` `WorldState`/`Story` would be — **do not participate in rollback**, and "probably should not be changed after creation." Rollback (rewinding through prior dialogue) is a standard, expected VN feature; mutating a live `WorldState` turn-by-turn as the player clicks through a Ren'Py script would silently break it unless designed around. Two ways to design around it:
- **`renpy.block_rollback()` after every `ion_act`-driven turn** — simple, a known/supported Ren'Py idiom for exactly this situation. Recommended for an MVP: the honest, documented constraint becomes "you can't rewind through engine-driven scenes," which is a reasonable, statable limitation, not a silent bug.
- **Snapshot `world`'s state (§2's mechanism) into Ren'Py's own rollback-tracked variables every turn**, so Ren'Py's native rollback restores `ion_act`'s state alongside its own. Real, more correct, and a legitimate future refinement — just more work than an MVP needs.

**Concrete — Tea for Three's `Collapse` event, as Ren'Py:**
```renpy
scene bg_drawing_room
show mrs_abernathy fainting
"Mrs. Abernathy gives a soft cry, drops her teacup, and slumps sideways in her chair."
```
**Whitfield's `Say` event** (his display name and current `mood` already flow through unchanged from `entities.yaml`/`cast.yaml`):
```renpy
show whitfield irritated
whitfield "Colonel Whitfield's jaw tightens. \"I've already told you where I was...\""
```
The `mood` tag is already exactly what `cast.yaml`'s dialogue-cycling logic emits in the event payload (`docs/05-cast-yaml.md`) — `show whitfield {mood}` falls out of existing data with no new authoring convention needed, just a `mood → portrait filename` lookup table on the Ren'Py side.

**Updated (docs/10):** an ambient, autonomous NPC action (a character deciding to speak on its own initiative, no beat involved) still emits the exact same shape of event, `mood` payload included — `RenpyView` needs no new case at all to handle it. Worth confirming explicitly rather than leaving implicit: agent autonomy is invisible to this mapping by construction, the same way it's invisible to `ViewManager.render_events` itself (docs/10 §5's "not a new special case" framing, extended here to the view layer too).

**The Handshake**, by contrast, never changes location — the entire story happens at `stall`. Its five-verb vocabulary (`offer`/`haggle`/`threaten`/`leave`/`wait`) maps naturally onto a Ren'Py `menu:` block of fixed choices, arguably a *better* fit for VN conventions than Tea for Three's freer `examine`/`accuse`/`ask about` vocabulary — worth noting because it shows the two existing stories aren't equally VN-shaped, a genuine, story-specific finding rather than a generic one.

**Real, unavoidable non-code cost:** placeholder art — a handful of portraits (2-4 per named character, matching however many `mood` variants a story actually uses) and a few backgrounds (3 for Tea for Three, 1 for The Handshake). Solid-color or silhouette placeholders are sufficient for a functional MVP; real art is a separate production concern, not an engineering one.

**Effort: medium** — the cheapest of the three "keep-`ion_act`-live" options, since importing a Python package inside another Python process needs zero network/serialization boundary at all.

**Ceiling: full engine fidelity** (memory, LLM plugin, everything) minus rollback-through-engine-turns, which is a documented, acceptable constraint rather than a hard cap.

## 6. §D — Full game engine (Unity or Godot, 2D or 3D)

Two structurally different strategies:

**(1) Client-server split — recommended.** `ion_act` stays the live, authoritative Python process; the game engine is a thin renderer and input-forwarder talking over a local socket. This is not a novel pattern to invent — verified this session:
- Unity ships an official first-party **"Python for Unity"** package with an *out-of-process* API: a localhost socket, Python runs as a genuinely separate process, RPC-style calls in both directions.
- Godot has native **`WebSocketPeer`** (client and server, both native and web export).

Either way: a `GameBridgeView` `Presentation` implementation on the Python side serializes `ViewAction`s to JSON over the socket; player input (typed text, or structured button/interaction events) comes back the same way.

**(2) Full reimplementation in C#/GDScript — explicitly not recommended.** Would mean re-deriving and re-testing the entire beat sequencer, memory model, content loader, and (if wanted) the LLM plugin in another language — abandoning ~115 passing tests and every validated design decision from this whole session, for a payoff (one fewer local process) that doesn't come close to justifying the cost. Named here only so it's clear it was considered and rejected, not overlooked.

**The ViewAction vocabulary gap is real and specific here.** A 3D/2D game engine needs movement, animation, and camera cues — `show_actor`, `move_to`, `play_animation`, `set_camera` — that no other target requires. This is directly, precisely the same list Sobral's own thesis already specified for its 3D View Manager (`docs/01-beat-concept-and-literature.md` §3.2: "play animation," "move object," "zoom camera") — a genuine full-circle validation that the architecture this session ported was built with exactly this eventual target in mind, decades before this codebase existed.

**Concrete — the same "examine sugar bowl" turn**, contrasted:
- §A (web) / §C (Ren'Py): one `print_line` — plain text.
- §D (game engine): plausibly `{"kind": "play_animation", "payload": {"actor": "detective", "animation": "inspect", "target": "sugar_bowl"}}` *followed by* the same descriptive text as a UI popup or subtitle — strictly more ViewAction kinds doing strictly more work for the same narrative event.

**Scope reality check.** The Handshake (1 location, 2 characters) is a far more tractable first candidate than Tea for Three (3 locations, 4 characters) purely on asset-count grounds — worth choosing for exactly that reason if this target is pursued at all.

**New open question (docs/10).** This is the target where "an ambient NPC action and the main scripted beat look identical to the view layer" (§2's new bullet, above) matters most concretely: a game engine has the richest presentation vocabulary of any target here (animation, camera, movement), which is exactly where a player might most want an autonomous character quietly doing something in the background to *read* differently — a small gesture, not a full cutscene — from the main plot beat's own `play_animation`/camera cue. Nothing in `ViewAction` today distinguishes the two sources. Not solved here; naming it because this target is where the gap would be felt first, not last.

**Recommendation within this target:** Godot over Unity *for this plan specifically* — free, native WebSocket support already confirmed, faster GDScript iteration for a prototype. And **2D portraits, not full 3D** — full 3D (character rigs, animation, pathing across a modeled Ashcombe Manor, camera direction) is a genuine production undertaking (environment art, character art, animation, all outside engineering scope) that doesn't fit any reasonable reading of "minimal."

**Honest ceiling.** At 2D-portrait scope, this lands at roughly the *same* fidelity as §C (Ren'Py) — but with strictly more plumbing (a real network boundary, a second codebase in a second language) for no extra visual payoff. Worth choosing over Ren'Py only if genuine spatial/3D presence is a hard requirement, not by default just because "game engine" sounds more ambitious than "visual novel tool."

## 7. Comparative recommendation

| Rank | Target | Why |
|---|---|---|
| 1 | **Web page** (§A) | Best effort-to-value ratio by a wide margin. Reuses nearly everything unchanged; both stories drop in with zero story-specific frontend code; reaches *full* fidelity, not a lossy demo. |
| 2 | **Ren'Py VN** (§C) | Second-best. Stays fully in-process (no network boundary at all); main new costs are placeholder art and the documented rollback constraint. Most visual payoff per unit of engineering effort. |
| 3 | **Game engine, 2D, client-server, Godot** (§D) | Valuable specifically when spatial/3D presence genuinely matters; otherwise doesn't clearly beat Ren'Py on payoff-per-effort, and adds a second language/process boundary for parity, not improvement, at 2D scope. |
| 4 | **Web+Inform true export** (§B-iii) | The most intellectually interesting, and the *only* target producing a standalone, ecosystem-portable artifact independent of `ion_act`'s own runtime — but the highest cost, and the only target where the delivered experience is knowingly *less* capable than the live engine (no memory/LLM features carry over). Treat as a research spike, not a milestone. |

§B is qualitatively different from the other three and shouldn't be scored on the same effort/value axis without that caveat: §A/§C/§D all keep `ion_act` itself as the live, authoritative brain behind a thin presentation layer; §B produces a separate, simplified, static artifact. That's not a flaw in the idea, just a different kind of deliverable than "another view onto the same engine."

**Confirmed on revisiting (docs/07, docs/10):** this ranking is unchanged. Agent autonomy and Narrative Manager intervention enrich what's *possible* within each target (richer web responses, ambient VN dialogue for free, a sharper open question for the game-engine target) without shifting the underlying effort/value calculus between them.

## 8. What this document doesn't do

Per the plan this followed: no code was written for any target, no art/audio assets were produced, and no single target was chosen to build next — that's a follow-up decision, informed by this document, not part of it.
