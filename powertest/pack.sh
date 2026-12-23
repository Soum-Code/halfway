#!/bin/sh
# Packs node, its libraries and some servers from the study's image: sh powertest/pack.sh SERVER ... > servers.tar
MSYS_NO_PATHCONV=1 exec docker run --rm --network none --entrypoint sh "${IMAGE:-halfway-study}" -c '
  cd / && for s; do set -- "$@" srv/$s; shift; done
  tar chf - --ignore-failed-read lib64/ld-linux-x86-64.so.2 usr/local/bin/node \
    $(ldd usr/local/bin/node | sed -n "s/.*=> \/\([^ ]*\).*/\1/p") "$@"' sh "$@"
