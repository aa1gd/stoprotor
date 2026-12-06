"""SeriesRotor graph analysis (PLAN 7.1): how many direct circuits each menu can give hot pairs,
against how much direct coverage it keeps, plus 'randomness' metrics and LP throughput bounds.

  python3 experiments/seriesrotor/graph/run.py            # all sizes (~10 min, mostly 108 racks)
  python3 experiments/seriesrotor/graph/run.py --racks 24
Writes results/seriesrotor/graph/{tradeoff.csv, summary.csv, lp.csv, tradeoff.png}.
"""

import argparse
import time

import numpy as np
import pandas as pd

from rotortools import experiment as ex
from rotortools import opera as op
from rotortools import seriesrotor as sr


def pattern(name, n, rng):
    D = np.zeros((n, n))
    if name == "hotmatch":
        H = sr.random_matching(n, rng)
        D[np.arange(n), H] = 1.0
    elif name == "hotracks":
        H = sr.partial_matching(n, max(1, n // 8), rng)
        ok = H >= 0
        D[np.arange(n)[ok], H[ok]] = 1.0
    elif name == "derange":
        p = rng.permutation(n)
        while np.any(p == np.arange(n)):
            p = rng.permutation(n)
        D[np.arange(n), p] = 1.0
    return D * 1e12        # very hot: demand >> cap = 1


def make_menu(name, n, u):
    if name.startswith("shift"):
        return sr.shift_menu(n, u, hw_order=name.split("-")[1])
    return sr.random_menu(n, u, int(name.split("-")[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--racks", type=int, nargs="*")
    a = ap.parse_args()
    p, out = ex.load_params(__file__)
    rows, lps = [], []
    for sz in p["sizes"]:
        n, u = sz["racks"], sz["switches"]
        if a.racks and n not in a.racks:
            continue
        opera = sr.opera_baseline(n, u, 2)
        om = sr.metrics(opera)
        for mname in sz["menus"]:
            t0 = time.time()
            m = make_menu(mname, n, u)
            print(f"{n} racks, {mname}: K={m.K}, unit coverage {m.unit_coverage().min():.3f} "
                  f"({time.time() - t0:.0f} s)", flush=True)
            for pat in p["patterns"]:
                for seed in range(sz["seeds"]):
                    D = pattern(pat, n, np.random.default_rng(1000 + seed))
                    for c_min in p["c_min"]:
                        t1 = time.time()
                        s = sr.select(m, D, cap=1.0, c_min=c_min, margin=0.0)
                        lay = m.layout(s.settings)
                        mt = sr.metrics(lay, D, lp=(n == p["lp_racks"] and seed == 0 and pat == "hotmatch"))
                        rows.append({"racks": n, "menu": mname, "K": m.K, "pattern": pat, "seed": seed,
                                     "c_min": c_min, "fallback": s.fallback, "method": s.method,
                                     "select_s": time.time() - t1, **mt})
                print(f"   {pat}: done ({time.time() - t0:.0f} s)", flush=True)
        # baselines (hot pattern = max-weight matching of D, as the SST harness does)
        for pat in p["patterns"]:
            for seed in range(sz["seeds"]):
                D = pattern(pat, n, np.random.default_rng(1000 + seed))
                H = sr.hot_matching(D)
                lp = n == p["lp_racks"] and seed == 0 and pat == "hotmatch"
                base = [("opera", opera)] + [("hybrid", sr.hybrid_layout(n, u, H, seed=seed + 1))]
                if pat != "derange":
                    full = H.copy()
                    if np.any(full < 0):        # partial: complete it so the factorization can contain it
                        full = sr.hot_matching(D + 1e-3 * (1 - np.eye(n)))
                    base += [(f"ideal-r{r}", sr.ideal_layout(n, u, full, r, seed=seed + 1))
                             for r in p["ideal_r"] if r <= u]
                for name, lay in base:
                    rows.append({"racks": n, "menu": name, "K": 0, "pattern": pat, "seed": seed, "c_min": np.nan,
                                 "fallback": False, "method": "baseline", "select_s": 0.0, **sr.metrics(lay, D, lp=lp)})
        print(f"{n} racks: Opera slice mean hops {om['slice_mean_hops']:.3f}", flush=True)
    df = pd.DataFrame(rows)
    old = out / "tradeoff.csv"
    if a.racks and old.exists():
        prev = pd.read_csv(old)
        df = pd.concat([prev[~prev.racks.isin(a.racks)], df], ignore_index=True)
    df.to_csv(old, index=False, float_format="%.5g")
    summary = (df.groupby(["racks", "menu", "K", "pattern", "c_min"], dropna=False)
                 .agg(hot_circuits=("hot_circuits", "mean"), hot_circuits_min=("hot_circuits", "min"),
                      coverage=("coverage", "mean"), slice_mean_hops=("slice_mean_hops", "mean"),
                      slice_max_hops=("slice_max_hops", "max"), fallback=("fallback", "mean"),
                      lp_uniform=("lp_uniform", "mean"), lp_perm_min=("lp_perm_min", "mean"),
                      lp_hot=("lp_hot", "mean"), runs=("seed", "count"))
                 .reset_index())
    summary.to_csv(out / "summary.csv", index=False, float_format="%.4g")
    plot(summary, out)
    with pd.option_context("display.width", 220, "display.max_rows", 400):
        print(summary.drop(columns=["runs"]).round(3).to_string(index=False))


def plot(summary, out):
    import matplotlib.pyplot as plt
    sizes = sorted(summary.racks.unique())
    pats = list(dict.fromkeys(summary.pattern))
    fig, axes = plt.subplots(len(pats), len(sizes), figsize=(4.4 * len(sizes), 3.6 * len(pats)), dpi=150,
                             squeeze=False)
    fig.patch.set_facecolor(ex.SURFACE)
    palette = ex.SERIES + ["#7a5af5", "#00a3a3", "#b5651d"]
    for i, pat in enumerate(pats):
        for j, n in enumerate(sizes):
            ax = axes[i][j]
            g = summary[(summary.racks == n) & (summary.pattern == pat)]
            menus = [m for m in dict.fromkeys(g.menu) if m not in ("opera", "hybrid") and not m.startswith("ideal")]
            for k, m in enumerate(menus):
                d = g[g.menu == m].sort_values("coverage")
                ax.plot(d.coverage, d.hot_circuits, "-o", ms=3.5, lw=1.2, color=palette[k % len(palette)], label=m)
            for name, mk in (("opera", "s"), ("hybrid", "^")):
                d = g[g.menu == name]
                if len(d):
                    ax.plot(d.coverage, d.hot_circuits, mk, color=ex.INK, ms=6, mfc="none", label=name)
            d = g[g.menu.str.startswith("ideal")]
            if len(d):
                ax.plot(d.coverage, d.hot_circuits, "x--", color=ex.INK_MUTED, ms=6, lw=1, label="ideal (r copies)")
            ex.style_axes(ax, "Direct coverage (pairs ever direct)" if i == len(pats) - 1 else "",
                          "Hot circuits per cycle\n(Opera = 1)" if j == 0 else "")
            ax.set_title(f"{pat}, {n} racks", color=ex.INK, fontsize=10)
            ax.invert_xaxis()
    h, l = axes[0][-1].get_legend_handles_labels()
    leg = {}
    for ax in axes.flat:
        for hh, ll in zip(*ax.get_legend_handles_labels()):
            leg.setdefault(ll, hh)
    fig.legend(list(leg.values()), list(leg), loc="lower center", ncol=6, fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(out / "tradeoff.png", facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    main()
