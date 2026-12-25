"""Works out what a power cut could leave on disk, from one recording of the call.

A killed process leaves everything it wrote in the system's cache. A power cut also loses what was written but never
flushed with fsync. The model: names, sizes set by truncation and deletions reach the disk at once and in order, while
written data only gets there when it is flushed. POSIX allows this. `ext4` adds two protections that ext4 has by
default: replacing a file by renaming, and emptying a file and closing it again, both flush the new data.
"""
import codecs
import os
import re
import stat

CALLS = ("open openat creat close dup dup2 dup3 fcntl lseek read readv write writev pwrite64 pwritev pwritev2 "
         "ftruncate truncate fallocate copy_file_range sendfile rename renameat renameat2 unlink unlinkat rmdir mkdir "
         "mkdirat link linkat symlink symlinkat fsync fdatasync sync syncfs clone clone3 fork vfork").split()
STRING = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"(\.\.\.)?')
DONE = re.compile(r"(\d+)\s+(\w+)\((.*)\)\s+= (-?\d+)(.*)", re.S)


class Unclear(Exception):
    """The recording cannot be followed, so nothing can be said."""


class File:
    def __init__(self, data=b""):
        self.data, self.safe, self.emptied = bytearray(data), bytes(data), False
        self.copy = None  # of the data, so that an unchanged file is not copied at every step

    def write(self, at, new):
        if at > len(self.data):
            self.data.extend(bytes(at - len(self.data)))
        self.data[at:at + len(new)] = new
        self.copy = None

    def now(self):
        if self.copy is None:
            self.copy = bytes(self.data)
        return self.copy

    def resize(self, size):
        self.emptied |= size == 0 < len(self.data)
        self.data = self.data[:size].ljust(size, b"\0")
        self.copy = None
        self.safe = self.safe[:size].ljust(size, b"\0")

    def flush(self):
        self.safe = self.now()


class Open:
    """An open file. Copies of its descriptor share the position."""
    def __init__(self, file, at=0, flags=""):
        self.file, self.at = file, at
        self.append, self.sync = "O_APPEND" in flags, "SYNC" in flags


class Disk:
    def __init__(self, root, pids):
        """Reads the present state. Everything in it counts as flushed."""
        self.root, self.files, self.folders, self.tables = root, {}, set(), {}
        for base, dirs, names in os.walk(root):
            self.folders.add(base)
            for path in (os.path.join(base, n) for n in names + dirs):
                if os.path.islink(path):
                    self.files[path] = os.readlink(path)
                elif os.path.isfile(path):
                    with open(path, "rb") as f:
                        self.files[path] = File(f.read())
        for pid in pids:
            table = {}
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    file = self.files.get(os.readlink(f"/proc/{pid}/fd/{fd}"))
                    with open(f"/proc/{pid}/fdinfo/{fd}") as f:
                        info = dict(line.split(":", 1) for line in f if ":" in line)
                except OSError:
                    continue
                if file:
                    flags = int(info["flags"], 8)
                    table[int(fd)] = Open(file, int(info["pos"]), ("O_APPEND " if flags & os.O_APPEND else "")
                                          + ("O_SYNC" if flags & os.O_DSYNC else ""))
            for thread in os.listdir(f"/proc/{pid}/task"):
                self.tables[int(thread)] = table

    def now(self, safe=True):
        """What a power cut would leave at this moment, or with safe=False, a killed process."""
        return tuple(sorted((path, f if isinstance(f, str) else f.safe if safe else f.now())
                            for path, f in self.files.items())), tuple(sorted(self.folders))

    def path(self, folder, name):
        # Older calls do not say which folder a relative name is in. A wrong guess shows up in the final comparison.
        return os.path.normpath(os.path.join(folder or f"{self.root}/work", name))


def text(escaped):
    return codecs.escape_decode(escaped.encode())[0]


def joined(lines):
    """Finished calls only, in order. Calls that overlapped with another are logged in two parts."""
    begun = {}
    for line in lines:
        pid, _, rest = line.rstrip("\n").partition(" ")
        rest = rest.lstrip()
        if rest.endswith("<unfinished ...>"):
            begun[pid] = rest[:-len("<unfinished ...>")].rstrip()
        elif rest.startswith("<... "):
            yield f"{pid} {begun.pop(pid, '')}{rest.partition('resumed>')[2]}"
        else:
            yield f"{pid} {rest}"


