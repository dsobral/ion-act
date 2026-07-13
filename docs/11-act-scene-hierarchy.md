# Addendum: Should the Act/Scene Hierarchy Actually Be Implemented?

*Prompted by a direct question during design discussion: is Sobral's act → scene → beat hierarchy a genuine contribution, or an authorial gimmick this project doesn't need? `docs/01-beat-concept-and-literature.md` §3.1 already documents what the hierarchy *is* (including Sobral's own caveat that it's "a convenience default, not a formal requirement," and the meta-scene concept). This doc captures the follow-up analysis that was missing: whether *this* codebase should build it, and under what conditions that answer would change. That reasoning didn't exist anywhere until now — worth persisting rather than letting it evaporate at the end of a conversation.*

## 1. What the hierarchy would actually buy you

Three real things, not decoration (`docs/01` §3.1): (a) scoping which beats are even *candidates* at a given moment, so a story's whole beat pool isn't searched every turn; (b) the "meta-scene" idea — reusable, parameterized scene templates re-instantiable at multiple points, a direct response to Façade's own stated authorial-cost problem (~200 beats, 2 person-years for a 20-minute experience); (c) scene transitions as their own first-class, authorable narrative moment, rather than something that has to emerge implicitly from individual beat preconditions.

## 2. Why it isn't needed at this project's current scale — and this is evidenced, not asserted

Everything the hierarchy would provide, `ion_act` already gets more cheaply through mechanisms that exist for other reasons, in the actual shipped content:

- **Location-scoping.** A beat's own precondition already does this (`content/tea_for_three/beats.yaml`'s `"at('detective', 'study') and ..."`) — no containment construct needed.
- **Sequencing/transition constraints.** `Beat.must_follow`/`must_follow_location` (`ion_act/beats.py`) already give a per-beat "only a candidate right after that one" mechanism — lighter than a containment hierarchy, and already load-bearing (`b_delacroix_confesses`'s `must_follow: b_delacroix_confronted`).
- **"Is this the main plot moment or something ambient?"** Already covered by priority tiers (1000/500/100/0 in Tea for Three's own documented scheme, `docs/02` §7.4/7.5).
- **The performance/search-space argument for scoping candidates.** At 12-15 beats, `BeatSequencer.next_beat()` evaluates the whole pool in microseconds. There's no computational pressure the way there was at Façade's ~200-beat scale — the scoping problem the hierarchy solves doesn't exist yet at this size.
- **The reuse motivation.** Only pays off once a story has enough *repeated* narrative shapes to amortize a templating mechanism's cost. Tea for Three and The Handshake, at a dozen beats each, generate zero reuse pressure.

Building the hierarchy now would add real authorial and engine overhead to solve a problem this project doesn't have — the same discipline `docs/08-formal-logic-for-beats.md` already applied to "should the beat layer use a formal logic system": don't adopt heavier machinery than the current scale demands, but name the threshold honestly rather than dismissing the idea outright.

## 3. The threshold where this answer would flip

A story with enough beats — instinct says somewhere past 40-60 — spanning clearly distinct narrative movements, *and* enough repeated shapes across those movements (e.g. a "confrontation" pattern reused for three different suspects) that hand-duplicating near-identical beat clusters becomes real authoring pain, not a style preference. At that point, holding the whole flat precondition-space in one's head to reason about "could this other beat also fire right now" — the same authoring-signal philosophy `tools/verify_story.py` (`docs/09-static-verification.md`) already exists to help with at a smaller scale — genuinely gets harder, and a scoping mechanism starts paying for itself.

## 4. If that threshold is ever hit: a cheaper first step than the full hierarchy

Consistent with this project's recurring bias (`reachable()`, `arc_drift()`/`stalled()`, `docs/07`/`docs/10` — reuse the existing precondition mini-language with one small helper, rather than inventing new machinery): a plain `scene` story value, checked in ordinary preconditions (`story('scene') == 'confrontation'`), set via ordinary beat `effects` — no new engine construct, no new authoring surface, just a convention. This gets most of the scoping benefit before a real containment hierarchy (with its own `.yaml` shape, its own loader logic, its own interaction with `must_follow`) would be justified. Worth trying first, and worth being honest that it might turn out to be *sufficient*, never actually requiring the full hierarchy at all.

## 5. Bottom line

Not a gimmick — it's a genuine response to a real authorial-cost problem Façade's own history documents. But it's also not yet earned here, and shouldn't be built preemptively. The right trigger is observed authoring pain at real scale, not the mere existence of the idea in the source material this project draws from.
