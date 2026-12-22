"""Tests pilot servers and prints one JSON result per tool.

    python pilot/run.py COMMANDS.jsonl [--check] [--only SLUG[/TOOL]] [--shard I/N] [--max-points N]
--check only confirms that every input works, without crashing anything.
--replay RESULTS crashes each broken tool five times at the first point that broke it.
"""
import argparse
import concurrent.futures as cf
import contextlib
import json
import sys
import tempfile
import time

from halfway.explore import UNKNOWN, Explorer
from halfway.session import Session
from pilot.cases import CASES, spec

p = argparse.ArgumentParser()
p.add_argument("commands")
p.add_argument("--check", action="store_true")
p.add_argument("--replay")
p.add_argument("--only", default="")
p.add_argument("--shard", default="0/1")
p.add_argument("--jobs", type=int, default=3)
p.add_argument("--workers", type=int, default=3)
p.add_argument("--max-points", type=int, default=60)
a = p.parse_args()

commands = {}
with open(a.commands, encoding="utf-8") as f:
    for line in f:
        d = json.loads(line)
        commands[d["slug"]] = d
work = [(slug, case) for slug in CASES for case in spec(slug, commands[slug]["cmd"])["cases"]
        if f"{slug}/{case['tool']}".startswith(a.only)]
points = {}
if a.replay:
    with open(a.replay, encoding="utf-8") as f:
        for r in map(json.loads, f):
            if r["verdict"] in ("duplicated", "torn", "stuck"):
                first = next(c["point"] for c in r["crashes"] if c["verdict"] == r["verdict"])
                points[r["server"], r["tool"], json.dumps(r["args"])] = [first] * 5
    work = [w for w in work if (w[0], w[1]["tool"], json.dumps(w[1]["args"])) in points]
i, n = map(int, a.shard.split("/"))
work = work[i::n]


def one(item):
    slug, case = item
    s = spec(slug, commands[slug]["cmd"])
    hints = next((t.get("annotations") or {} for t in commands[slug]["tools"] if t["name"] == case["tool"]), {})
    began = time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        e = Explorer(s, case, scratch, a.max_points)
        try:
            if a.check:
                e.prepare()
                ok, _ = e.complete()
                r = {"verdict": "input works" if ok else "input rejected"}
                if not ok:
                    root = e.fresh()
                    session = e.open(root)
                    with contextlib.closing(session):
                        r["why"] = str(e.invoke(session, case, root))[:300]
            else:
                r = e.run(a.workers, points.get((slug, case["tool"], json.dumps(case["args"]))))
        except Exception as err:
            r = {"verdict": UNKNOWN, "why": f"{type(err).__name__}: {err}"}
    return {"server": slug, "tool": case["tool"], "args": case["args"], "hints": hints,
            "promised_safe": bool(hints.get("idempotentHint") or hints.get("readOnlyHint")),
            "seconds": round(time.monotonic() - began, 1), **r}


with cf.ThreadPoolExecutor(a.jobs) as pool:
    for r in pool.map(one, work):
        print(json.dumps(r), flush=True)
