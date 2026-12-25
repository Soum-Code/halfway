"""Kills a tool at each point where it changes something, retries, and judges."""
import copy as copying
import difflib
import itertools
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import power
from .session import Died, Session, fill
from .state import DATABASE, clean as clean_text, mask, snapshot, words
from .trace import Tracer

SAFE, LITTER, BLOCKED, DUPLICATED, TORN, STUCK, UNKNOWN = (
    "safe", "litter", "blocked", "duplicated", "torn", "stuck", "cannot tell")
WORST_FIRST = [STUCK, TORN, DUPLICATED, BLOCKED, LITTER, SAFE]
PROMISE_KEPT = (SAFE, LITTER, BLOCKED)  # the data ends up right


class Explorer:
    def __init__(self, spec, case, scratch, max_points=60, timeout=20):
        self.spec, self.case, self.max_points, self.timeout = spec, case, max_points, timeout
        self.scratch = tempfile.mkdtemp(dir=scratch)
        self.base = f"{self.scratch}/r0000"  # as long as the names of its copies, see fresh()
        self.runs = itertools.count(1)  # safe to share between threads
        self.clean = None  # what undisturbed runs lead to, once run() has found out
        self.known = set()  # words that every clean run agrees on

    def open(self, root):
        return Session(self.spec["cmd"], root, self.spec.get("env"), self.timeout)

    def invoke(self, session, call, root, stop=lambda: False):
        return session.call(call["tool"], fill(call.get("args", {}), root), stop)

    def prepare(self):
        """Builds the starting state once. Every run begins from a copy of it."""
        if self.case.get("base"):
            return copy(self.case["base"], self.base)
        os.makedirs(f"{self.base}/work")
        for name, text in self.spec.get("files", {}).items():
            path = f"{self.base}/work/{name}"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        os.makedirs(f"{self.base}/home")
        for cmd in self.spec.get("prepare", []):
            subprocess.run(fill(cmd, self.base), check=True, cwd=f"{self.base}/work", capture_output=True,
                           env={**os.environ, "HOME": f"{self.base}/home"})
        s = self.open(self.base)
        try:
            for step in self.case.get("setup", []):
                r = self.invoke(s, step, self.base)
                if r.get("isError"):
                    raise ValueError(f"setup call failed: {str(r)[:300]}")
        finally:
            s.close()

    def view(self, state):
        out = []
        for path, body in state:
            lines = mask(body, self.known).splitlines()
            if body.startswith(DATABASE):
                lines.sort()  # rows have no order, and random IDs would give them one
            out.append((mask(path, self.known), "\n".join(lines)))
        return sorted(out)

    def fresh_name(self):
        return f"{self.scratch}/r{next(self.runs):04d}"

    def fresh(self):
        root = self.fresh_name()
        copy(self.base, root)
        return root

    def complete(self, times=1, root=None, starts=1):
        """Calls the tool normally; returns (all calls worked, raw final state)."""
        root = root or self.fresh()
        ok = True
        for _ in range(starts - 1):
            self.open(root).close()
        s = self.open(root)
        try:
            for _ in range(times):
                ok = not self.invoke(s, self.case, root).get("isError") and ok
        finally:
            s.close()
        return ok, snapshot(root)

    def traced(self, kill_at=None):
        root = self.fresh()
        s = self.open(root)
        try:
            t = Tracer(s, root, f"{root}.log", kill_at)
            try:
                reply = self.invoke(s, self.case, root, stop=t.killed if kill_at else lambda: False)
                t.settle()
            except Died:
                reply = None
        finally:
            s.kill()
        events = t.finish()
        if t.outside:
            raise ValueError(f"it changes files outside the test folder, which are not checked: {', '.join(t.outside[:3])}")
        return root, events, reply

    def points(self):
        _, events, reply = self.traced()
        if reply is None or reply.get("isError"):
            raise ValueError(f"tool call failed: {str(reply)[:300]}")
        replies = [i for i, e in enumerate(events) if e.target == "reply"]
        return events[:replies[-1] + 1] if replies else events

    def steps(self, events):
        return [(e.syscall, mask(e.target, self.known)) for e in events]

    def crash(self, events, k, clean, attempts=15):
        """Kills at event k. Tries again if the kill missed or threads ran in another order."""
        aim = events[k]
        for _ in range(attempts):
            root, seen, _ = self.traced(aim)
            # If a child process was the one killed, the server may still manage
            # to reply. That is harmless; any further change to disk is not.
            wanted = [e for e in events[:k + 1] if events[k].first or e.thread == events[k].thread]
            late = {e.target for e in seen[len(wanted):]} - {"reply"}
            if self.steps(seen[:len(wanted)]) == self.steps(wanted):
                if seen[len(wanted) - 1].cut and not late:
                    break
                # Unrelated calls shift the count from run to run: aim at the new one.
                aim = aim._replace(nth=seen[len(wanted) - 1].nth)
            shutil.rmtree(root, ignore_errors=True)
        else:
            return {"point": k, "verdict": UNKNOWN, "why": "could not hit this point reliably"}
        out = {"point": k, "at": " ".join(self.steps(events)[k])}
        out |= self.recover(root, clean)
        shutil.rmtree(root, ignore_errors=True)
        return out

    def recover(self, root, clean):
        """Restarts the server on what is left, repeats the call and judges the result."""
        broken = self.view(snapshot(root))
        verdict, after, why = self.retry(root, clean)
        if verdict == STUCK:  # is it for good, or only until a leftover lock expires?
            age(root)
            later, state, _ = self.retry(root, clean)
            if later != STUCK:
                verdict = BLOCKED if later in PROMISE_KEPT else later
                after, why = state, f"refused at first ({why}), accepted after an hour"
        out = {"verdict": verdict}
        if verdict != SAFE:
            lost = self.kept - content(after or broken)
            closest = min((diff(once, after or broken) for once, _, _ in clean), key=len)
            out |= {"why": why, "diff": closest, "lost": sorted(lost)[:20]}
        return out

    def record(self):
        """One undisturbed call: its folder, the disk before it, everything it did, and the reply's pipe."""
        root = self.fresh()
        s = self.open(root)
        try:
            t = Tracer(s, root, f"{root}.log", record=power.CALLS)
            disk = power.Disk(root, s.pids())
            reply = self.invoke(s, self.case, root)
            t.settle()
        finally:
            s.kill()
        lines = t.stop()
        if reply.get("isError"):
            raise power.Unclear(f"the recorded call failed: {str(reply)[:300]}")
        return root, disk, lines, t.reply_pipe

    def power(self, workers=4):
        """What power cuts do that kills cannot. To be called after run(), which finds out what is normal."""
        try:
            return self._power(workers)
        except Exception as err:  # such as a log line in a form not seen before: the kills still have their verdict
            return {"verdict": UNKNOWN, "why": f"{type(err).__name__}: {err}"}

    def _power(self, workers):
        root, disk, lines, pipe = self.record()
        found = {ext4: power.leftovers(copying.deepcopy(disk), lines, pipe, ext4) for ext4 in (False, True)}
        states = {**found[True][0], **found[False][0]}
        chosen = [list(states)[i] for i in sample(len(states), self.max_points)]

        def restored(state):
            to = self.fresh_name()
            power.restore(state, root, to)
            return to

        def test(state):
            step, before, after = states[state]
            to = restored(state)
            call, _, target = step.partition(" ")
            hit = {"after": f"{call} {mask(clean_text(target, root), self.known)}".strip(), "after_reply": after,
                   "ext4": state in found[True][0], **self.recover(to, self.clean)}
            shutil.rmtree(to, ignore_errors=True)
            if hit["verdict"] == DUPLICATED and not before:
                hit["verdict"] = SAFE  # the call was already answered, so nobody repeats it because of this
            return hit

        with ThreadPoolExecutor(workers) as pool:
            hits = list(pool.map(test, chosen))

        def forgotten(ext4):
            """Whether the call was answered but its effect is gone, once the server is started again."""
            to = restored(found[ext4][1])
            try:
                after = self.view(self.complete(times=0, root=to)[1])
            except Died:
                return True
            return all(Counter(once) - Counter(after) for once, _, _ in self.clean)

        def worst(hits):
            return next((v for v in WORST_FIRST if any(h["verdict"] == v for h in hits)), SAFE)

        verdict = worst(hits)
        if verdict in PROMISE_KEPT and len(chosen) < len(states):
            verdict = UNKNOWN
        on_ext4 = [h for h in hits if h["ext4"]]
        return {"verdict": verdict, "why": "", "states": len(states), "tried": len(chosen), "hits": hits,
                "lost_old_data": any(h.get("lost") for h in hits), "forgotten": forgotten(False),
                "ext4": {"verdict": worst(on_ext4), "lost_old_data": any(h.get("lost") for h in on_ext4),
                         "forgotten": forgotten(True)}}

    def restarted(self, starts):
        """What one call and two calls lead to, without a crash, if the server is started several times."""
        _, once = self.complete(starts=starts)
        root = self.fresh()
        self.complete(root=root)
        ok, twice = self.complete(root=root, starts=starts - 1)
        return self.view(once), self.view(twice), ok

    def retry(self, root, clean):
        try:
            ok, after = self.complete(root=root)
        except Died as e:
            return STUCK, None, str(e)
        after = self.view(after)
        return judge(ok, after, clean), after, "" if ok else "the retry returned an error"

    def run(self, workers=4, only=None):
        self.prepare()
        clean = [self.complete() for _ in range(3)]
        if not all(ok for ok, _ in clean):
            return {"verdict": UNKNOWN, "why": "the call fails even without a crash"}
        try:
            traces = [self.points() for _ in range(2)]
        except ValueError as err:
            return {"verdict": UNKNOWN, "why": str(err)}
        self.known = set.intersection(
            *(words(part for item in state for part in item) for _, state in clean)
        ) | set.intersection(*(words(e.target for e in events) for events in traces))
        clean = [(ok, self.view(state)) for ok, state in clean]
        once, start, events = clean[0][1], self.view(snapshot(self.base)), traces[0]
        if any(state != once for _, state in clean):
            return {"verdict": UNKNOWN, "why": "clean runs differ from each other",
                    "diff": diff(once, next(s for _, s in clean if s != once))}
        twice_ok, twice = self.complete(times=2)
        twice = self.view(twice)
        # A retry also means a second start, and a third if it had to wait. A start may change things by itself.
        clean = [(once, twice, twice_ok), self.restarted(2), self.restarted(3)]
        # older data that neither calls nor restarts would touch, so it must survive a crash as well
        self.kept = content(start)
        for one, two, _ in clean:
            self.kept &= content(one) & content(two)
        self.clean = clean
        reachable = [k for k, e in enumerate(events) if e.reachable]
        chosen = only if only is not None else [
            reachable[i] for i in sample(len(reachable), self.max_points)]
        with ThreadPoolExecutor(workers) as pool:
            hits = list(pool.map(lambda k: self.crash(events, k, clean), chosen))
        judged = [h for h in hits if h["verdict"] != UNKNOWN]
        verdict = next((v for v in WORST_FIRST if any(h["verdict"] == v for h in judged)), UNKNOWN)
        why = {}
        if verdict in PROMISE_KEPT and only is None and len(judged) < len(events):
            # never pass a tool on partial evidence
            why = {"why": f"nothing worse than '{verdict}', but some crash points were not tested"}
            verdict = UNKNOWN
        return {
            "verdict": verdict, **why, "changes_state": once != start,
            "points": len(events), "tried": len(chosen), "judged": len(judged),
            "lost_old_data": any(h.get("lost") for h in judged),
            "events": [" ".join(step) for step in self.steps(events)], "crashes": hits,
            # what simpler checks would have concluded
            "baseline_twice": SAFE if twice == once and twice_ok else "changed or failed",
            "baseline_lost_reply": next((h["verdict"] for h in reversed(hits)
                                         if h["verdict"] != UNKNOWN and h["at"].endswith("reply")), UNKNOWN),
        }

    def cleanup(self):
        shutil.rmtree(self.scratch, ignore_errors=True)


