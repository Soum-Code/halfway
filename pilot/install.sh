#!/bin/sh
# Installs one package into its own folder without running its install scripts.
# The one exception is the well-known SQLite driver, which needs its binary.
slug=$(echo "$1" | sed 's/@[^@/]*$//; s/^@//; s#/#__#g')
mkdir -p "/srv/$slug" && cd "/srv/$slug" || exit 0
if timeout 150 npm install --ignore-scripts --omit=dev --no-audit --no-fund --loglevel=error "$1" >install.log 2>&1; then
  [ -d node_modules/better-sqlite3 ] && timeout 100 npm rebuild better-sqlite3 >>install.log 2>&1
  size=$(du -sm . | cut -f1)
  [ "$size" -gt 400 ] && { rm -rf node_modules; echo "too big: ${size}MB" >FAILED; }
else
  rm -rf node_modules; echo "npm install failed" >FAILED
fi
echo "$slug $(cat FAILED 2>/dev/null || echo ok)"
