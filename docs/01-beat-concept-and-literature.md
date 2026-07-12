# The Beat Concept: From Façade to ION-Act to Today

*A synthesis of `Sobral_MSC.pdf` (Sobral, 2006), `other_papers/mateas-gdc2003.pdf` (Mateas & Stern, 2003), `other_papers/CMU-CS-02-206.pdf` (Mateas, 2002 PhD thesis), and the literature that followed.*

## 1. Why the beat exists: the narrative paradox

Every source in this project starts from the same tension. Sobral calls it the **narrative paradox** (and, in the pedagogical/VICTEC context, the **edutainment paradox**): authors want a coherent, purposeful experience; users want freedom; the more freedom you give, the harder it is to guarantee coherence, and vice versa. Mateas frames the identical problem as a balance between **material affordances** (what the player can actually do) and **formal affordances** (what the player understands they can/should do) — his replacement for the vaguer word "interactivity" is **agency**.

The historical answer, traced through both documents, has three broad shapes:

1. **Plot-first / plan-based** (Galyean, Young/Mimesis, Weyhrauch/Moe): the system holds a plan or a scored space of futures and steers the player back onto it.
2. **Character-first / simulation** (Cavazza, Tale-Spin-style systems): autonomous characters generate action; narrative is supposed to *emerge*. Usually produces coherent local behavior but no dramatic shape.
3. **The beat**: a middle layer that is neither a whole plot nor a raw simulation — a small, locally-authored, resequenceable chunk that fuses "what the characters are motivated to do right now" with "what the plot needs right now." This is Façade's central architectural bet, and it's what Sobral adopted wholesale into ION-Act.

## 2. The beat, formally (Façade / Mateas 2002, Ch. 3 & 8)

### 2.1 Definition

> "In the theory of dramatic writing, beats are the smallest unit of dramatic action, consisting of a short dialog exchange or small amount of physical action. Any activity below the level of the beat is not associated with value change." — Mateas, quoted in Sobral §2.2.1

A beat is not a scripted scene and not a single line of dialogue — it's the smallest chunk of interaction that *changes a story value* (tension, an affinity score, a piece of revealed information). Beats are **architectural entities**: they bundle both the *procedural* knowledge needed to perform the beat (ABL behaviors) and the *declarative* knowledge needed to sequence it (preconditions/effects). This dual nature — "little machine" + "story piece" — is the crux of why beats generalized so well outside Façade.

### 2.2 The beat definition language

From Ch. 8 of Mateas' thesis, a beat has:

| Field | Meaning |
|---|---|
| `precondition {<wme test>}` | Must hold for the beat to be a selection candidate. Multiple allowed. |
| `priority <float>` / `priority_test <int> {<test>}` | Beats compete only within the highest-priority tier of satisfied candidates. |
| `weight <float>` / `weight_test <float> {<test>}` | Multiplies selection probability once scored. |
| `effects <story value changes>` | Declares how much this beat moves named story values (absolute or `inc`/`dec`), used for scoring against the target arc. |
| `init_action` / `select_action` / `succeed_action` / `abort_action` | Java code hooks run at each stage of the beat's lifecycle. |
| beat-scope variables | Persist across selection cycles; bound in a fixed order (init → precondition → priority test → weight test → select → succeed/abort). |

Beats can be **polyvalent**: their effects are an *or-ed* list of possible and-ed outcomes, because what actually happens during a beat (and thus its effect on story value) depends on how the player reacts.

### 2.3 The beat sequencer (the "drama manager")

A sequencing decision fires whenever the current beat terminates (succeeds or aborts). The algorithm, verbatim from Ch. 8:

1. Run `init_action` on every unused beat.
2. Evaluate preconditions → set `Satisfied`.
3. Evaluate priority tests on `Satisfied` → keep only the highest tier → `HighestPriority`.
4. **Score** each beat in `HighestPriority` against the desired story-value arc → `ScoredHighestPriority`.
5. Apply weight tests (multiply score by weight) → `WeightedScoredHighestPriority`.
6. **Weighted random draw** from that set. The chosen beat is sequenced next.

