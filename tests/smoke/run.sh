#!/usr/bin/env bash
# Container smoke test (PLAN step 0.2). Run inside the container, e.g. `scripts/dev.sh test`.
# Checks: SST version, building a custom element library, and loading/running it.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "== sst --version"
sst --version
sst --version | grep -q "16.0.0" || { echo "SMOKETEST FAIL: expected SST 16.0.0"; exit 1; }

echo "== build smoketest element"
make -s -C "$here/sst_element" clean all

echo "== run two-pinger simulation"
out="$(sst --add-lib-path="$here/sst_element/build" "$here/sst_element/pinger_test.py" 2>&1)"
echo "$out"

passes="$(grep -c "^SMOKETEST PASS" <<<"$out" || true)"
# 5 rounds each: messages alternate every 10 ns, the 10th lands at t=100 ns.
if [[ "$passes" == "2" ]] && grep -q "t=100 ns  pinger 0 received 'pong 5'" <<<"$out"; then
  echo "SMOKETEST OK"
else
  echo "SMOKETEST FAIL"; exit 1
fi