def replay(disk, lines, reply_pipe, ext4=False):
    """Yields (what was just done, whether the reply is out) after every call that may matter."""
    calls = [m.groups() for m in map(DONE.match, joined(lines)) if m]
    parents = {int(result): (int(pid), "CLONE_THREAD" in args) for pid, name, args, result, _ in calls
               if name in ("clone", "clone3", "fork", "vfork") and int(result) > 0}

    def table(pid):
        if pid not in disk.tables:
            if pid not in parents:
                raise Unclear(f"process {pid} appeared from nowhere")
            parent, thread = parents[pid]
            disk.tables[pid] = table(parent) if thread else dict(table(parent))
        return disk.tables[pid]

    # A server may send other messages first, such as log lines. The last one is the reply.
    waiting = sum(name.startswith("write") and f"<{reply_pipe}>" in args[:99] and int(result) >= 0
                  for _, name, args, result, _ in calls)
    for pid, name, args, result, rest in calls:
        result = int(result)
        if result < 0 or name in ("clone", "clone3", "fork", "vfork"):
            continue
        fds, files = table(int(pid)), disk.files
        fd = re.match(r"(\d+)(?:<((?:[^>\\]|\\.)*)>)?", args)
        number, where = (int(fd[1]), fd[2] or "") if fd else (None, "")
        fh = fds.get(number)
        inside = where.startswith(disk.root + "/")
        if name in ("open", "openat", "creat"):
            path = text((re.match(r"<(.*)>", rest) or ["", ""])[1]).decode(errors="surrogateescape")
            tail = STRING.sub("", args)
            fds.pop(result, None)
            if "O_TMPFILE" in tail:  # it has no name, so nothing of it is left after a crash
                fds[result] = Open(File())
                continue
            if not path.startswith(disk.root + "/") or path in disk.folders:
                continue
            if path not in files:
                if "O_CREAT" not in tail and name != "creat":
                    raise Unclear(f"unknown file {path}")
                files[path] = File()
            if "O_TRUNC" in tail or name == "creat":
                files[path].resize(0)
            fds[result] = Open(files[path], 0, tail)
        elif name == "close":
            if fds.pop(number, None) and ext4 and fh.file.emptied:
                fh.file.flush()
                fh.file.emptied = False
        elif name in ("dup", "dup2", "dup3") or name == "fcntl" and "F_DUPFD" in args:
            fds.pop(result, None)
            if fh:
                fds[result] = fh
            continue
        elif name == "lseek" or name in ("read", "readv"):
            if fh:
                fh.at = result if name == "lseek" else fh.at + result
            continue
        elif name in ("write", "writev", "pwrite64", "pwritev", "pwritev2"):
            if where == reply_pipe:
                waiting -= 1
            elif not fh:
                if inside:
                    raise Unclear(f"write to an unknown file {where}")
                continue
            else:
                parts = STRING.findall(args)
                new = b"".join(text(part) for part, _ in parts)[:result]
                if len(new) < result:
                    raise Unclear("a write was too long to record")
                if name.startswith("p"):
                    fh.file.write(int(args.rsplit(", ", 2)[-2 if name == "pwritev2" else -1]), new)
                else:
                    at = len(fh.file.data) if fh.append else fh.at
                    fh.file.write(at, new)
                    fh.at = at + result
                if fh.sync:
                    fh.file.flush()
        elif name in ("copy_file_range", "sendfile"):
            # each end is followed by where to start, or by NULL to go on from the descriptor's own position
            ends = re.findall(r"(\d+)<([^>]*)>(?:, (?:\[(\d+)\]|NULL))?", args)
            source, target = ends if name == "copy_file_range" else ends[::-1]
            src, out = fds.get(int(source[0])), fds.get(int(target[0]))
            if not out:
                continue
            if not src and not source[2]:
                raise Unclear(f"a {name} that cannot be followed")
            if src:
                data = src.file.data
            else:
                with open(source[1], "rb") as f:
                    data = f.read()
            start = int(source[2] or src.at)
            out.file.write(int(target[2] or out.at), data[start:start + result])
            if not source[2]:
                src.at += result
            if not target[2]:
                out.at += result
        elif name == "ftruncate" and fh:
            fh.file.resize(int(re.search(r", (\d+)$", args)[1]))
        elif name == "fallocate" and fh:
            mode, start, length = re.search(r", (\w+), (\d+), (\d+)$", args).groups()
            if mode != "0":
                raise Unclear("an unusual fallocate")
            fh.file.resize(max(len(fh.file.data), int(start) + int(length)))
        elif name in ("fsync", "fdatasync"):
            if fh:
                fh.file.flush()
        elif name in ("sync", "syncfs"):
            for f in files.values():
                if isinstance(f, File):
                    f.flush()
        elif name in ("rename", "renameat", "renameat2", "unlink", "unlinkat", "rmdir", "mkdir", "mkdirat", "link",
                      "linkat", "symlink", "symlinkat", "truncate"):
            names = [text(s).decode(errors="surrogateescape") for s, _ in STRING.findall(args)]
            shown = [text(s).decode(errors="surrogateescape") for s in re.findall(r"(?:AT_FDCWD|\d+)<([^>]*)>", args)]
            if name.startswith("symlink"):
                files[disk.path(shown and shown[0], names[1])] = names[0]
            else:
                paths = [disk.path(shown and shown[min(i, len(shown) - 1)], n) for i, n in enumerate(names)]
                _change_names(disk, name, args, paths, ext4)
        else:
            continue
        yield " ".join([name, os.path.relpath(where, disk.root) if inside else
                        " -> ".join(os.path.basename(s) for s, _ in STRING.findall(args)[:2])
                        if name[:2] in ("op", "cr", "re", "un", "li", "rm", "mk", "sy") else ""]).strip(), not waiting


