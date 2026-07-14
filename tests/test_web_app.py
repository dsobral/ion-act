"""Flask backend for the web view (docs/12-web-view-design.md, docs/13-
web-view-implementation.md). Skipped entirely if flask isn't installed --
it's an optional extra (requirements-web.txt), not part of the core
engine's dependencies (docs/04-llm-plugin.md's requirements-llm.txt set
this precedent first).
"""

import pytest

pytest.importorskip("flask")

from web.app import create_app  # noqa: E402


@pytest.fixture()
def client():
    app = create_app("content/tea_for_three")
    return app.test_client()


def test_new_session_starts_the_story(client):
    res = client.post("/session")
    data = res.get_json()

    assert res.status_code == 200
    assert data["session_id"]
    assert data["ended"] is False
    assert data["actions"]  # Tea for Three's opening beat narrates something
    assert "go" in data["available_acts"]
    assert data["location"]


def test_turn_moves_the_player_and_updates_location(client):
    session_id = client.post("/session").get_json()["session_id"]

    res = client.post(f"/session/{session_id}/turn", json={"text": "go drawing room"})
    data = res.get_json()

    assert res.status_code == 200
    assert data["location"] == "drawing_room"
    assert data["recent_moment"] is not None


def test_unknown_session_id_returns_404(client):
    res = client.post("/session/does-not-exist/turn", json={"text": "wait"})
    assert res.status_code == 404


def test_turn_after_session_ended_returns_409(client):
    session_id = client.post("/session").get_json()["session_id"]
    client.post(f"/session/{session_id}/turn", json={"text": "quit"})

    res = client.post(f"/session/{session_id}/turn", json={"text": "wait"})
    assert res.status_code == 409


def test_quitting_ends_the_session_and_clears_available_acts(client):
    session_id = client.post("/session").get_json()["session_id"]

    res = client.post(f"/session/{session_id}/turn", json={"text": "quit"})
    data = res.get_json()

    assert data["ended"] is True
    assert data["available_acts"] == {}


def test_index_serves_the_static_page(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"ion_act" in res.data or b"<html" in res.data.lower()


def test_two_sessions_are_independent(client):
    a = client.post("/session").get_json()["session_id"]
    b = client.post("/session").get_json()["session_id"]
    assert a != b

    client.post(f"/session/{a}/turn", json={"text": "go drawing room"})
    location_a = client.post(f"/session/{a}/turn", json={"text": "wait"}).get_json()["location"]
    location_b = client.post(f"/session/{b}/turn", json={"text": "wait"}).get_json()["location"]

    assert location_a == "drawing_room"
    assert location_b == "garden"  # unaffected by session a's own moves
