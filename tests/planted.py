"""An MCP server whose bugs are planted on purpose. EXPECTED says which."""
import inspect
import json
import os
import pathlib
import secrets
import sqlite3
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

POOL = ThreadPoolExecutor(1)
EXPECTED = {}
TOOLS = {}


def tool(verdict, twice="safe", **hints):
    """Registers a tool with its correct verdict, and what calling twice shows."""
    def add(fn):
        EXPECTED[fn.__name__] = (verdict, twice)
        TOOLS[fn.__name__] = fn, hints or {"idempotentHint": True}
        return fn
    return add


def load(name, default):
    p = pathlib.Path(name)
    return json.loads(p.read_text()) if p.exists() else default


def save(name, value):
    """Atomic: a reader sees the old file or the new one."""
    with open(name + ".new", "w") as f:
        json.dump(value, f)
    os.replace(name + ".new", name)


def db():
    con = sqlite3.connect("shop.db", isolation_level=None)
    con.execute("create table if not exists orders(id text primary key, qty int)")
    con.execute("create table if not exists stock(item text primary key, n int)")
    con.execute("insert or ignore into stock values('widget', 10)")
    return con


@tool("safe")
def atomic_order(id: str) -> str:
    s = load("shop.json", {"orders": [], "stock": 10})
    if id not in s["orders"]:
        s["orders"].append(id)
        s["stock"] -= 1
        save("shop.json", s)
    return "ok"


@tool("torn")
def two_file_order(id: str) -> str:
    """The order is saved before the stock, and a retry stops at the order."""
    orders = load("orders.json", [])
    if id not in orders:
        save("orders.json", orders + [id])
        save("stock.json", load("stock.json", 10) - 1)
    return "ok"


@tool("stuck")
def in_place_set(id: str) -> str:
    """Empties the file before writing it, then cannot parse the empty file."""
    s = load("settings.json", {})
    s["last"] = id
    with open("settings.json", "w") as f:
        json.dump(s, f)
    return "ok"


@tool("torn")
def in_place_forgiving(id: str) -> str:
    """As above, but treats the damaged file as empty, losing older records."""
    try:
        s = load("notes.json", {"older": "record"})
    except ValueError:
        s = {}
    s[id] = 1
    with open("notes.json", "w") as f:
        json.dump(s, f)
    return "ok"


@tool("duplicated", twice="changed or failed")
def append_log(id: str) -> str:
    with open("log.txt", "a") as f:
        f.write(id + "\n")
    return "ok"


@tool("safe")
def sql_one_transaction(id: str) -> str:
    con = db()
    con.execute("begin immediate")
    if con.execute("insert or ignore into orders values(?, 1)", (id,)).rowcount:
        con.execute("update stock set n = n - 1")
    con.execute("commit")
    con.close()
    return "ok"


@tool("torn")
def sql_two_transactions(id: str) -> str:
    con = db()
    if con.execute("insert or ignore into orders values(?, 1)", (id,)).rowcount:
        con.execute("update stock set n = n - 1")
    con.close()
    return "ok"


@tool("safe")
def noisy_but_safe(id: str) -> str:
    """Writes a new time on every call, which is not a fault. Nor is a message on stderr."""
    print("saving", file=sys.stderr, flush=True)
    save("seen.json", {"id": id, "at": datetime.now(timezone.utc).isoformat()})
    return "ok"


@tool("duplicated", twice="changed or failed", readOnlyHint=False)
def random_name_file(id: str) -> str:
    os.makedirs("items", exist_ok=True)
    save(f"items/{uuid.uuid4()}.json", {"id": id})
    return "ok"


@tool("litter")
def random_temp_file(id: str) -> str:
    """Correct, except that a crash leaves its temporary file behind."""
    tmp = f"value.{uuid.uuid4()}.tmp"
    pathlib.Path(tmp).write_text(id)
    os.replace(tmp, "value.txt")
    return "ok"


@tool("safe", readOnlyHint=True)
def only_reads(id: str) -> str:
    return str(sorted(os.listdir(".")))


