"""halfway SPEC.json [--tool NAME] [--point K] [--list] [-o OUT.jsonl]"""
import argparse
import json
import sys
import tempfile
import time

from .explore import PROMISE_KEPT, SAFE, UNKNOWN, Explorer
from .session import Died, Session


def main(argv=None):
    p = argparse.ArgumentParser(prog="halfway", description="Crash an MCP tool halfway, retry it, check the result.")
    p.add_argument("spec")
    p.add_argument("--tool", help="test only this tool")
    p.add_argument("--point", type=int, help="replay a single crash point")
    p.add_argument("--list", action="store_true", help="print the server's tools and stop")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("-o", "--out", help="append results to this file as JSON lines")
    a = p.parse_args(argv)
    with open(a.spec) as f:
        spec = json.load(f)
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
        for case in spec["cases"]:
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
                 "promised_safe": promised, "seconds": round(time.monotonic() - began, 1), **r}
            verdicts.append(r["verdict"])
            broken += promised and r["verdict"] not in (*PROMISE_KEPT, UNKNOWN)
            report(r)
            if a.out:
                with open(a.out, "a") as f:
                    f.write(json.dumps(r) + "\n")
    if broken:
        return 1
    return 2 if not verdicts or UNKNOWN in verdicts else 0  # untested is not a pass


def report(r):
    label = "declared safe to repeat" if r["promised_safe"] else "no promise"
    print(f"{r['verdict'].upper():12} {r['server']}/{r['tool']}  ({label}; "
          f"{r.get('judged', 0)}/{r.get('points', 0)} points; {r['seconds']}s) {r.get('why', '')}")
    bad = [c for c in r.get("crashes", []) if c["verdict"] == r["verdict"] != SAFE]
    if bad:
        c = bad[0]
        print(f"    killed before: {c['at']}   replay with: --tool {r['tool']} --point {c['point']}")
        for line in c.get("diff", [])[:8]:
            print("    " + line)


if __name__ == "__main__":
    sys.exit(main())
