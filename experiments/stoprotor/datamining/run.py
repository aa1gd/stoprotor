"""StopRotor evaluation, datamining workload (PLAN 5.6/5.7). See docs/stoprotor-runbook.md.

Run inside the container:
  python3 experiments/stoprotor/datamining/run.py --list            # the run matrix
  python3 experiments/stoprotor/datamining/run.py --tier 1 --jobs 2 # Tier 1 (full scale, Isabel's desktop)
  python3 experiments/stoprotor/datamining/run.py --quick           # 24 racks, seconds per run
Finished runs are kept in runs.csv and skipped next time (resumable).
"""

from rotortools.stopexp import main_for

if __name__ == "__main__":
    main_for(__file__)
