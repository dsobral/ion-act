"""Default Narrator: deterministic Python format-strings keyed by domain
verb. Zero dependencies, always available, fully offline (doc 2 Sec. 2.4).

Templates are plain `str.format()` strings, e.g.
    "{actor} accuses {target} of poisoning the tea."
filled in with the event's actor (display name) and payload fields; any
payload value that happens to be an entity id is itself resolved to a
display name, so content authors can write `target: colonel_whitfield` in
YAML and get "Colonel Whitfield" in the rendered text for free.
"""

from __future__ import annotations

from typing import Any

from ion_act.world import Event, WorldState


class TemplateNarrator:
    def __init__(self, templates: dict[str, str] | None = None) -> None:
        self.templates: dict[str, str] = dict(templates or {})

    def register(self, verb: str, template: str) -> None:
        self.templates[verb] = template

    def realize(self, event: Event, world: WorldState) -> str | None:
        if event.kind != "domain_action":
            return None
        verb = event.payload.get("verb", "")
        actor = _display_name(event.entity_id, world)
        fields: dict[str, Any] = {
            key: _display_value(value, world) for key, value in event.payload.items()
        }
        fields["actor"] = actor

        template = self.templates.get(verb)
        if template is None:
            return f"{actor} performs {verb}." if verb else None
        try:
            return template.format(**fields)
        except (KeyError, IndexError):
            # a content gap (template references a field this event didn't
            # supply) -- degrade gracefully rather than crash the story.
            return f"{actor} performs {verb}."


def _display_name(entity_id: str | None, world: WorldState) -> str:
    if entity_id is None:
        return "Someone"
    entity = world.entities.get(entity_id)
    if entity is not None:
        return str(entity.get("name", entity_id))
    return entity_id


def _display_value(value: Any, world: WorldState) -> Any:
    if isinstance(value, str) and value in world.entities:
        return _display_name(value, world)
    return value
