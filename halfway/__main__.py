"""halfway [OPTIONS] SPEC.json, or halfway [OPTIONS] -- COMMAND THAT STARTS A SERVER"""
import argparse
import json
import os
import sys
import tempfile
import time

from .explore import PROMISE_KEPT, SAFE, UNKNOWN, Explorer
from .inputs import discover
from .session import Died, Session


def main(argv=None):
    p = argparse.ArgumentParser(prog="halfway", description="Crash an MCP tool halfway, retry it, check the result.")
    p.add_argument("spec", nargs="+", metavar="SPEC.json | -- COMMAND",
                   help="a description of the server, or just the command that starts it")
    p.add_argument("--tool", help="test only this tool")
    p.add_argument("--point", type=int, help="replay a single crash point")
    p.add_argument("--list", action="store_true", help="print the server's tools and stop")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("-o", "--out", help="append results to this file as JSON lines")
    a = p.parse_args(argv)
    if len(a.spec) == 1 and a.spec[0].endswith(".json"):
        with open(a.spec[0]) as f:
            spec = json.load(f)
    else:
        # The server runs in a folder of its own, so paths must not depend on this one.
        spec = {"name": "server", "cmd": [a.spec[0] if "/" not in a.spec[0] else os.path.abspath(a.spec[0]),
                                          *(os.path.abspath(w) if os.path.exists(w) else w for w in a.spec[1:])]}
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
            for name, case in zip(tools, found):
                if not case:
                    print(f"NOT TESTED   {spec['name']}/{name}  (found no input that works)")
            cases = [c for c in found if c]
        for case in cases:
            if a.tool and case["tool"] != a.tool:
                continue
            hints = tools.get(case["tool"], {}).get("annotations") or {}
            promised = bool(hints.get("idempotentHint") or hints.get("readOnlyHint"))
            began, e = time.monotonic(), Explorer(spec, case, scratch)
            try:
                r = e.run(a.workers, None if a.point is None else [a.point])
            except Exception as err:  # one bad case must not hide the others
                r = {"verdict": UNKNOWN, "why": f"{type(err).__name__}: {err}"}
            finally:
                e.cleanup()
            r = {"server": spec["name"], "tool": case["tool"], "hints": hints,
                 "args": case.get("args", {}), "promised_safe": promised, "seconds": round(time.monotonic() - began, 1), **r}
            verdicts.append(r["verdict"])
            broken += bool(r.get("lost_old_data") or promised and r["verdict"] not in (*PROMISE_KEPT, UNKNOWN))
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
    label = "declared safe to repeat" if r["promised_safe"] else "no promise"
    print(f"{r['verdict'].upper():12} {r['server']}/{r['tool']}  ({label}; "
          f"{r.get('judged', 0)}/{r.get('points', 0)} points; {r['seconds']}s) {r.get('why', '')}")
    bad = [c for c in r.get("crashes", []) if c["verdict"] == r["verdict"] != SAFE]
    if bad:
        c = bad[0]
        if r.get("lost_old_data"):
            silent = any(c.get("lost") and not c["why"] for c in bad)
            print("    OLDER DATA IS LOST" + (", and the retry reports success" if silent else ""))
        print(f"    killed before: {c['at']}   replay with: --tool {r['tool']} --point {c['point']}")
        for line in c.get("diff", [])[:8]:
            print("    " + line)


if __name__ == "__main__":
    sys.exit(main())
