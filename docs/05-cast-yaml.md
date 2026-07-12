# Addendum: `cast.yaml` — Extracting Character Behavior Out of Python

*Extends `docs/03-memory-model.md` (whose `AgentMemory.count` this reuses) and the discourse/cast generalization work. Documents `ion_act/variant_rules.py`, `content.py::_load_cast_yaml`, and Tea for Three's migration off `cast.py`.*

## 1. What was actually in `cast.py`

Before this change, `content/tea_for_three/cast.py` was ~90 lines doing exactly four things: two dicts of pre-written line variants keyed by mood (calm/irritated), a `_deflect()` helper picking a mood from a story-value threshold and then picking *which* variant within that mood by indexing on `memory.count("Say", mood=mood) % len(variants)`, two one-line per-character wrappers around it, and `build_cast()` wiring those into `ReactiveRule`s. None of that is actually procedural in any deep sense — the mood condition is exactly the same shape as a `beats.yaml` precondition, and "cycle through a pool without repeating" is a generic pattern, not something specific to Colonel Whitfield.

## 2. Is YAML the right syntax for this, though?

Asked and worth taking seriously, because the honest answer is "for the structure, yes; for the dialogue text itself, no." A real line from the old `cast.py`:

```
Colonel Whitfield's jaw tightens. "I've already told you where I was. Must we go over this again?"
```

That's an apostrophe in a possessive, an apostrophe in a contraction, and a pair of double quotes wrapping spoken dialogue, all in one line. Encoded as a YAML value: double-quoted needs the inner `"` escaped (`\"`); single-quoted needs every `'` doubled (`''`, a convention almost nobody knows on sight); unquoted (plain scalar) looks fine for this particular line but is a landmine the moment some future line contains `: ` or a leading special character. Block scalars (`|`/`>`) sidestep this — no escaping needed, since content inside them is literal — but only if every author remembers to reach for one instead of the more "obvious" quoted string, for every line, forever.

The resolution: keep **structure** in YAML (`goal_kind`, `condition`, `mood` — short, single-line, no internal quoting problem, and exactly what `entities.yaml`/`beats.yaml`/`discourse.yaml` already do well) and put **prose** in plain text files, referenced by path. This isn't a new principle for this project — it's the same one `docs/04-llm-plugin.md §3` already established for LLM prompts (`prompts/*.md` instead of prompt text embedded in YAML strings), just applied to dialogue variant pools too.

## 3. The mechanism

`ion_act/variant_rules.py`:
- `load_lines_file(path) -> list[str]` — splits a plain text file into blocks on a line containing only `---`. No escaping of any kind; a quote character is just a character. Tolerant of blank lines around delimiters and empty blocks.
- `VariantGroup(condition, mood, lines)` — `condition` is compiled through the *exact same* `_compile_precondition` beats.yaml already uses, so `cast.yaml` conditions are the identical mini-language (`story()`, `at()`, `prop()`, `did()`, `used()`, `times()`, `remembers()`, `beats_played`, `always`) — no second grammar to learn.
- `make_variant_reactive_rule(entity_id, goal_kind, verb, groups)` — builds a normal `ReactiveRule`: on firing, finds the *first* group whose condition holds, picks a line indexed by `memory.count(verb, mood=group.mood) % len(group.lines)` (the exact cycling logic `_deflect` hand-wrote), emits it as a `domain_action`. Declines (so `CharacterAgent.act_on` can fall through to another rule or the literal-action fallback) if no group matches. `mood` is a free-form tag here, not a privileged engine concept — it's just what `AgentMemory.count` groups repeats by, and it rides along in the emitted event's payload for narration/LLM-prompt purposes.

`content.py::_load_cast` now tries three tiers, most to least specific:

1. `cast.py` (`build_cast(world, player_id) -> Cast`) — full Python, wins if a story has both.
2. `cast.yaml` — the declarative pattern above, reusing `_load_cast_yaml`.
3. Nothing — every character gets a fully generic `CharacterAgent` (unchanged from before).

Tea for Three has migrated to tier 2: `cast.py` is deleted; `cast.yaml` plus four `lines/*.txt` files reproduce identical runtime behavior (verified by the full test suite and a real console playthrough, not just unit tests). The Handshake still uses tier 3, unchanged.

## 4. So — can `cast.py` become fully generic? What can't be extracted?

No, not entirely, and it's worth being precise about the actual boundary rather than hand-waving "procedural logic" the way the original `cast.py` docstring did. What the "conditioned variant pool" pattern **cannot** express, concretely:

- **More than one effect per reaction.** `make_variant_reactive_rule` always does exactly one thing: emit one `domain_action`. A reaction that also needs to mutate a property, move an entity, or touch story state directly (not through a beat's own `effects`) needs real code. (`test_cast_py_still_works_as_a_pure_python_escape_hatch` in `tests/test_content_loading.py` exercises exactly this shape — a reactive rule that bumps a story value *and* speaks a line.)
- **Conditions beyond the precondition mini-language.** That grammar is deliberately small — comparisons and boolean combinators over a fixed helper set. Genuine computation (aggregating across multiple agents' memories with custom logic, anything needing an intermediate variable or a loop) is out of reach for a single `eval`'d expression string.
- **Selection logic other than round-robin cycling.** Weighted random choice, a decision that blends two different memories' counts, anything beyond "index by how many times this exact group has been used" needs Python.
- **Coordinated/joint behavior across multiple characters reacting together.** Not something either mechanism has strong support for today (this engine doesn't implement ABL-style joint behaviors at all, doc 2's own explicit non-goal), but to the extent anyone hacks something together, only `cast.py` could attempt it.
- **Anything depending on the specific `BeatGoal` a reaction is responding to, not just world state.** `VariantGroup.condition` only ever sees `WorldState` (reusing `_compile_precondition`'s existing environment) — it has no access to `goal.action`'s own payload. A reaction that needs to branch on what the *beat* specifically asked for, not just current story state, needs `cast.py`'s full `(world, goal, memory)` signature.
- **Dynamically generated (non-pool) content** — procedural sentence assembly, or a character-specific custom LLM call beyond what `LLMNarrator` + `prompts/<entity_id>.md` (`docs/04-llm-plugin.md`) already provide.

None of these came up in Tea for Three's actual content, which is exactly why it was fully extractable — the domain happened to sit entirely inside what the declarative pattern covers. A future story that needs any of the above still reaches for `cast.py`, and that's by design: the goal was never "eliminate Python," it was "don't require Python for the common case, and keep it available, precisely scoped, for the uncommon one."
