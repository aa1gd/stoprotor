"""StopRotor connectivity (PLAN 5.3; Godwin 2026-12-04): the average number of rack hops between two
racks as a function of how many rotors n are stopped, on the authors' 108-rack Opera topology.
Graph analysis only (no SST; rotortools.stopgraph.stopped_hops_sweep). Outputs:
results/stoprotor/connectivity/{summary.csv, hops_vs_n.png}; per-slice rows in raw/sweep.csv.gz.

Run inside the container:  python3 experiments/stoprotor/connectivity/run.py [--quick]   (~2 min)
"""

import argparse

from rotortools import experiment as ex
from rotortools import opera as op
from rotortools import operasim
from rotortools.stopgraph import stopped_hops_sweep, summarize_sweep
from rotortools.workloads import opera_sim_dir


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    p, out = ex.load_params(__file__)
    if a.quick:
        p.update(p["quick"])
    if p.get("small"):
        s = p["small"]
        lay = op.opera_layout(s["racks"], s["switches"], seed=s["seed"], n_runs=1)
    else:
        lay, _ = op.load_opera_sim(opera_sim_dir() / operasim.OPERA_TOPOLOGY)
    n_values = [n for n in p["n_values"] if n < lay.n_switches]
    df = stopped_hops_sweep(lay, n_values, samples=p["samples"], seed=p["seed"])
    (out / "raw").mkdir(exist_ok=True)
    df.to_csv(out / "raw" / "sweep.csv.gz", index=False)
    summ = summarize_sweep(df, lay.n_racks)
    summ.to_csv(out / "summary.csv", index=False, float_format="%.4g")
    print(f"{lay.n_racks} racks, {lay.n_switches} switches, {p['samples']} samples per n")
    print(summ.round(4).to_string(index=False))

    import matplotlib.pyplot as plt
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(10.5, 4.6), dpi=150)
    fig.patch.set_facecolor(ex.SURFACE)
    for mode, color, marker, label in (("share", ex.SERIES[0], "o", "stopped circuits shared with low-latency traffic"),
                                       ("exclude", ex.SERIES[1], "s", "stopped circuits reserved for bulk")):
        d = summ[summ["mode"] == mode]
        ok = d[d.unreachable_frac < 0.5]  # a mean over a few reachable pairs would mislead
        ax.plot(ok.n_stopped, ok.mean_hops, "-", marker=marker, color=color, lw=2, ms=8, label=label)
        ax.plot(ok.n_stopped, ok.worst_slice_mean_hops, ":", color=color, lw=1.2)
        bx.plot(d.n_stopped, 100 * d.unreachable_frac, "-", marker=marker, color=color, lw=2, ms=8, label=label)
    for x in (ax, bx):
        x.set_xticks(n_values)
    ex.style_axes(ax, "Rotors stopped (n)", "Mean rack hops between two racks")
    ex.style_axes(bx, "Rotors stopped (n)", "Rack pairs with no path (%)")
    ax.set_title("Mean hops (dotted: worst slice; shown while\nunder half of the pairs are unreachable)", color=ex.INK, fontsize=9)
    bx.set_title("Rack pairs with no low-latency path", color=ex.INK, fontsize=9)
    fig.suptitle(f"Opera, {lay.n_racks} racks / {lay.n_switches} rotors: low-latency paths vs stopped rotors",
                 color=ex.INK, fontsize=11)
    h, l = ax.get_legend_handles_labels()
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.legend(h, l, loc="lower center", ncol=2, fontsize=9, frameon=False)
    fig.savefig(out / "hops_vs_n.png", facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    main()
