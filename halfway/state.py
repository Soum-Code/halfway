"""Reads what a server left on disk, in a form that can be compared."""
import gzip
import json
import os
import re
import sqlite3
import shutil
import subprocess
import tempfile
import zlib

NOISE = [
    (re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"), "<uuid>"),
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?"), "<time>"),
    (re.compile(r"(?<![\w.])1[789]\d{8}(?:\d{3}|\d{6})?(?:\.\d+)?(?![\w.])"), "<epoch>"),
    (re.compile(r"(?<![\w:])\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?![\w:])"), "<time>"),
]
DATABASE = "SQLite database\n"
WORD = re.compile(r"\w+")
RANDOM = re.compile(r"\w*\d\w*|[0-9a-f]{6,}|\w{16,}")  # words that may well be IDs


def clean(text, root):
    text = text.replace(root, "<root>")
    for pattern, name in NOISE:
        text = pattern.sub(name, text)
    return text


def words(texts):
    return {w for text in texts for w in WORD.findall(text)}


def mask(text, known):
    """Replaces every word that clean runs do not agree on. Such a word is an
    ID, a hash or a process number, and says nothing about the outcome."""
    text = WORD.sub(lambda m: m[0] if m[0] in known else "\ue000", text)
    return re.sub("\ue000(?:-\ue000)*", "<id>", text)


def snapshot(root):
    """A sorted list of (path, content). A list, so that two files whose
    names differ only by a random ID still count as two."""
    out = []
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root)
        if rel == "tmp" or rel.startswith("tmp/"):
            continue  # scratch space, by definition disposable
        if ".git" in dirs:
            dirs.remove(".git")
            out.append((clean(f"{rel}/.git", root), clean(_git(base), root)))
        if not dirs and not files and rel.count("/"):
            out.append((clean(rel, root) + "/", ""))
        for name in files:
            if re.search(r"-(wal|shm|journal)$", name):
                continue  # part of the SQLite database next to it
            path = os.path.join(base, name)
            if os.path.islink(path):
                body = "link " + os.readlink(path)
            else:
                with open(path, "rb") as f:
                    raw = f.read()
                body = _sqlite(path) if raw[:15] == b"SQLite format 3" else _text(raw)
            out.append((clean(os.path.join(rel, name), root), clean(body, root)))
    return sorted(out)


def _text(raw):
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError, zlib.error):
            pass  # cut short or mixed up: compare the bytes as they are
    text = raw.decode("utf-8", "backslashreplace")
    try:
        return json.dumps(_ordered(json.loads(text)), indent=1)
    except ValueError:
        return text


def _ordered(value):
    """Sorts keys, but never by a random ID: that would give the same data a new order in every run."""
    if isinstance(value, list):
        return [_ordered(v) for v in value]
    if not isinstance(value, dict):
        return value
    items = [(k, _ordered(v)) for k, v in value.items()]
    shape = lambda item: RANDOM.sub("#", clean(json.dumps(item), "\0"))
    return dict(sorted(items, key=lambda item: (shape((item[0], "")), shape(item))))


def _sqlite(path):
    with tempfile.TemporaryDirectory() as tmp:  # opening may roll back, so use a copy
        for suffix in ("", "-wal", "-journal"):
            if os.path.exists(path + suffix):
                shutil.copy(path + suffix, f"{tmp}/db{suffix}")
        db = sqlite3.connect(f"{tmp}/db")
        try:
            return DATABASE + "\n".join(_dump(db))
        except sqlite3.Error as e:
            return f"unreadable database: {e}"
        finally:
            db.close()


def _dump(db):
    """Schema and rows, but not the shadow tables behind a full-text index: their
    layout depends on how often a row was written, even if its value is the same."""
    kinds = {name: kind for _, name, kind, *_ in db.execute("pragma main.table_list")}
    for name, sql in db.execute("select name, sql from sqlite_master where sql is not null order by name"):
        if kinds.get(name) != "shadow":
            yield sql
    for name, kind in sorted(kinds.items()):
        if kind == "shadow" or name in ("sqlite_schema", "sqlite_temp_schema"):
            continue
        quoted = name.replace('"', '""')
        try:
            rows = sorted(map(repr, db.execute(f'select * from "{quoted}"')))
        except sqlite3.OperationalError as e:
            if "no such module" not in str(e):
                raise
            rows = ["needs an extension we do not have"]
        yield from (f"{name}: {row}" for row in rows)


def _git(repo):
    def run(*args):
        r = subprocess.run(["git", "-c", "safe.directory=*", "-C", repo, *args],
                           capture_output=True, text=True)
        return r.stdout + r.stderr
    return "\n".join([
        run("log", "--all", "--format=%T %s %D"), run("status", "--porcelain"),
        run("branch", "-a"), run("stash", "list"), run("diff", "--cached"),
        "locks: " + " ".join(sorted(f for f in os.listdir(f"{repo}/.git") if f.endswith(".lock"))),
    ])
