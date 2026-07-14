# ion_act

A small, text-first beat engine in the spirit of ION-Act (Sobral, 2006)
and Facade (Mateas & Stern, 2002-2003). See `docs/` for the full design:

- [`docs/01-beat-concept-and-literature.md`](docs/01-beat-concept-and-literature.md)
  — what a "beat" is, where it came from, and what's happened since.
- [`docs/02-implementation-plan.md`](docs/02-implementation-plan.md) —
  the architecture and phased plan this codebase implements.
- [`docs/03-memory-model.md`](docs/03-memory-model.md) — the two-tier
  memory model (shared drama-manager memory + per-agent scoped memory),
  added after the MVP, with the Sobral-vs-Façade fact-check behind it.
- [`docs/04-llm-plugin.md`](docs/04-llm-plugin.md) — the optional,
  local-first LLM plugin: context-budgeted narration and an escalating
  discourse parser, both behind the existing interfaces.
- [`docs/05-cast-yaml.md`](docs/05-cast-yaml.md) — a declarative
  alternative to `cast.py` for the common case, why dialogue text
  shouldn't live in YAML strings, and a precise account of what still
  needs real Python.
- [`docs/06-view-layer-expansion.md`](docs/06-view-layer-expansion.md) —
  research/plan (no code yet) for presentation targets beyond the text
  console: a web page, a web page exported to real Inform 7, a Ren'Py-style
  2D visual novel, and Unity/Godot, each worked through concretely against
  both example stories, with a ranked recommendation.
- [`docs/07-action-legality.md`](docs/07-action-legality.md) — location
  connectivity, gated exits, and target visibility: an optional
  `locations:` graph in `entities.yaml` and an optional `target_kind:
  entity` per act, both reusing the existing precondition mini-language
  and narrated through ordinary reaction beats, no new mechanism.
- [`docs/08-formal-logic-for-beats.md`](docs/08-formal-logic-for-beats.md)
  — research/analysis on whether the beat layer should use a more formal
  logic system (production rules, Prolog/Datalog, ASP, planning): splits
  "the beat logic" into precondition evaluation vs. dramatic-pacing
  selection, weighs each candidate against this project's own history
  (ION-Act's original Jess engine, Weyhrauch's SBDM), and recommends
  against a core swap in favor of two narrow, optional follow-ups -- both
  now implemented (§4; `docs/09-static-verification.md`).
- [`docs/09-static-verification.md`](docs/09-static-verification.md) — the
  second follow-up: `tools/verify_story.py`, an optional, author-time
  checker (never imported by the engine) for location reachability,
  dangling `must_follow` references, and a best-effort, honestly-limited
  bound check on whether a beat's precondition could ever be satisfied.
- [`docs/10-agent-autonomy-and-narrative-intervention.md`](docs/10-agent-autonomy-and-narrative-intervention.md)
  — generalizes character control (a `Controller` abstraction unifying the
  player's input and an NPC's own independent, opt-in "ambient" decisions,
  both validated through the same action-legality layer) and adds Narrative
  Manager intervention: an optional `interventions:` list in `beats.yaml`
  (with `arc_drift()`/`stalled()` precondition helpers) letting the
  Manager nudge world state directly, *before* beat selection, so an
  ordinary beat's own precondition becomes newly true in time for
  `next_beat()` to pick it up the same turn -- not a second narrative
  track: an intervention narrates nothing itself. An optional
  `interventions.py` (§5a) is the Python escape hatch for hand-written
  preconditions/dynamically-computed effects, mirroring `cast.py`'s role,
  additive with the YAML form rather than replacing it. Fully additive,
  zero behavior change for either example story.
- [`docs/11-act-scene-hierarchy.md`](docs/11-act-scene-hierarchy.md) —
  should Sobral's act/scene hierarchy actually be implemented? A genuine
  response to a real authorial-cost problem, but not yet earned at this
  project's current scale (evidenced, not asserted: everything it would
  provide is already covered more cheaply by existing mechanisms), with
  a concrete scale threshold for revisiting it and a cheaper first step
  (a plain `scene` story value) than the full hierarchy.
