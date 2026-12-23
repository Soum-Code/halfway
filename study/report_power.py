"""Summarises the power cuts: python study/report_power.py study/power.jsonl study/checked_power.json

`lost_when_killed` comes from the main study. checked_power.json holds one label for each tool that lost data in a power cut but not when killed, written by hand."""
import collections
import json
import sys


def read(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def show(title, part):
    print(f"{len(part):5} tools on {len({r['server'] for r in part}):3} servers  {title}")


name = lambda r: (r["server"], r.get("tool"))
rows = [r for r in read(sys.argv[1]) if "power" in r]
with open(sys.argv[2], encoding="utf-8") as f:
    checked = json.load(f)
show("tested", rows)
print(f"{sum(r['power']['tried'] for r in rows):5} states that only a power cut leaves")
lost = [r for r in rows if r["power"]["lost_old_data"]]
new = [r for r in lost if not r["lost_when_killed"]]
show("lost older data", lost)
show("of these, lost nothing when killed", new)
show("on ext4 with default settings as well", [r for r in new if r["power"]["ext4"]["lost_old_data"]])
show("reply before the change is flushed", [r for r in rows if r["power"]["forgotten"]])
labels = collections.defaultdict(list)
for r in new:
    labels[checked.get("/".join(name(r)), ["NOT CHECKED"])[0]].append(r)
print()
for label, part in sorted(labels.items()):
    show(f"lost only in a power cut: {label}", part)
