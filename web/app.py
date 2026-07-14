"""Flask backend for the web view (docs/12-web-view-design.md,
docs/13-web-view-implementation.md): a thin JSON layer over StorySession.

Deliberately just two routes -- no second, structured "perform this act
with this target" endpoint (docs/12-web-view-design.md §2). The static
frontend's action/target picker composes plain text client-side and sends
it through the same `/turn` endpoint a typed line would use, so the
backend never needs a code path that could drift from the real
discourse parser's behavior.

Single-process, in-memory sessions only (docs/12-web-view-design.md §4.5):
no persistence across restarts, no cleanup of abandoned sessions, no auth.
A real deployment concern, deliberately out of scope here.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from flask import Flask, jsonify, request

from ion_act.content import load_story
from ion_act.discourse import available_acts
from ion_act.session import StorySession
from ion_act.view import ViewAction

STATIC_DIR = Path(__file__).parent / "static"


def create_app(content_dir: str | Path) -> Flask:
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="")
    content_dir = Path(content_dir)
    sessions: dict[str, StorySession] = {}

    def _response(session: StorySession, actions: list[ViewAction]) -> dict:
        location = session.story.world.entity(session.story.player_id).location
        # "recent_moment" (docs/12-web-view-design.md §5) is nothing more
        # than the last action from this same turn -- no beat attribution,
        # no new backend concept (docs/12 §0), just a convenience echo of
        # data already being returned, for the left-pane panel to render
        # without re-deriving it client-side.
        recent = actions[-1] if actions else None
        return {
            "actions": [asdict(a) for a in actions],
            "recent_moment": asdict(recent) if recent else None,
            "ended": session.ended,
            # No available acts once the story has ended -- there's nothing
            # left to do (mirrors ConsoleView disabling input on end_story).
            "available_acts": {} if session.ended else available_acts(session.story, session.story.player_id),
            "location": location,
            "location_image": session.story.location_images.get(location),
        }

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.post("/session")
    def new_session():
        story = load_story(content_dir)
        session = StorySession(story)
        actions = session.start()
        session_id = uuid4().hex
        sessions[session_id] = session
        payload = _response(session, actions)
        payload["session_id"] = session_id
        return jsonify(payload)

    @app.post("/session/<session_id>/turn")
    def turn(session_id: str):
        session = sessions.get(session_id)
        if session is None:
            return jsonify({"error": "unknown session"}), 404
        if session.ended:
            return jsonify({"error": "session already ended"}), 409

        text = (request.get_json(silent=True) or {}).get("text", "")
        actions = session.step(text)
        return jsonify(_response(session, actions))

    return app


def main() -> None:
    argp = argparse.ArgumentParser(description="ion_act web view (docs/12-web-view-design.md)")
    argp.add_argument("--content", default="content/tea_for_three")
    argp.add_argument("--host", default="127.0.0.1")
    argp.add_argument("--port", type=int, default=5000)
    argp.add_argument("--debug", action="store_true")
    args = argp.parse_args()

    app = create_app(args.content)
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
