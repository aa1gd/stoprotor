"""PLAN 3.5: cross-validate our SST Opera (rotorsim packet mode) against the authors' opera-sim.

Identical inputs for both: the authors' topology file (dynexp_N=108_k=12_1path.txt: schedule,
60.5 us slices, label-switched paths), one flow file (Poisson Websearch arrivals, explicit seed),
15 MB bulk cutoff, NDP with cwnd 20 and 8-packet queues, RotorLB for bulk. Flows are matched one
to one by (src, dst, bytes, start); FCT median and p99 are compared per flow-size bucket.
Outputs: results/opera/xval/{flows_load*.csv, summary.csv, xval.png}.

Run inside the container:  python3 experiments/opera/xval/run.py [--quick | --replot]
"""

import argparse
import time

import numpy as np
import pandas as pd

from rotortools import experiment as ex
from rotortools import opera as op
from rotortools import operasim
from rotortools.packet import run_packet
from rotortools.workloads import generate_flows, load_workload, opera_sim_dir


def run_rotorsim(flows, p, routes_dir):
    lay, _ = op.load_opera_sim(opera_sim_dir() / operasim.OPERA_TOPOLOGY)
    slice_ns = int(round(lay.timing_ns["slice_ns"]))
    sch = op.to_schedule(lay, slice_ns, int(round(lay.timing_ns["r_ns"])))
    t0 = time.time()
    r = run_packet(sch, routes_dir, flows, slice_ns, lay.n_slices, f"{p['simtime_s'] * 1e3}ms",
                   rlb=True, lowlat_cutoff=int(p["cutoff_bytes"]), rlb_epsilon_ns=p["rlb_epsilon_ns"],
                   seed=p["seed"])
    return r, time.time() - t0


def match(flows, sst, osim):
    key = ["src", "dst", "bytes", "start_ns"]
    f = flows.rename(columns={"size_bytes": "bytes"})[key[:3] + ["start_ns"]]
    out = f.copy()
    for name, df in (("rotorsim", sst), ("operasim", osim)):
        d = df.assign(start_ns=np.round(df.start_ms * 1e6).astype(np.int64))[key + ["fct_ms"]]
        d = d.drop_duplicates(key)
        out = out.merge(d.rename(columns={"fct_ms": f"fct_{name}"}), on=key, how="left")
    return out


def summarize(m, p, load):
    rows = []
    cats = pd.cut(m.bytes, [float(b) for b in p["buckets"]], labels=p["bucket_labels"], right=False)
    for label, g in m.groupby(cats, observed=False):
        both = g.dropna(subset=["fct_rotorsim", "fct_operasim"])
        row = {"load": load, "bucket": label, "flows": len(g),
               "done_rotorsim": int(g.fct_rotorsim.notna().sum()), "done_operasim": int(g.fct_operasim.notna().sum())}
        for q, qn in ((0.5, "median"), (0.99, "p99")):
            for s in ("rotorsim", "operasim"):
                row[f"{qn}_{s}"] = both[f"fct_{s}"].quantile(q) if len(both) else np.nan
            row[f"{qn}_ratio"] = row[f"{qn}_rotorsim"] / row[f"{qn}_operasim"] if len(both) else np.nan
        rows.append(row)
    return rows


def plot(summary, out):
    import matplotlib.pyplot as plt
    loads = sorted(summary.load.unique())
    fig, axes = plt.subplots(1, len(loads), figsize=(5.2 * len(loads), 4.6), dpi=150, sharey=True, squeeze=False)
    fig.patch.set_facecolor(ex.SURFACE)
    for ax, load in zip(axes[0], loads):
        s = summary[(summary.load == load) & summary.median_operasim.notna()]
        x = np.arange(len(s))
        for i, (name, label) in enumerate((("operasim", "opera-sim (authors)"), ("rotorsim", "rotorsim (ours, SST)"))):
            dx = -0.12 if i == 0 else 0.12
            ax.scatter(x + dx, s[f"median_{name}"], color=ex.SERIES[i], s=46, zorder=3, label=f"{label}: median")
            ax.scatter(x + dx, s[f"p99_{name}"], s=52, marker="^", zorder=3, facecolors="none",
                       edgecolors=ex.SERIES[i], linewidths=1.8, label=f"{label}: p99")
        ax.set_yscale("log")
        ax.set_xticks(x, s.bucket, rotation=20)
        ex.style_axes(ax, "Flow size", "FCT (ms)" if load == loads[0] else "")
        ax.set_title(f"Websearch, load {load:.0%}", color=ex.INK, fontsize=11)
    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    fig.legend(handles, labels, loc="lower center", ncol=2, fontsize=9, frameon=False)
    fig.savefig(out / "xval.png", facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--replot", action="store_true", help="redraw xval.png from summary.csv")
    a = ap.parse_args()
    p, out = ex.load_params(__file__)
    if a.replot:
        plot(pd.read_csv(out / "summary.csv"), out)
        return
    if a.quick:
        p.update(p["quick"])
    cdf = load_workload(p["workload"])
    routes_dir = op.write_routes(opera_sim_dir() / operasim.OPERA_TOPOLOGY, out / "raw" / "routes")
    rows = []
    for load in p["loads"]:
        flows = generate_flows(cdf, 108, 6, load, p["arrivals_s"], p["seed"])
        print(f"load {load:.0%}: {len(flows)} flows (seed {p['seed']}), {flows.size_bytes.sum() / 1e6:.0f} MB")
        osim = operasim.run("opera", flows, p["simtime_s"], cutoff=int(p["cutoff_bytes"]))
        print(f"  opera-sim: {len(osim.fct)} done, wall {osim.wall_s:.0f} s, peak {osim.peak_mb:.0f} MB")
        sst, wall = run_rotorsim(flows, p, routes_dir)
        print(f"  rotorsim:  {len(sst.fct)} done, wall {wall:.0f} s, switch drops {sst.switch_drops}")
        m = match(flows, sst.fct, osim.fct)
        m.to_csv(out / f"flows_load{load:g}.csv", index=False, float_format="%.6g")
        rows += summarize(m, p, load)
    summary = pd.DataFrame(rows)
    summary.to_csv(out / "summary.csv", index=False, float_format="%.4g")
    with pd.option_context("display.width", 200):
        print(summary.round(3).to_string(index=False))
    plot(summary, out)


if __name__ == "__main__":
    main()
