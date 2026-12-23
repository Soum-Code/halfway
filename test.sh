#!/bin/sh
# The full test suite, split into seven independent containers.
cd "$(dirname "$0")" || exit 1
dir=$(mktemp -d); pids=
i=0
for k in "verdict and (order or two_file) or in_place_set or uneven or lock_file" \
         "verdict and forgiving or append_log or sql_one or random_name" \
         "verdict and sql_two or noisy_but or random_temp or unpredictable or expiring or order_number or create_once or row_order or elsewhere" \
         "only_reads or git_add or threads or missed or recent_starts" "not planted_verdict and not missed and not power and not last_message" \
         "power and (atomic or flushed)" "power and not atomic and not flushed or last_message"; do
  i=$((i+1))
  sh run.sh timeout 240 python -m pytest -q -p no:cacheprovider -k "$k" >"$dir/$i" 2>&1 & pids="$pids $!"
done
bad=0; for p in $pids; do wait "$p" || bad=1; done
cat "$dir"/*; rm -r "$dir"; exit $bad
