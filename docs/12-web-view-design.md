# Web View: Concrete Layout and Design

*A concrete follow-on to `docs/06-view-layer-expansion.md` §A (the Web page target), prompted by the user specifying an actual layout: a right-hand scrolling log with input, and a left-hand pane split into a current-location display and a "recent moment" panel, plus a point-and-click action/target picker. Docs/06 §A sketched the backend shape only; this doc works out the UI itself and, more importantly, is honest about what's genuinely hard or risks breaking the domain/view separation this whole project is built around. Documentation only — no code in this pass.*

## 0. Scope note

Per explicit direction: the "recent moment" panel does **not** name or expose which `Beat` produced an action. It just mirrors the action text that already exists (`print_line`/`describe_location` payloads) — a highlighted echo of "what just happened," not a beat label. This removes any need for beat-id attribution, a new authoring field, or a decision about whether showing the engine's internal mechanism to the player breaks immersion. That question is named in §4 as deliberately not addressed here, not solved.

## 1. Layout, concretely

Two-column page.

**Right column** — the log: an append-only scrollback of every `print_line`/`describe_location` text produced so far (including ambient NPC chatter — nothing is filtered out), plus a persistent input box at the bottom. The input box is enabled only while the engine is actually waiting on the player (i.e. between turns); it's disabled/greyed both while a turn is being resolved server-side and permanently once `end_story` arrives.

**Left column, split top/bottom:**
- **Top** — current location: name, an image (see the fallback rule below), and the location's prose description (`Story.location_descriptions`).
- **Bottom** — the "recent moment" panel: simply the most recent turn's action text, restated/highlighted so a player doesn't have to scroll the log to see what just happened.

**Fallback rule for the location image** (required, not optional): if a location has no authored `image` hint, render a generic placeholder graphic or a plain color block, never a broken image or blank space. Every story must render correctly on day one, including both existing stories, which will author no image hints at all initially.

## 2. The action/target picker — the one decision that resolves most of the risk

The picker does **not** get its own structured backend endpoint (e.g. `POST /act {"act": "go", "target": "study"}`). Instead, it's a client-side convenience that composes plain text into the same input box already wired to the single `POST /session/{id}/turn {"text": ...}` endpoint — mirroring what `KeywordDiscourseParser` already does internally (phrase + target → one string). Clicking "go" then "study" fills the input with `"go study"` rather than submitting it immediately, so the player can see and edit the composed command before sending.

This buys two things:
- The backend never needs a second code path for structured actions that could drift from the real discourse parser's behavior (`Story.discourse_parser`, `story.act_table`) — there is exactly one way an action reaches the engine, regardless of whether it was typed or clicked.
- Free text stays available *simultaneously* with the picker, not as a fallback mode the player has to switch into. This matters concretely for `ask_about`, whose target is a free-text topic and can never be a button list (§4.4).

**Populating the picker:**
- The act list comes from `Story.act_table` — never hardcoded per story, exactly like every other view-facing surface in this engine.
- The target list per selected act reuses the same logic `LLMDiscourseParser._current_targets()` (`ion_act/llm_discourse.py`) already computes each turn — reachable locations (from `story.location_graph`, gates evaluated live) for `go`, and co-located entities (`world.entities_at(current)`) for any act with `target_kind == "entity"`. This logic should be extracted into one shared helper both the LLM parser and this new endpoint call, rather than duplicated a second time.
- Acts with `target_kind is None` and no `special: move` — i.e. `ask_about` — get no target-button list at all. Free-text-only, and that's named explicitly in §4 as a permanent property of this design, not a bug to fix later.

## 3. Interactivity improvements

- **Grey out or omit acts with an empty target list** for the current turn (e.g. `accuse` when nobody is co-located) — computed from the same per-turn target data the picker already needs, no extra backend work.
- **Distinguish ambient/background lines from beat-driven ones in the main log** (muted color or italics), once a source tag exists on events (§4.3) — a small, optional extension, not required for this design to work.
- **Fade-in or brief highlight animation** on the recent-moment panel each time it updates, so a player notices without having to re-read the scrollback.
- **A turn/pacing indicator**, using `story.max_turns` and `world.turn` — both already tracked, currently unused by `ConsoleView`.
- **`end_story` handling**: disable the input box and show an ending banner, a direct port of `ConsoleView`'s existing `end_story` branch, not new design.