@tool("stuck")
def uneven_writes(id: str) -> str:
    """As in_place_set, but unrelated writes shift the count on every run."""
    with open("/dev/null", "wb", buffering=0) as null:
        for _ in range(secrets.randbelow(2)):
            null.write(b"x")
    return in_place_set(id)


@tool("stuck")
def lock_file(id: str) -> str:
    """Never removes a lock left by a dead process."""
    fd = os.open("my.lock", os.O_CREAT | os.O_EXCL)
    os.close(fd)
    save("locked.json", id)
    os.unlink("my.lock")
    return "ok"


@tool("blocked")
def expiring_lock(id: str) -> str:
    """Ignores a lock left by a dead process once it is 30 seconds old."""
    p = pathlib.Path("old.lock")
    if p.exists() and time.time() - p.stat().st_mtime > 30:
        p.unlink()
    os.close(os.open(p, os.O_CREAT | os.O_EXCL))
    save("expiring.json", id)
    p.unlink()
    return "ok"


@tool("stuck")
def git_add(id: str) -> str:
    """The write happens in a child process, and git has its own lock file."""
    pathlib.Path("a.txt").write_text(id)
    if not os.path.isdir(".git"):
        subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "a.txt"], check=True, capture_output=True)
    return "ok"


@tool("torn")
def two_threads(id: str) -> str:
    """The bug is in a second thread, hidden behind the first one's calls."""
    for name in "abc":
        save(f"{name}.json", id)
    POOL.submit(two_file_order, id).result()
    return "ok"


@tool("cannot tell")
def unpredictable(id: str) -> str:
    """Leaves a different number of files each time."""
    for i in range(1 + secrets.randbelow(1000)):
        pathlib.Path(f"dice{i}").touch()
    return "ok"


@tool("litter", twice="changed or failed")
def create_once(id: str) -> str:
    """Refuses to repeat finished work. That is an answer, not a fault."""
    if os.path.exists("made.txt"):
        raise FileExistsError("made.txt")
    pathlib.Path("draft.tmp").write_text(id)
    os.link("draft.tmp", "made.txt")
    os.unlink("draft.tmp")
    return "ok"


@tool("safe")
def random_row_order(id: str) -> str:
    con = db()
    con.execute("begin")
    if not con.execute("select 1 from orders").fetchone():
        for qty in (1, 2, 3):
            con.execute("insert into orders values(?, ?)", (secrets.token_hex(8), qty))
    con.execute("commit")
    con.close()
    return "ok"


@tool("cannot tell")
def writes_elsewhere(id: str) -> str:
    """Broken, but in a folder that Halfway does not look at."""
    pathlib.Path("/tmp/elsewhere.json").write_text(id)
    return "ok"


@tool("safe")
def keeps_recent_starts(id: str) -> str:
    """The server itself forgets the oldest start, see serve(). That is not lost data."""
    save("recent.json", id)
    return "ok"


@tool("safe")
def random_order_number(id: str) -> str:
    """The order number is random, but there is only ever one of them."""
    save("number.json", {"id": id, "number": secrets.token_hex(3)})
    return "ok"


def schema(fn):
    names = list(inspect.signature(fn).parameters)
    return {"type": "object", "properties": {n: {"type": "string"} for n in names}, "required": names}


def serve():
    """Speaks just enough MCP by hand, because importing the SDK takes seconds.
    Like the SDK, it moves its replies off descriptor 1."""
    save("starts.json", (load("starts.json", ["start x", "start y", "start z"]) + ["start " + secrets.token_hex(4)])[-3:])
    POOL.submit(int).result()  # so that the thread exists before the first call
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        params = msg.get("params", {})
        if msg["method"] == "tools/list":
            result = {"tools": [{"name": n, "inputSchema": schema(f), "annotations": h}
                                for n, (f, h) in TOOLS.items()]}
        elif msg["method"] == "tools/call":
            try:
                text, bad = TOOLS[params["name"]][0](**params["arguments"]), False
            except Exception as e:
                text, bad = repr(e), True
            result = {"content": [{"type": "text", "text": text}], "isError": bad}
        else:
            result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "planted", "version": "1"}}
        out.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}) + "\n")
        out.flush()


if __name__ == "__main__":
    serve()
