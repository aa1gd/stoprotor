"""SeriesRotor small-scale SST evaluation (PLAN 7.2/7.3; docs/design/seriesrotor.md §6).

Run inside the container (each run is about a minute or less; every run < 15 min):
  python3 experiments/seriesrotor/small/run.py --list
  python3 experiments/seriesrotor/small/run.py --jobs 2
  python3 experiments/seriesrotor/small/run.py --sizes r24 --configs opera-s2 rand96-c50 --workloads hotracks3
Finished runs are kept in results/seriesrotor/small/runs.csv and skipped next time.
"""

from rotortools.seriesexp import main_for

if __name__ == "__main__":
    main_for(__file__)
