"""Hand-written inputs for the pilot. Each entry: (tool, args[, setup calls]).

Setup leaves an older record behind, so a retry that loses data is visible.
"""
KG = ("create_entities", {"entities": [{"name": "Old", "entityType": "person", "observations": ["first"]}]})
KG2 = ("create_entities", {"entities": [{"name": "Two", "entityType": "person", "observations": ["second"]}]})
REL = {"relations": [{"from": "Old", "to": "Two", "relationType": "knows"}]}
OBS = [{"entityName": "Old", "contents": ["liked tea"]}]
NOTE = {"content": "older record", "tags": ["old"]}

CASES = {
    "abhishekmcp__notes": [
        ("create_note", {"name": "plan", "content": "new"}, [("create_note", {"name": "old", "content": "keep"})]),
        ("append_note", {"name": "old", "content": "more"}, [("create_note", {"name": "old", "content": "keep"})]),
        ("move_note", {"from": "old", "to": "new"}, [("create_note", {"name": "old", "content": "keep"}),
                                                    ("create_note", {"name": "ref", "content": "see [[old]]"})]),
        ("rename_tag", {"from": "a", "to": "b"}, [("create_note", {"name": "x", "content": "#a one"}),
                                                  ("create_note", {"name": "y", "content": "#a two"})])],
    "agent-trading-journal": [
        ("upsert_account", {"name": "main", "starting_balance": 500}, [("upsert_account", {"name": "old"})]),
        ("upsert_strategy", {"name": "breakout", "rules": [{"text": "wait"}, {"text": "act"}]}),
        ("start_session", {"symbol": "ABC", "date": "2026-01-02"}),
        ("add_lesson", {"category": "risk", "text": "size down"})],
    "ai-notes-agent-task-manager-notehandoff-mcp": [
        ("note_add", {"text": "buy milk", "author": "user"}, [("note_add", {"text": "older", "author": "user"})])],
    "aide-memory": [
        ("aide_remember", {"what": "use tabs", "layer": "preferences"},
         [("aide_remember", {"what": "older", "layer": "technical"})]),
        ("aide_forget", {"id": 1}, [("aide_remember", {"what": "older", "layer": "technical"})])],
    "bothpage-mcp": [
        ("journal_append", {"text": "did a thing"}, [("journal_append", {"text": "older"})]),
        ("note_add", {"type": "note", "title": "T", "conclusion": "C"},
         [("note_add", {"type": "note", "title": "older", "conclusion": "keep"})])],
    "crbro-memory": [
        ("crbro_learn", {"topic": "db", "type": "fact", "content": "uses postgres"},
         [("crbro_boot", {}), ("crbro_learn", {"topic": "older", "type": "fact", "content": "keep me"})]),
        ("crbro_map", {"neuron": "arch", "content": "one -> two"},
         [("crbro_boot", {}), ("crbro_learn", {"topic": "older", "type": "fact", "content": "keep me"})]),
        ("crbro_context", {"add_pending": "ship it"}, [("crbro_boot", {})]),
        ("crbro_consolidate", {"summary": "we did things"}, [("crbro_boot", {})])],
    "delx-memory": [
        ("memory_set", {"key": "k", "value": "v", "explicit_user_intent": True},
         [("memory_set", {"key": "old", "value": "keep", "explicit_user_intent": True})]),
        ("memory_forget", {"key": "old", "explicit_user_intent": True},
         [("memory_set", {"key": "old", "value": "x", "explicit_user_intent": True})]),
        ("memory_forget_by_tag", {"tag": "t", "explicit_user_intent": True},
         [("memory_set", {"key": "a", "value": 1, "tags": ["t"], "explicit_user_intent": True}),
          ("memory_set", {"key": "b", "value": 2, "tags": ["t"], "explicit_user_intent": True})])],
    "fastrmemory": [
        ("fastr_remember", {"kind": "rule", "title": "R", "content": "always test"},
         [("fastr_remember", {"kind": "rule", "title": "older", "content": "keep"})])],
    "filesystem-mcp": [
        ("create", {"path": "{work}/a.txt", "content": "hello"}),
        ("str_replace", {"path": "{work}/old.txt", "old_str": "one", "new_str": "two"}),
        ("insert", {"path": "{work}/old.txt", "insert_line": 1, "insert_text": "x"})],
    "fimemory": [
        ("fimemory_create", {"id": "p1", "title": "P"}, [("fimemory_create", {"id": "old", "title": "Old"})]),
        ("fimemory_log", {"id": "old", "type": "decision", "project": "x", "summary": "did"},
         [("fimemory_create", {"id": "old", "title": "Old"})])],
    "hippo-memory": [
        ("hippo_remember", {"text": "likes tea"}, [("hippo_remember", {"text": "older record"})]),
        ("hippo_learn", {"days": 1}, [("hippo_remember", {"text": "older record"})])],
    "j0hanz__filesystem-mcp": [
        ("create", {"files": [{"path": "{work}/a.txt", "content": "a"}, {"path": "{work}/b.txt", "content": "b"}]}),
        ("edit", {"path": "{work}/old.txt", "edits": [{"oldText": "one", "newText": "two"}]}),
        ("move", {"moves": [{"source": "{work}/old.txt", "destination": "{work}/new.txt"}]})],
    "j0hanz__memory-mcp": [
        ("store_memory", {"content": "likes tea", "tags": ["x"]}, [("store_memory", NOTE)]),
        ("store_memories", {"items": [{"content": "m1", "tags": ["x"]}, {"content": "m2", "tags": ["x"]}]},
         [("store_memory", NOTE)])],
    "kaaustubh__project-memory-mcp": [
        ("append_decision", {"project": "p", "text": "use rust"}, [("append_decision", {"project": "p", "text": "older"})]),
        ("remember_preference", {"text": "tabs"}, [("remember_preference", {"text": "older"})]),
        ("log_issue", {"project": "p", "symptom": "crash"}, [("log_issue", {"project": "p", "symptom": "older"})])],
    "kiraautonoma__agent-memory-mcp": [
        ("memory_store", {"content": "likes tea", "category": "fact"},
         [("memory_store", {"content": "older record", "category": "fact"})])],
    "linksee-memory": [
        ("remember", {"entity_name": "Ann", "entity_kind": "person", "layer": "context", "content": "likes tea"},
         [("remember", {"entity_name": "Old", "entity_kind": "person", "layer": "context", "content": "keep"})])],
    "lodekeep": [
        ("capture_note", {"content": "use tabs", "type": "decision", "tags": ["x"], "project": "p", "platform": "api"},
         [("capture_note", {"content": "older", "type": "decision", "tags": ["x"], "project": "p", "platform": "api"})])],
    "longterm-memory-mcp": [
        ("save_memory", {"content": "likes tea"}, [("save_memory", {"content": "older record"})])],
    "mcp-sqlite-tools": [
        ("create_table", {"database": "{work}/d.db", "name": "t", "columns": [{"name": "a", "type": "TEXT"}]}),
        ("bulk_insert", {"database": "{work}/d.db", "table": "t", "data": [{"a": "1"}, {"a": "2"}, {"a": "3"}], "batch_size": 1},
         [("create_table", {"database": "{work}/d.db", "name": "t", "columns": [{"name": "a", "type": "TEXT"}]})])],
    "memory-vault": [
        ("create", {"path": "/memories/a.md", "file_text": "hello"}, [("create", {"path": "/memories/old.md", "file_text": "keep"})]),
        ("str_replace", {"path": "/memories/old.md", "old_str": "keep", "new_str": "kept"},
         [("create", {"path": "/memories/old.md", "file_text": "keep"})]),
        ("rename", {"old_path": "/memories/old.md", "new_path": "/memories/new.md"},
         [("create", {"path": "/memories/old.md", "file_text": "keep"})])],
    "mneme-memory": [
        ("memory_save", {"type": "decision", "title": "T", "content": "C"},
         [("memory_save", {"type": "decision", "title": "older", "content": "keep"})])],
    "modelcontextprotocol__server-memory": [
        ("create_entities", KG2[1], [KG]), ("create_relations", REL, [KG, KG2]),
        ("add_observations", {"observations": OBS}, [KG]), ("delete_entities", {"entityNames": ["Two"]}, [KG, KG2]),
        ("delete_observations", {"deletions": [{"entityName": "Old", "observations": ["first"]}]}, [KG]),
        ("delete_relations", REL, [KG, KG2, ("create_relations", REL)])],
    "neurodivergent-memory": [
        ("store_memory", {"content": "likes tea", "district": "logical_analysis"},
         [("store_memory", {"content": "older record", "district": "logical_analysis"})]),
        ("delete_memory", {"memory_id": "memory_1"},
         [("store_memory", {"content": "older record", "district": "logical_analysis"})])],
    "nuzo__memory-mcp": [
        ("memory.remember", {"content": "likes tea", "kind": "fact"}, [("memory.remember", {"content": "older record", "kind": "fact"})])],
    "outask": [
        ("create_task", {"task": {"title": "new", "status": "pending"}}, [("create_task", {"task": {"title": "older", "status": "pending"}})])],
    "plaintask": [
        ("capture", {"title": "new"}, [("capture", {"title": "older"})]),
        ("plan", {"task": "older", "action": "rename", "title": "renamed"}, [("capture", {"title": "older"})]),
        ("done", {"task": "older"}, [("capture", {"title": "older"})])],
    "project-knowledge-mcp": [
        ("register_project", {"name": "p", "path": "{work}"}, [("register_project", {"name": "old", "path": "{work}"})]),
        ("register_feature", {"name": "login", "description": "d", "workflow": [{"step": 1, "name": "a", "description": "b"}]},
         [("register_feature", {"name": "older", "description": "keep", "workflow": [{"step": 1, "name": "a", "description": "b"}]})]),
        ("remove_feature", {"name": "older"},
         [("register_feature", {"name": "older", "description": "x", "workflow": [{"step": 1, "name": "a", "description": "b"}]})])],
    "putervision__state-memory-mcp": [
        ("manage_nodes", {"action": "create", "project": "p", "id": "n1", "type": "task", "title": "T"},
         [("manage_nodes", {"action": "create", "project": "p", "id": "old", "type": "task", "title": "keep"})]),
        ("manage_edges", {"action": "add", "project": "p", "source_id": "a", "target_id": "b", "type": "blocks"},
         [("manage_nodes", {"action": "create", "project": "p", "id": "a", "type": "task", "title": "A"}),
          ("manage_nodes", {"action": "create", "project": "p", "id": "b", "type": "task", "title": "B"})])],
    "reneturcios__vaultnotes": [
        ("append_content", {"filepath": "old.txt", "content": "more"}),
        ("append_content", {"filepath": "new.md", "content": "first"})],
    "rog0x__mcp-task-tools": [
        ("todo_manager", {"action": "add", "title": "new"}, [("todo_manager", {"action": "add", "title": "older"})])],
    "tan-memory": [
        ("memory_add", {"text": "likes tea"}, [("memory_add", {"text": "older record"})]),
        ("reminder_write", {"text": "call", "keywords": ["ann"]}, [("reminder_write", {"text": "older", "keywords": ["bob"]})]),
        ("journal_write", {"summary": "good day", "date": "2026-01-02"})],
    "task-eta-mcp": [
        ("start_task", {"title": "T", "steps": ["a", "b"]}, [("start_task", {"title": "older", "steps": ["a"]})]),
        ("complete_step", {"step": 1}, [("start_task", {"title": "older", "steps": ["a", "b"]})])],
    "toon-memory": [
        ("memory_remember", {"category": "decision", "key": "k", "content": "use tabs"},
         [("memory_remember", {"category": "decision", "key": "older", "content": "keep"})]),
        ("memory_summary", {"action": "set", "file": "old.txt", "summary": "text"}),
        ("memory_checkpoint", {"note": "here"})],
    "wallaby-memory": [
        ("memory_note", {"text": "likes tea"}, [("memory_note", {"text": "older record"})]),
        ("memory_propose", {"fact": "sky is blue", "source": "me"}, [("memory_propose", {"fact": "older", "source": "me"})])],
    "mrfentmen__sqlite-mcp": [
        ("execute", {"sql": "insert into t values (1)"}, [("execute", {"sql": "create table t(a)"})])],
}

