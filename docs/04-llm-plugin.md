# Addendum: LLM Plugin (Local-First, Cloud-Capable)

*Extends `02-implementation-plan.md`'s Phase 5 (deferred at the time) and `03-memory-model.md` (whose per-agent memory this is the first real consumer of). Documents `ion_act/llm_client.py`, `llm_prompts.py`, `llm_narrator.py`, `llm_discourse.py`, and the `--llm` flag in `main.py`.*

## 1. The deployment assumption that shapes this design

Phase 5 was originally scoped generically ("an LLM API"). The actual primary target is narrower and more specific: **a local OpenAI-compatible server (Ollama, LM Studio) running a small 7-9B model.** That's a different design problem than calling a hosted frontier model, in ways that matter:

- **Context windows are small in practice**, often 4k-8k regardless of what a model's card advertises, because that's what fits comfortably on consumer hardware at usable speed. Prompts have to be built with an actual token budget, not "just include everything relevant."
- **Instruction-following is weaker.** A 7-9B model is more likely to ignore subtle formatting requests, ramble past a requested length, or almost-but-not-quite produce valid JSON. Prompts need to be short and directive; parsing responses needs to be defensive, not optimistic.
- **Local inference is slower**, especially on CPU. Timeouts need to be generous, and every avoidable round-trip has a real latency cost — worth designing away, not just tolerating.
- **Every setup is different.** Base URL, model name, and usable context size vary by machine and by which of Ollama/LM Studio/something else is running. This has to be config, not constants.

Every knob described below traces back to one of these four — and every one of them is also just a number that can be turned the *other* way for a larger, hosted model. §8 spells that out concretely; this isn't an aspiration, every knob involved is a real, tested `LLMConfig` field.

## 2. The client boundary: one mockable seam, fully configurable

`ion_act/llm_client.py` is the only place that touches the network. `LLMConfig` (a dataclass) holds every tunable:

| Field | Default | What it controls |
|---|---|---|
| `base_url`, `model` | *(required)* | which server/model |
| `api_key` | `"not-needed"` | ignored by Ollama/LM Studio; a real key for a hosted endpoint |
| `context_window` | `4096` | token budget `LLMNarrator` plans history around |
| `max_response_tokens` | `200` | generation cap sent to the API |
| `temperature` | `0.7` | `LLMNarrator` only — `LLMDiscourseParser`'s classification call is always `0.0`, at any model size |
| `timeout` | `30.0` | seconds before giving up and falling back |
| `max_history_events` | `6` | hard cap on witnessed events included, independent of the token budget |
| `max_words` | `30` | narration line-length instruction given to the model |
| `max_chars` | `400` | hard truncation safety net, regardless of `max_words` or what the model actually did |
| `confidence_threshold` | `0.5` | discourse classification: below this, treated as no-match |
| `always_classify` | `False` | if `True`, `LLMDiscourseParser` asks the LLM *first* instead of only escalating to it after the keyword parser misses (§5) |

`LLMConfig.from_env(prefix="ION_ACT_LLM_")` reads all eleven as `ION_ACT_LLM_*` env vars and returns `None` if `BASE_URL`/`MODEL` aren't both set. This is the entire "configurable for different setups" surface — pointing at a different server, model, or model *class* is an environment change, not a code change.

