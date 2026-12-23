"""Summarises the study: python study/report.py study/results.jsonl study/checked.json

checked.json holds one label per suspicious tool, written by hand after replaying it."""
import collections
import json
import sys

BROKEN = ("duplicated", "torn", "stuck")
with open(sys.argv[1], encoding="utf-8") as f:
    rows = [json.loads(line) for line in f]
with open(sys.argv[2], encoding="utf-8") as f:
    checked = json.load(f)


def servers(part):
    return len({r["server"] for r in part})


def show(title, part):
    print(f"{len(part):5} tools on {servers(part):3} servers  {title}")


tools = [r for r in rows if "tool" in r]
print(f"{servers(rows)} servers, {len(tools)} tools; {len(rows) - len(tools)} servers failed while inputs were worked out")
for status, n in collections.Counter(r["status"] for r in tools).most_common():
    print(f"{n:5} {status}")
judged = [r for r in tools if r.get("judged")]
print()
show("crash-tested", judged)
print(f"{sum(r['judged'] for r in judged):5} crash points")
lost = [r for r in judged if r["lost_old_data"]]
broken = [r for r in judged if r["promised_safe"] and r["verdict"] in BROKEN]
show("lost older data", lost)
show("declared safe to repeat", [r for r in judged if r["promised_safe"]])
show("of these, duplicated, torn or stuck", broken)
print("\nverdicts:", dict(collections.Counter(r["verdict"] for r in judged).most_common()))
print()
for title, part in ("lost older data", lost), ("broken promise", broken):
    labels = collections.defaultdict(list)
    for r in part:
        labels[checked.get(f"{r['server']}/{r['tool']}", ["NOT CHECKED"])[0]].append(r)
    for label, found in sorted(labels.items()):
        show(f"{title}: {label}", found)
