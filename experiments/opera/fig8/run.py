"""Opera Fig 8: throughput over time and FCTs for a 100 KB all-to-all shuffle (648 hosts).

Ours: SST rotorsim (packet mode, RotorLB for every flow) on the authors' flow file and topology.
Baselines: the authors' published opera-sim outputs for Opera, the u = 7 expander and the 3:1 Clos.
Outputs: results/opera/fig8/{summary.csv, util.csv, fig8.png}; raw FCTs under raw/.

Run inside the container:  python3 experiments/opera/fig8/run.py [--replot]
Full run: ~15-40 min, peak memory recorded in summary.csv (see docs/results/opera.md).
"""

import argparse
import resource
import time

import numpy as np
import pandas as pd

from rotortools import experiment as ex
from rotortools import opera as op
from rotortools import operasim
from rotortools.packet import run_packet
from rotortools.workloads import opera_sim_dir, read_htsim

HOST_BPS, N_HOSTS = 10e9, 648


def p99(x):
    """Matlab plotter convention: sorted(x)[round(0.99 n)] (1-based)."""
    s = np.sort(np.asarray(x))
    return s[max(int(round(0.99 * len(s))) - 1, 0)] if len(s) else np.nan


def run_ours(p, flows, raw):
    topo = opera_sim_dir() / operasim.OPERA_TOPOLOGY
    lay, _ = op.load_opera_sim(topo)
    slice_ns = int(round(lay.timing_ns["slice_ns"]))
    sch = op.to_schedule(lay, slice_ns, int(round(lay.timing_ns["r_ns"])))
    routes = op.write_routes(topo, raw / "routes")
    t0 = time.time()
    r = run_packet(sch, routes, flows, slice_ns, lay.n_slices, f"{p['stop_ms']}ms", rlb=True, lowlat_cutoff=0,
                   rlb_epsilon_ns=p["rlb_epsilon_ns"], util_period_ns=p["util_period_ns"], seed=p["seed"],
                   workdir=raw / "sst", timeout_s=6 * 3600)
    wall = time.time() - t0
    peak_mb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    util = r.util.assign(util=lambda d: d.bytes / (N_HOSTS * HOST_BPS / 8 * p["util_period_ns"] * 1e-9))
    # opera-sim prints the period's utilization at its end time
    util = util.assign(t_ms=util.t_ms + p["util_period_ns"] / 1e6)[["util", "t_ms"]]
    return r.fct, util, wall, peak_mb, r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replot", action="store_true")
    a = ap.parse_args()
    p, out = ex.load_params(__file__)
    raw = out / "raw"
    raw.mkdir(exist_ok=True)
    ours_name = "Opera, rotorsim (ours, SST)"
    series = {}
    for name, rel in p["baselines"].items():
        fct, util = operasim.read_output(operasim.published(rel)[0])
        series[name] = (fct, util)
    if a.replot:
        series[ours_name] = (pd.read_csv(raw / "fct_ours.csv"), pd.read_csv(raw / "util_ours.csv"))
        meta = pd.read_csv(out / "summary.csv").set_index("network")
    else:
        flows = read_htsim(operasim.published(p["flows"])[0])
        print(f"{len(flows)} flows, {flows.size_bytes.sum() / 1e9:.1f} GB")
        fct, util, wall, peak, r = run_ours(p, flows, raw)
        print(f"ours: {len(fct)} / {len(flows)} done, wall {wall / 60:.1f} min, peak {peak:.0f} MB, "
              f"switch drops {r.switch_drops}")
        fct.to_csv(raw / "fct_ours.csv", index=False)
        util.to_csv(raw / "util_ours.csv", index=False)
        series[ours_name] = (fct, util)
        meta = pd.DataFrame({"wall_min": [wall / 60], "peak_mb": [peak], "n_flows": [len(flows)]},
                            index=[ours_name])
    rows = []
    for name, (fct, util) in series.items():
        rows.append({"network": name, "flows_done": len(fct), "median_fct_ms": fct.fct_ms.median(),
                     "p99_fct_ms": p99(fct.fct_ms), "max_fct_ms": fct.fct_ms.max(),
                     "peak_util": util.util.max() if len(util) else np.nan,
                     "wall_min": meta.wall_min.get(name, np.nan) if "wall_min" in meta else np.nan,
                     "peak_mb": meta.peak_mb.get(name, np.nan) if "peak_mb" in meta else np.nan})
    summary = pd.DataFrame(rows)
    summary.to_csv(out / "summary.csv", index=False, float_format="%.4g")
    pd.concat([u.assign(network=n) for n, (_, u) in series.items()]).to_csv(out / "util.csv", index=False,
                                                                            float_format="%.5g")
    print(summary.round(2).to_string(index=False))
    print("paper:", p["paper"])

    import matplotlib.pyplot as plt
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.4), dpi=150)
    fig.patch.set_facecolor(ex.SURFACE)
    order = [ours_name] + list(p["baselines"])
    colors = {ours_name: ex.SERIES[1], order[1]: ex.SERIES[0], order[2]: ex.SERIES[2], order[3]: ex.SERIES[3]}
    styles = {ours_name: "-", order[1]: "--", order[2]: "-", order[3]: "-"}
    for name in order:
        fct, util = series[name]
        t = np.concatenate([[0], util.t_ms.values])
        u = np.concatenate([[0], util.util.values])
        ax1.plot(t, u, styles[name], color=colors[name], lw=2, label=name)
        x = np.sort(fct.fct_ms.values)
        ax2.plot(x, np.arange(1, len(x) + 1) / len(x), styles[name], color=colors[name], lw=2, label=name)
    ex.style_axes(ax1, "Time (ms)", "Throughput (fraction of host capacity)")
    ax1.set_ylim(0, 1); ax1.set_xlim(0, 260)
    ex.style_axes(ax2, "Flow completion time (ms)", "CDF")
    ax2.set_ylim(0, 1.01); ax2.set_xlim(0, 260)
    ax1.set_title("Fig 8a: shuffle throughput", color=ex.INK, fontsize=11)
    ax2.set_title("Fig 8b: shuffle FCTs", color=ex.INK, fontsize=11)
    handles, labels = ax1.get_legend_handles_labels()
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    fig.legend(handles, labels, loc="lower center", ncol=2, fontsize=9, frameon=False)
    fig.savefig(out / "fig8.png", facecolor=fig.get_facecolor())


if __name__ == "__main__":
    main()
