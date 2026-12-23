"""A small notes server. Editing needs the ID of an existing note, and can lose the other notes."""
import json
import pathlib
import uuid

from tests.planted import TOOLS, load, save, serve, tool

TOOLS.clear()


@tool("safe")
def add_note(text: str) -> str:
    notes, new = load("notes.json", {}), str(uuid.uuid4())
    save("notes.json", {**notes, new: text})
    return json.dumps({"id": new})


@tool("torn")
def edit_note(note_id: str, text: str) -> str:
    try:
        notes = load("notes.json", {})
        if note_id not in notes:
            raise KeyError(note_id)
    except json.JSONDecodeError:
        notes = {}
    pathlib.Path("notes.json").write_text(json.dumps({**notes, note_id: text}))
    return "ok"


@tool("safe")
def impossible(text: str) -> str:
    raise ValueError("never works")


if __name__ == "__main__":
    serve()
