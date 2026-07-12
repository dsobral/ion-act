# Implementation Plan: A Modern, Text-First ION-Act/Façade-Style Beat Engine

*Companion to `01-beat-concept-and-literature.md`. This document proposes a concrete, phased implementation — not yet built — for a Python beat-based narrative engine, with an original small murder-mystery domain ("Tea for Three," in the spirit of Weyhrauch's demo of the same name) as the first authored content.*

## 1. Design principles (carried from document 1)

1. **Structured plot layer, separate from content generation.** A `Beat` is data (preconditions, priority, weight, effects) plus a reference to behavior — never free text baked into the sequencer.
2. **Domain language ≠ view language.** Character/world actions (`Accuse`, `Serve`, `Confess`, `MoveTo`) are distinct from presentation primitives (`print_line`, `describe_room`). A `ViewManager` is the only thing that knows the current presentation medium; for the MVP that medium is a text console, but nothing in the beat layer or the character layer may assume that.
3. **LLM is optional and swappable, never load-bearing.** Every place an LLM *could* help (dialogue surface realization, free-text input understanding) is behind a small interface with a deterministic default implementation. The system must run start-to-finish with zero network calls and zero API keys.
4. **Cheap to add one more beat.** Beats are declared as plain data (Python dataclasses or JSON/YAML), not code, so authoring content doesn't require touching the engine.
5. **Small, closed demo domain first.** Validate the mechanism on a hand-traceable story before ever worrying about scale — this is precisely why Weyhrauch shrank *Deadline* into *Tea for Three*, and why VICTEC's first artifact was a non-interactive trailer, not the full system.

## 2. Architecture

```
                    ┌─────────────────────┐
                    │     World Model      │  entities, properties, event log
                    └──────────┬───────────┘
                               │ events (property changes, effector starts/ends)
                    ┌──────────▼───────────┐
                    │      Beat Layer       │  precondition/priority/weight/effects
                    │   (the drama manager) │  6-step sequencing algorithm (§3)
                    └──────────┬───────────┘
                               │ activates beat goals for the active beat
                    ┌──────────▼───────────┐
                    │   Character Agents    │  small reactive rule sets per NPC,
                    │  (autonomous, scoped  │  scoped to whatever the active beat
                    │   by the active beat) │  makes available (ION-Act's "characters
                    └──────────┬───────────┘  only need to know Start/Stop + domain lang")
                               │ domain-language actions (Speak, Accuse, MoveTo...)
                    ┌──────────▼───────────┐
                    │     View Manager      │  maps domain events → view-actions
                    └──────────┬───────────┘
                               │ view-actions (print_line, describe_room...)
                    ┌──────────▼───────────┐
                    │  Presentation (MVP:   │  text console renderer + input loop
                    │   text console)       │
                    └──────────┬───────────┘
                               │ player free text / commands
                    ┌──────────▼───────────┐
                    │   Discourse Parser    │  text → discourse act (closed vocabulary
                    │ (keyword | LLM plugin)│  by default; LLM plugin optional)
                    └──────────┬───────────┘
                               │ discourse act, fed back into World Model as an event
                               └──────────────────────────────┘
```

This is a direct, deliberately smaller-scope mapping of the ION Framework's World Model / Agent / Narrative Manager / View split (Sobral thesis §3.2–3.3) combined with Façade's beat definition/sequencing split (Mateas thesis Ch. 8). Where ION-Act used Jess rules and a Java client-server split across a network, the MVP uses in-process Python — multiplayer/remote agents are not a goal for the MVP (see §6, out of scope).

### 2.1 World Model

- `Entity`: id, type, properties (dict), location.
- `Event`: timestamped record of a property change or an effector start/end — the same idea as ION-Act's event stream, simplified to a single-process append log rather than a distributed pub/sub bus.
- `StoryMemory`: a dict of named story values (e.g. `suspicion_delacroix`, `tension`) that beats read/write via `effects` — this is Façade's "story memory" WME concept, minus the Jess/WME machinery.

### 2.2 Beat Layer (the drama manager)

Ported directly from the formal beat language in document 1 §2.2–2.3, as Python dataclasses:

```python
@dataclass
class Beat:
    id: str
    precondition: Callable[[WorldState], bool]
    priority: float | Callable[[WorldState], float] = 0.0
    weight: float | Callable[[WorldState], float] = 1.0
    effects: dict[str, float]          # story value name -> delta (or absolute, prefixed)
    goals: list[BeatGoal]              # see 2.3
    on_select: Callable | None = None
    on_succeed: Callable | None = None
    on_abort: Callable | None = None
```

`BeatSequencer.next_beat(world)` implements the 6 steps verbatim (Satisfied → HighestPriority → ScoredHighestPriority via the story-value-arc scoring formula → WeightedScoredHighestPriority → weighted random draw). The scoring function and target-arc redraw logic are ported with the *same* `1 / e^|slope − delta|` formula so the MVP is a faithful, testable implementation of the documented algorithm, not a loose inspiration. Unit tests assert the sequencer's step-by-step intermediate sets against hand-computed examples (see §5, Phase 1).

Two configuration knobs are added, both purely additive to the original algorithm and off by default: a **must-follow** / **must-follow-location** constraint (borrowed from the Nelson & Mateas Anchorhead follow-up, document 1 §4) to keep authoring tractable as beat count grows past the MVP's dozen.

### 2.3 Character Agents

Deliberately *not* a port of ABL (ABL's joint-behavior, multi-threaded semantics are a large undertaking on their own and are exactly the "authorial complexity" cost flagged in document 1 §2.5). Instead: each NPC has a small ordered list of **reactive rules** (precondition → domain action), *scoped to whatever the currently active beat exposes* — mirroring ION-Act's finding that characters only need to know `Start`/`Stop` plus the shared domain language, not the whole plot. A beat's `goals` list (§2.2) is what "activates" a subset of an NPC's rules for the beat's duration; this is the MVP's answer to Façade's 5 beat-goal types (transition-in / body / mix-in / wait-with-timeout / transition-out), collapsed to whatever the demo domain actually needs (see §7).

### 2.4 Narrator interface (the LLM-optionality boundary)

```python
class Narrator(Protocol):
    def realize(self, domain_event: DomainEvent, world: WorldState) -> str: ...

class TemplateNarrator:
    """Default. Deterministic Python format-strings keyed by domain event type.
    Zero dependencies, always available, fully offline."""

class LLMNarrator:
    """Optional. Wraps TemplateNarrator's output as a fallback; only asked to
    rephrase/embellish a line, never to decide *what* happens. Behind a
    feature flag (config or --llm CLI switch); absence of an API key or any
    network failure transparently falls back to TemplateNarrator."""
```

The same pattern applies to input understanding:

```python
class DiscourseParser(Protocol):
    def parse(self, text: str) -> DiscourseAct | None: ...

class KeywordDiscourseParser:
    """Default. Small closed vocabulary for the MVP domain: accuse, deny,
    ask_about(topic), comfort, examine(object), go(location), leave.
    Same idea as Façade's ~40 discourse acts, sized down to what Tea for
    Three actually needs (see §7.3)."""

class LLMDiscourseParser:
    """Optional. Same interface; maps free text to the same closed
    DiscourseAct vocabulary (does not invent new act types), so beats never
    need to know which parser produced the act."""
```

This directly satisfies the requirement that the system work with no LLM: `Narrator` and `DiscourseParser` are constructed once at startup based on config, and every other module only ever sees the `Protocol`, never a concrete implementation.

### 2.5 View Manager & Presentation

`ViewManager.on_domain_event(event)` maps a domain event to a sequence of view-actions using a small static table (the same "AESOP problem, ION-Act fix" from document 1 §3.2 — the table is data, swappable per medium). For the MVP, `ConsoleView` is the only `Presentation` implementation: it renders view-actions as text (room descriptions, dialogue lines via the `Narrator`, a prompt for player input) and reads a line of player text per turn, handing it to the `DiscourseParser`.

## 3. Repository layout (proposed, not yet created)

```
ION_ACT/
  Sobral_MSC.pdf
  other_papers/
  docs/
    01-beat-concept-and-literature.md
    02-implementation-plan.md
  ion_act/
    __init__.py
    world.py            # Entity, Event, WorldState, StoryMemory
    beats.py             # Beat, BeatGoal, BeatSequencer (the 6-step algorithm)
    agents.py             # CharacterAgent, reactive rule matching
    narrator.py            # Narrator Protocol
    template_narrator.py    # TemplateNarrator (default)
    llm_narrator.py           # LLMNarrator (optional, isolated import of an LLM SDK)
    discourse.py               # DiscourseAct, DiscourseParser Protocol, KeywordDiscourseParser
    llm_discourse.py             # LLMDiscourseParser (optional)
    view.py                       # ViewManager, domain-event -> view-action table
    console_view.py                # ConsoleView presentation
  content/
    tea_for_three/
      entities.yaml        # characters, objects, locations
      beats.yaml            # beat definitions for the demo story (see §7)
      view_actions.yaml       # domain-event -> text template table
  main.py                        # console loop: World + Sequencer + Agents + View
  tests/
    test_beats.py                 # sequencer unit tests against hand-computed cases
    test_tea_for_three.py          # scripted playthroughs asserting reachable endings
```

## 4. Phased plan

- **Phase 0 — World model (ION-lite).** `Entity`/`Event`/`WorldState`/`StoryMemory`, no agents, no beats. Deliverable: can load `entities.yaml`, apply a hand-written sequence of property changes, and print the resulting event log.
- **Phase 1 — Beat language & sequencer.** Implement `Beat`, `BeatSequencer`, the story-value-arc scoring formula, and the must-follow constraints. Deliverable: `test_beats.py` passes against 3-4 hand-computed sequencing decisions (including one that exercises polyvalent effects and one that exercises an empty-candidate-set failure, matching the "authoring signal, not runtime crash" behavior documented in §2.3 of doc 1).
- **Phase 2 — Character agents.** Reactive rule matching scoped by active-beat goals. Deliverable: given a fixed beat, an NPC agent autonomously picks and executes a domain action satisfying that beat's goal.
- **Phase 3 — View layer.** `TemplateNarrator`, `ViewManager`, `ConsoleView`, `KeywordDiscourseParser`. Deliverable: a fully playable (if content-empty) console loop.
- **Phase 4 — Author "Tea for Three."** Write `content/tea_for_three/*.yaml` per §7 below, wire it through Phases 0-3, playtest by hand, tune weights/preconditions until both endings are reachable and the sequencer's error metric stays low across a handful of manual playthroughs.
- **Phase 5 (stretch, explicitly optional/future) — LLM plugins.** `LLMNarrator` and `LLMDiscourseParser` behind the existing interfaces; zero changes to Phases 0-3. Only attempted after Phase 4 is solid, since it's the one phase that reintroduces nondeterminism and an external dependency.

Each phase is independently testable and independently useful — the console loop is playable (with template-only content) as early as Phase 3, before any real story content exists.

## 5. Verification approach

- Phases 0-2: unit tests with hand-computed expected sequencer output (no I/O).
- Phase 3: manual smoke test of the console loop with a trivial 2-beat placeholder story.
- Phase 4: scripted playthrough tests (`test_tea_for_three.py`) that drive fixed input sequences through `main.py`'s loop and assert (a) both documented endings are reachable, (b) the sequencer never hits an empty-candidate-set failure on the "happy path" input sequences, (c) cumulative story-value error stays under a threshold — directly mirroring how Façade's own authors used sequencing failures as a development-time signal (doc 1 §2.3).
- Phase 5: since LLM output is nondeterministic, verification here is a fallback test only — assert that killing network access or unsetting the API key still produces a fully playable session via `TemplateNarrator`/`KeywordDiscourseParser`.

## 6. Explicitly out of scope for the MVP

- Graphical/3D or web presentation (the whole point of the view-language split is that this becomes a later, additive `Presentation` implementation, not a rewrite).
- Full ABL-style joint/parallel/multi-threaded character behaviors.
- Networked/remote agents (ION Framework's client-server split).
- General natural-language understanding beyond the closed discourse-act vocabulary, unless the Phase-5 LLM plugin is enabled.
- Save/load, replay, or learning/adaptation across sessions.
- Search-based drama management (Weyhrauch/Moe-style projective search) as an *alternate sequencer* — noted here as a natural Phase-6+ extension precisely because "Tea for Three" is the domain historically used to demo it, but not attempted in this plan; the MVP's sequencer is beat-scoring only.

## 7. MVP domain: "Tea for Three"

An original, small, hand-authorable mystery, sized deliberately the way Weyhrauch sized his own *Tea for Three* (document 1 §4) and VICTEC's trailer (document 1 §3.4) — small enough to fully hand-trace every reachable beat sequence before writing a line of engine code.

### 7.1 Premise

Mid-afternoon tea at Ashcombe Manor. The host, **Mrs. Abernathy**, collapses moments after drinking her tea — poisoned, but not fatally; she is unconscious, not dead, which keeps the domain's tone light enough for a demo while still giving the detective a real question to answer before she wakes. The player is **the Detective**, a family friend already on-site who was in the garden when it happened. Two people were alone with Mrs. Abernathy and the tea service in the ten minutes before she collapsed: **Colonel Whitfield** (an old family friend, secretly deep in gambling debt that Mrs. Abernathy's household ledger — which she was about to review — would expose) and **Miss Delacroix** (Mrs. Abernathy's companion, who intercepted a letter Mrs. Abernathy had written disinheriting her). Both had motive and opportunity; only one is guilty (Miss Delacroix, who swapped the sugar bowl). The other's secret is real but is a red herring for *this* crime.

### 7.2 Entities

- **Locations**: `drawing_room` (where it happened, tea service present), `garden` (where the Detective starts), `study` (Mrs. Abernathy's ledger and the disinheritance letter are here).
- **Characters**: `detective` (player), `colonel_whitfield`, `miss_delacroix`, `mrs_abernathy` (unconscious, non-interactive until/unless revived near the end).
- **Objects**: `teapot`, `sugar_bowl` (the murder weapon — swapped, not just poisoned in place, so `examine(sugar_bowl)` vs `examine(teapot)` matters), `ledger`, `letter`.
- **Domain action verbs**: `Accuse(target)`, `Deny`, `AskAbout(topic)`, `Examine(object)`, `Go(location)`, `Comfort(target)`, `Confess`.

### 7.3 Discourse acts (closed vocabulary for `KeywordDiscourseParser`)

`accuse`, `deny`, `ask_about`, `examine`, `go`, `comfort`, `leave` — seven acts, each with an optional target/topic argument. Deliberately far smaller than Façade's ~40; enough to drive the beats below, expandable later without touching the engine.

### 7.4 Beats (first pass — preconditions and effects, `tension` and `suspicion_<name>` as story values)

| Beat | Precondition | Priority | Effects | Notes |
|---|---|---|---|---|
| `b_collapse` | story start | highest (must-follow: none, always first) | `tension: 3` | Mrs. Abernathy collapses; unconditional opening beat, mirrors ION-Act's "first unconditional rule fires" act-transition pattern. |
| `b_arrive_drawing_room` | Detective not in `drawing_room` | high | `tension: +0` | Guides player toward the scene without forcing it (a *causer*-flavored nudge beat, not a denier). |
| `b_whitfield_deflects` | Detective in `drawing_room`, `suspicion_whitfield` low | default | `suspicion_whitfield: +1` | Colonel Whitfield offers an unprompted, slightly-too-eager alibi. |
| `b_delacroix_deflects` | Detective in `drawing_room`, `suspicion_delacroix` low | default | `suspicion_delacroix: +1` | Symmetric beat for Miss Delacroix; the two `_deflects` beats compete on `weight`, tuned so neither dominates. |
| `b_examine_sugar_bowl` | player `examine(sugar_bowl)` event present | high | `tension: +1`, `clue_sugar_bowl: 1` | Player-triggered; reveals the swap, the actual method. |
| `b_find_ledger` | Detective in `study`, ledger not yet examined | default | `clue_ledger: 1` | Reveals Whitfield's debt — the red herring. |
| `b_find_letter` | Detective in `study`, letter not yet examined | default | `clue_letter: 1` | Reveals the disinheritance — the real motive. |
| `b_whitfield_confronted` | `clue_ledger=1` AND player `accuse(colonel_whitfield)` | high | `suspicion_whitfield: +2` | If pursued, Whitfield admits the debt but truthfully denies poisoning anyone — precondition-gated red-herring resolution, not a dead end. |
| `b_delacroix_confronted` | `clue_letter=1` AND `clue_sugar_bowl=1` AND player `accuse(miss_delacroix)` | highest | `suspicion_delacroix: +3` | The correct accusation, with *both* supporting clues in hand. |
| `b_delacroix_confesses` | previous beat succeeded AND `suspicion_delacroix >= 4` | highest, must-follow `b_delacroix_confronted` | `tension: -3` (resolution) | Good ending. |
| `b_wrongful_accusation` | player `accuse(colonel_whitfield)` without `clue_ledger` and `clue_sugar_bowl` both present, OR accuses without enough suspicion | default | `tension: +1` | Whitfield is offended and clams up — a soft failure state, not a hard game-over, matching VICTEC's "avoid punishing failure harshly" pedagogical lesson even though this domain isn't pedagogical. |
| `b_timeout_unresolved` | beat count exceeds max AND no confession beat fired | must-follow-location: none, catch-all | `tension: +2` | Bad/ambiguous ending — Mrs. Abernathy wakes and names her attacker herself, taking the resolution out of the player's hands. Exists specifically so the sequencer's "empty candidate set" failure mode (doc 1 §2.3) never actually triggers in play; it's the documented escape hatch. |

This is a first pass, expected to be revised during Phase 4 playtesting (per the plan's own verification approach in §5) — in particular the exact weight/priority values need tuning once real playthroughs are possible, exactly as Façade's own story-value-arc numbers were tuned empirically rather than derived analytically.

### 7.5 Why this domain fits the engine being built

- Small enough (10 beats, 3 locations, 4 characters) to fully hand-trace, the same design discipline behind both historical "Tea for Three" and VICTEC's trailer.
- Has both a clean "good ending" (correct, evidence-backed accusation) and at least two soft failure states (wrongful accusation, timeout) — enough to exercise the story-value-arc scoring and the must-follow constraints without needing branching complexity Façade-scale content would require.
- Two characters with independent, competing `_deflects` beats is enough to exercise weighted random draw and priority tiers meaningfully, without needing ABL-style joint behaviors.
- Doubles as the natural Phase-6+ extension point noted in §6: because it's modeled on Weyhrauch's own demo domain, it could later be re-driven by an alternate search-based sequencer for direct architectural comparison, which was never possible with Façade's own (much larger, never-shrunk) content.
