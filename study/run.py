"""Tests every eligible server from pilot/candidates.json, with inputs worked out by halfway.inputs.

    python -m study.run COMMANDS.jsonl [--only SLUG[/TOOL]] [--shard I/N] [--replay RESULTS.jsonl] [--power]

These rules were committed (2188ab4) before the first full run. Until then, only three servers with known faults had
been used to try the input finder: filesystem-mcp, project-knowledge-mcp and tan-memory. The first run reached too few
tools and a review found two ways to get a verdict wrong, so the tool was improved and the study run again.
study/first_run.jsonl holds the first results. The rules did not change:
- all 290 packages in study/install.txt are tried. None was chosen, and none is dropped for its result;
- a tool is crash-tested if a generated input works and changes something on disk;
- at most 10 such tools per server: those declared safe to repeat first, then those that change the most lines;
- at most 40 crash points per tool, spread evenly. A sampled tool can fail but never pass;
- the main outcome is `lost_old_data`: records that were there before the call, and that neither one nor two
  undisturbed calls touch, are missing after a crash and a retry;
- the second is a tool declared safe to repeat that ends up duplicated, torn or stuck;
- nothing counts as a failure until it has been replayed and checked by hand.

--power cuts the power instead of killing the process (see halfway/power.py). Its rules, also fixed before the first run:
- the same choice of tools; at most 40 states per tool;
- the main outcome is a tool that loses older data in a power cut but lost none when it was killed;
- each is reported for any file system, and for ext4 with default settings, separately;
- `forgotten`, a change undone after the reply, is counted but not called a fault: few programs promise more.
"""
import argparse
import concurrent.futures as cf
import json
import tempfile
import time

from halfway.explore import UNKNOWN, Explorer
from halfway.inputs import discover

TOOLS, POINTS = 10, 40


def memory_kills():
    """How often the system killed something here for lack of memory. A result during which this grows is suspect."""
    with open("/sys/fs/cgroup/memory.events") as f:
        return int(dict(line.split() for line in f)["oom_kill"])


def promised(tool):
    hints = tool.get("annotations") or {}
    return bool(hints.get("idempotentHint") or hints.get("readOnlyHint"))


def study(server, workers, only="", replay=None, power=False):
    """Yields one result per tool. `replay` maps a tool to the crash point to repeat five times."""
    spec = {"name": server["slug"], "cmd": server["cmd"]}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        kills = memory_kills()
        tools, cases, _ = discover(spec, scratch)
        kills = memory_kills() - kills
        found = {t["name"]: c for t, c in zip(tools, cases)}
        order = lambda t: (not promised(t), -found[t["name"]].get("changes", 0), t["name"])
        ready = sorted((t for t in tools if found[t["name"]].get("changes")), key=order)
        chosen = {t["name"] for t in ready[:TOOLS]}
        for tool in sorted(tools, key=order):
            name = tool["name"]
            if only and name != only or replay is not None and name not in replay:
                continue
            case, began = found[name], time.monotonic()
            row = {"server": server["slug"], "tool": name, "hints": tool.get("annotations") or {},
                   "promised_safe": promised(tool), "args": case.get("args")}
            if "args" not in case:
                yield {**row, "status": "no input found", "why": case["why"], "memory_kills": kills}
            elif not case["changes"] and replay is None:
                yield {**row, "status": "changes nothing"}
            elif name not in chosen and not only and replay is None:
                yield {**row, "status": "over the limit"}
            else:
                e, kills = Explorer(spec, case, scratch, POINTS), memory_kills()
                try:
                    r = e.run(workers, [] if power else [replay[name]] * 5 if replay else None)
                    if power and e.clean:
                        r = {k: r[k] for k in ("changes_state", "points")} | {"setup": case.get("setup"), "power": e.power(workers)}
                except Exception as err:  # one bad tool must not hide the others
                    r = {"verdict": UNKNOWN, "why": f"{type(err).__name__}: {err}"}
                finally:
                    e.cleanup()
                yield {**row, "status": "tested", "seconds": round(time.monotonic() - began, 1),
                       "memory_kills": memory_kills() - kills, **r}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("commands")
    p.add_argument("--only", default="")
    p.add_argument("--shard", default="0/1")
    p.add_argument("--replay")
    p.add_argument("--power", action="store_true")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args()
    with open(a.commands, encoding="utf-8") as f:
        servers = [s for s in map(json.loads, f) if s["cmd"]]
    slug, _, tool = a.only.partition("/")
    points = {}
    if a.replay:
        with open(a.replay, encoding="utf-8") as f:
            for r in map(json.loads, f):
                bad = [c for c in r.get("crashes", []) if c.get("lost")] or [
                    c for c in r.get("crashes", []) if c["verdict"] == r["verdict"] in ("duplicated", "torn", "stuck")]
                if bad:
                    points.setdefault(r["server"], {})[r["tool"]] = bad[0]["point"]
        servers = [s for s in servers if s["slug"] in points]
    servers = [s for s in servers if slug in ("", s["slug"])]
    i, n = map(int, a.shard.split("/"))

    def one(server):
        try:
            return [*study(server, a.workers, tool, points.get(server["slug"]) if a.replay else None, a.power)]
        except Exception as err:
            return [{"server": server["slug"], "status": "failed", "why": f"{type(err).__name__}: {err}"}]

    with cf.ThreadPoolExecutor(a.jobs) as pool:
        for done in cf.as_completed([pool.submit(one, s) for s in servers[i::n]]):
            for row in done.result():
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
