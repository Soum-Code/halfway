"""Pins each chosen package to the version the registry listed."""
import json
import pathlib

eligible = {c["package"]: c for c in json.load(open("pilot/candidates.json", encoding="utf-8"))["eligible"]}
names = pathlib.Path("pilot/chosen.txt").read_text().split()
missing = [n for n in names if n not in eligible]
assert not missing, missing
pathlib.Path("pilot/install.txt").write_text(
    "".join(f"{n}@{eligible[n]['version']}\n" for n in names), newline="\n")
print(len(names), "pinned")
