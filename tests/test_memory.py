"""Tier-2 memory: AgentMemory's query API, the sensor policies, and
Cast.witness_turn's event distribution (docs/03-memory-model.md)."""

from ion_act.agents import Cast, CharacterAgent
from ion_act.memory import AgentMemory, omniscient_sensor, same_location_sensor
from ion_act.world import Entity, WorldState


def test_agent_memory_recall_filters_by_verb_and_payload():
    memory = AgentMemory()
    memory.remember(_domain_event("Say", "colonel_whitfield", text="a", mood="calm"))
    memory.remember(_domain_event("Say", "colonel_whitfield", text="b", mood="irritated"))
    memory.remember(_domain_event("Examine", "colonel_whitfield", object="sugar_bowl"))

    assert len(memory.recall("Say")) == 2
    assert len(memory.recall("Say", mood="irritated")) == 1
    assert memory.recall("Say", mood="irritated")[0].payload["text"] == "b"
    assert len(memory.recall("Accuse")) == 0


def test_agent_memory_count_and_last():
    memory = AgentMemory()
    assert memory.count("Say") == 0
    assert memory.last("Say") is None

    memory.remember(_domain_event("Say", "x", text="first"))
    memory.remember(_domain_event("Say", "x", text="second"))

    assert memory.count("Say") == 2
    assert memory.last("Say").payload["text"] == "second"


def test_agent_memory_ignores_non_domain_action_events():
    memory = AgentMemory()
    memory.remember(_domain_event("Say", "x", text="hi"))
    memory.events.append(_bookkeeping_event())  # a beat_start-style event

    assert memory.count() == 1  # only the domain_action counts toward recall/count


def test_same_location_sensor_perceives_only_co_located_actors():
    world = WorldState()
    world.add_entity(Entity(id="whitfield", type="character", location="drawing_room"))
    world.add_entity(Entity(id="delacroix", type="character", location="study"))

    sensor = same_location_sensor("whitfield")
    event_in_drawing_room = _domain_event("Say", "whitfield", text="hi")

    assert sensor(event_in_drawing_room, world) is True  # co-located with self
    event_from_study = _domain_event("Say", "delacroix", text="hi")
    assert sensor(event_from_study, world) is False  # different room


def test_same_location_sensor_perceives_a_co_located_third_party():
    world = WorldState()
    world.add_entity(Entity(id="whitfield", type="character", location="drawing_room"))
    world.add_entity(Entity(id="detective", type="character", location="drawing_room"))

    sensor = same_location_sensor("whitfield")
    event = _domain_event("Accuse", "detective", target="whitfield")

    assert sensor(event, world) is True


def test_omniscient_sensor_perceives_everything_regardless_of_location():
    world = WorldState()
    world.add_entity(Entity(id="someone", type="character", location="study"))

    sensor = omniscient_sensor()
    event = _domain_event("Say", "someone", text="hi")

    assert sensor(event, world) is True


def test_cast_witness_turn_scopes_memory_by_location():
    world = WorldState()
    world.add_entity(Entity(id="whitfield", type="character", location="drawing_room"))
    world.add_entity(Entity(id="detective", type="character", location="study"))

    whitfield = CharacterAgent("whitfield")
    cast = Cast([whitfield])

    events = [_domain_event("Examine", "detective", object="letter")]  # happens in the study
    cast.witness_turn(events, world)

    assert whitfield.memory.count("Examine") == 0  # not in the room, didn't witness it


def test_cast_witness_turn_narrator_is_omniscient_by_convention():
    world = WorldState()
    world.add_entity(Entity(id="detective", type="character", location="study"))

    narrator = CharacterAgent("narrator", sensor=omniscient_sensor())
    cast = Cast([narrator])

    events = [_domain_event("Examine", "detective", object="letter")]
    cast.witness_turn(events, world)

    assert narrator.memory.count("Examine", object="letter") == 1


def test_cast_witness_turn_excludes_beat_lifecycle_bookkeeping():
    world = WorldState()
    world.add_entity(Entity(id="whitfield", type="character", location="drawing_room"))
    agent = CharacterAgent("whitfield", sensor=omniscient_sensor())
    cast = Cast([agent])

    cast.witness_turn([_bookkeeping_event()], world)

    assert agent.memory.events == []  # beat_start isn't something a character witnesses


def _domain_event(verb, actor, **payload):
    from ion_act.world import Event

    return Event(turn=0, kind="domain_action", entity_id=actor, payload={"verb": verb, **payload})


def _bookkeeping_event():
    from ion_act.world import Event

    return Event(turn=0, kind="beat_start", entity_id=None, payload={"beat_id": "b_x"})