`chat(config, messages, *, max_tokens=None, temperature=None, json_mode=False) -> str | None` lazily imports the `openai` package (only inside this function — the core engine, both example stories, and every test that doesn't touch this file never need it installed; see `requirements-llm.txt`, kept separate from `requirements.txt` on purpose) and wraps `OpenAI(base_url=..., api_key=...).chat.completions.create(...)`. It catches every failure mode — missing package, connection refused, timeout, malformed response — and returns `None`. **This function must never raise into the game loop**; every caller depends on that.

`estimate_tokens(text) -> int` is a `len(text) // 4` heuristic — the standard rough approximation for English. No `tiktoken` dependency: this is for prompt *budgeting*, not billing accuracy.

## 3. Prompts are content, not code

`ion_act/llm_prompts.py` loads a story's own `prompts/` directory (fully optional — every piece falls back independently to a built-in default) instead of the system-prompt text living as Python string literals:

```
content/<story>/prompts/
    narrator.md            -- the general narration system prompt (the
                               "narrative guide": tone, style, constraints
                               for the whole story). Falls back to a
                               generic built-in default.
    discourse.md            -- the input-classification system prompt.
                               Falls back to a generic built-in default.
    <character_entity_id>.md  -- a per-character voice/persona snippet,
                               layered *on top of* narrator.md when
                               narrating that specific character. Purely
                               additive; a story with no character files
                               still works, just without character-
                               specific voice guidance.
```

`content/tea_for_three/prompts/` is a real, working example: `narrator.md` sets a "cozy Agatha Christie pastiche" tone for the whole story, `colonel_whitfield.md` and `miss_delacroix.md` each give that one character a distinct voice (his bluster thinning into clipped formality under pressure; her deference growing brittle rather than warm), and there's deliberately no `discourse.md` — proving each file falls back independently rather than all-or-nothing.

Files use `$name`-style placeholders (Python's `string.Template`, **not** `str.format`) specifically because the discourse prompt needs to show the model a literal JSON example (`{"kind": ...}`) — with `.format()`-style `{}` placeholders that literal JSON would need every brace doubled to escape, which is a bad authoring experience for a file a human is meant to hand-edit. `$max_words` in `narrator.md`, `$kinds`/`$targets` in `discourse.md`.

Prompts are loaded once, by `main.py::_enable_llm`, from the same `--content` directory as everything else — not by `content.load_story()` (kept LLM-agnostic throughout, §6) and not baked into `llm_narrator.py`/`llm_discourse.py` (so editing voice/tone never means touching engine code).

## 4. `LLMNarrator`: history-aware surface text, budgeted by config

Implements the existing `Narrator` protocol (`realize(event, world) -> str | None`), unchanged from when it was first designed as an interface. Constructed with `(config, fallback, prompts=None, max_words=None, max_chars=None)` — `fallback` is normally the story's own already-loaded `TemplateNarrator`; `max_words`/`max_chars` default to `config`'s values but can be overridden per-instance if needed.

The key architectural point: it reads the **acting character's own tier-2 `AgentMemory`** (`world.agent_memories.get(event.entity_id)`, `docs/03-memory-model.md`), not the full omniscient `world.events`. This is correct on two levels at once — it's the epistemically right scope (a character shouldn't "remember," for prompting purposes, things it never witnessed), and it's naturally small.

History selection (`_recent_history_lines`) walks the agent's memory most-recent-first, stopping at **whichever limit is hit first**: `max_history_events` (a hard count cap) or a token budget (`context_window - max_response_tokens - a fixed 300-token overhead`). The count cap is deliberate, not just a token-budget backstop: a small model doesn't get better at avoiding repetition by being given 20 prior lines instead of 6. Turn `max_history_events` and `context_window` up together for a bigger model and both limits genuinely relax (`tests/test_llm_narrator.py` exercises both caps independently).

The system prompt (`prompts.narrator`, §3) gets the character's own persona (`prompts.characters[entity_id]`, if one exists) appended when narrating that character specifically. Response post-processing (`_clean`) doesn't trust the model to have followed the length instruction: strips a layer of quotes if present, hard-truncates to `max_chars` regardless. Any failure at any step — no reachable server, empty response, an exception — falls back to `self.fallback.realize(event, world)`.

## 5. `LLMDiscourseParser`: escalating by default, invertible

**Default behavior** (`always_classify=False`): `fallback.parse(text)` — the story's own `KeywordDiscourseParser` — is tried first. If it matches, that's returned immediately; the LLM is never called. Against a small local model, every avoidable call is latency the player feels, and unambiguous input like `"accuse miss delacroix"` gains nothing from being routed through a model that might occasionally misclassify it.

**`always_classify=True`** (env: `ION_ACT_LLM_ALWAYS_CLASSIFY=true`) inverts the order: the LLM is asked *first*, for every input, including things the keyword parser would have matched instantly. This is the knob to flip once a model is capable and fast enough that giving it a real shot at nuance the keyword parser can't see is worth the round-trip — a strong cloud model, most plausibly. The keyword parser doesn't disappear in this mode; it becomes the **safety net**: if the LLM is unreachable, returns malformed JSON, names a kind outside the story's vocabulary, or scores below `confidence_threshold`, `parse()` still tries `fallback.parse(text)` before giving up. The one thing that does *not* trigger the safety net is the LLM confidently answering `"kind": "none"` — that's treated as a real, considered answer, not unreliability, so the cheap parser doesn't get to second-guess it. (`_UNAVAILABLE`, an internal sentinel, is exactly this distinction — see `llm_discourse.py`.)

Either way, the request asks for structured JSON (`json_mode=True`) with `"none"` as an explicit valid `kind` value, using `prompts.discourse` (§3) filled in with the story's actual vocabulary and valid target ids — never hardcoded. A confidence threshold biases toward under-triggering: **a wrong-but-confident act is worse than an honest miss**, since it can silently corrupt story state.

## 6. Construction-time targets, not a Protocol change

The `DiscourseParser` protocol is `parse(self, text: str) -> DiscourseAct | None` — it was never given access to `WorldState`. Rather than widen that Protocol, `LLMDiscourseParser` takes `valid_targets` as a constructor argument, snapshotted once when `--llm` wires it up (`main.py::_enable_llm`), the same way `valid_kinds` already works from `story.act_table`. Entity/location *identities* don't change mid-story, so a one-time snapshot is sufficient.

## 7. Wiring: a runtime decorator, not story content

`main.py`'s `--llm` flag calls `_enable_llm(story, content_dir)` *after* `content.load_story()` has already fully built the story. It wraps, rather than replaces, and loads prompts from the same content directory:

```python
prompts = load_prompts(content_dir)
story.narrator = LLMNarrator(config, fallback=story.narrator, prompts=prompts)
story.discourse_parser = LLMDiscourseParser(config, fallback=story.discourse_parser,
                                             valid_kinds=list(story.act_table),
                                             valid_targets=list(story.world.entities),
                                             prompts=prompts)
```

This keeps `content.py` completely unaware LLM mode exists. Both example stories work with `--llm` unmodified. If `--llm` is passed but `ION_ACT_LLM_BASE_URL`/`ION_ACT_LLM_MODEL` aren't set, `main.py` prints one clear line to stderr and continues in template/keyword mode.

## 8. Small local model vs. large cloud model: the same config, turned two ways

This is the direct answer to "how flexible is it to take advantage of a more powerful model": every knob in §2 that gates output richness or how much the system trusts the model is real config, not a hardcoded assumption baked in for one deployment shape.

```
# Small local (the default-shaped setup)
ION_ACT_LLM_BASE_URL=http://localhost:11434/v1
ION_ACT_LLM_MODEL=qwen2.5:7b
ION_ACT_LLM_CONTEXT_WINDOW=4096
ION_ACT_LLM_MAX_HISTORY_EVENTS=6
ION_ACT_LLM_MAX_WORDS=30
ION_ACT_LLM_MAX_CHARS=400
ION_ACT_LLM_ALWAYS_CLASSIFY=false        # lean on the free keyword parser first

# Large cloud
ION_ACT_LLM_BASE_URL=https://api.openai.com/v1
ION_ACT_LLM_MODEL=gpt-4o
ION_ACT_LLM_API_KEY=sk-...
ION_ACT_LLM_CONTEXT_WINDOW=128000
ION_ACT_LLM_MAX_HISTORY_EVENTS=50
ION_ACT_LLM_MAX_WORDS=80
ION_ACT_LLM_MAX_CHARS=1000
ION_ACT_LLM_ALWAYS_CLASSIFY=true         # let the model interpret everything, not just misses
```

Bumping `CONTEXT_WINDOW`/`MAX_HISTORY_EVENTS` genuinely changes what `LLMNarrator` includes (both limits are live in `_recent_history_lines`, not decorative). Bumping `MAX_WORDS`/`MAX_CHARS` genuinely changes how much the model is allowed to write and how much of it survives post-processing. `ALWAYS_CLASSIFY` genuinely changes control flow, not just a threshold — verified in `tests/test_llm_discourse.py`'s `always_classify` cases, including that a capable model's confident "none" isn't second-guessed by the cheap parser.

What does **not** scale with model size, on purpose: `LLMDiscourseParser`'s classification `temperature` (always `0.0` — low temperature is correct for classification at any model size) and the `json_mode=True` request shape itself. And what's still a real limitation, not a knob: the prompt *text* in `prompts/*.md` is static content — a more capable model doesn't automatically get a more ambitious ask (e.g. multiple phrasing options, tone metadata); that requires actually writing a richer prompt file, which is exactly why §3 made prompts editable content instead of leaving them as fixed Python strings.

## 9. Using it

```
pip install -r requirements-llm.txt

# Ollama
ION_ACT_LLM_BASE_URL=http://localhost:11434/v1 \
ION_ACT_LLM_MODEL=qwen2.5:7b \
python main.py --content content/tea_for_three --llm

# LM Studio (start its local server first; default port 1234)
ION_ACT_LLM_BASE_URL=http://localhost:1234/v1 \
ION_ACT_LLM_MODEL=your-loaded-model-name \
python main.py --content content/the_handshake --llm

# A hosted OpenAI-compatible endpoint
ION_ACT_LLM_BASE_URL=https://api.openai.com/v1 \
ION_ACT_LLM_API_KEY=sk-... \
ION_ACT_LLM_MODEL=gpt-4o \
ION_ACT_LLM_CONTEXT_WINDOW=128000 ION_ACT_LLM_ALWAYS_CLASSIFY=true \
python main.py --content content/tea_for_three --llm
```

## 10. What this doesn't do (yet)

- No live test against a real Ollama/LM Studio/cloud instance was run while building this (none was available this session) — verification is mocked at the `llm_client.chat` boundary throughout. The client is designed so pointing it at a real server is the only step needed to try it live.
- No streaming.
- `content/tea_for_three/cast.py`'s reactive rules still emit literal text (`Say`/`text=...`), not abstract intent, for Whitfield/Delacroix's *deterministic* deflect variety. `LLMNarrator` and the character persona files (§3) work fine against that today — it just narrates the `Say` event, and the persona layers on top regardless — but the fuller "agents emit intent, the narrator decides wording" architecture discussed earlier remains a separate, optional future change.
- Prompt files are per-story, not per-model — there's no mechanism yet for "use this narrator.md with a small model and a different, more ambitious one with a large model." Right now one story has one set of prompt files regardless of which model is configured.
