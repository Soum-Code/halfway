"""Checks the model in halfway/power.py against real power cuts.

A virtual machine writes some files, then its power is cut: the emulator is killed, so all that the guest had not yet
sent to its disk is gone. It boots again and lists what is left.

    docker build -t halfway-powertest powertest
    docker run --rm --network none -v "$PWD/powertest:/app:ro" halfway-powertest python3 run.py [REPEATS]
"""
import collections
import concurrent.futures as cf
import glob
import itertools
import lzma
import os
import subprocess
import sys
import tempfile
import time

KERNEL = glob.glob("/lib/modules/*")[0].rsplit("/", 1)[1]
SYSTEMS = {"ext4": ("ext4", "rw"), "ext4 noauto_da_alloc": ("ext4", "noauto_da_alloc"),
           "xfs": ("xfs", "rw"), "btrfs": ("btrfs", "rw")}
# When the power goes. Any program that flushes a file of its own also makes the system write down recent renames.
CUTS = {"another program flushes, then cut": ("echo x | flushed /d/other", 0.3), "cut after 8 s": (":", 8)}
FILES = ["replace", "replace_flushed", "new", "rewrite", "append"]
INIT = r"""#!/bin/sh
/bin/busybox --install -s /bin
mount -t proc p /proc; mount -t devtmpfs d /dev
while read m; do insmod /m/$m 2>/dev/null; done < /m/order
set -- $(cat /proc/cmdline | tr ' ' '\n' | sed -n 's/^t=//p' | tr '|' ' ')
flushed() { dd of=$1 conv=fsync 2>/tmp/e || echo FAILED to flush; }
mkdir /d /tmp; mount -t $1 -o $2 /dev/vda /d || echo MOUNT FAILED
if [ $3 = look ]; then
  for f in FILES; do
    if [ ! -e /d/$f ]; then s=absent; elif [ ! -s /d/$f ]; then s=EMPTY; else s=$(tr '\n' , < /d/$f); fi
    echo "FOUND $f $s"
  done
  echo READY; sleep 99
fi
for f in replace replace_flushed rewrite append; do echo old > /d/$f; done; sync; sleep 1
echo new > /d/t1; mv /d/t1 /d/replace
echo new | flushed /d/t2; mv /d/t2 /d/replace_flushed
echo new > /d/t3; mv /d/t3 /d/new
echo new > /d/rewrite
echo new >> /d/append
EXTRA
echo READY; sleep 999
""".replace("FILES", " ".join(FILES))


def build(where, extra):
    root = f"{where}/root"
    for d in ("bin", "proc", "dev", "m"):
        os.makedirs(f"{root}/{d}")
    subprocess.run(["cp", "/bin/busybox", f"{root}/bin/"], check=True)
    os.symlink("busybox", f"{root}/bin/sh")
    order = []
    for module in ("virtio_blk", "xfs", "btrfs"):
        listed = subprocess.run(["modprobe", "-S", KERNEL, "--show-depends", module], capture_output=True, text=True)
        for path in (line.split()[1] for line in listed.stdout.splitlines() if line.startswith("insmod")):
            name = os.path.basename(path).removesuffix(".xz")
            if name not in order:
                order.append(name)
                with lzma.open(path) as packed, open(f"{root}/m/{name}", "wb") as f:
                    f.write(packed.read())
    with open(f"{root}/m/order", "w") as f:
        f.write("\n".join(order) + "\n")
    with open(f"{root}/init", "w") as f:
        f.write(INIT.replace("EXTRA", extra))
    os.chmod(f"{root}/init", 0o755)
    subprocess.run(f"cd {root} && find . | cpio -o -H newc --quiet > {where}/initrd", shell=True, check=True)


def boot(where, disk, kind, options, mode, wait, more=()):
    """Runs the machine until it is ready and `wait` seconds longer, then cuts its power. Returns what it printed."""
    vm = subprocess.Popen(
        ["qemu-system-x86_64", "-accel", "tcg", "-m", "384", "-nographic", "-no-reboot", "-net", "none",
         "-kernel", f"/boot/vmlinuz-{KERNEL}", "-initrd", f"{where}/initrd",
         "-append", f"console=ttyS0 quiet panic=1 t={kind}|{options}|{mode}",
         "-drive", f"file={disk},format=raw,if=virtio", *more],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    said = []
    for line in vm.stdout:
        said.append(line.strip())
        if os.environ.get("SHOW"):
            print(line.rstrip(), file=sys.stderr, flush=True)
        if line.strip().endswith("READY"):
            time.sleep(wait)
            break
    vm.kill()
    vm.wait()
    return said


def trial(system, cut):
    kind, options = SYSTEMS[system]
    extra, wait = CUTS[cut]
    with tempfile.TemporaryDirectory() as where:
        build(where, extra)
        disk = f"{where}/disk"
        with open(disk, "wb") as f:
            f.truncate(320 << 20)
        subprocess.run([f"mkfs.{kind}", "-q", disk], check=True, capture_output=True)
        first = boot(where, disk, kind, options, "write", wait)
        second = boot(where, disk, kind, options, "look", 0)
    found = dict(line.split("FOUND ")[1].split(" ", 1) for line in second if "FOUND " in line)
    if len(found) != len(FILES) or any("FAILED" in line for line in first + second):
        raise RuntimeError("\n".join(first[-9:] + second[-9:]))
    return system, cut, found


def main():
    repeats = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    seen = collections.defaultdict(collections.Counter)
    with cf.ThreadPoolExecutor(4) as pool:
        for system, cut, found in pool.map(lambda a: trial(*a[:2]), itertools.product(SYSTEMS, CUTS, range(repeats))):
            for name, state in found.items():
                seen[cut, system][name, state.strip(",")] += 1
    for cut in CUTS:
        print(f"\n{cut}\n\n| | " + " | ".join(FILES) + " |\n|---" * 1 + "|---" * len(FILES) + "|")
        for system in SYSTEMS:
            cells = [", ".join(f"{s} ({n})" for (f, s), n in seen[cut, system].items() if f == name) for name in FILES]
            print(f"| {system} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
