"""halfway [OPTIONS] SPEC.json, or halfway [OPTIONS] -- COMMAND THAT STARTS A SERVER"""
import argparse
import json
import os
import sys
import tempfile
import time

from .explore import PROMISE_KEPT, SAFE, UNKNOWN, WORST_FIRST, Explorer
from .inputs import discover
from .session import Died, Session
from .trace import check


def main(argv=None):
    p = argparse.ArgumentParser(prog="halfway", description="Crash an MCP tool halfway, retry it, check the result.")
    p.add_argument("spec", nargs="+", metavar="SPEC.json | -- COMMAND",
                   help="a description of the server, or just the command that starts it")
    p.add_argument("--tool", help="test only this tool")
    p.add_argument("--point", type=int, help="replay a single crash point")
    p.add_argument("--list", action="store_true", help="print the server's tools and stop")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--power", action="store_true", help="also cut the power: lose what was never flushed to disk")
    p.add_argument("-o", "--out", help="append results to this file as JSON lines")
    p.add_argument("--env", action="append", default=[], metavar="NAME", help="pass on this environment variable")
    p.add_argument("--yes", action="store_true", help="with a COMMAND: call every tool with made-up input")
    a = p.parse_args(argv)
    if len(a.spec) == 1 and a.spec[0].endswith(".json"):
        with open(a.spec[0]) as f:
            spec = json.load(f)
    else:
        # The server runs in a folder of its own, so paths must not depend on this one.
        spec = {"name": "server", "cmd": [a.spec[0] if "/" not in a.spec[0] else os.path.abspath(a.spec[0]),
                                          *(os.path.abspath(w) if os.path.exists(w) else w for w in a.spec[1:])],
                "env": {"PYTHONPATH": os.pathsep.join(filter(None, [os.getcwd(), os.environ.get("PYTHONPATH")]))}}
    if "cases" not in spec and not (a.yes or a.list):
        print("Halfway will call every tool of this server with made-up input, including tools that delete.\n"
              "Only its working, home and temporary folders are replaced: anything else it can reach, such as a\n"
              "database, a file beside its code or an online account, is changed for real. Add --yes to go on.",
              file=sys.stderr)
        return 2
    spec["env"] = {**spec.get("env", {}), **{n: os.environ[n] for n in a.env if n in os.environ}}
    problem = None if a.list else check()
    if problem:
        print(f"{problem}. Use the container, or see 'Test your own server' in the README.", file=sys.stderr)
        return 2
    verdicts, broken = [], 0
    with tempfile.TemporaryDirectory(prefix="halfway-") as scratch:
        try:
            s = Session(spec["cmd"], f"{scratch}/list", spec.get("env"))
            try:
                tools = {t["name"]: t for t in s.tools()}
            finally:
                s.close()
        except (Died, OSError) as err:
            print(f"could not start the server: {err}", file=sys.stderr)
            return 2
        if a.list:
            print(json.dumps(list(tools.values()), indent=1))
            return 0
        cases = spec.get("cases")
        if cases is None:
            print("no inputs given, working them out", file=sys.stderr)
            _, found, _ = discover(spec, scratch)
            for case in found:
                if "args" not in case:
                    print(f"NOT TESTED   {spec['name']}/{case['tool']}  (found no input that works: {case['why'][:160]})")
            cases = [c for c in found if "args" in c]
        for case in cases:
            if a.tool and case["tool"] != a.tool:
                continue
            hints = tools.get(case["tool"], {}).get("annotations") or {}
            promised = bool(hints.get("idempotentHint") or hints.get("readOnlyHint"))
            # A read-only tool that adds to a log on every call has not broken a promise about retries.
            strict = hints.get("idempotentHint") and not hints.get("readOnlyHint")
            began, e = time.monotonic(), Explorer(spec, case, scratch)
            try:
                r = e.run(a.workers, None if a.point is None else [a.point])
                if a.power and e.clean:
                    r["power"] = e.power(a.workers)
            except Exception as err:  # one bad case must not hide the others
                r = {"verdict": UNKNOWN, "why": f"{type(err).__name__}: {err}"}
            finally:
                e.cleanup()
            r = {"server": spec["name"], "tool": case["tool"], "hints": hints,
                 "args": case.get("args", {}), "promised_safe": promised, "seconds": round(time.monotonic() - began, 1), **r}
            verdicts.append(UNKNOWN if r.get("power", {}).get("verdict") == UNKNOWN else r["verdict"])
            broken += bool(r.get("lost_old_data") or r.get("power", {}).get("lost_old_data") or strict and r["verdict"] not in (*PROMISE_KEPT, UNKNOWN))
            report(r)
            if a.out:
                with open(a.out, "a") as f:
                    f.write(json.dumps(r) + "\n")
    if broken:
        return 1
    untested = verdicts.count(UNKNOWN)
    if "cases" not in spec and untested < len(verdicts):
        return 0  # nobody asked for these tools by name; those left out are listed above
    return 2 if not verdicts or untested else 0  # untested is not a pass


def report(r):
    label = ("declared read-only" if r["hints"].get("readOnlyHint") else
             "declared safe to repeat" if r["promised_safe"] else "no promise")
    print(f"{r['verdict'].upper():12} {r['server']}/{r['tool']}  ({label}; "
          f"{r.get('judged', 0)}/{r.get('points', 0)} points; {r['seconds']}s) "
          + r.get("why", "" if r.get("changes_state", True) else "it changed nothing on disk"))
    bad = [c for c in r.get("crashes", []) if c["verdict"] == r["verdict"] != SAFE]
    if bad:
        c = bad[0]
        if r.get("lost_old_data"):
            silent = any(c.get("lost") and not c["why"] for c in bad)
            print("    OLDER DATA IS LOST" + (", and the retry reports success" if silent else ""))
        print(f"    killed before: {c['at']}   replay with: --tool {r['tool']} --point {c['point']}")
        for line in c.get("diff", [])[:8]:
            print("    " + line)
    if "power" in r:
        report_power(r)


def report_power(r):
    p = r["power"]
    order = [*WORST_FIRST, UNKNOWN]
    if p["verdict"] == UNKNOWN:
        print(f"    power cut: cannot tell ({p['why'] or 'nothing worse found, but not every state was tested'})")
        return
    bad = [h for h in p["hits"] if h.get("lost")] or [h for h in p["hits"] if h["verdict"] == p["verdict"] != SAFE]
    worse = order.index(p["verdict"]) < order.index(r["verdict"])
    if bad and (worse or p["lost_old_data"] or p["verdict"] not in PROMISE_KEPT and any(h["after_reply"] for h in bad)):
        h = max(bad, key=lambda h: h["after_reply"])
        print(f"    POWER CUT: {p['verdict']}" + (", OLDER DATA IS LOST" if p["lost_old_data"] else "")
              + (", even after the tool reported success" if h["after_reply"] else "")
              + ("" if any(h["ext4"] for h in bad) else "; ext4 with default settings prevents this"))
        print(f"    power lost after: {h['after']}")
        for line in h.get("diff", [])[:8]:
            print("    " + line)
    else:
        print("    power cut: nothing worse than a kill")
    if p["forgotten"]:
        print("    the reply comes before the change is flushed to disk, so a power cut can undo it")


if __name__ == "__main__":
    sys.exit(main())
