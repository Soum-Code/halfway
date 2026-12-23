"""Watches, and optionally kills, a running server at a chosen system call."""
import os
import re
import shutil
import subprocess
import time
from collections import Counter
from typing import NamedTuple

from .state import clean

FD_CALLS = "write writev pwrite64 pwritev ftruncate fallocate copy_file_range sendfile".split()
PATH_CALLS = ("open openat creat rename renameat renameat2 unlink unlinkat rmdir mkdir "
              "mkdirat link linkat symlink symlinkat truncate").split()
CALLS = ",".join("?" + c for c in FD_CALLS + PATH_CALLS)
LINE = re.compile(r"^(\d+)\s+(\w+)\((.*)")


class Event(NamedTuple):
    syscall: str
    nth: int       # strace counts per thread and per system call, so we do too
    target: str    # "reply", or the path being changed
    first: bool = True     # False if another thread gets to the same count earlier
    thread: int | None = None  # its place among the threads we attached to
    cut: bool = False      # True if the process died before the call could finish

    @property
    def reachable(self):
        return self.first or self.thread is not None


def check():
    """Why strace cannot be used here, or None. To be asked before any tool is called."""
    if not shutil.which("strace"):
        return "strace is not installed"
    with subprocess.Popen(["sleep", "9"]) as other:
        try:
            with subprocess.Popen(["strace", "-o", "/dev/null", "-p", str(other.pid)],
                                  stderr=subprocess.PIPE, text=True) as strace:
                line = strace.stderr.readline()
                strace.kill()
        finally:
            other.kill()
    return None if "attached" in line else f"strace may not watch other processes ({line.strip()})"


class Tracer:
    def __init__(self, session, root, log, kill_at=None, record=None):
        """`record` lists the calls to log together with all their data."""
        self.root, self.log = root, log
        # Identified from our end: some servers move their output off descriptor 1.
        self.reply_pipe = f"pipe:[{os.fstat(session.proc.stdout.fileno()).st_ino}]"
        self.threads = [int(t) for p in session.pids() for t in sorted(os.listdir(f"/proc/{p}/task"), key=int)]
        cmd = ["strace", "-y", "-s", "4000000" if record else "0", "-o", log, "-e",
               "trace=" + (",".join("?" + c for c in record) if record else CALLS)]
        if kill_at:
            cmd += ["-e", f"inject={kill_at.syscall}:signal=SIGKILL:when={kill_at.nth}"]
        self.alone = ""
        if kill_at and not kill_at.first:
            pids = [self.threads[kill_at.thread]]  # follow that thread alone, so its count is the only one
            self.alone = f"{pids[0]} "  # strace then leaves the number out of its log
        else:
            pids = session.pids()
            cmd.append("-f")
        for p in pids:
            cmd += ["-p", str(p)]
        self.proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True)
        for _ in pids:  # one "attached" line per process
            line = self.proc.stderr.readline()
            if "attached" not in line:
                self.proc.kill()
                raise RuntimeError(f"strace could not attach: {line.strip()}")

    def killed(self):
        with open(self.log, errors="replace") as f:
            return "killed by SIGKILL" in f.read()

    def settle(self, quiet=0.25, limit=5):
        """Waits until the server stops changing things."""
        size, since, end = -1, time.monotonic(), time.monotonic() + limit
        while time.monotonic() < end and time.monotonic() - since < quiet:
            now = os.path.getsize(self.log)
            if now != size:
                size, since = now, time.monotonic()
            time.sleep(0.02)

    def stop(self):
        """Waits for strace to end; returns its log."""
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stderr.close()
        with open(self.log, errors="replace") as f:
            return [self.alone + line for line in f]

    def finish(self):
        lines = self.stop()
        self.outside = outside(lines, self.root)
        return parse(lines, self.root, self.reply_pipe, self.threads)


def outside(lines, root):
    """Files elsewhere that the server changed. Nothing about them is compared, so no verdict would hold."""
    found = set()
    for line in lines:
        m = LINE.match(line)
        if not m or " = -1 " in line:
            continue
        name, args = m[2], m[3]
        if name in FD_CALLS:
            paths = re.findall(r"^\d+<(/[^>]*)>", args)
        elif name in ("open", "openat") and not re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC)", args):
            continue
        else:  # a relative name belongs to the folder shown before it
            folder = re.match(r"(?:AT_FDCWD|\d+)<(.*?)>", args)
            paths = [os.path.join(folder[1] if folder else root, p) for p in re.findall(r'"([^"]*)"', args)]
        found |= {p for p in map(os.path.normpath, paths) if not p.startswith((root + "/", "/dev/", "/proc/"))
                  and not re.search(r"/#\d+( \(deleted\))?$", p)}  # a file without a name, such as our own for stderr
    return sorted(found)


def parse(lines, root, reply_pipe, threads=()):
    counts, seen, events, pending = Counter(), set(), [], {}
    for line in lines:
        m = LINE.match(line)
        if not m:  # "resumed", exit and signal lines
            done = re.match(r"(\d+)\s+<\.\.\. .* = [^?]", line)
            if done and done[1] in pending:
                i = pending.pop(done[1])
                events[i] = events[i]._replace(cut=False)
            continue
        pid, name, args = m.groups()
        counts[pid, name] += 1
        spot = name, counts[pid, name]
        target = _target(name, args, root, reply_pipe)
        if target:
            thread = threads.index(int(pid)) if int(pid) in threads else None
            events.append(Event(*spot, clean(target, root), spot not in seen, thread,
                                cut="<unfinished" in args or args.rstrip().endswith("= ?")))
            if "<unfinished" in args:
                pending[pid] = len(events) - 1
        seen.add(spot)
    return events


def _target(name, args, root, reply_pipe):
    if name in FD_CALLS:
        fd = re.match(r"\d+<(.*?)>(?:\(deleted\))?(?:,|\)| <unf)", args)
        if name in ("copy_file_range",):
            fd = re.search(r", \w+, \d+<(.*?)>,", args)
        if not fd:
            return None
        if fd[1] == reply_pipe:
            return "reply"
        return fd[1].replace(root, "") if fd[1].startswith(root) else None
    if name in ("open", "openat") and not re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC)", args):
        return None
    paths = re.findall(r'"([^"]*)"', args)
    if not paths or any(p.startswith("/") and not p.startswith(root) for p in paths):
        return None
    return " -> ".join(p.replace(root, "") for p in paths)
