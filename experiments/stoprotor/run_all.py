"""Run every StopRotor workload of a tier, in the runbook's order (docs/stoprotor-runbook.md §2).

Run inside the container (Isabel: one command per tier):
  python3 experiments/stoprotor/run_all.py              # Tier 1: elephant, shuffle, Datamining, Websearch, connectivity
  python3 experiments/stoprotor/run_all.py --tier 2     # then Tier 2, then --tier 3
  python3 experiments/stoprotor/run_all.py --list       # print every run, simulate nothing
  python3 experiments/stoprotor/run_all.py --quick      # 24 racks, a few minutes in total

Resumable: each workload skips the runs already in its results/stoprotor/<workload>/runs.csv, so
after a crash or Ctrl-C just run the same command again.

--jobs defaults to as many parallel runs as the container's memory cap (STOPROTOR_MEM) and the CPU
allow, at most 6. After the elephant workload in Tier 1 it checks the best case: if policy 4
(sum-n1-w1+ha+hb) is not faster than Opera on one elephant per rack, it stops so that Godwin can
look first (--keep-going skips the check).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ORDER = ["elephant", "shuffle", "datamining", "websearch"]
GB_PER_JOB = {"websearch": 4.5}      # runbook §3: Websearch 10% peaks at ~3.8 GB; the others at <= 2 GB
GB_PER_JOB_DEFAULT = 3.0
HEADLINE = "sum-n1-w1+ha+hb"


def mem_limit_gb() -> float | None:
    """The container's memory cap (cgroup v2), or None if unlimited or unknown."""
    try:
        v = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        return None if v == "max" else int(v) / 2**30
    except (OSError, ValueError):
        return None


def jobs_for(workload: str, requested: int | None) -> int:
    cap = max(1, (os.cpu_count() or 2) - 1)
    mem = mem_limit_gb()
    if mem is not None:
        cap = min(cap, max(1, int(mem // GB_PER_JOB.get(workload, GB_PER_JOB_DEFAULT))))
    return min(requested, cap) if requested else min(6, cap)


def results_dir(workload: str, stop_on_completion: bool = False, quick: bool = False) -> Path:
    root = Path(os.environ.get("STOPROTOR_RESULTS_DIR", HERE.parents[1] / "results"))
    out = root / "stoprotor" / workload
    return out / ("completion-quick" if quick else "completion") if stop_on_completion else out


def best_case_ok(stop_on_completion: bool = False, quick: bool = False) -> bool:
    """Policy 4 + changes faster than Opera on one elephant per rack (mean FCT)?"""
    f = results_dir("elephant", stop_on_completion, quick) / "runs.csv"
    if not f.exists():
        return False
    r = pd.read_csv(f)
    r = r[r.load.astype(str).str.startswith("matching-1perrack")]
    mean = r.set_index("config").bulk_mean_ms
    if "opera" not in mean or HEADLINE not in mean:
        return False
    pair = r[r.config.isin(["opera", HEADLINE])]
    if len(pair) != 2 or not (pair.flows_done == pair.flows).all() or (pair.flows == 0).any():
        print("Best-case check: both configurations must finish every input flow.", flush=True)
        return False
    if not pd.to_numeric(pair.bulk_mean_ms, errors="coerce").map(lambda x: 0 < x < float("inf")).all():
        return False
    for counter in ("switch_drops", "no_route"):
        if counter not in pair or (pair[counter] != 0).any():
            print(f"Best-case check: {counter} must be zero for both configurations.", flush=True)
            return False
    print(f"\nBest case (one elephant per rack): Opera {mean['opera']:.2f} ms, "
          f"{HEADLINE} {mean[HEADLINE]:.2f} ms ({100 * (mean[HEADLINE] / mean['opera'] - 1):+.1f}%)", flush=True)
    return mean[HEADLINE] < mean["opera"]


def main() -> None:
    ap = argparse.ArgumentParser(description="All StopRotor workloads of a tier (docs/stoprotor-runbook.md)")
    ap.add_argument("--tier", type=int, nargs="*", default=[1])
    ap.add_argument("--jobs", type=int, default=None, help="parallel runs (default: from memory cap and CPU, at most 6)")
    ap.add_argument("--quick", action="store_true", help="24 racks, short runs")
    ap.add_argument("--stop-on-completion", action="store_true", help="end each simulation once all input flows finish")
    ap.add_argument("--list", action="store_true", help="print the runs and exit")
    ap.add_argument("--keep-going", action="store_true", help="don't stop if the elephant best case loses")
    ap.add_argument("--workloads", nargs="*", default=ORDER, choices=ORDER)
    a = ap.parse_args()
    mem = mem_limit_gb()
    print(f"Tier {' '.join(map(str, a.tier))}; container memory cap "
          f"{'none' if mem is None else f'{mem:.0f} GB'}; {os.cpu_count()} CPUs", flush=True)
    for wl in a.workloads:
        jobs = jobs_for(wl, a.jobs)
        cmd = [sys.executable, str(HERE / wl / "run.py"), "--tier", *map(str, a.tier), "--jobs", str(jobs)]
        cmd += ["--quick"] * a.quick + ["--list"] * a.list
        cmd += ["--stop-on-completion"] * a.stop_on_completion
        print(f"\n=== {wl} ({jobs} at a time)", flush=True)
        if subprocess.run(cmd).returncode != 0:
            sys.exit(f"\n{wl} failed. Rerun the same command to resume; if it fails again, tell Godwin.")
        if wl == "elephant" and 1 in a.tier and not a.list and not a.keep_going and not best_case_ok(a.stop_on_completion, a.quick):
            sys.exit("\nBest-case check failed (incomplete/invalid results or policy 4 did not beat Opera). Stopping here (runbook §2): tell Godwin "
                     "and commit the elephant results. --keep-going runs the rest anyway.")
    if 1 in a.tier and not a.list:
        print("\n=== connectivity", flush=True)
        subprocess.run([sys.executable, str(HERE / "connectivity" / "run.py")] + ["--quick"] * a.quick, check=True)
    if not a.list:
        suffix = ("completion-quick/" if a.quick else "completion/") if a.stop_on_completion else ""
        print(f"\nDone. Results: {results_dir('elephant').parent}/<workload>/{suffix}. Commit them (runbook §5).")


if __name__ == "__main__":
    main()
