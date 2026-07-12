"""Phase 0 deliverable: World model can be built by hand or loaded from
YAML, mutated, and produces a readable event log."""

import textwrap

from ion_act.world import Entity, WorldState, load_entities


def test_entities_and_properties_emit_events():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))
    world.add_entity(Entity(id="teapot", type="object", location="drawing_room"))

    world.set_property("teapot", "poisoned", True)
    world.move("detective", "drawing_room")

    assert world.entity("teapot").get("poisoned") is True
    assert world.entity("detective").location == "drawing_room"

    kinds = [e.kind for e in world.events]
    assert kinds == ["property_changed", "moved"]


def test_has_event_is_scoped_to_current_turn():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="garden"))

    world.domain_action("Examine", "detective", object="sugar_bowl")
    assert world.has_event("domain_action", verb="Examine", object="sugar_bowl")
    assert not world.has_event("domain_action", verb="Accuse")

    world.advance_turn()
    # the Examine event happened last turn, so it should no longer be "live"
    assert not world.has_event("domain_action", verb="Examine", object="sugar_bowl")


def test_load_entities_from_yaml(tmp_path):
    yaml_text = textwrap.dedent(
        """
        story_values:
          tension: 0
          suspicion_delacroix: 0

        entities:
          - id: detective
            type: character
            location: garden
          - id: sugar_bowl
            type: object
            location: drawing_room
            properties:
              swapped: true
        """
    )
    path = tmp_path / "entities.yaml"
    path.write_text(yaml_text, encoding="utf-8")

    world = load_entities(path)

    assert set(world.entities) == {"detective", "sugar_bowl"}
    assert world.entity("sugar_bowl").get("swapped") is True
    assert world.story.get("tension") == 0
    assert world.story.get("suspicion_delacroix") == 0
    assert world.story.get("nonexistent_value") == 0.0  # default


def test_story_memory_apply_is_relative_delta():
    world = WorldState()
    world.story.apply({"tension": 3})
    world.story.apply({"tension": -1, "suspicion_delacroix": 1})

    assert world.story.get("tension") == 2
    assert world.story.get("suspicion_delacroix") == 1
