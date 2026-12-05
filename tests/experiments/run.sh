#!/usr/bin/env bash
# Smoke-run every experiment script in --quick mode at small scale, writing to a temp dir
# (STOPROTOR_RESULTS_DIR) so real results/ are never touched. Catches scripts that rot.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export STOPROTOR_RESULTS_DIR="$(mktemp -d)"
echo "  fig8a --quick (16 racks)";        python3 experiments/rotornet/fig8a/run.py --quick > /dev/null
echo "  fig9_fig11 --quick --racks 16";   python3 experiments/rotornet/fig9_fig11/run.py --quick --racks 16 > /dev/null
echo "  fig8bc (from the 16-rack sweep)"
python3 - <<'PY'
import os, yaml, pathlib
p = pathlib.Path("experiments/rotornet/fig8bc/params.yaml")
cfg = yaml.safe_load(p.read_text()); cfg["n_racks"] = 16
tmp = pathlib.Path(os.environ["STOPROTOR_RESULTS_DIR"]) / "fig8bc_params.yaml"
tmp.write_text(yaml.safe_dump(cfg))
PY
STOPROTOR_FIG8BC_PARAMS="$STOPROTOR_RESULTS_DIR/fig8bc_params.yaml" python3 experiments/rotornet/fig8bc/run.py > /dev/null
echo "  opera fig4 (108 racks, ~10 s)";  python3 experiments/opera/fig4/run.py > /dev/null
if [ -d .cache/opera-sim-fig7/Figure7_datamining ]; then   # authors' published files (fetched by the full runs)
  echo "  opera fig7, fig9 --quick (648 hosts, 20 ms of arrivals)"
  python3 experiments/opera/fig7/run.py --quick > /dev/null
  python3 experiments/opera/fig9/run.py --quick > /dev/null
  for f in opera/fig7/fig7.png opera/fig9/fig9.png; do
    test -s "$STOPROTOR_RESULTS_DIR/$f" || { echo "EXPERIMENTS FAIL: missing $f"; exit 1; }
  done
else
  echo "  opera fig7, fig9: SKIPPED (no .cache/opera-sim-fig7; run experiments/opera/fig7/run.py once to fetch)"
fi
echo "  stoprotor --quick (24 racks; opera, sum-n1-w1+ha+hb, sum-n3-nobump+ha+hb per workload) + connectivity"
for wl in datamining websearch shuffle elephant; do
  python3 experiments/stoprotor/$wl/run.py --quick --configs opera sum-n1-w1+ha+hb sum-n3-nobump+ha+hb > /dev/null
  test -s "$STOPROTOR_RESULTS_DIR/stoprotor/$wl/runs.csv" || { echo "EXPERIMENTS FAIL: missing stoprotor/$wl/runs.csv"; exit 1; }
done
echo "  stoprotor completion termination --quick (elephant, Opera vs policy 4)"
python3 experiments/stoprotor/elephant/run.py --quick --configs opera sum-n1-w1+ha+hb --stop-on-completion > /dev/null
test -s "$STOPROTOR_RESULTS_DIR/stoprotor/elephant/completion-quick/runs.csv"
python3 experiments/stoprotor/run_all.py --list > /dev/null
python3 experiments/stoprotor/connectivity/run.py --quick > /dev/null
for f in stoprotor/datamining/datamining.png stoprotor/elephant/elephant.png stoprotor/connectivity/hops_vs_n.png \
         opera/fig4/fig4.png rotornet/fig8a/fig8a.png rotornet/fig9_fig11/fig9a.png rotornet/fig9_fig11/fig11b.png rotornet/fig8bc/fig8b.png; do
  test -s "$STOPROTOR_RESULTS_DIR/$f" || { echo "EXPERIMENTS FAIL: missing $f"; exit 1; }
done
echo "EXPERIMENTS OK"
