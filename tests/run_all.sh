#!/usr/bin/env bash
# Runs every test suite inside the container. Invoked by `scripts/dev.sh test` / `dev.ps1 test`.
# Later steps append suites here (pytest in P0.4, SST regression configs in Phase 1+).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "### python: pytest (rotortools)"
python3 -m pytest -q tests/python

echo
echo "### smoke: container + SST custom element"
bash tests/smoke/run.sh

echo
echo "### opera-sim: 3 tiny flows on Opera, 3:1 Clos, u=7 expander (~90 s, ~2 GB for Opera)"
bash tests/opera_sim/run.sh

echo
echo "### rotornet-ref: authors' RotorLB Matlab model under Octave (16 racks, ~1 s)"
bash tests/rotornet_ref/run.sh

echo
echo "### rotorsim: our SST element library skeleton (2-4 racks, ~1 s)"
bash tests/rotorsim/run.sh

echo
echo "### viz: visualizer data layer (node --test, deterministic stepping, numbers == trace)"
node --test tests/viz/

echo
echo "### experiments: every experiment script in --quick mode (~2 min, temp output)"
bash tests/experiments/run.sh

echo
echo "ALL TESTS PASSED"