## 4. What's genuinely hard, named honestly

1. **`Story.step()` is the load-bearing prerequisite, and the riskiest piece of work.** Today there is no `Story.step()`/`Story.start()` — `main.py::run_story()` is a single blocking `for` loop, and `HumanController` calls a blocking `input_fn()` directly inside it. A web backend needs the opposite shape: hand in this turn's text, get back this turn's `ViewAction`s, return control immediately. Building that means turning the blocking loop into an externally-drivable step function while preserving the exact turn order that's already tested (`_run_controllers` — human first, then autonomous — → `_apply_interventions` → `_resolve_one_beat`, proven in `tests/test_agent_autonomy_e2e.py`). Any web UI, including this one, inherits whatever bugs land here — this is the single piece of groundwork every other item in this doc assumes exists.

2. **Deliberately deferred: tagging events with "which beat caused this."** Per §0, the recent-moment panel was explicitly scoped down to not need this, so this doc names the gap without proposing to close it: neither `ViewAction` nor `Event` carries a beat id, an actor id, or an ambient/beat-driven flag anywhere today. Worth stating why leaving it alone is the right call, not just a convenient deferral: a raw beat id like `b_delacroix_confesses` is an authorial/debug string that was never meant to be player-facing, and surfacing it risks the same fourth-wall break that got the original Beat-shaped intervention design rejected during this project's own history (`docs/10-agent-autonomy-and-narrative-intervention.md`). Scoping the panel to plain action text sidesteps that whole design question rather than answering it.

3. **A "source" tag (ambient vs. beat-driven) is a real but now-optional nicety, not a requirement.** It would only ever be needed for §3's muted-styling suggestion in the main log — nothing in this design's core functionality (picker, panel, layout) depends on it. Downgraded from "must build" (as an earlier draft of this analysis assumed) to "cheap to add later, whenever someone wants the log styling."

4. **`ask_about`'s free-text topic can never be button-enumerated, and that's fundamental, not a gap this design closes.** This recurs across every non-text medium docs/06 considered (§C's VN, §D's game engine both hit the same wall harder, since menu-first UIs traditionally have no keyboard fallback at all). Worth stating plainly here too: the web target is actually the *easiest* of the four precisely because it can keep a real text box present at all times alongside the picker, rather than needing to solve open-vocabulary target enumeration to have any input path at all.

5. **Session/concurrency plumbing is real cost but not a narrative-generalization risk.** A per-session, in-memory `Story` (docs/06 §A's original recommendation), cleanup of abandoned sessions, and the absence of any auth are ordinary web-engineering concerns — distinguished deliberately from items 1 and 4 above, which are the two that actually touch the domain/view boundary this project cares about.

6. **The location `image` hint is placeholder-only in this design.** A new optional `image:` key on `entities.yaml`'s `locations:` block (ignored by `ConsoleView` and any other medium that doesn't care about it) — the same additive-hint pattern docs/06 §0 already proposed for character portraits. No real art is produced or scoped here, consistent with docs/06's existing stance on assets for §C/§D.

## 5. Revised concrete request/response sketch

Supersedes docs/06 §A's original sketch by incorporating §2's picker decision (no new endpoint) and confirming no beat/source field is included (§4.2):

```
POST /session/abc123/turn   {"text": "go study"}
→ 200 OK
{
  "actions": [
    {"kind": "describe_location", "payload": {"location": "study", "text": "A cramped room lined with ledgers..."}},
    {"kind": "print_line", "payload": {"text": "A door creaks open somewhere in the house."}}
  ],
  "recent_moment": {"kind": "print_line", "text": "A door creaks open somewhere in the house."},
  "available_acts": {"go": ["drawing_room"], "examine": ["ledger"], "ask_about": null},
  "ended": false
}
```

`recent_moment` is nothing more than the last action from that same turn's `actions` list — a convenience echo of data already being returned, not a new backend concept. (If `describe_location` should stay reserved for the top panel only, `recent_moment` would instead pick the last `print_line`-shaped entry — a small rendering choice, not a design fork.)

## 6. Explicit non-goals for this doc

No code is written in this pass. No backend framework choice is made beyond what docs/06 §A already suggested (Flask/FastAPI, unchanged). No real art or image assets are produced. §B (Web+Inform), §C (Ren'Py-style VN), and §D (game engine) are untouched — their own open questions stand as docs/06 already left them.