def _change_names(disk, name, args, paths, ext4):
    files, old, new = disk.files, paths[0], paths[-1]
    inside = [p.startswith(disk.root + "/") for p in (old, new)]
    if inside != [True, True]:
        if any(inside):
            raise Unclear("a file moved in or out of the test folder")
    elif name.startswith("mkdir"):
        disk.folders.add(old)
    elif name == "rmdir" or "AT_REMOVEDIR" in args:
        disk.folders.discard(old)
    elif name.startswith("unlink"):
        files.pop(old, None)
    elif name == "truncate":
        files[old].resize(int(re.search(r", (\d+)$", args)[1]))
    elif name.startswith("link"):
        files[new] = files[old]
    elif "RENAME_EXCHANGE" in args:
        raise Unclear("files were exchanged")
    elif old in files:
        if ext4 and new in files and isinstance(files[old], File):
            files[old].flush()
        files[new] = files.pop(old)
    else:
        move = lambda p: new + p[len(old):] if p == old or p.startswith(old + "/") else p
        disk.files = {move(p): f for p, f in files.items()}
        disk.folders = {move(p) for p in disk.folders}


def leftovers(disk, lines, reply_pipe, ext4=False):
    """The states that a power cut can leave and a kill, at that moment, cannot: {state: [what came before it, seen before the reply, seen after]}.
    Also the very last state. `disk` is as it was before the call, and is changed."""
    found, last = {}, disk.now()
    seen, answered = {last}, set()
    for step, replied in replay(disk, lines, reply_pipe, ext4):
        (answered if replied else seen).add(disk.now(safe=False))
        last = disk.now()
        found.setdefault(last, [step, False, False])[1 + replied] = True
    real = Disk(disk.root, []).now()
    steady = lambda state: ([f for f in state[0] if not f[0].endswith("-shm")], state[1])  # written through memory
    if steady(disk.now(safe=False)) != steady(real):
        raise Unclear("the recording does not lead to the files that are really there")
    # A state that a kill can leave too is only of interest if the caller has already been told that all went well.
    return {s: how for s, how in found.items() if s not in answered and (s not in seen or how[2])}, last


def restore(state, source, root):
    """Writes a state to a new folder, and points stored absolute paths at it."""
    files, folders = state
    move = lambda p: root + p[len(source):]
    for folder in folders:
        os.makedirs(move(folder), exist_ok=True)
    for path, body in files:
        if isinstance(body, str):
            os.symlink(body.replace(source, root), move(path))
            continue
        with open(move(path), "wb") as f:
            f.write(body.replace(source.encode(), root.encode()))
        if os.path.isfile(path):
            os.chmod(move(path), stat.S_IMODE(os.stat(path).st_mode))
