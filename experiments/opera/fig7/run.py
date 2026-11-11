"""Opera Fig 7: Datamining FCT vs flow size at 1, 10, 25, 30, 40% load (648 hosts).

Ours: SST rotorsim (NDP below 15 MB, RotorLB bulk) on the authors' flow files and topology,
simulating the first `window_s` of arrivals per load (deviation #14). Reference: the authors'
published opera-sim Opera FCTs for the same flows (started inside the window), and their published
u = 7 expander and 3:1 Clos results. Statistics follow their plotter.m (rotortools.fctstats).
Outputs: results/opera/fig7/{runs.csv, per_size.csv, compare_opera.csv, fig7.png}; raw/ FCTs.

Run inside the container:  python3 experiments/opera/fig7/run.py [--loads 1 10] [--quick] [--replot]
Each load is one SST run; loads run one after another, and finished loads are kept in raw/.
"""

from rotortools.operaexp import main_for

if __name__ == "__main__":
    main_for(__file__, "datamining.csv", "Opera Fig 7: Datamining FCTs (648 hosts)", "fig7.png")
