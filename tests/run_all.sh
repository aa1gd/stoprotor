#!/usr/bin/env bash
# Runs every test suite inside the container. Invoked by `scripts/dev.sh test` / `dev.ps1 test`.
# Later steps append suites here (pytest in P0.4, SST regression configs in Phase 1+).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "### smoke: container + SST custom element"
bash tests/smoke/run.sh

echo
echo "ALL TESTS PASSED"