- [`docs/12-web-view-design.md`](docs/12-web-view-design.md) — a concrete
  layout for docs/06 §A's web target (log + input, current-location pane,
  a recent-moment panel, a click-to-compose action/target picker built on
  the existing text pipeline rather than a second endpoint), and an honest
  list of what's genuinely hard: `Story.step()` as the load-bearing
  prerequisite, why beat attribution is deliberately left unsolved, and
  why `ask_about`'s free-text target can never be button-enumerated.
- [`docs/13-web-view-implementation.md`](docs/13-web-view-implementation.md)
  — what actually got built for docs/12's design: `StorySession`
  (`ion_act/session.py`) as the concrete `Story.step()`, a two-route Flask
  backend (`web/app.py`), and a build-step-free HTML/JS/CSS frontend
  (`web/static/`), plus a real ambiguity found along the way (an empty
  target list can mean "no target needed" or "no target valid right now"
  — indistinguishable without a backend change, so greying out acts was
  dropped rather than guessed at).

## Quickstart

```
pip install -r requirements.txt
python main.py --content content/tea_for_three
```

or the second example story, a short negotiation with its own vocabulary:

```
python main.py --content content/the_handshake
```

Each story defines its own commands; Tea for Three's are `go <place>`,
`examine <thing>`, `accuse <name>`, `ask about <topic>`, `comfort <name>`,
`deny`, `leave`, `quit` (printed in its intro text too).

## Tests

```
python -m pytest tests/ -v
```

## Optional: verifying story content

```
python tools/verify_story.py content/tea_for_three
```

A standalone, author-facing checker (`docs/09-static-verification.md`) --
never imported by the engine, so it can't affect actual play. Catches
unreachable locations, dangling `must_follow` references, and (best
effort, with stated limitations) beat preconditions that can never be
satisfied given every beat's own effects. Exits `1` if it finds anything
at `FAIL` level, `0` otherwise.

## Optional: the web view

```
pip install -r requirements-web.txt
python -m web.app --content content/tea_for_three
```

Then open `http://127.0.0.1:5000/`. A minimal, build-step-free HTML/JS/CSS
frontend (`docs/12-web-view-design.md`, `docs/13-web-view-implementation.md`)
talking to a two-route Flask backend (`web/app.py`) over `StorySession`
(`ion_act/session.py`) -- the same `Story`, `BeatSequencer`, and action-
legality layer as the console, just driven one HTTP turn at a time instead
of a blocking loop. `--content content/the_handshake` runs the other
example story unmodified -- nothing web-specific is story-specific.
Single-process, in-memory sessions only; not part of `requirements.txt`,
so the core engine and console entry point need no extra installs.

## Optional: LLM-backed narration and input parsing

By default everything runs fully offline (`TemplateNarrator`,
`KeywordDiscourseParser`). To enable LLM-backed variety and free-text
input, point `--llm` at a local OpenAI-compatible server:

```
pip install -r requirements-llm.txt

# Ollama
ION_ACT_LLM_BASE_URL=http://localhost:11434/v1 \
ION_ACT_LLM_MODEL=qwen2.5:7b \
python main.py --content content/tea_for_three --llm

# LM Studio (start its local server first)
ION_ACT_LLM_BASE_URL=http://localhost:1234/v1 \
ION_ACT_LLM_MODEL=your-loaded-model-name \
python main.py --content content/the_handshake --llm
```

Defaults are sized for a small (7-9B) local model: prompts are budgeted
against `ION_ACT_LLM_CONTEXT_WINDOW` (default 4096) using each
character's own witnessed memory (`docs/03-memory-model.md`), not the
full game history; the discourse parser tries the story's deterministic
keyword parser first and only calls the LLM on a genuine miss; and any
failure (server unreachable, malformed response) falls back to the
deterministic default with a one-line warning, never a crash. Every knob
is an `ION_ACT_LLM_*` environment variable and the same set works for a
large hosted model too (`docs/04-llm-plugin.md` §8 has a worked
side-by-side):

