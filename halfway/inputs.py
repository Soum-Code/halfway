"""Works out inputs for a server's tools, so that nobody has to write them by hand.

First it calls the tools that sound like they create something, to leave older records behind.
Then it looks for a call to each tool that works and changes something in that state. When a
tool refuses, its message usually names the property to add or to leave out, so that is tried next.
"""
import copy
import json
import re
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .explore import Explorer
from .session import Died
from .state import snapshot

CREATES = re.compile(r"(?i)(^|[_\W]|(?<=[a-z]))(create|add|new|write|save|store|remember|set|put|insert|upsert|"
                     r"register|init|log|append|record|import|learn|capture|start)")
ID = re.compile(r"(?i)(^|_)(id|uuid|key|slug|ref|name|title|path|file)s?$|(Id|ID|Key|Name|Path)s?$")
LABELLED = re.compile(r"(?i)\b(id|key|slug|uuid)\b[\"'`*]*\s*[:=#]\s*[\"'`*]*([\w.-]+)")
BARE = re.compile(r"\b([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|[a-z]{1,8}[-_][0-9a-zA-Z]{4,})\b")
OTHERWISE = re.compile(r"(?i)remove|delete|clear|preview|dry_?run")  # options that turn a call into another one
PREPARES = re.compile(r"(?i)(^|_)(boot|init|setup|start|open|connect|configure|enable)")
MODE = re.compile(r"(?i)^(action|op|operation|mode|command|method)$")
FILES = {"old.txt": "one\nabout two\nthree\n"}


class Seen:
    """Values that earlier replies mentioned, to refer to existing records with."""
    def __init__(self):
        self.named, self.ids, self.paths = {}, [], True

    def note(self, name, value):
        if isinstance(value, (str, int)) and not isinstance(value, bool) and value != "" and len(str(value)) < 200:
            self.named.setdefault(_plain(name), value)
            if re.search(r"(?i)(^|_)(id|uuid)$|Id$", name):
                self.ids.append(value)

    def read(self, reply, root):
        """Takes values from a reply: from JSON if there is any, else from 'id: x' in the text."""
        texts = [c.get("text", "") for c in reply.get("content", []) if isinstance(c, dict)]
        for text in [t.replace(root, "{root}") for t in texts]:
            try:
                self.walk(json.loads(text))
            except ValueError:
                for name, value in LABELLED.findall(text):
                    self.note(name.lower(), value)
                self.ids += BARE.findall(text)
        self.walk(json.loads(json.dumps(reply.get("structuredContent")).replace(root, "{root}")))

    def walk(self, value):
        if isinstance(value, dict):
            for k, v in value.items():
                self.note(k, v)
                self.walk(v)
        elif isinstance(value, list):
            for v in value:
                self.walk(v)

    def find(self, name):
        """The best known value for a property such as 'noteId', or None."""
        plain = _plain(name)
        if not self.paths and re.search("path|file", plain):
            return None
        if plain in self.named:
            return self.named[plain]
        if plain.endswith(("id", "ids", "uuid")) and self.ids:
            return self.ids[0]
        if plain.endswith("name"):
            return self.named.get("name")
        return None


