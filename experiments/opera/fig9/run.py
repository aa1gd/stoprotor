"""Opera Fig 9: Websearch FCT vs flow size at 1, 5, 10% load (Opera) and 1-25% (baselines).

As Fig 7 (rotortools.operaexp), with the authors' Figure9 run.sh settings: -cutoff 30000000 (every
Websearch flow is low-latency), 1 s of arrivals. The authors' Opera runs used a 5-path topology
file that is not in their repository; we use the 1-path file (deviation #14).
Outputs: results/opera/fig9/{runs.csv, per_size.csv, compare_opera.csv, fig9.png}.

Run inside the container:  python3 experiments/opera/fig9/run.py [--loads 1] [--quick] [--replot]
"""

from rotortools.operaexp import main_for

if __name__ == "__main__":
    main_for(__file__, "websearch.csv", "Opera Fig 9: Websearch FCTs (648 hosts)", "fig9.png")