| Var | Default | |
|---|---|---|
| `BASE_URL`, `MODEL` | *(required)* | |
| `API_KEY` | `not-needed` | |
| `CONTEXT_WINDOW` | `4096` | how much history `LLMNarrator` can include |
| `MAX_RESPONSE_TOKENS` | `200` | |
| `TEMPERATURE` | `0.7` | narration only |
| `TIMEOUT` | `30.0` | |
| `MAX_HISTORY_EVENTS` | `6` | hard cap, independent of the token budget |
| `MAX_WORDS` / `MAX_CHARS` | `30` / `400` | how much the model is allowed to write |
| `CONFIDENCE_THRESHOLD` | `0.5` | discourse classification cutoff |
| `ALWAYS_CLASSIFY` | `false` | `true` = ask the LLM before the keyword parser, not just after it misses |
| `SUPPRESS_THINKING` | `false` | `true` = work around "reasoning" models (Qwen3-style) that burn their whole token budget on a hidden `<think>` block and never reach visible content. Only tested to help on llama.cpp-based servers (LM Studio, etc.) |

**Prompts are content, not code.** A story's optional
`content/<name>/prompts/` directory holds `narrator.md` (the general
narration style/tone), `discourse.md` (the classification instructions),
and one `<entity_id>.md` per character needing a distinct voice — all
hand-editable text, none of it Python. `content/tea_for_three/prompts/`
is a working example (a cozy-mystery narrator tone, plus distinct voices
for Colonel Whitfield and Miss Delacroix); anything a story doesn't
provide falls back to a sensible built-in default.

## Layout

- `ion_act/` — the engine: world model (`world.py`), the beat sequencer
  (`beats.py`), character agents (`agents.py`), per-agent scoped memory
  (`memory.py`), the LLM-optional narrator boundary (`narrator.py`/
  `template_narrator.py`, optional `llm_narrator.py`), discourse-act
  parsing (`discourse.py`, optional `llm_discourse.py`), the LLM client
  boundary and config (`llm_client.py`), story-editable LLM prompts
  (`llm_prompts.py`), the declarative `cast.yaml` reactive-rule pattern
  (`variant_rules.py`), the view layer (`view.py`/`console_view.py`), and
  the generalized content loader (`content.py`).
- `content/tea_for_three/` and `content/the_handshake/` — two authored
  stories, deliberately different (murder mystery vs. negotiation,
  multi-location vs. single-location, Python-authored character autonomy
  vs. fully generic agents) to prove the loader generalizes. See "Writing
  a new story" below.
- `main.py` — the console entry point / engine loop.
- `tests/` — unit tests per layer, `test_content_loading.py` for the
  loader's generalization mechanics, and scripted end-to-end playthroughs
  of each story.

## Writing a new story

A story is a directory under `content/`. Four files are required, one is
optional:

- `entities.yaml` — required. A top-level `player: <entity id>` key, a
  `story_values` map (initial floats), an `entities` list (`id`, `type`,
  `location`, `properties` incl. a display `name`), and an optional
  `locations` map (`docs/07-action-legality.md`) of location id → `exits`
  (a list of destination ids, or `{to, requires}` for a gated exit using
  the same precondition mini-language as `beats.yaml`). Omit `locations`
  entirely for full legacy connectivity (every location reachable from
  anywhere) — The Handshake does this, since its single location makes
  connectivity moot.