def _plain(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def make(schema, name, seen, tag, full, top=None, depth=0):
    """A value that fits a JSON schema. `seen` is None when the value should be new."""
    top = top if top is not None else schema
    if not isinstance(schema, dict) or depth > 8:
        return tag
    if "$ref" in schema:
        found = top
        for part in schema["$ref"].lstrip("#/").split("/"):
            found = found.get(part, {}) if isinstance(found, dict) else {}
        return make(found, name, seen, tag, full, top, depth + 1)
    for many in ("anyOf", "oneOf"):
        if schema.get(many):
            options = [o for o in schema[many] if o.get("type") != "null"] or schema[many]
            return make({**schema, many: None, **options[0]}, name, seen, tag, full, top, depth + 1)
    for part in schema.get("allOf") or []:
        schema = {**schema, **part, "allOf": None,
                  "properties": {**schema.get("properties", {}), **part.get("properties", {})}}
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]
    kind = schema.get("type") or ("object" if "properties" in schema else "string")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "string")
    if kind == "object":
        properties = schema.get("properties", {})
        wanted = [p for p in schema.get("required", []) if p in properties]
        optional = [p for p in properties if p not in wanted and not OTHERWISE.search(p)]
        wanted += {"required": [], "one more": optional[:1], "all": optional}[full]
        if depth and not wanted:  # an empty record is rarely valid
            wanted = [p for p in properties if ID.search(p)][:1] or optional[:1]
        return {p: make(properties[p], p, seen, tag, full, top, depth + 1) for p in wanted}
    if kind == "array":
        item = make(schema.get("items", {}), name, seen, tag, full, top, depth + 1)
        if isinstance(item, str) and "/" not in item:
            item = item.replace(" ", "-")  # tags may not contain spaces
        return [item] * max(1, schema.get("minItems", 1))
    if kind == "boolean":
        return bool(re.search(r"(?i)confirm|force|intent|yes|allow|approve", name)) or schema.get("default", False)
    if kind == "string" and re.search(r"(?i)^(from|source|src|old_?(path|name)?)$", name):
        return str(seen.find("name") or "{work}/old.txt") if seen and seen.paths else "{work}/old.txt"
    known = seen.find(name) if seen and (ID.search(name) or kind != "string") else None
    if kind in ("integer", "number"):
        if isinstance(known, int):
            return known
        low = schema.get("minimum", schema.get("exclusiveMinimum", 0) + 1)
        return schema["default"] if isinstance(schema.get("default"), (int, float)) else max(1, low)
    if known is not None:
        return str(known)
    return _text(schema, name, seen, tag)


def _text(schema, name, seen, tag):
    if schema.get("default"):
        return schema["default"]
    fmt = schema.get("format", "")
    if fmt == "date-time" or re.search(r"(?i)timestamp|datetime|(_at|At)$", name):
        return "2026-01-02T10:00:00Z"
    if fmt == "date" or re.search(r"(?i)date|(^|_)(day|due|since|until)$", name):
        return "2026-01-02"
    if fmt in ("uri", "url") or re.search(r"(?i)ur[li]$", name):
        return f"https://example.com/{tag}"
    if fmt == "time" or name.lower() == "time":
        return "10:00"
    if fmt == "email" or re.search(r"(?i)email", name):
        return f"{tag}@example.com"
    about = schema.get("description") or ""
    if re.search(r"(?i)(dir|directory|folder|root|cwd|workspace)$", name) or (
            re.search(r"(?i)path$", name) and re.search(r"(?i)\b(directory|folder)\b", about)
            and not re.search(r"(?i)\bfile", about)):
        return "{work}"
    if re.search(r"(?i)^(destination|dest|new_?path)$", name):
        return f"{{work}}/{tag}.txt"
    if re.search(r"(?i)path|file(name)?$", name):
        return "{work}/old.txt" if seen else f"{{work}}/{tag}.txt"
    if re.search(r"(?i)^old_?(str|text|string)", name):
        return "about"  # occurs once in old.txt, and in every text made up below
    if schema.get("examples") and isinstance(schema["examples"][0], str):
        return schema["examples"][0]
    text = tag if ID.search(name) else f"{tag} text about tea"
    text += "x" * (schema.get("minLength", 0) - len(text))
    return text[:schema.get("maxLength", 10_000)]


def variants(tool, seen, tag):
    """Inputs to try, most promising first: for new records or existing ones, minimal or complete."""
    schema = {**(tool.get("inputSchema") or {}), "type": "object"}
    ours = copy.copy(seen)
    ours.paths = False  # refer to old.txt, not to a file that an earlier call may have changed
    order = (None, seen, ours) if CREATES.search(tool["name"]) else (seen, ours, None)
    out = []
    for full in ("required", "one more", "all"):
        for known in order:
            args = make(schema, "", known, tag, full)
            if args not in out:
                out.append(args)
    for name, mode in (schema.get("properties") or {}).items():
        if MODE.search(name) and isinstance(mode, dict) and mode.get("enum"):
            out += [{**out[0], name: value} for value in mode["enum"][:10] if value != out[0].get(name)]
    return out


