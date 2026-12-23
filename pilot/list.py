"""Starts every installed server and prints how to run it and what it offers."""
import concurrent.futures as cf
import json
import pathlib
import re
import sys
import tempfile

from halfway.session import Died, Session

WAYS = [["mcp"], ["serve"], [], ["start"], ["server"], ["stdio"], ["--stdio"], ["{work}"], ["--db", "{work}/data.db"]]


def probe(folder):
    pkg = pathlib.Path(folder)
    if (pkg / "FAILED").exists():
        return pkg.name, None, None
    name = next(iter(json.loads((pkg / "package.json").read_text())["dependencies"]))
    home = pkg / "node_modules" / name
    bins = json.loads((home / "package.json").read_text()).get("bin") or {}
    if isinstance(bins, str):
        bins = {name.split("/")[-1]: bins}
    order = sorted(bins, key=lambda b: ("mcp" not in b, b != name.split("/")[-1]))
    for b in order[:3]:
        for way in ([[]] + WAYS if "mcp" in b else WAYS):
            cmd = ["node", str((home / bins[b]).resolve()), *way]
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
                try:
                    s = Session(cmd, root, timeout=9)
                except (Died, OSError):
                    continue
                try:
                    return pkg.name, cmd, s.tools()
                except Died:
                    continue
                finally:
                    s.kill()
    return pkg.name, None, None


if __name__ == "__main__":
    i, n = map(int, (sys.argv[1:] or ["0/1"])[0].split("/"))
    folders = sorted(str(p) for p in pathlib.Path("/srv").iterdir() if p.name != "pkgs")[i::n]
    with cf.ThreadPoolExecutor(6) as pool:
        for slug, cmd, tools in pool.map(probe, folders):
            print(json.dumps({"slug": slug, "cmd": cmd, "tools": tools}), flush=True)