Scoring (step 4) compares a beat's declared `effects` (`deltaXbeat`) to the *slope needed right now* to get back on the target arc:

```
slope(n+1) = (X_avg − X_n) / (beat_max − n)
score(beat) = 1 / e^|slope(n+1) − deltaXbeat|
```

The target arc is redrawn after every beat from the *current* value toward the *average* target (not toward the original ideal-line value) — a deliberate choice to avoid "spiky" overcorrection while still tracking a roughly Aristotelian tension curve (rising action → climax). The system tracks cumulative RMS error against the ideal arc; a growing error or an empty candidate set is treated as **authoring signal** ("you don't have enough beats to cover this part of the story"), not a runtime failure to hide.

Two numbers make the design's stakes concrete: Façade shipped with **~200 beats**, a typical playthrough uses **~18**, a typical beat contains **~6 beat goals** drawn from **10 local + 30+ global** options — by the authors' own estimate, "thousands" of distinct possible beat orderings, requiring **two person-years of authoring** for a 20-minute, 6-7-playthrough experience. This ratio (huge authorial cost per minute of guaranteed-coherent content) is the single most important practical fact carried into every successor system, including the one proposed in document 2.

### 2.4 Local vs. global agency, and the beat's internal shape

Mateas splits agency into:
- **Local agency** — the player types something, a character visibly reacts *now*. Handled inside the beat by **interaction handlers**: NLP resolves player text/gesture into a **discourse act** (~40 types: agree, disagree, criticize, flirt, referTo\<topic\>, hug, ...), a beat-specific or global **context** (a Jess rule set) proposes a reaction, and the beat inserts it as a high-priority sub-goal (a *mix-in*, mid-beat, or a *transition-out*, if it resolves the beat).
- **Global agency** — does what the player did three beats ago still shape the story now? That's the sequencer's job, not any single beat's.

