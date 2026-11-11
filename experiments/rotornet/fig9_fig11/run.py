"""RotorNet Fig 9 (subflow delivery time) and Fig 11 (per-rack buffer), from one RotorLB sweep.

Per run (random saturated binary demand at a given density, RotorLB, `cycles` cycles):
  * Fig 9: fine-grained delivery time of every two-hop subflow piece, defined as in the
    authors' RotorLB_latency.m: (delivery slot - first-hop slot) - 1 + in-slot offset of the
    first hop + in-slot end position of the second hop  [slots]. Bound: N_m + 1.
  * Fig 11: each rack's stored two-hop data at the end of every slot (RotorLBbuffers.m:
    sum(queues{c,2}) after merging), in MB at the configured link rate and slot time.
Outputs: results/rotornet/fig9_fig11/{runs.csv, delivery_hist.csv, buffer_samples_*.csv,
         fig9a.png, fig9b.png, fig11a.png, fig11b.png}.

Run inside the container:  python3 experiments/rotornet/fig9_fig11/run.py [--racks 64] [--quick]
"""

import argparse
import shutil
import tempfile

import numpy as np
import pandas as pd

from rotortools import demand as dm
from rotortools import experiment as ex
from rotortools import topology as tp
from rotortools.fluid import run_fluid


def density_grid(n_racks: int, p: dict) -> list[int]:
    """The authors' 256-rack grid as densities, mapped to n_racks; plus the CDF densities."""
    pairs_256 = 256 * 255
    nf = list(range(1, 2401, 200)) + list(range(2400, pairs_256 + 1, 3000)) + [pairs_256]
    dens = sorted(set(x / pairs_256 for x in nf) | {p["cdf_density_fig9"], p["cdf_density_fig11"]})
    pairs = n_racks * (n_racks - 1)
    return sorted(set(max(1, round(d * pairs)) for d in dens))


