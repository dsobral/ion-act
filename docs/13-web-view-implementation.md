# Web View: Implementation

*What actually got built for `docs/12-web-view-design.md`'s design, on the `view-layer-expansion` branch: `Story.step()` (as `StorySession`), a Flask backend, and a minimal vanilla-JS/HTML/CSS frontend. This doc records the decisions made turning that design into code, not a restatement of the design itself.*

## 1. `Story.step()`, concretely: `ion_act/session.py`

Docs/12 §4.1 named this the riskiest, load-bearing piece: `main.py::run_story()` was a blocking `for` loop, and `HumanController.decide()` always called a blocking `input_fn()` internally. The actual fix turned out smaller than the risk assessment implied, because two facts held once re-checked against the real code:

- `_run_controllers`/`_apply_interventions`/`_resolve_one_beat` (`main.py`, now `ion_act/engine.py`) were already duck-typed against a `console`/`view_manager` argument — they only ever call `.render(actions)`. Swapping in a non-printing collector needed **zero changes to their bodies**.
- `HumanController.__init__` stores `input_fn` once and calls it unconditionally inside `decide()`. A callable object that returns a pre-loaded string (fed right before each turn) slots in with **zero changes to `HumanController`/`Controller`** either.

So `StorySession` (`ion_act/session.py`) is genuinely just plumbing: a `_TextFeeder` (a callable returning whatever was last `feed()`-ed) standing in for `input_fn`, and a `CollectingView` (a `Presentation`, `ion_act/view.py`) appending to a list instead of printing, standing in for `ConsoleView`. `start()`/`step(text)` call `ion_act.engine`'s three functions one call at a time, in exactly the order `run_story()`'s own loop already used. No new turn-ordering logic was written; the existing one was made externally steppable.

One real bug this surfaced and fixed: `run_story()` had a raw `print(story.intro)` bypassing `console.render(...)` entirely — invisible to any non-printing `Presentation`. Now routed through `console.render([ViewAction("print_line", {"text": story.intro})])`, behavior-identical for `ConsoleView`.

`ion_act/engine.py` is a new module holding `apply_discourse_act`, `resolve_one_beat`, `apply_interventions`, `run_controllers` — moved out of `main.py` (renamed, dropping their leading underscores now that two callers exist) since they're reusable engine mechanics, not console-specific. `main.py` re-exports `apply_discourse_act` so `from main import apply_discourse_act` (used by several existing tests) kept working unchanged; nothing else needed a re-export, since nothing outside `main.py` imported the other three by name.

## 2. Available-acts enumeration: `ion_act/discourse.py`

`LLMDiscourseParser._current_targets()` was promoted to a free function, `current_targets(world, player_id, location_graph, all_locations)`, with the LLM parser now delegating to it (behavior-preserving; its own tests were unaffected). A new `available_acts(story, actor_id)` builds on it, bucketing every act in `story.act_table` three ways, confirmed against `content/tea_for_three/discourse.yaml`'s real acts:

- `special == "move"` → the currently reachable locations (`go`).
- `target_kind == "entity"` → the currently co-located entities (`examine`, `accuse`, `comfort`).
- otherwise, if the act takes an argument at all (`arg is not None`) → `None`, meaning "free-text target, not enumerable" (`ask_about`).
- otherwise → `[]`, meaning "no target needed at all" (`deny`, `leave`).

**A real ambiguity surfaced building the frontend around this**: `[]` means two different things — "this act never takes a target" and "this act takes a target but none is valid this turn" (e.g. `examine` with nobody around). `available_acts()`'s three-way bucket can't distinguish them without a backend shape change, so docs/12 §3's suggestion to grey out acts with an empty target list was **not implemented** — every act stays clickable regardless, and a no-op click is caught by the existing action-legality layer (`docs/07-action-legality.md`) exactly like a typed one would be. Worth revisiting only if this ambiguity turns out to matter in practice.

## 3. Location image hint: `content.py`, `Story.location_images`

A small, independent parse (`_load_location_images`, mirroring `_load_locations`) reads an optional `image:` key per location from `entities.yaml`'s `locations:` block, populating `Story.location_images: dict[str, str]`. Empty by default; ignored entirely by `ConsoleView`. Neither example story authors any image hints yet — the frontend's placeholder fallback (a plain CSS pattern block) is what actually renders for both today.

## 4. Flask backend: `web/app.py`

Two routes only, exactly matching docs/12 §2's decision not to add a second, structured endpoint:
- `POST /session` — loads a fresh `Story`, wraps it in a `StorySession`, calls `start()`, returns the first response payload plus a new `session_id`.
- `POST /session/<id>/turn` — looks up the session, calls `step(text)`, returns the same payload shape. 404 on an unknown id, 409 if the session already ended.

Response shape: `actions` (serialized `ViewAction`s), `recent_moment` (the last of those actions, or `null` — no beat attribution, per docs/12 §0), `ended`, `available_acts`, `location`, `location_image`. Sessions are an in-memory `dict[str, StorySession]`, single-process — no persistence, no cleanup, no auth, exactly the scope docs/12 §4.5 named as real-but-mundane and out of scope.

## 5. Frontend: `web/static/{index.html,app.js,style.css}`

Vanilla JS, no build step, no framework. Implements docs/12 §1's layout (right: log + input; left: location pane over a recent-moment panel over the picker) and §2's picker (click-to-compose into the input box, never auto-submitting, never a second request path). One deliberate addition beyond the design doc: the frontend echoes the player's own typed/composed text into the log (`> go study`) before sending it — `ViewManager` never narrates the player's own actions (by design, so the console doesn't double-print what the user just typed), but a terminal naturally keeps that line visible in scrollback where a web input box, once cleared, would not. This is a client-side-only cosmetic addition; no backend change.

One design simplification from docs/12's sketch: rather than exposing `KeywordDiscourseParser.verbs`' phrase table over the API to get a "natural" display phrase per act, the frontend just derives one from the act's kind string (`ask_about` → "ask about"). Simpler, no backend coupling to parser internals, and good enough for every act in both example stories' vocabularies.

## 6. What's still exactly as docs/12 left it

Beat attribution remains unaddressed (§4.2) — the recent-moment panel is still just the last action's text, nothing more. The ambient-vs-beat-driven "source" tag (§4.3) was not built; the log doesn't visually distinguish ambient chatter from beat-driven narration yet. Session/concurrency plumbing (§4.5) is exactly the minimal in-memory version described, not hardened. §B/§C/§D of docs/06 remain untouched.

## Running it

```
pip install -r requirements-web.txt
python -m web.app --content content/tea_for_three
```
Then open `http://127.0.0.1:5000/`. `--content content/the_handshake` runs the other example story unmodified — nothing in `web/app.py` or the frontend is story-specific.
