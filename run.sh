#!/bin/sh
# Runs a command in the test image: no network, no spare privileges, source mounted read-only.
# SERVER=/folder makes that folder available, read-only, as /server.
cd "$(dirname "$0")" || exit 1
SRC=$(pwd -W 2>/dev/null || pwd)
MSYS_NO_PATHCONV=1 exec docker run --rm --network none --cap-drop ALL --cap-add SYS_PTRACE \
  --memory "${MEM:-1300m}" --cpus "${CPUS:-4}" --pids-limit 1024 --read-only \
  --tmpfs /tmp:exec,size=1g --tmpfs /var/tmp --tmpfs /home/app:uid=1000 -v "$SRC:/app:ro" ${SERVER:+-v "$SERVER:/server:ro"} "${IMAGE:-halfway}" "$@"
