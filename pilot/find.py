"""Lists candidate servers from the official MCP registry.

The search terms and the filter were fixed before any server was tested:
latest version, npm package, stdio, no required settings.
"""
import concurrent.futures as cf
import json
import urllib.parse
import urllib.request

TERMS = ["todo", "task", "note", "memory", "knowledge", "kanban", "sqlite", "filesystem",
         "bookmark", "journal", "snippet", "habit", "expense", "checklist", "diary", "local"]
API = "https://registry.modelcontextprotocol.io/v0/servers?limit=100&version=latest&search="


def search(term):
    out, cursor = [], ""
    for _ in range(3):
        with urllib.request.urlopen(API + urllib.parse.quote(term) + cursor, timeout=40) as r:
            page = json.load(r)
        out += page["servers"]
        nxt = page.get("metadata", {}).get("nextCursor")
        if not nxt:
            break
        cursor = "&cursor=" + urllib.parse.quote(nxt)
    return term, out


total, found = set(), {}
with cf.ThreadPoolExecutor(4) as pool:
    for term, servers in pool.map(search, TERMS):
        for s in (x["server"] for x in servers):
            total.add(s["name"])
            for p in s.get("packages", []):
                needs = [e["name"] for e in p.get("environmentVariables", []) if e.get("isRequired")]
                needs += [a.get("name") or a.get("valueHint") for a in p.get("packageArguments", []) if a.get("isRequired")]
                if p.get("registryType") == "npm" and p.get("transport", {}).get("type") == "stdio" and not needs:
                    found.setdefault(p["identifier"], {
                        "package": p["identifier"], "version": p.get("version"), "server": s["name"],
                        "term": term, "repo": s.get("repository", {}).get("url"),
                        "about": s.get("description", "")[:160]})
with open("pilot/candidates.json", "w", encoding="utf-8") as f:
    json.dump({"matched": len(total), "eligible": list(found.values())}, f, indent=1, ensure_ascii=False)
print(len(total), "servers matched;", len(found), "eligible")
for c in found.values():
    print(c["term"][:6], c["package"], c["version"], "|", c["about"][:88])
