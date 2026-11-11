"""Shared machinery for the Opera FCT-vs-flow-size figures (Opera Figs 7 and 9; PLAN 3.6).

Ours: SST rotorsim in packet mode on the authors' flow files and topology file (file timing,
deviation #10 decision). Reference: the authors' published opera-sim outputs. Statistics follow
their plotter.m (rotortools.fctstats): per discrete flow size, mean at 1% load, else 99th pct.
"""

from __future__ import annotations

import resource
import time
from pathlib import Path

import numpy as np
import pandas as pd

from rotortools import experiment as ex
from rotortools import opera as op
from rotortools import operasim
from rotortools.fctstats import per_size
from rotortools.packet import run_packet
from rotortools.workloads import opera_sim_dir, read_htsim

# One fixed color + marker per load across Figs 7-9 (palette order, validated: dataviz 8-slot
# categorical), so the same load never shares a style with another in any figure.
_LOADS = [1, 5, 10, 15, 20, 25, 30, 40]
LOAD_COLORS = dict(zip(_LOADS, ex.SERIES + ["#008300", "#6250d6", "#e34948"]))
MARKERS = dict(zip(_LOADS, ["o", "s", "^", "D", "v", "P", "X", "h"]))


def opera_net(raw: Path):
    topo = opera_sim_dir() / operasim.OPERA_TOPOLOGY
    lay, _ = op.load_opera_sim(topo)
    slice_ns = int(round(lay.timing_ns["slice_ns"]))
    sch = op.to_schedule(lay, slice_ns, int(round(lay.timing_ns["r_ns"])))
    routes = raw / "routes"
    if not (routes / "rack0.routes").exists():
        op.write_routes(topo, routes)
    return sch, routes, slice_ns, lay.n_slices


def window_flows(p: dict, load: int, cfg: dict) -> pd.DataFrame:
    """The authors' flow file for `load`, cut to arrivals in the first cfg['window_s']."""
    flows = read_htsim(operasim.published(p["opera_flows"].format(load=load))[0])
    flows = flows[flows.start_ns < cfg["window_s"] * 1e9]
    if p.get("rlbflow"):
        flows = flows.assign(bulk=(flows.size_bytes >= p["cutoff_bytes"]) | (flows.size_bytes == p["rlbflow"]))
    return flows


def run_load(load: int, cfg: dict, p: dict, raw: Path) -> dict:
    """Simulate the first cfg['window_s'] of arrivals of the authors' flow file for `load`, then
    cfg['drain_s'] more. Writes raw/fct_<load>.csv; returns a row for runs.csv."""
    sch, routes, slice_ns, n_slices = opera_net(raw)
    flows = window_flows(p, load, cfg)
    stop_ms = (cfg["window_s"] + cfg["drain_s"]) * 1e3
    print(f"load {load}%: {len(flows)} flows in the first {cfg['window_s']} s "
          f"({flows.size_bytes.sum() / 1e9:.1f} GB), simulating {stop_ms:.0f} ms", flush=True)
    t0 = time.time()
    r = run_packet(sch, routes, flows, slice_ns, n_slices, f"{stop_ms}ms", rlb=True,
                   lowlat_cutoff=int(p["cutoff_bytes"]), rlb_epsilon_ns=p["rlb_epsilon_ns"], seed=p["seed"],
                   workdir=raw / f"sst_{load}", timeout_s=8 * 3600)
    wall = time.time() - t0
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    tot = r.racks.drop(columns="rack").astype(float).sum()
    print(f"  done {len(r.fct)} / {len(flows)}, wall {wall / 60:.1f} min, peak RSS (largest run so far) "
          f"{peak:.0f} MB, switch drops {r.switch_drops}, rto_events {int(tot.rto_events)}", flush=True)
    r.fct.to_csv(raw / f"fct_{load}.csv", index=False)
    return {"load": load, "window_s": cfg["window_s"], "drain_s": cfg["drain_s"], "flows": len(flows),
            "flows_done": len(r.fct), "gbytes": round(flows.size_bytes.sum() / 1e9, 2), "wall_min": wall / 60,
            "peak_mb_so_far": peak, "switch_drops": r.switch_drops, "rto_events": int(tot.rto_events),
            "rlb_nacks": int(tot.get("rlb_nacks", 0))}


