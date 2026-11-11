"""RotorNet Fig 8a: relative aggregate throughput vs traffic density (N_R = 16, N_m = 4).

For each density (n heavy rack pairs out of 240) and each of `realizations` random binary demand
matrices (saturated), compute:
  * RotorLB bandwidth in cycle 4 (SST, rotorsim.RotorLB),
  * one-hop bandwidth in cycle 4 (SST, rotorsim.DirectOnly),
  * the RotorNet LP upper bound and the ideal packet switch (rotortools.lp).
Relative throughput = mean(X) / mean(ideal packet switch), as in PlotFig8a.m.
Outputs: results/rotornet/fig8a/{runs.csv, summary.csv, fig8a.png}.

Run inside the container:  python3 experiments/rotornet/fig8a/run.py [--quick]
"""

import argparse
import sys

import numpy as np
import pandas as pd

from rotortools import demand as dm
from rotortools import experiment as ex
from rotortools import topology as tp
from rotortools.fluid import run_fluid
from rotortools.lp import packet_switch_bw, rotornet_lp_bw

N, NS, NM = 16, 4, 4


def one_run(job):
    n_flows, rep, seed, p = job
    d = dm.random_binary(N, n_flows, seed)  # authors: random placement of n ones off-diagonal
    sched = tp.to_schedule(tp.crossover16_layout(), p["slot_ns"], p["reconfig_ns"])
    k = p["measure_cycle"] - 1
    rlb = run_fluid(sched, d, cycles=p["cycles"], bulk="rotorlb").throughput_active[k] * N
    one = run_fluid(sched, d, cycles=p["cycles"], bulk="direct").throughput_active[k] * N
    return {"n_flows": n_flows, "rep": rep, "seed": seed, "density": n_flows / (N * N - N),
            "ps_bw": packet_switch_bw(d), "lp_bw": rotornet_lp_bw(d, 1 / NS, NM),
            "rotorlb_bw": rlb, "onehop_bw": one}


def plot(summary: pd.DataFrame, path) -> None:
    fig, ax = ex.new_figure(height=5.0)
    x = summary["density"]
    ax.plot([0, 1], [(N - 1) / N] * 2, "--", color=ex.INK_MUTED, lw=1.5, label="Matching fill factor (15/16)")
    ax.plot([0, 1], [1 / 3] * 2, ":", color=ex.INK_MUTED, lw=1.5, label="Ideal 3:1 Fat Tree")
    ax.plot([1 / (N * N - N), 1], [1 / N, (N - 1) / N], "-.", color=ex.INK, lw=1.2,
            label="One-hop (paper's line)")
    ax.plot(x, summary["rel_lp"], "-o", color=ex.SERIES[1], lw=2, ms=6, mfc="white", mew=1.8,
            label="LP solver (ours)")
    ax.errorbar(x, summary["rel_rotorlb"],
                yerr=[(summary["rel_rotorlb"] - summary["rotorlb_min"]).clip(lower=0), (summary["rotorlb_max"] - summary["rel_rotorlb"]).clip(lower=0)],
                fmt="-^", color=ex.SERIES[0], lw=2, ms=7, elinewidth=1, capsize=2,
                label="RotorLB (SST; bars = min-max over realizations)")
    ax.plot(x, summary["rel_onehop"], "-s", color=ex.SERIES[2], lw=2, ms=5, label="One-hop (SST)")
    ex.style_axes(ax, "Traffic density", "Relative aggregate throughput")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_title("RotorNet Fig 8a reproduction: N_R = 16, N_m = 4", color=ex.INK, fontsize=12)
    ex.legend_below(ax)
    ex.save_figure(fig, path)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--quick", action="store_true", help="3 realizations, every 3rd density")
    a.add_argument("--replot", action="store_true", help="re-plot from existing runs.csv")
    args = a.parse_args()
    p, out = ex.load_params(__file__)
    if args.replot:
        return summarize_and_plot(pd.read_csv(out / "runs.csv"), out)
    n_flows = list(range(1, N * N - N + 1, p["n_flows_step"]))
    if n_flows[-1] != N * N - N:
        n_flows.append(N * N - N)
    reps = p["realizations"]
    if args.quick:
        n_flows, reps = sorted(set(n_flows[::3] + [N * N - N])), 3
    jobs = [(nf, r, p["seed"] * 1_000_000 + nf * 1000 + r, p) for nf in n_flows for r in range(reps)]
    print(f"Fig 8a: {len(n_flows)} densities x {reps} realizations = {len(jobs)} jobs "
          f"(2 SST runs + 1 LP each), {p['workers']} workers")
    runs = pd.DataFrame(ex.parallel_map(one_run, jobs, p["workers"], "fig8a"))
    runs.to_csv(out / "runs.csv", index=False)
    summarize_and_plot(runs, out)


def summarize_and_plot(runs: pd.DataFrame, out) -> None:
    g = runs.groupby("n_flows")
    summary = pd.DataFrame({
        "n_flows": g.size().index, "density": g["density"].first().values,
        "realizations": g.size().values,
        "rel_rotorlb": (g["rotorlb_bw"].sum() / g["ps_bw"].sum()).values,
        "rel_lp": (g["lp_bw"].sum() / g["ps_bw"].sum()).values,
        "rel_onehop": (g["onehop_bw"].sum() / g["ps_bw"].sum()).values,
        "rotorlb_over_lp": (g["rotorlb_bw"].sum() / g["lp_bw"].sum()).values,
        "rotorlb_min": runs.assign(r=runs.rotorlb_bw / runs.ps_bw).groupby("n_flows")["r"].min().values,
        "rotorlb_max": runs.assign(r=runs.rotorlb_bw / runs.ps_bw).groupby("n_flows")["r"].max().values,
    })
    summary.to_csv(out / "summary.csv", index=False, float_format="%.6g")
    plot(summary, out / "fig8a.png")
    print(summary.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"wrote {out}/runs.csv, summary.csv, fig8a.png")


if __name__ == "__main__":
    sys.exit(main())