Internally, a beat is organized into 5 idiomatic **beat goal** types, executed as ABL behaviors: `transition-in` (characters signal intent) → `body` (pose the dramatic question) → `local/global mix-in` (react to the player without resolving) → `wait-with-timeout` → `transition-out` (final reaction, resolves the beat). Each beat goal typically subgoals a *joint* pair of parallel behaviors (one per character) covering staging, dialogue, gaze, gesture, facial expression and emphasis timing simultaneously — this is what ABL (A Behavior Language, Façade's character-authoring language, built on Hap) exists to make tractable: multi-threaded, prioritized, joint behavior authoring with success/failure propagation through an Active Behavior Tree.

### 2.5 What Façade's own authors flagged as weaknesses

Directly relevant to any reimplementation plan: NLU false positives/non-understanding (mitigated by permissive templates + graceful deflection, never an error message), **authorial labor** as the dominant bottleneck (not sequencing sophistication — "the beat management bottleneck was not in the sophistication of the beat management logic, but rather in authoring enough beats"), steep authorial complexity of ABL itself, an open question about whether critical-mass content was ever reached, and an explicit non-goal of scaling beyond an intimate 1-player/2-character setting.

## 3. ION-Act: Sobral's adaptation (thesis Ch. 3–4)

Sobral keeps Mateas' beat almost unchanged in spirit but simplifies and generalizes it for a different production context (a multidisciplinary, partly non-technical team building educational content, not two expert author-programmers building one drama).

### 3.1 The act / scene / beat hierarchy

- **Act** — most abstract, a fixed macro-sequence of scenes (own "meta-scene" idea below softens this).
- **Scene** — a namespace of facts + a pattern of beats; ends when a beat pattern is satisfied.
- **Beat** — "the essential granule with which everything can be built upon" (Sobral's own closing words in the Conclusions chapter) — detects a *pattern of narrative events*, not just one action; e.g. a "psychological violence" beat can fire on a *sequence* of otherwise-innocuous exclusion events, not a single act.

Sobral is explicit that this three-level hierarchy is a **convenience default**, not a formal requirement — "this does not prevent the development of other particular hierarchies." What's load-bearing is the beat itself and the layering principle, not the exact tree depth.

### 3.2 The two-language separation (the thesis's own core contribution)

The most consistently repeated argument across all four chapters: **the character/domain action language must be kept separate from the view-action (presentation) language.**

- **Domain language**: entities, character action verbs (`SpeechAct`, `Hit`, `Cry`, `Kick`, `MoveTo`, `Pick`, `Push`...), defined per-application by domain experts.
- **View-action language**: presentation-medium primitives (`play animation`, `play sound`, `move object`, `zoom camera`, or in a text medium, `print_line`/`describe`). A **View Manager** agent translates domain events into view-actions; different View Manager implementations (Sobral built both a Java-applet web engine and a native C# 3D engine against the *same* domain language) can be swapped without touching narrative logic.

Sobral calls this out as costing AESOP (a contemporary edutainment authoring tool) real flexibility: AESOP's character verbs were *Speak/Gesture/Move* — literally the 2D cartoon engine's primitives leaking into the domain model. ION-Act's insistence on the split is presented as the fix.

### 3.3 Agent architecture (the ION Framework)

- **World Model**: entities + properties, the shared ontology/"language" all agents communicate through.
- **Agent**: an entity with a Mind, connected via sensors/effectors; can be a local (in-process Java) agent or a **remote agent** (any language, XML message passing over the network) — deliberately done so character-control research (e.g. emotion models) stays decoupled from the narrative engine.
- **Narrative Manager**: a special agent holding the plot; authored in **Jess** (a Java CLIPS-like forward-chaining rule engine) — beats are literally Jess rules, acts/scenes are Jess namespaces to avoid cross-scene rule/fact collisions.
- **Effector synchronization**: an effector (e.g. `TalkTo`) isn't "done" in narrative time until every agent that needs to see its visualization (View Manager included) has finished displaying it — this is how virtual time and wall-clock presentation time are kept consistent, and how joint behaviors become possible without a global lockstep clock.
- **View**: itself just another agent, mediating both output (visualization) and input (user actions → domain events).

### 3.4 What VICTEC (Ch. 4) actually taught, and why it matters for the plan

VICTEC built three successive prototypes:
1. **The trailer** — pure fixed script of view-actions (2D storyboard-driven), used to validate visual/domain requirements with real children before committing to interactivity. Explicitly *not* interactive; a design tool, not a shipping mode.
2. **The scripted prototype** — a "stage manager" plus branch points chosen from a small fixed menu (free text was deliberately excluded after Wizard-of-Oz testing showed it was unnecessary and risky). Worked pedagogically, was received well, but: *"clearly demonstrated the fragility of purely scripted systems"* — too few authored combinations meant children's choices frequently didn't correspond to a meaningfully different outcome.
3. **The complete system** — autonomous Bully/Victim character agents (each only needing to understand `Start`/`Stop` plus the domain language) dropped into the *same* narrative structure. This validated the domain-language separation (character agents were swappable without touching the Jess narrative rules) but also reproduced **Sengers' "schizophrenic behavior"** failure mode — autonomous characters drifting into repetitive, narratively-meaningless behavior over longer runs, requiring the narrative layer to be able to *dynamically re-tighten* its level of control (script-level intervention) when that happens.

Sobral's own proposed mitigation, introduced late in Ch. 4 and easy to miss on a first read: the **meta-scene** — an abstract scene template that gets instantiated with different initial facts (e.g., "same encounter, but start without the Bully present" → a definite non-bullying instance). This is functionally a *parameterized beat/scene*, i.e. a storylet with typed slots — a genuinely forward-looking idea, arguably closer to modern storylet/abstract-act systems (§5 below) than to Façade's fixed, individually-hand-authored beats.

## 4. The other paradigm in the room: Weyhrauch's Moe and search-based drama management

Sobral's Ch. 2.2.1 covers this in parallel with Façade, and it matters for document 2 because the user chose a demo domain from this lineage.

Peter Weyhrauch's **Moe** (PhD thesis, CMU-CS-97-109, "Guiding Interactive Drama," 1997 — also cited by Sobral as the direct ancestor of Façade's own drama manager) treats narrative guidance as **adversary search where both sides want the player to win**: the system models an abstract quality/aesthetic evaluation function over sequences of *plot points*, projects possible future worlds from the current state, and only intervenes (a "MOE MOVE") when a player action threatens to derail the story off a high-quality trajectory. Because it discovered exploitable symmetries in its evaluation function, Weyhrauch could **memoize the entire search into an offline-computed lookup table**, so the online system was pure table lookup.

To make full-depth memoized search computationally tractable at all, Weyhrauch tested this on a *deliberately shrunk* domain: **"Tea for Three,"** his own simplified version of Infocom's 1982 interactive-fiction murder mystery **Deadline** (Marc Blank) — a detective investigating the apparent suicide (possible murder) of industrialist Marshall Robner at a Connecticut estate, six free-willed suspects, a 12-hour in-fiction time limit. Weyhrauch's cut-down version was small enough that the *entire* search tree collapsed into a table of **~2.7 million nodes**, and reported strikingly good results — mean story quality around the **97th percentile** of unmanaged play using a depth-1 sampling search (SAS+), nearly matching the full memoized search's 99th percentile.

This is a genuinely different mechanism from Façade's beat scoring:

| | Façade beats | Weyhrauch/Moe SBDM |
|---|---|---|
| Unit | Locally-scored beat (precondition+weight+priority) | Plot point in a globally-searched space |
| Decision rule | Greedy local scoring vs. a target *value arc*, weighted random draw | Projective search (exhaustive or sampled) vs. a global evaluation function |
| Intervention style | Select the next whole beat | Fine-grained "DM actions" on individual plot points: **temporary/permanent deniers** (block an action, possibly reversibly) and **causers** (make something happen) |
| Scales by | Adding more beats (linear authoring cost, ~2 person-years for 200 beats) | Search-space size (exponential; later work — Nelson & Mateas' *Anchorhead* SBDM follow-up, 2005 — found Weyhrauch's 97th-percentile result did **not** generalize to a larger story: memoized search blew up past feasible table size, and sampling search only reached the ~64th percentile) |

The follow-up result matters for planning purposes: **SBDM's own inventors' successors found it doesn't scale gracefully**, which is exactly the finding that makes the beat's *local, additive, linearly-authorable* structure the more durable engineering choice for an MVP, even though "Tea for Three" (small, closed, enumerable) is a genuinely good shape for a first demo *content set* regardless of which sequencing algorithm sits underneath it.

## 5. What happened after 2006

### 5.1 Comme il Faut / Prom Week (McCoy, Mateas, Wardrip-Fruin; DAC 2009, FDG 2011)

Mateas' own next step past hand-authored Façade beats: **social physics**. Rather than an author hand-writing every beat, **Comme il Faut** is a rule system defining *social games* (asking someone out, gossiping, backstabbing) as generative structures over character relationship state (status, romantic interest, like/dislike per social-network edge). **Prom Week** is the shipped game built on it: instead of ~200 hand-authored beats, the *combinatorics of the relationship graph* generate the beat-equivalents at runtime. This directly answers Façade's own stated bottleneck (authorial labor, not sequencing sophistication) by moving authored content up a level of abstraction — author *rules that generate situations*, not situations themselves.

### 5.2 Versu / Praxis (Richard Evans & Emily Short, ~2011–2014)

A commercial attempt at the same generalization: **Praxis**, a language for "social practices" — reusable, parameterized templates of multi-character interaction (very close in shape to Sobral's meta-scene) — driven by a detailed, queryable world-state model. Widely regarded as ABL's/beat's spiritual successor for *authorable* social simulation; shut down after an acquisition (Linden Lab, 2014) rather than for technical reasons, but its core "practices as reusable, precondition-gated interaction templates" idea persisted directly into commercial narrative tooling (below).

### 5.3 Storylets & saliency (Yarn Spinner 3, and the broader "storylet" tradition going back to Failbetter Games' *StoryNexus*)

The production-game-dev descendant of the same core idea, stripped to its essentials and made ergonomic: a **storylet** is a chunk of content (a node/line/fragment) gated by a **precondition** and ranked by a **saliency** score; a saliency *strategy* (pluggable) picks the most relevant storylet given current game state. This is architecturally almost identical to Façade's precondition+weight+priority scoring — minus the story-value-arc scoring machinery — and it's a genuinely useful reference for an MVP's *data format and selection API*, since it's been battle-tested in shipped commercial games (*Night in the Woods*, *A Short Hike*, *DREDGE*).

### 5.4 A 2025 formal unification

**"Modeling Interactive Narrative Systems: A Formal Approach"** (arXiv:2508.05653, 2025) retroactively formalizes exactly the space this document has been walking through: beats as precondition→effect state transformers, drama managers as decision systems over narrative state, and a three-way taxonomy — **plan-based** (Young/Mimesis, Weyhrauch/Moe lineage), **graph-based** (explicit branching, storylets), **experience-management** (optimizing a player-experience metric, closest to Façade's story-value-arc scoring). The useful takeaway: two decades on, the field's *formal* consensus still maps cleanly onto the Façade/ION-Act model — nothing since has replaced the core precondition/effect/local-scoring pattern, only extended who or what authors the content that fills it in.

### 5.5 LLM-native systems (2023–2025)

The newest wave keeps the same structured "plot layer / free generation layer" split, but fills the *generation* side with an LLM instead of pre-recorded audio/animation, and increasingly the *authoring* side too:

- **StoryVerse** (2024) — writers author **"abstract acts"**: high-level dramatic goals with preconditions and variable placeholders (functionally: a beat, minus hand-written dialogue). An **Act Director** LLM instantiates the next abstract act into concrete character actions given world state, prior acts, and the output of a separate LLM-driven **Character Simulator**. Structurally this is Façade's beat sequencer with an LLM standing in for both the ABL behavior author and part of the sequencing judgment.
- **Drama Llama** (2025) — LLM-powered **storylets**: LLM used to help author/select/fill storylet content dynamically rather than purely by hand.
- **IBSEN** (ACL 2024) — a **director agent** (LLM) holds the plot outline and reschedules it in response to player participation, while separate **actor agents** (LLM) roleplay characters — an explicit director/actor split that mirrors the Narrative Manager / Character Agent split in ION-Act almost exactly, just with LLM agents standing in for the Jess rule engine and the character control system respectively.
- **Open-Theatre** (2025) — an open-source toolkit consolidating these patterns for reuse, evidence the pattern has stabilized enough to be tooled rather than reinvented per paper.
- Underlying all of this: **Generative Agents** (Park et al., 2023, "interactive simulacra of human behavior") established the now-standard recipe for individual LLM-driven characters (memory stream + reflection + planning) that the drama-level systems above build their Character Simulators on top of.

## 6. What this means for a reimplementation (bridge to document 2)

Three findings recur across every generation from 1997 to 2025, and they are the design constraints carried into the implementation plan:

1. **Keep a structured, locally-scored plot layer distinct from free-form content generation**, whatever generates the content (a human author, Comme il Faut's social rules, or an LLM). Every system that dropped this split (pure simulation à la Tale-Spin) produced narratively weak results; every system that kept it — including the newest LLM-native ones — remained tractable to author and debug.
2. **Authorial cost, not sequencing sophistication, is the perennial bottleneck.** Façade's own authors said so explicitly; it's the direct motivation behind Comme il Faut, Praxis, storylets, and now LLM-assisted beat authoring. A reimplementation should treat "how cheap is it to add one more beat" as a first-order design metric, not an afterthought.
3. **Small, closed demo domains (Tea for Three, VICTEC's trailer) are a legitimate and historically well-precedented way to validate a drama-management mechanism before scaling content.** This directly motivates the MVP scope in document 2.

Document 2 (`02-implementation-plan.md`) turns these three findings, plus the local-scoring beat algorithm in §2.3 and the domain/view-language split in §3.2, into a concrete, phased, text-console MVP plan.
