"""Summarises pilot results: python pilot/report.py pilot/results.jsonl

Raw verdicts come from the tester. Labels come from checked.json, written by hand
after reproducing each failure and reading the server's source."""
import collections
import json
import pathlib
import sys

BROKEN = ("duplicated", "torn", "stuck")
checked = json.loads((pathlib.Path(__file__).parent / "checked.json").read_text(encoding="utf-8"))
with open(sys.argv[1], encoding="utf-8") as f:
    rows = [json.loads(line) for line in f]


def name(r):
    return f"{r['server']}/{r['tool']}"


def label(r):
    if r["verdict"] not in BROKEN:
        return r["verdict"]
    if name(r) in checked:
        return checked[name(r)][0]
    # A tool that never promised anything and simply acts again is not faulty,
    # but it is not safe to retry either.
    return "plain repeat" if r["verdict"] == "duplicated" and not r["promised_safe"] else "NOT CHECKED"


tested = [r for r in rows if r.get("judged")]
print(f"{len(rows)} tools tried, {len(tested)} crash-tested on {len({r['server'] for r in tested})} servers, "
      f"{sum(r['judged'] for r in tested)} crash points judged")
for title, keep in ("declared safe to repeat", True), ("no such promise", False):
    part = [r for r in tested if r["promised_safe"] == keep]
    print(f"\n{title}: {len(part)} tools on {len({r['server'] for r in part})} servers")
    for what, n in collections.Counter(map(label, part)).most_common():
        print(f"  {n:3} {what}")

real = [r for r in tested if label(r) in ("broken promise", "damage")]
print(f"\n{len(real)} confirmed failures on {len({r['server'] for r in real})} servers")
print("  lost-reply check alone catches", sum(r["baseline_lost_reply"] in BROKEN for r in real))
print("  calling twice alone flags     ", sum(r["baseline_twice"] != "safe" for r in real))
for r in sorted(real, key=lambda r: (not r["promised_safe"], name(r))):
    bad = [c for c in r["crashes"] if c["verdict"] == r["verdict"]]
    print(f"  {label(r):14} {name(r)}: {r['verdict']} at {len(bad)}/{r['judged']} points; twice: {r['baseline_twice']}; "
          f"lost reply: {r['baseline_lost_reply']}\n{'':17}{checked[name(r)][1]}")
todo = [name(r) for r in tested if label(r) == "NOT CHECKED"]
print("\nnot checked by hand:", ", ".join(todo) or "none")
print("\nnot crash-tested:")
for r in rows:
    if not r.get("judged"):
        print(f"  {name(r)}: {r.get('why', '')[:120]}")
