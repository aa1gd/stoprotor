"""RotorNet Fig 8b/c from the fig9_fig11 RotorLB sweep (no new simulation).

Relative throughput = mean(RotorLB BW in cycle 4) / mean(ideal packet switch BW), as in
PlotFig8bc.m. Outputs: results/rotornet/fig8bc/{summary.csv, fig8b.png, fig8c.png}.
Run inside the container after experiments/rotornet/fig9_fig11/run.py.
"""

import os

import numpy as np
import pandas as pd
import yaml

from rotortools import demand as dm
from rotortools import experiment as ex
from rotortools.lp import packet_switch_bw


def main():
    p, out = ex.load_params(__file__)
    if os.environ.get("STOPROTOR_FIG8BC_PARAMS"):  # tests: point at a small sweep
        p = yaml.safe_load(open(os.environ["STOPROTOR_FIG8BC_PARAMS"]))
    n = p["n_racks"]
    runs = pd.read_csv(out.parent / p["source"] / "runs.csv")
    runs["ps_bw"] = [packet_switch_bw(dm.random_binary(n, int(nf), int(sd)))
                     for nf, sd in zip(runs.n_flows, runs.seed)]
    runs["rotorlb_bw"] = runs["throughput_active_last"] * n
    g = runs.groupby("n_flows")
    s = pd.DataFrame({"density": g.density.first(), "realizations": g.size(),
                      "rel_rotorlb": g.rotorlb_bw.sum() / g.ps_bw.sum(),
                      "rel_min": (runs.rotorlb_bw / runs.ps_bw).groupby(runs.n_flows).min(),
                      "rel_max": (runs.rotorlb_bw / runs.ps_bw).groupby(runs.n_flows).max()}).reset_index()
    s.to_csv(out / "summary.csv", index=False, float_format="%.6g")
    fill = (n - 1) / n
    for name, xmax in (("fig8b", 1.0), ("fig8c", 0.05)):
        fig, ax = ex.new_figure(height=5.0)
        ax.plot([0, 1], [fill] * 2, "--", color=ex.INK_MUTED, lw=1.5, label=f"Matching fill factor ({n - 1}/{n})")
        ax.plot([0, 1], [1 / 3] * 2, ":", color=ex.INK_MUTED, lw=1.5, label="Ideal 3:1 Fat Tree")
        ax.plot([1 / (n * n - n), 1], [1 / n, fill], "-.", color=ex.INK, lw=1.2, label="One-hop (paper's line)")
        yerr = [(s.rel_rotorlb - s.rel_min).clip(lower=0), (s.rel_max - s.rel_rotorlb).clip(lower=0)]  # fp noise
        ax.errorbar(s.density, s.rel_rotorlb, yerr=yerr,
                    fmt="-^", color=ex.SERIES[0], lw=2, ms=6, elinewidth=1, capsize=2,
                    label="RotorLB, synthetic traffic (SST)")
        ex.style_axes(ax, "Traffic density", "Relative agg. throughput")
        ax.set_xlim(0, xmax); ax.set_ylim(0, 1)
        ax.set_title(f"RotorNet Fig {name[3:]} reproduction: N_R = {n}, N_m = 8", color=ex.INK, fontsize=12)
        ex.legend_below(ax)
        ex.save_figure(fig, out / f"{name}.png")
    print(s.to_string(index=False, float_format=lambda v: f"{v:.4f}"))


if __name__ == "__main__":
    main()
