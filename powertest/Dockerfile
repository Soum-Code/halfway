# A small virtual machine whose power can really be cut. See powertest/run.py.
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends qemu-system-x86 linux-image-cloud-amd64 \
      busybox-static cpio e2fsprogs xfsprogs btrfs-progs python3 kmod && rm -rf /var/lib/apt/lists/*
WORKDIR /app
