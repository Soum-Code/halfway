"""Writes the cases for server.py: python powertest/export.py COMMANDS.jsonl SERVER/TOOL ... > cases.jsonl

Each has the tool's input and the files as they were before the call, both worked out by halfway.inputs."""
import base64
import collections
import concurrent.futures as cf
import json
import os
import sys
import tempfile

from halfway.inputs import discover

HOME = "/d"  # the test folder's name inside the virtual machine


def export(server, tools):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        _, cases, _ = discover({"name": server["slug"], "cmd": server["cmd"]}, scratch)
        for case in cases:
            if case["tool"] not in tools or "args" not in case:
                continue
            files = {}
            for folder, _, names in os.walk(case["base"]):
                for path in (os.path.join(folder, n) for n in names):
                    if os.path.isfile(path) and not os.path.islink(path):
                        with open(path, "rb") as f:
                            body = f.read().replace(case["base"].encode(), HOME.encode())
                        files[os.path.relpath(path, case["base"])] = base64.b64encode(body).decode()
            yield {"server": server["slug"], "tool": case["tool"], "cmd": server["cmd"], "args": case["args"], "files": files}


wanted = collections.defaultdict(set)
for name in sys.argv[2:]:
    wanted[name.partition("/")[0]].add(name.partition("/")[2])
with open(sys.argv[1], encoding="utf-8") as f:
    servers = [s for s in map(json.loads, f) if s["slug"] in wanted]
with cf.ThreadPoolExecutor(4) as pool:
    for done in pool.map(lambda s: list(export(s, wanted[s["slug"]])), servers):
        for row in done:
            print(json.dumps(row), flush=True)
