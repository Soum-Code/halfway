import json
import sys

import pytest

from halfway.__main__ import main
from halfway.inputs import Seen, make
from halfway.session import refused


def test_finds_inputs_and_the_loss_of_older_data(tmp_path, capsys):
    out = tmp_path / "out.jsonl"
    assert main(["-o", str(out), "--", sys.executable, "-m", "tests.notes"]) == 1
    rows = {r["tool"]: r for r in map(json.loads, out.read_text().splitlines())}
    assert rows["edit_note"]["verdict"] == "torn"
    assert rows["edit_note"]["lost_old_data"]
    assert any("gamma" in line for c in rows["edit_note"]["crashes"] for line in c.get("lost", []))
    assert rows["add_note"]["verdict"] == "duplicated"
    assert not rows["add_note"]["lost_old_data"]
    printed = capsys.readouterr().out
    assert "OLDER DATA IS LOST, and the retry reports success" in printed
    assert "NOT TESTED   server/impossible" in printed


@pytest.mark.parametrize("schema, name, want", [
    ({"type": "string"}, "title", "t"),
    ({"type": "string"}, "path", "{work}/t.txt"),
    ({"type": "string", "enum": ["a", "b"]}, "kind", "a"),
    ({"type": ["null", "integer"], "minimum": 5}, "n", 5),
    ({"anyOf": [{"type": "null"}, {"type": "array", "items": {"type": "number"}, "minItems": 2}]}, "n", [1, 1]),
    ({"type": "string", "maxLength": 4}, "body", "t te"),
    ({"type": "object", "properties": {"a": {"const": 1}, "b": {}}, "required": ["a"]}, "", {"a": 1}),
    ({"$ref": "#/$defs/x", "$defs": {"x": {"type": "boolean"}}}, "confirm", True),
])
def test_values_fit_the_schema(schema, name, want):
    assert make(schema, name, None, "t", "required") == want


def test_a_schema_that_refers_to_itself_ends():
    make({"$ref": "#/$defs/x", "$defs": {"x": {"properties": {"x": {"$ref": "#/$defs/x"}}}}}, "", None, "t", "all")


def test_options_that_change_the_meaning_are_left_out():
    schema = {"type": "object", "properties": {"text": {"type": "string"}, "remove": {"type": "string"}}}
    assert list(make(schema, "", None, "t", "all")) == ["text"]


@pytest.mark.parametrize("text, want", [
    ('{"ok": false}', True), ('{"ok": true, "error": "old"}', False), ('{"error": "no"}', True),
    ('{"error": null}', False), ("error: no", False), ("[1]", False)])
def test_a_failure_may_only_be_in_the_text(text, want):
    assert refused({"content": [{"type": "text", "text": text}]}) is want


def test_ids_are_taken_from_replies():
    seen = Seen()
    seen.read({"content": [{"type": "text", "text": '{"note": {"id": "n-1", "path": "/r/work/a.md"}}'}]}, "/r")
    assert seen.find("noteId") == "n-1"
    assert seen.find("path") == "{root}/work/a.md"
    seen = Seen()
    seen.read({"content": [{"type": "text", "text": "Saved with ID: 42"}]}, "/r")
    assert seen.find("task_id") == "42"


def test_a_relative_path_in_the_command_works(monkeypatch):
    monkeypatch.chdir("/app")
    assert main(["--tool", "atomic_order", "--", sys.executable, "tests/planted.py"]) == 0