def layout_for(p: dict, n_racks: int):
    if p["layout"] == "crossover" and n_racks in (16, 256):
        return tp.crossover_layout(n_racks)
    return tp.rotornet_layout(n_racks, max(1, -(-(n_racks - 1) // 8)))  # N_m = 8 like the paper


def one_run(job):
    n_flows, rep, seed, p, n_racks, keep_samples = job
    lay = layout_for(p, n_racks)
    sched = tp.to_schedule(lay, p["slot_ns"], p["reconfig_ns"])
    work = tempfile.mkdtemp(prefix="f911_")
    try:
        r = run_fluid(sched, dm.random_binary(n_racks, n_flows, seed), cycles=p["cycles"],
                      bulk="rotorlb", link_rate_bps=p["link_rate_bps"], workdir=work)
    finally:
        pass
    buf_mb = r.buffer["bytes"].to_numpy() / 1e6
    d = r.delivery if r.delivery is not None else pd.DataFrame(columns=["bin_lo_slots", "subflows", "bytes"])
    shutil.rmtree(work, ignore_errors=True)
    n_sub = int(d["subflows"].sum())
    mean_t = float((d["bin_lo_slots"] * d["subflows"]).sum() / n_sub) if n_sub else np.nan
    row = {"n_flows": n_flows, "rep": rep, "seed": seed, "density": n_flows / (n_racks * (n_racks - 1)),
           "n_m": lay.n_m, "subflows": n_sub, "delivery_mean_slots": mean_t,
           "delivery_max_slots": r.delivery_max_slots or 0.0,
           "buffer_max_mb": float(buf_mb.max()), "buffer_mean_mb": float(buf_mb.mean()),
           "throughput_active_last": float(r.throughput_active[-1])}
    return row, d.assign(n_flows=n_flows), (buf_mb if keep_samples else None)


def plots(runs: pd.DataFrame, hist: pd.DataFrame, samples: dict, out, p: dict, n_racks: int) -> None:
    n_m = int(runs["n_m"].iloc[0])
    g = runs.groupby("n_flows")
    dens = g["density"].first()
    # Fig 9 only where two-hop traffic exists (uniform demand at density 1 needs no indirection)
    g9 = runs[runs.subflows > 0].groupby("n_flows")
    dens9 = g9["density"].first()
    # ---- Fig 9a: delivery time vs density (distribution band + mean + max), bound N_m + 1
    q = {}
    for nf, h in hist.groupby("n_flows"):
        h = h.sort_values("bin_lo_slots")
        c = h["subflows"].cumsum() / h["subflows"].sum()
        q[nf] = [h["bin_lo_slots"].iloc[int(np.searchsorted(c.to_numpy(), x))] for x in (0.05, 0.5, 0.95)]
    qs = pd.DataFrame(q, index=["p5", "p50", "p95"]).T.reindex(dens9.index)
    fig, ax = ex.new_figure(height=5.0)
    ax.plot([0, 1], [n_m + 1] * 2, "--", color=ex.INK_MUTED, lw=1.5, label=f"Delivery bound (N_m + 1 = {n_m + 1})")
    ax.fill_between(dens9, qs["p5"], qs["p95"], color=ex.SERIES[0], alpha=0.18, lw=0,
                    label="Subflows, 5th-95th percentile")
    ax.plot(dens9, g9["delivery_max_slots"].max(), "-v", color=ex.SERIES[1], lw=2, ms=6, label="Worst subflow observed")
    ax.plot(dens9, g9["delivery_mean_slots"].mean(), "-o", color=ex.SERIES[0], lw=2, ms=5, label="Average")
    ex.style_axes(ax, "Traffic density", "Subflow delivery [slots]")
    ax.set_xlim(0, 1); ax.set_ylim(0, 15)
    ax.set_title(f"RotorNet Fig 9a reproduction: N_R = {n_racks}, N_m = {n_m}", color=ex.INK, fontsize=12)
    ex.legend_below(ax)
    ex.save_figure(fig, out / "fig9a.png")
    # ---- Fig 9b: CDF of delivery time at the caption density
    nf9 = min(dens.index, key=lambda nf: abs(dens[nf] - p["cdf_density_fig9"]))
    h = hist[hist.n_flows == nf9].sort_values("bin_lo_slots")
    fig, ax = ex.new_figure()
    ax.step(h["bin_lo_slots"] + 1 / 64, h["subflows"].cumsum() / h["subflows"].sum(), where="post",
            color=ex.SERIES[0], lw=2, label=f"density {dens[nf9]:.3f}")
    ax.axvline(n_m + 1, ls="--", color=ex.INK_MUTED, lw=1.5)
    ex.style_axes(ax, "Subflow delivery time [slots]", "CDF")
    ax.set_xlim(0, n_m + 1); ax.set_ylim(0, 1)
    ax.set_title(f"RotorNet Fig 9b reproduction (density {dens[nf9]:.2f})", color=ex.INK, fontsize=12)
    ex.save_figure(fig, out / "fig9b.png")
    # ---- Fig 11a: per-rack buffer vs density: worst case (mean over realizations, min-max bars)
    worst = g["buffer_max_mb"]
    fig, ax = ex.new_figure(height=4.8)
    ax.errorbar(dens, worst.mean(), yerr=[(worst.mean() - worst.min()).clip(lower=0), (worst.max() - worst.mean()).clip(lower=0)],
                fmt="-v", color=ex.SERIES[1], lw=2, ms=7, elinewidth=1, capsize=2, label="Worst cases observed")
    ax.plot(dens, g["buffer_mean_mb"].mean(), "-o", color=ex.SERIES[0], lw=2, ms=6, label="Average")
    ex.style_axes(ax, "Traffic density", "Per rack buffer (MB)")
    ax.set_xlim(0, 1); ax.set_ylim(bottom=0)
    ax.set_title(f"RotorNet Fig 11a reproduction: N_R = {n_racks}, 100 Gb/s", color=ex.INK, fontsize=12)
    ex.legend_below(ax)
    ex.save_figure(fig, out / "fig11a.png")
    # ---- Fig 11b: CDF of per-rack buffer samples at the caption density
    nf11 = min(samples, key=lambda nf: abs(dens[nf] - p["cdf_density_fig11"]))
    x = np.sort(samples[nf11])
    fig, ax = ex.new_figure()
    ax.step(x, np.arange(1, len(x) + 1) / len(x), where="post", color=ex.SERIES[0], lw=2)
    lines = ["Buffer needed per rack for loss of:"]
    for frac, lab, mk in ((0.999, "0.1%", "s"), (0.9999, "0.01%", "^"), (1.0, "0%", "o")):
        v = np.quantile(x, frac)
        ax.plot(v, frac, mk, color=ex.SERIES[1], ms=8, mfc="white", mew=1.8)
        lines.append(f"  {lab:>5}: {v:6.1f} MB")
    ax.text(0.98, 0.04, "\n".join(lines), transform=ax.transAxes, ha="right", va="bottom",
            fontsize=9, color=ex.INK, family="monospace")
    ex.style_axes(ax, "Per rack buffer (MB)", "CDF")
    ax.set_title(f"RotorNet Fig 11b reproduction (density {dens[nf11]:.3f})", color=ex.INK, fontsize=12)
    ex.save_figure(fig, out / "fig11b.png")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--racks", type=int, help="override n_racks (e.g. 64 for a dry run)")
    a.add_argument("--quick", action="store_true", help="2 realizations, every 4th density")
    a.add_argument("--outdir-suffix", default="", help="write to results/.../fig9_fig11<suffix>")
    a.add_argument("--replot", action="store_true", help="re-plot from saved CSVs")
    args = a.parse_args()
    p, out = ex.load_params(__file__)
    if args.outdir_suffix:
        out = out.parent / (out.name + args.outdir_suffix)
        out.mkdir(parents=True, exist_ok=True)
    n_racks = args.racks or p["n_racks"]
    if args.replot:
        runs = pd.read_csv(out / "runs.csv")
        hist = pd.read_csv(out / "delivery_hist.csv")
        samples = {int(f.stem.split("nflows")[1]): pd.read_csv(f)["buffer_mb"].to_numpy()
                   for f in out.glob("buffer_samples_nflows*.csv")}
        return plots(runs, hist, samples, out, p, n_racks)
    grid = density_grid(n_racks, p)
    reps = p["realizations"]
    pairs = n_racks * (n_racks - 1)
    cdf_nf = {min(grid, key=lambda nf: abs(nf / pairs - p[k])) for k in ("cdf_density_fig9", "cdf_density_fig11")}
    if args.quick:
        grid, reps = sorted(set(grid[::4]) | cdf_nf), 2
    jobs = [(nf, r, p["seed"] * 10_000_000 + nf * 100 + r, p, n_racks, nf in cdf_nf) for nf in grid for r in range(reps)]
    print(f"Fig 9/11: N_R={n_racks}, {len(grid)} densities x {reps} realizations = {len(jobs)} runs, "
          f"{p['workers']} workers", flush=True)
    res = ex.parallel_map(one_run, jobs, p["workers"], "fig9/11")
    runs = pd.DataFrame([r[0] for r in res])
    hist = (pd.concat([r[1] for r in res]).groupby(["n_flows", "bin_lo_slots"], as_index=False)[["subflows", "bytes"]].sum())
    samples = {}
    for (row, _, s) in res:
        if s is not None:
            samples.setdefault(row["n_flows"], []).append(s)
    samples = {k: np.concatenate(v) for k, v in samples.items()}
    runs.to_csv(out / "runs.csv", index=False, float_format="%.6g")
    hist.to_csv(out / "delivery_hist.csv", index=False, float_format="%.6g")
    for nf, s in samples.items():
        pd.DataFrame({"buffer_mb": s}).to_csv(out / f"buffer_samples_nflows{nf}.csv", index=False, float_format="%.6g")
    plots(runs, hist, samples, out, p, n_racks)
    g = runs.groupby("n_flows")
    print(pd.DataFrame({"density": g.density.first(), "deliv_mean": g.delivery_mean_slots.mean(),
                        "deliv_max": g.delivery_max_slots.max(), "buf_worst_mb": g.buffer_max_mb.mean(),
                        "buf_avg_mb": g.buffer_mean_mb.mean()}).to_string(float_format=lambda v: f"{v:.3f}"))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