def repair(args, message, schema, seen, tag):
    """Changes the input the way the tool's complaint suggests, or returns None."""
    properties = schema.get("properties") or {}
    named = [p for p in properties if re.search(rf"(?<![\w]){re.escape(p)}(?!\w)", message)]
    missing = [p for p in named if p not in args]
    if missing:
        return {**args, missing[0]: make(properties[missing[0]], missing[0], seen, tag, "required", schema, 1)}
    if "{work}/" in json.dumps(args) and re.search(r"(?i)path|not found|no such|outside|absolute|relative", message):
        return json.loads(json.dumps(args).replace("{work}/", ""))
    optional = [p for p in named if p not in schema.get("required", [])]
    if optional:
        return {k: v for k, v in args.items() if k != optional[0]}
    return None


def attempt(e, s, root, tool, args, seen, tag, tries=6):
    """Calls a tool, and again after each complaint. Returns (input that worked or None, reply)."""
    schema, tried = tool.get("inputSchema") or {}, []
    while args is not None and args not in tried and len(tried) < tries:
        tried.append(args)
        reply = e.invoke(s, {"tool": tool["name"], "args": args}, root)
        if not reply.get("isError"):
            return args, reply
        args = repair(args, json.dumps(reply), schema, seen, tag)
    return None, reply


def _lines(state):
    return Counter((path, line) for path, body in state for line in body.splitlines() or [""])


def discover(spec, scratch, timeout=10, jobs=4):
    """Returns (tools, cases, base). `base` is a folder with older records, which the cases start from.
    A case is {"tool", "args", "changes", "base"}, or {"tool", "why"} if no input worked."""
    e = Explorer({**spec, "files": {**FILES, **spec.get("files", {})}}, {}, scratch, timeout=timeout)
    e.prepare()
    seen, s = Seen(), e.open(e.base)
    try:
        tools = s.tools()
        # Two of each: a call may change the first, and must then leave the second alone.
        makers = sorted((t for t in tools if PREPARES.search(t["name"]) or CREATES.search(t["name"])),
                        key=lambda t: not PREPARES.search(t["name"]))
        for tag, tool in [(tag, t) for t in makers for tag in ("alpha", "gamma")]:
            for args in variants(tool, seen, tag)[:6]:
                try:
                    args, reply = attempt(e, s, e.base, tool, args, seen, tag)
                except Died:
                    s.kill()
                    s = e.open(e.base)
                    break
                if args is not None:
                    seen.walk(args)
                    seen.read(reply, e.base)
                    break
    finally:
        s.close()

    root = e.fresh()
    e.open(root).close()
    idle = _lines(snapshot(root))  # what merely starting the server does

    def find(tool):
        """The input that changes the most, since an empty one may 'work' and only write a log line."""
        best, why = None, ""
        for args in variants(tool, seen, "beta"):
            root = e.fresh()
            try:
                s = e.open(root)
                try:
                    args, reply = attempt(e, s, root, tool, args, seen, "beta")
                finally:
                    s.close()
            except Died as err:
                why = str(err)
                continue
            if args is None:
                why = json.dumps(reply)[:300]
                continue
            now = _lines(snapshot(root))
            shutil.rmtree(root, ignore_errors=True)
            changes = ((now - idle) + (idle - now)).total()
            if not best or changes > best["changes"]:
                best = {"tool": tool["name"], "args": args, "changes": changes, "base": e.base}
        return best or {"tool": tool["name"], "why": why}

    with ThreadPoolExecutor(jobs) as pool:
        return tools, list(pool.map(find, tools)), e.base