- `beats.yaml` — required. An optional `story_arcs` list (only needed for
  pacing-arc scoring) and a `beats` list. Each beat's `precondition` is a
  small boolean expression evaluated against a fixed helper namespace:
  `story(name)`, `at(entity, location)`, `prop(entity, name)`,
  `did(verb, **kwargs)`, `used(beat_id)`, `times(beat_id)`,
  `remembers(agent_id, verb, **kwargs)`, `reachable(from_location,
  to_location)` (multi-hop, via the optional `locations:` graph below —
  `docs/08-formal-logic-for-beats.md` §4), `arc_drift(name)` / `stalled(name,
  turns)` (how far a story value has drifted from its arc, or whether
  nothing's affected it in N beats — `docs/10-agent-autonomy-and-narrative-
  intervention.md` §5), `beats_played`, `always`. See
  `ion_act/content.py::_build_precondition_env` for the full list, and
  either existing story's `beats.yaml` for real examples. **Every story
  needs some way for `beats_played` to advance even when the player does
  nothing narratively meaningful** — either a repeatable "nudge" beat tied
  to a location (Tea for Three) or an explicit always-true,
  lowest-priority ambient beat (The Handshake's `b_idle`) — otherwise a
  `beats_played >= N` catch-all ending can be unreachable under passive
  play. This was a real bug caught by playtesting, not a hypothetical.
  An optional sibling `interventions:` list
  (`docs/10-agent-autonomy-and-narrative-intervention.md` §5) is the
  Narrative Manager reaching directly into world state — each entry is
  just `id`/`precondition`/`effects`/`repeatable` (no `goals`/`priority`,
  a deliberately smaller shape than `beats:`). Every currently-satisfied
  one applies its `effects` directly, *before* that turn's normal beat is
  selected, so the nudge can make an ordinary beat's own precondition
  newly true in time for `next_beat()` to pick it up the same turn — an
  intervention never narrates anything itself; the only text a player
  ever sees is the ordinary beat it enabled. Tracked in its own history,
  so it never perturbs `beats_played` (queryable via the
  `intervention_used(id)`/`intervention_times(id)` precondition helpers).
  Absent entirely (both example stories) means zero behavior change.
  An optional `interventions.py` (`build_interventions(world) ->
  list[Intervention]`, docs/10 §5a) is the Python escape hatch, mirroring
  `cast.py`'s role: a hand-written `precondition` beyond the mini-language,
  or an `apply(world)` callable instead of a fixed `effects` dict for a
  dynamically computed nudge. Additive with `interventions:` YAML, not
  "wins if present" like `cast.py`/`cast.yaml` — interventions from both
  are simply combined, since they're independent, non-competing nudges,
  not a single coherent policy to pick one implementation of.
- `view_actions.yaml` — required. `intro`, `location_descriptions`, and
  `templates` (domain verb → format string, filled with `{actor}` + any
  event payload fields).
- `discourse.yaml` — required. A story's own vocabulary: a `verbs` list
  (`phrase` → act `kind`, many-to-one is fine) and an `acts` map (`kind` →
  `{domain_verb, arg}`, or `{special: move}` for a `go`-style act that
  moves the player instead of emitting a plain domain action). An act can
  also set `target_kind: entity` (`docs/07-action-legality.md`) to require
  its target be a real entity at the player's own location — use this for
  acts whose target is an entity id (Tea for Three: `examine`, `accuse`,
  `comfort`), not for free-text targets (`ask_about`'s `topic`). There is
  **no** implicit fallback — the engine itself isn't coupled to any one
  story's verbs, so even Tea for Three defines its own
  (`content/tea_for_three/discourse.yaml`); a missing file raises a clear
  error at load time rather than silently borrowing another story's
  vocabulary. See it or `content/the_handshake/discourse.yaml` for the
  format.
- **If a story uses `locations:` exits or `target_kind: entity`**, author
  a `did('BlockedMove')` and/or `did('NotVisible')` reaction beat in
  `beats.yaml` with a `BlockedMove`/`NotVisible` template in
  `view_actions.yaml` (see Tea for Three's `b_blocked_move`/
  `b_not_visible`) — otherwise a blocked action is silently rejected with
  no narration at all. Same class of authoring requirement as the
  `beats_played` note above; see `docs/07-action-legality.md`.
- `cast.py` **or** `cast.yaml` — both optional; `cast.py` wins if a story
  somehow has both. `cast.yaml` (see Tea for Three's) covers the common
  "conditioned, non-repeating dialogue pool" pattern declaratively — a
  `goal_kind`, per-character `variants` gated by a `condition` (the same
  precondition mini-language as `beats.yaml`), each pointing at a plain
  `lines_file` (dialogue text never lives in YAML — see
  `docs/05-cast-yaml.md` for why). `cast.py` (`build_cast(world,
  player_id) -> Cast`, `ion_act/agents.py`'s `ReactiveRule`) is the
  escape hatch for whatever that pattern can't express — multiple
  effects per reaction, richer conditions, non-cycling selection;
  `docs/05-cast-yaml.md §4` has the precise list. Any character entity
  neither file covers — and any story with neither, like The Handshake —
  gets a generic agent that just performs whatever a beat's goal
  literally specifies.
- **Ambient/autonomous NPC behavior** (`docs/10-agent-autonomy-and-narrative-
  intervention.md`, `cast.py` only for now, not `cast.yaml`): give a
  character a `ReactiveRule` registered under
  `ion_act.controllers.AMBIENT_GOAL_KIND` and it gets an independent,
  every-turn opportunity to act on its own — no beat has to hand it a
  goal. Unlike an ordinary beat-goal rule (which mutates `world` directly),
  an ambient rule's `action` must instead *return* a `DiscourseAct` (or
  `None`, meaning "decided not to act this turn") — that's what lets it be
  validated through the exact same action-legality checks
  (`docs/07-action-legality.md`) a human player's input already is.
  Opt-in purely by authoring such a rule; neither example story does.

Run it with `python main.py --content content/<name>`.

## Status

Phases 0-4 of the implementation plan are complete: world model, beat
sequencer (Facade's 6-step algorithm, story-value-arc scoring, polyvalent
beats, must-follow constraints), character agents, the text-console view
layer, and two demo stories exercising both ends of the content-loader's
generalization (per-story discourse vocabulary, optional Python-authored
character autonomy), all with passing tests. On top of that MVP, a
two-tier memory model is also in place (`docs/03-memory-model.md`):
shared/omniscient drama-manager memory (`world.events`/`world.story`/
`world.beat_history`) plus per-agent scoped memory (`AgentMemory`,
populated by a `Sensor` policy — same-location by default, omniscient for
the narrator), reachable from both beat preconditions (`times()`/
`remembers()`) and reactive rules. Phase 5 is also in place now
(`docs/04-llm-plugin.md`): an optional, local-first LLM plugin
(`LLMNarrator`/`LLMDiscourseParser`, `--llm`) that consumes that
per-agent memory for context-budgeted, history-aware narration, and
escalates to the LLM for input parsing only when the deterministic
keyword parser misses. The engine still runs entirely offline by
default; nothing above requires `--llm` or the `openai` package.
`cast.yaml` (`docs/05-cast-yaml.md`) came next: Tea for Three's custom
character behavior is now fully data-driven (`cast.py` deleted), with
`cast.py` kept as a precisely-scoped Python escape hatch for what that
declarative pattern genuinely can't express, not a default. Then came
action legality (`docs/07-action-legality.md`): an optional location
connectivity graph (with gated exits reusing the same precondition
mini-language) and an optional target-visibility check per act, both
narrated through ordinary reaction beats rather than a new mechanism —
Tea for Three now rejects `go study` directly from the garden and
`examine`/`accuse`/`comfort` on anything not at the player's own location.
Newest is generalized agent control
(`docs/10-agent-autonomy-and-narrative-intervention.md`, `agent-autonomy`
branch): a `Controller` abstraction unifying the player's input and an
NPC's own independent, opt-in "ambient" decisions under one action-legality
layer, plus Narrative Manager intervention — an optional `interventions:`
list (`arc_drift()`/`stalled()` precondition helpers) letting the Manager
nudge world state directly, before beat selection, rather than narrating
as a second track of its own — both fully additive, zero behavior change
for either example story.