def window_of(fct: pd.DataFrame, window_s: float) -> pd.DataFrame:
    return fct[fct.start_ms < window_s * 1e3]


def collect(p: dict, loads: dict, sizes: list[int], raw: Path) -> pd.DataFrame:
    """Per-size statistics for ours and the authors' Opera (same window) and the baselines."""
    rows = []
    for load, cfg in loads.items():
        f = raw / f"fct_{load}.csv"
        if f.exists():
            ours = window_of(pd.read_csv(f), cfg["window_s"])
            pub, _ = operasim.read_output(operasim.published(p["opera_published"].format(load=load))[0])
            # Censoring: a size with any flow still running at the end of our drain has no valid
            # statistic (the unfinished flows are the slowest ones), so it is left out.
            started = window_flows(p, load, cfg).groupby("size_bytes").size()
            s = per_size(ours, sizes)
            s["censored"] = s["size"].map(started).fillna(0).astype(int) - s.n
            s.loc[s.censored > 0, ["mean_ms", "p_ms"]] = np.nan
            rows.append(s.assign(network="Opera, rotorsim (ours)", load=load))
            rows.append(per_size(window_of(pub, cfg["window_s"]), sizes).assign(
                network="Opera, opera-sim (authors)", load=load))
    for bname, b in p["baselines"].items():
        for load in b["loads"]:
            bf, _ = operasim.read_output(operasim.published(b["file"].format(load=load))[0])
            rows.append(per_size(bf, sizes).assign(network=f"{bname}, opera-sim (authors)", load=load))
    ps = pd.concat(rows)
    ps["stat_ms"] = np.where(ps.load == 1, ps.mean_ms, ps.p_ms)
    return ps


def match_flows(a: pd.DataFrame, b: pd.DataFrame, sa: str, sb: str) -> pd.DataFrame:
    """One-to-one by (src, dst, bytes) and start time to the microsecond (opera-sim prints ms with
    6 decimals); ambiguous keys are dropped."""
    a = a.assign(k=(a.start_ms * 1e3).round().astype(np.int64))
    b = b.assign(k=(b.start_ms * 1e3).round().astype(np.int64))
    m = a.merge(b, on=["src", "dst", "bytes", "k"], suffixes=(sa, sb))
    return m.drop_duplicates(["src", "dst", "bytes", "k"], keep=False)


BANDS = [(0, 1e4, "< 10 KB"), (1e4, 1e6, "10 KB - 1 MB"), (1e6, None, "1 MB - cutoff"), (None, None, "bulk")]


def matched_in_window(p: dict, loads: dict, raw: Path) -> pd.DataFrame:
    """Per-flow ours / authors FCT ratio for flows that finished inside the arrival window in the
    authors' run: during their whole life both simulators saw exactly the same arrivals, so the
    window cut does not bias this comparison (it does bias long flows in the per-size statistics)."""
    rows = []
    cut = p["cutoff_bytes"]
    for load, cfg in loads.items():
        f = raw / f"fct_{load}.csv"
        if not f.exists():
            continue
        pub, _ = operasim.read_output(operasim.published(p["opera_published"].format(load=load))[0])
        m = match_flows(pd.read_csv(f), pub, "_ours", "_pub")
        m = m[m.start_ms_pub + m.fct_ms_pub < cfg["window_s"] * 1e3]
        r = m.fct_ms_ours / m.fct_ms_pub
        for lo, hi, name in BANDS:
            sel = (m.bytes >= cut) if name == "bulk" else ((m.bytes >= lo) & (m.bytes < (hi or cut)))
            x = r[sel]
            rows.append({"load": load, "band": name, "n": len(x), "median_ratio": x.median() if len(x) else np.nan,
                         "p10_ratio": x.quantile(0.1) if len(x) else np.nan,
                         "p90_ratio": x.quantile(0.9) if len(x) else np.nan})
    return pd.DataFrame(rows)


def compare(ps: pd.DataFrame) -> pd.DataFrame:
    cmp = ps[ps.network.str.startswith("Opera")].pivot_table(index=["load", "size"], columns="network",
                                                             values="stat_ms")
    cmp = cmp.join(ps[ps.network == "Opera, rotorsim (ours)"].set_index(["load", "size"]).n.rename("n_flows"))
    cmp = cmp.dropna()
    cmp["ratio"] = cmp["Opera, rotorsim (ours)"] / cmp["Opera, opera-sim (authors)"]
    return cmp