FILES = {"old.txt": "one\n"}
ENV = {
    "modelcontextprotocol__server-memory": {"MEMORY_FILE_PATH": "{work}/memory.json"},
    "reneturcios__vaultnotes": {"VAULT_PATH": "{work}", "OBSIDIAN_VAULT_PATH": "{work}"},
    "abhishekmcp__notes": {"NOTES_DIR": "{work}/notes"},
}


ARGS = {"j0hanz__filesystem-mcp": ["{work}"]}
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
PREPARE = {"hippo-memory": lambda cmd: [
               ["git", "init", "-q"], ["git", "add", "old.txt"],
               GIT + ["commit", "-qm", "fix: login crashed when the password was empty"]],
           "fimemory": lambda cmd: [cmd[:2] + ["init", "--plaintext", "--no-seed"]],
           "plaintask": lambda cmd: [cmd[:2] + ["folder", "{work}"]]}


def spec(slug, cmd, env=None):
    return {"name": slug, "cmd": cmd + ARGS.get(slug, []), "prepare": PREPARE.get(slug, lambda _: [])(cmd),
            "env": {**ENV.get(slug, {}), **(env or {})}, "files": FILES,
            "cases": [{"tool": c[0], "args": c[1],
                       "setup": [{"tool": t, "args": a} for t, a in (c[2] if len(c) > 2 else [])]}
                      for c in CASES[slug]]}
