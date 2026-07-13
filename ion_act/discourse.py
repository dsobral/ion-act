"""Discourse acts -- the player's range of expression.

Facade recognized ~40 discourse act types (agree, criticize, referTo, ...).
The MVP reduces this to a small closed vocabulary (doc 2 Sec. 2.4/7.3),
expandable per-story without touching the beat/agent layers.

Two tables define a story's vocabulary:
  - a verb-phrase -> act-kind table (what the player can type), consumed by
    `KeywordDiscourseParser`
  - an act-kind -> `ActSpec` table (what that act actually does to the
    world -- which domain verb it becomes, or the "move" special case for
    `go`), consumed by `main.apply_discourse_act`

Every loaded story defines its own vocabulary via a required
`discourse.yaml` (see `ion_act.content._load_discourse`) -- there is no
implicit per-story fallback; `content/tea_for_three/discourse.yaml` and
`content/the_handshake/discourse.yaml` are both explicit, independent
files. `DEFAULT_VERBS`/`DEFAULT_ACT_TABLE` below are *not* either story's
vocabulary in disguise -- they're a minimal, engine-internal placeholder
used only when something constructs a `KeywordDiscourseParser` or `Story`
by hand without going through `content.load_story()` at all (e.g. the
Phase-3 tests in tests/test_console_loop.py). Real content always
supplies its own file; this constant exists purely so ad hoc/test code
has *something* to fall back on, not because any story is coupled to it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class DiscourseAct:
    kind: str
    target: str | None = None


class DiscourseParser(Protocol):
    def parse(self, text: str) -> DiscourseAct | None: ...


@dataclass(frozen=True)
class ActSpec:
    """What a discourse act of a given `kind` does to the world.

    Either `domain_verb` is set (the act becomes
    `world.domain_action(domain_verb, player_id, **{arg: target})`), or
    `special` is set to a marker the engine handles directly -- currently
    only "move" (the `go` act, which moves the player entity instead of
    emitting a plain domain action).

    `target_kind`, if set to "entity", means this act's target must be a
    real entity currently at the player's own location -- enforced by
    `main.apply_discourse_act` (docs/07-action-legality.md), not here.
    `None` (the default) means no such check applies, which is correct
    for acts whose target is free text rather than an entity id (e.g.
    `ask_about`'s `topic`).
    """

    domain_verb: str | None = None
    arg: str | None = None
    special: str | None = None
    target_kind: str | None = None


# A minimal engine-internal placeholder vocabulary -- see the module
# docstring for why this is *not* any particular story's vocabulary.
# Longest phrases are matched first by KeywordDiscourseParser so e.g.
# "go to" wins over a bare "go".
DEFAULT_VERBS: dict[str, str] = {
    "accuse": "accuse",
    "deny": "deny",
    "ask about": "ask_about",
    "ask": "ask_about",
    "examine": "examine",
    "inspect": "examine",
    "look at": "examine",
    "look": "examine",
    "go to": "go",
    "move to": "go",
    "go": "go",
    "comfort": "comfort",
    "leave": "leave",
}

DEFAULT_ACT_TABLE: dict[str, ActSpec] = {
    "accuse": ActSpec(domain_verb="Accuse", arg="target"),
    "deny": ActSpec(domain_verb="Deny"),
    "ask_about": ActSpec(domain_verb="AskAbout", arg="topic"),
    "examine": ActSpec(domain_verb="Examine", arg="object"),
    "go": ActSpec(special="move"),
    "comfort": ActSpec(domain_verb="Comfort", arg="target"),
    "leave": ActSpec(domain_verb="Leave"),
}

_FILLERS = ("the ", "about ", "at ", "to ")


class KeywordDiscourseParser:
    """Default, deterministic parser. Matches a leading verb keyword and
    treats the remainder of the line as the target/topic. No dependencies,
    no network -- this is what makes the engine playable with zero LLM
    involvement (doc 2 Sec. 2.4).

    `verbs` is a story's own phrase -> kind table (loaded from its
    discourse.yaml by `ion_act.content._load_discourse`); omit it only for
    ad hoc/test construction, where it falls back to the minimal
    placeholder `DEFAULT_VERBS` (see module docstring) -- never used for
    actual loaded content.
    """

    def __init__(self, verbs: dict[str, str] | None = None) -> None:
        self.verbs: dict[str, str] = dict(verbs) if verbs is not None else dict(DEFAULT_VERBS)

    def parse(self, text: str) -> DiscourseAct | None:
        normalized = " ".join(text.strip().lower().split())
        if not normalized:
            return None

        for verb in sorted(self.verbs, key=len, reverse=True):
            kind = self.verbs[verb]
            if normalized == verb:
                return DiscourseAct(kind=kind, target=None)
            prefix = verb + " "
            if normalized.startswith(prefix):
                target = _normalize_target(normalized[len(prefix):])
                return DiscourseAct(kind=kind, target=target or None)

        return None


def _normalize_target(text: str) -> str:
    text = text.strip()
    changed = True
    while changed:
        changed = False
        for filler in _FILLERS:
            if text.startswith(filler):
                text = text[len(filler):]
                changed = True
    return text.strip().replace(" ", "_")
