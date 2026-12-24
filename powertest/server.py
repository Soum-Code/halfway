"""Runs a real MCP server in a virtual machine and cuts the power after it has replied. Uses nothing of Halfway's model.

    python3 server.py SERVERS.tar CASES.jsonl [FILE SYSTEM ...]

SERVERS.tar holds usr/local/bin/node, the libraries it needs and the servers, see powertest/pack.sh. Cases come
from powertest/export.py. For every file it prints the size before the call, after the reply, and after the power cut.
Between the reply and the cut another program flushes a file of its own, as happens all the time on a real machine.
"""
import base64
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import tempfile

import run

DRIVER = r"""
const { spawn } = require('child_process');
const [cmd, calls] = JSON.parse(require('fs').readFileSync(process.argv[2]));
const p = spawn(cmd[0], cmd.slice(1), { cwd: '/d/work', stdio: ['pipe', 'pipe', 'ignore'],
  env: { PATH: '/usr/local/bin:/bin', HOME: '/d/home', TMPDIR: '/d/tmp', LANG: 'C.UTF-8' } });
const send = m => p.stdin.write(JSON.stringify({ jsonrpc: '2.0', ...m }) + '\n');
let next = -1, text = '';
p.stdout.on('data', d => {
  text += d;
  for (let i; (i = text.indexOf('\n')) >= 0; text = text.slice(i + 1)) {
    let m; try { m = JSON.parse(text.slice(0, i)); } catch { continue; }
    if (m.id !== next + 1 || m.method) continue;
    if (next >= 0) console.log('REPLY ' + JSON.stringify(m.result || m.error).slice(0, 150));
    else send({ method: 'notifications/initialized' });
    if (++next < calls.length) send({ id: next + 1, method: 'tools/call', params: { name: calls[next].tool, arguments: calls[next].args || {} } });
    else process.argv[3] === 'stay' ? console.log('ANSWERED') : p.stdin.end();
  }
});
p.on('exit', () => process.exit());
send({ id: 0, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'powertest', version: '1' } } });
"""
INIT = r"""#!/bin/sh
/bin/busybox --install -s /bin
export PATH=/usr/local/bin:/bin
mount -t proc p /proc; mount -t devtmpfs d /dev
while read m; do insmod /m/$m 2>/dev/null; done < /m/order
set -- $(cat /proc/cmdline | tr ' ' '\n' | sed -n 's/^t=//p' | tr '|' ' ')
mkdir -p /d /tmp /t; ip link set lo up 2>/dev/null
mount -t ext4 -o ro /dev/vdb /t || echo MOUNT FAILED
for x in usr lib lib64 srv; do mkdir -p /$x; mount -o bind /t/$x /$x; done
mount -t $1 -o $2 /dev/vda /d || echo MOUNT FAILED
sizes() { cd /d; find work home -type f | while read f; do echo "SIZE $1 $(wc -c < "$f") $f"; done; cd /; }
if [ $3 = look ]; then sizes cut; echo READY; sleep 99; fi
cp -r /t/before/. /d; mkdir -p /d/work /d/home /d/tmp; sync; sleep 1; sizes before
node /t/driver.js /t/call.json stay > /tmp/said & 
n=0; until grep -q ANSWERED /tmp/said || [ $n = 240 ]; do sleep 1; n=$((n+1)); done
cat /tmp/said; grep -q ANSWERED /tmp/said || echo NO ANSWER, FAILED; sizes replied
echo x | dd of=/d/other conv=fsync 2>/dev/null
echo READY; sleep 999
"""


def trial(tar, case, system):
    kind, options = run.SYSTEMS[system]
    fill = lambda v: json.loads(re.sub(r"\{root\}", "/d", re.sub(r"\{work\}", "/d/work", json.dumps(v))))
    with tempfile.TemporaryDirectory() as where:
        run.INIT = INIT
        run.build(where, "")
        tools = f"{where}/tools"
        os.mkdir(tools)
        subprocess.run(["tar", "xf", tar, "-C", tools, "usr", "lib", "lib64", f"srv/{case['server']}"], check=True)
        call = {"tool": case["tool"], "args": case["args"]}
        with open(f"{tools}/call.json", "w") as f:
            json.dump([case["cmd"], fill([call])], f)
        for name, body in case["files"].items():
            path = f"{tools}/before/{name}"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(base64.b64decode(body))
        with open(f"{tools}/driver.js", "w") as f:
            f.write(DRIVER)
        disk = f"{where}/disk"
        with open(disk, "wb") as f:
            f.truncate(320 << 20)
        subprocess.run([f"mkfs.{kind}", "-q", disk], check=True, capture_output=True)
        subprocess.run(["mkfs.ext4", "-q", "-d", tools, f"{where}/tools.img", "900M"], check=True, capture_output=True)
        subprocess.run(["rm", "-r", tools], check=True)
        more = ["-m", "900", "-drive", f"file={where}/tools.img,format=raw,if=virtio,readonly=on"]
        first = run.boot(where, disk, kind, options, "write", 0.3, more)
        second = run.boot(where, disk, kind, options, "look", 0, more)
    sizes = {}
    for line in first + second:
        m = re.search(r"SIZE (\w+) (\d+) (.*)", line)
        if m:
            sizes.setdefault(m[3], {})[m[1]] = int(m[2])
    return {"server": case["server"], "tool": case["tool"], "system": system, "files": sizes,
            "replies": [line for line in first if line.startswith("REPLY")], "answered": any("ANSWERED" in s for s in first),
            "problems": [line for line in first + second if "FAILED" in line or "not found" in line]}


def main():
    with open(sys.argv[2], encoding="utf-8") as f:
        cases = [json.loads(line) for line in f]
    with cf.ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool:
        for done in cf.as_completed([pool.submit(trial, sys.argv[1], c, s) for c in cases for s in sys.argv[3:] or ["xfs"]]):
            print(json.dumps(done.result()), flush=True)


if __name__ == "__main__":
    main()
