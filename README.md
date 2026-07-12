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
  `story_values` map (initial floats), and an `entities` list (`id`,
  `type`, `location`, `properties` incl. a display `name`).
- `beats.yaml` — required. An optional `story_arcs` list (only needed for
  pacing-arc scoring) and a `beats` list. Each beat's `precondition` is a
  small boolean expression evaluated against a fixed helper namespace:
  `story(name)`, `at(entity, location)`, `prop(entity, name)`,
  `did(verb, **kwargs)`, `used(beat_id)`, `times(beat_id)`,
  `remembers(agent_id, verb, **kwargs)`, `beats_played`, `always`. See
  `ion_act/content.py::_build_precondition_env` for the full list, and
  either existing story's `beats.yaml` for real examples. **Every story
  needs some way for `beats_played` to advance even when the player does
  nothing narratively meaningful** — either a repeatable "nudge" beat tied
  to a location (Tea for Three) or an explicit always-true,
  lowest-priority ambient beat (The Handshake's `b_idle`) — otherwise a
  `beats_played >= N` catch-all ending can be unreachable under passive
  play. This was a real bug caught by playtesting, not a hypothetical.
- `view_actions.yaml` — required. `intro`, `location_descriptions`, and
  `templates` (domain verb → format string, filled with `{actor}` + any
  event payload fields).
- `discourse.yaml` — required. A story's own vocabulary: a `verbs` list
  (`phrase` → act `kind`, many-to-one is fine) and an `acts` map (`kind` →
  `{domain_verb, arg}`, or `{special: move}` for a `go`-style act that
  moves the player instead of emitting a plain domain action). There is
  **no** implicit fallback — the engine itself isn't coupled to any one
  story's verbs, so even Tea for Three defines its own
  (`content/tea_for_three/discourse.yaml`); a missing file raises a clear
  error at load time rather than silently borrowing another story's
  vocabulary. See it or `content/the_handshake/discourse.yaml` for the
  format.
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
`cast.yaml` (`docs/05-cast-yaml.md`) is the newest piece: Tea for Three's
custom character behavior is now fully data-driven (`cast.py` deleted),
with `cast.py` kept as a precisely-scoped Python escape hatch for what
that declarative pattern genuinely can't express, not a default.