def plot(ps: pd.DataFrame, sizes: list[int], out: Path, title: str, cutoff: float | None, name: str) -> None:
    import matplotlib.pyplot as plt
    panels = [n for n in ["Opera, rotorsim (ours)", "Opera, opera-sim (authors)", "u=7 expander, opera-sim (authors)",
                          "3:1 folded Clos, opera-sim (authors)"] if n in set(ps.network)]
    fig, axes = plt.subplots(1, len(panels), figsize=(4.3 * len(panels), 4.9), dpi=150, sharey=True, squeeze=False)
    axes = axes[0]
    fig.patch.set_facecolor(ex.SURFACE)
    ideal = (np.array(sizes) + 64) * 8 / 10e9 * 1e6     # plotter.m: serialization at 10 Gb/s (us)
    for ax, net in zip(axes, panels):
        d = ps[ps.network == net]
        ax.plot(sizes, ideal, "--", color=ex.INK_MUTED, lw=1, label="Serialization at 10 Gb/s")
        for load in sorted(d.load.unique()):
            x = d[(d.load == load) & d.n.gt(0)]
            lab = f"{load}% load, " + ("mean" if load == 1 else "99th pct.")
            ax.plot(x["size"], x.stat_ms * 1e3, "-", color=LOAD_COLORS[load], lw=0.9, alpha=0.7)
            ax.plot(x["size"], x.stat_ms * 1e3, MARKERS[load], color=LOAD_COLORS[load], ms=6, mfc="none",
                    mew=1.8, label=lab)
        if cutoff:
            ax.axvline(cutoff, color=ex.INK_MUTED, lw=1, ls=":")
        ax.set_xscale("log"); ax.set_yscale("log")
        ex.style_axes(ax, "Flow size (bytes)", "FCT (µs)" if ax is axes[0] else "")
        ax.set_title(net, color=ex.INK, fontsize=10)
    handles, labels = [], []
    for ax in axes:
        for h, l in zip(*ax.get_legend_handles_labels()):
            if l not in labels:
                handles.append(h); labels.append(l)
    fig.suptitle(title, color=ex.INK, fontsize=12)
    fig.tight_layout(rect=(0, 0.11, 1, 1))
    fig.legend(handles, labels, loc="lower center", ncol=min(len(labels), 5), fontsize=9, frameon=False)
    fig.savefig(out / name, facecolor=fig.get_facecolor())
    plt.close(fig)


def main_for(script_file: str, workload_csv: str, title: str, fig_name: str) -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--loads", type=int, nargs="*", help="run only these loads (others are reused)")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--replot", action="store_true")
    a = ap.parse_args()
    p, out = ex.load_params(script_file)
    if a.quick:
        p.update(p["quick"])
    loads = {int(k): v for k, v in p["loads"].items()}
    raw = out / "raw"
    raw.mkdir(exist_ok=True)
    runs_csv = out / "runs.csv"
    runs = pd.read_csv(runs_csv) if runs_csv.exists() and not a.quick else pd.DataFrame()
    if not a.replot:
        for load in (a.loads or list(loads)):
            row = run_load(load, loads[load], p, raw)
            runs = pd.concat([runs[runs.load != load] if len(runs) else runs, pd.DataFrame([row])])
            runs.sort_values("load").to_csv(runs_csv, index=False, float_format="%.4g")
    sizes = [int(s) for s in pd.read_csv(opera_sim_dir() / "Figure1_traffic" / workload_csv, header=None)[0]]
    ps = collect(p, loads, sizes, raw)
    ps.to_csv(out / "per_size.csv", index=False, float_format="%.5g")
    plot(ps, sizes, out, title, p.get("cutoff_bytes") if p.get("cutoff_bytes", 0) < 1e9 else None, fig_name)
    cmp = compare(ps)
    cmp.to_csv(out / "compare_opera.csv", float_format="%.4g")
    mw = matched_in_window(p, loads, raw)
    mw.to_csv(out / "matched_in_window.csv", index=False, float_format="%.4g")
    if len(runs):
        print(runs.round(2).to_string(index=False))
    with pd.option_context("display.width", 200):
        print(cmp.round(3).to_string())
        print(mw.round(3).to_string(index=False))
