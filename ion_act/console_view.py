"""Text console Presentation -- the MVP's only view implementation
(doc 2 Sec. 2.5, Sec. 6: a graphical/web Presentation is explicitly future
work, added alongside this one, not instead of it).
"""

from __future__ import annotations

from ion_act.view import ViewAction


class ConsoleView:
    def render(self, actions: list[ViewAction]) -> None:
        for action in actions:
            if action.kind == "print_line":
                text = action.payload.get("text")
                if text:
                    print(text)
            elif action.kind == "describe_location":
                text = action.payload.get("text")
                location = action.payload.get("location", "")
                print(f"\n-- {location.replace('_', ' ').title()} --")
                if text:
                    print(text)
            elif action.kind == "end_story":
                ending = action.payload.get("ending", "unknown")
                print(f"\n=== THE END ({ending}) ===")

    def prompt(self) -> str:
        try:
            return input("> ")
        except EOFError:
            return "quit"