def copy(source, root):
    """Both paths have the same length, so that replacing one with the other is safe even in a database."""
    assert len(source) == len(root)
    shutil.copytree(source, root, symlinks=True)
    for folder, _, files in os.walk(root):  # stored absolute paths must point at the copy
        for path in (os.path.join(folder, f) for f in files):
            if not os.path.isfile(path) or os.path.islink(path):
                continue
            with open(path, "rb") as f:
                old = f.read()
            new = old.replace(source.encode(), root.encode())
            if new != old:
                with open(path, "r+b") as f:
                    f.write(new)


def content(view):
    """The lines that say something, without the file they are in: moved data is not lost.
    Nor is the last record in a JSON list, which has no comma after it."""
    return Counter(line.strip(" \t,") for _, body in view for line in body.splitlines()
                   if re.search(r"\w", line.replace("<id>", "")))


def judge(ok, after, clean):
    """`clean` lists what undisturbed runs lead to: (state after one call, after two, whether two calls work).
    If calling twice fails anyway, an error after the crash may only mean "already done", so the state decides."""
    if not ok and clean[0][2]:
        return STUCK
    if any(after == once for once, _, _ in clean):
        return SAFE
    twice = any(after == state for _, state, _ in clean)
    if not twice and any(not Counter(once) - Counter(after) for once, _, _ in clean):
        return LITTER  # everything is right, plus leftover files
    if not ok:
        return STUCK
    return DUPLICATED if twice else TORN


def age(root, seconds=3600):
    """Makes everything look an hour old, instead of waiting for locks to expire."""
    for folder, _, files in os.walk(root):
        for path in [folder, *(os.path.join(folder, f) for f in files)]:
            t = os.lstat(path).st_mtime - seconds
            os.utime(path, (t, t), follow_symlinks=False)


def sample(n, limit):
    """All points, or an even spread that always includes the last one."""
    if n <= limit:
        return list(range(n))
    return sorted({round(i * (n - 1) / (limit - 1)) for i in range(limit)})


def diff(want, got):
    flat = lambda s: [f"{path}: {line}" for path, body in s for line in (body.splitlines() or [""])]
    lines = difflib.unified_diff(flat(want), flat(got), "ran once", "after crash and retry", n=0, lineterm="")
    return [line[:240] for line in lines][:40]
