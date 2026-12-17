"""Figures for Godwin's ELEN6488 report (docs/report/godwin/).

Reads only committed result tables; starts no simulation. Run inside the container:

    scripts/dev.sh run python3 docs/report/godwin/make_figures.py

Writes PDFs to docs/report/godwin/figures/.
"""
import csv
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OUT = os.path.join(HERE, "figures")
os.makedirs(OUT, exist_ok=True)

# Categorical slots 1-4 of the dataviz reference palette (light mode), fixed order.
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID = "#191919", "#666666", "#e3e3e3"

plt.rcParams.update({
    "font.size": 7.5, "axes.titlesize": 8, "axes.labelsize": 7.5,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 6.8,
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "lines.linewidth": 1.6, "lines.markersize": 4.5, "legend.frameon": False,
    "pdf.fonttype": 42, "font.family": "DejaVu Sans",
})
COL_W = 3.5     # IEEE column width (in)
FULL_W = 7.16   # IEEE text width (in)


def read(path):
    with open(os.path.join(ROOT, path)) as f:
        return list(csv.DictReader(f))


def save(fig, name):
    fig.savefig(os.path.join(OUT, name), bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    print("wrote", name)


# ---------------------------------------------------------------- StopRotor data
CMP = read("results/stoprotor/evaluation-20261206/comparisons.csv")


def ratio(workload, load, config):
    for r in CMP:
        if r["workload"] == workload and r["load"] == load and r["config"] == config:
            if r["flows_unfinished"] not in ("", "0"):
                return None  # censored
            return float(r["stoprotor_ms"]) / float(r["opera_ms"])
    return np.nan


WL4 = [  # (label, workload, load, colour)
    ("Datamining 25%", "datamining", "25", BLUE),
    ("Websearch 5%", "websearch", "5", ORANGE),
    ("Shuffle 100 KB", "shuffle", "100KB", AQUA),
    ("Aligned elephants", "elephant", "matching-1perrack-100MB", YELLOW),
]


def fig_hold_schedule():
    """Illustrative offset schedule (u = 4, 3 matchings each) with one hold on rotor 2."""
    u, nm, T = 4, 3, 22
    fig, ax = plt.subplots(figsize=(COL_W, 1.45))
    held_switch, extra = 2, 1  # rotor 2 held for one extra dwell on its first matching
    for s in range(u):
        y = u - 1 - s
        # segments: (start, end, label, kind)
        segs = []
        t = s - u  # previous matching started one dwell before the offset
        k = nm - 1
        holds_left = extra if s == held_switch else 0
        first = True
        while t < T:
            end = t + u
            label, kind = f"M{k}", "up"
            if s == held_switch and k == 0 and holds_left and not first:
                end = t + u * (1 + holds_left)
                kind = "held"
                holds_left = 0
            segs.append((t, end, label, kind))
            first = False
            t = end
            k = (k + 1) % nm
        for (a, b, lab, kind) in segs:
            a0, b0 = max(a, 0), min(b, T)
            if b0 <= a0:
                continue
            fc = ORANGE if kind == "held" else "#dce9f8"
            ax.add_patch(Rectangle((a0, y - 0.36), b0 - a0, 0.72, fc=fc, ec="white", lw=1.2))
            if b <= T:  # reconfiguration in the last part of the last slice
                ax.add_patch(Rectangle((b - 0.22, y - 0.36), 0.22, 0.72, fc=INK2, ec="none"))
            txt = lab + (" held" if kind == "held" else "")
            if b0 - a0 < 1.5:
                continue
            ax.text((a0 + b0) / 2, y, txt, ha="center", va="center", fontsize=6.3,
                    color="white" if kind == "held" else INK)
    ax.set_xlim(0, T)
    ax.set_ylim(-0.6, u - 0.4)
    ax.set_yticks(range(u))
    ax.set_yticklabels([f"Rotor {u - 1 - i}" for i in range(u)])
    ax.set_xticks(range(0, T + 1, 2))
    ax.set_xlabel("Slice")
    ax.grid(False)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    save(fig, "hold_schedule.pdf")


def fig_stop_sweep():
    fig, (a, b) = plt.subplots(1, 2, figsize=(COL_W, 1.75), gridspec_kw={"width_ratios": [1, 1.25]})
    ws = [0, 0.5, 1, 2]
    cfg = {0: "sum-n1+ha+hb", 0.5: "sum-n1-w0.5+ha+hb", 1: "sum-n1-w1+ha+hb", 2: "sum-n1-w2+ha+hb"}
    for (lab, w, l, c) in WL4:
        ys = [ratio(w, l, cfg[x]) for x in ws]
        a.plot(ws, ys, "-o", color=c, label=lab, mec="white", mew=0.8)
    a.axhline(1, color=INK, lw=0.9, ls="--")
    a.set_xticks(ws)
    a.set_xlabel("Waiting weight $w$ ($L \\geq wW$)")
    a.set_ylabel("Mean bulk FCT / Opera")
    a.set_title("(a) Waiting weight, $n=1$", loc="left")
    a.set_ylim(0.8, 1.65)

    variants = [("$w$=2", "sum-n1-w2+ha+hb"), ("$X$=15MB\n$w$=0", "sum-n1-X15MB+ha+hb"),
                ("$n$=2\n$w$=1", "sum-n2-w1+ha+hb"), ("$n$=3, no\nbump", "sum-n3-nobump+ha+hb")]
    x = np.arange(len(variants))
    bw = 0.19
    for i, (lab, w, l, c) in enumerate(WL4):
        ys = [ratio(w, l, v) for _, v in variants]
        for j, y in enumerate(ys):
            xx = x[j] + (i - 1.5) * bw
            if y is None:
                b.text(xx, 1.02, "capped", rotation=90, ha="center", va="bottom", fontsize=5.5, color=INK2)
                continue
            b.bar(xx, min(y, 2.0), bw * 0.92, color=c)
            if y > 2.0:
                b.text(xx, 2.0, f"{y:.1f}", ha="center", va="bottom", fontsize=4.8, color=INK)
    b.axhline(1, color=INK, lw=0.9, ls="--")
    b.set_xticks(x)
    b.set_xticklabels([v[0] for v in variants], fontsize=6.2)
    b.set_ylim(0, 2.15)
    b.set_title("(b) Other knobs", loc="left")
    h, lbl = a.get_legend_handles_labels()
    fig.legend(h, lbl, loc="upper center", ncol=4, bbox_to_anchor=(0.5, 1.1), fontsize=6.2,
               handlelength=1.4, columnspacing=0.8)
    fig.tight_layout(w_pad=0.6)
    save(fig, "stop_sweep.pdf")


def fig_stop_all():
    rows = [
        ("Aligned elephants, 1/rack", "elephant", "matching-1perrack-100MB"),
        ("Aligned elephants, 6/rack", "elephant", "matching-f100-100MB"),
        ("Random rack pairs, 6/rack", "elephant", "rack-f100-100MB"),
        ("Random hosts, 75% active", "elephant", "host-f75-100MB"),
        ("Shuffle 100 KB", "shuffle", "100KB"),
        ("Datamining 10%", "datamining", "10"),
        ("Datamining 25%", "datamining", "25"),
        ("Datamining 40%", "datamining", "40"),
        ("Websearch 1%", "websearch", "1"),
        ("Websearch 5%", "websearch", "5"),
        ("Websearch 10%", "websearch", "10"),
    ]
    fig, ax = plt.subplots(figsize=(COL_W, 2.25))
    ys = np.arange(len(rows))[::-1]
    for (lab, cfg, c, m, dy) in [("sum-n1-w1+ha+hb", "sum-n1-w1+ha+hb", BLUE, "o", 0.13),
                                 ("sum-n1-w2+ha+hb", "sum-n1-w2+ha+hb", ORANGE, "D", -0.13)]:
        vals = [ratio(w, l, cfg) for (_, w, l) in rows]
        xs = [v for v in vals]
        yy = [y + dy for y, v in zip(ys, vals) if v is not None and not np.isnan(v)]
        xx = [v for v in xs if v is not None and not np.isnan(v)]
        ax.scatter(xx, yy, color=c, marker=m, s=18, label=lab, zorder=3, edgecolors="white", linewidths=0.6)
    ax.axvline(1, color=INK, lw=0.9, ls="--")
    ax.set_yticks(ys)
    ax.set_yticklabels([r[0] for r in rows])
    ax.set_xlabel("Mean bulk FCT / Opera (left of 1 = StopRotor faster)")
    ax.set_xlim(0.85, 1.35)
    ax.legend(loc="lower right", handletextpad=0.2)
    ax.grid(axis="y", visible=False)
    save(fig, "stop_all.pdf")


# ---------------------------------------------------------------- SeriesRotor data
def fig_sr_tradeoff():
    rows = read("results/seriesrotor/graph/summary.csv")
    fig, axes = plt.subplots(1, 2, figsize=(COL_W, 1.75), sharey=True)
    series = [("random-384", "random menu, K=384", BLUE, "o"),
              ("random-24", "random menu, K=24", AQUA, "s"),
              ("shift", "shift menu, K=N/2", YELLOW, "^")]
    for ax, n in zip(axes, ["24", "108"]):
        sub = [r for r in rows if r["racks"] == n and r["pattern"] == "hotmatch"]
        for key, lab, c, m in series:
            pts = [r for r in sub if (r["menu"] == key or (key == "shift" and r["menu"] in (
                "shift-rotated" if n == "24" else "shift-same",)))]
            pts = sorted({(float(r["coverage"]), float(r["hot_circuits"])) for r in pts})
            ax.plot([p[0] for p in pts], [p[1] for p in pts], "-" + m, color=c, label=lab,
                    mec="white", mew=0.6, ms=4)
        ideal = sorted([(float(r["coverage"]), float(r["hot_circuits"])) for r in sub
                        if r["menu"].startswith("ideal") or r["menu"] == "opera"])
        ax.plot([p[0] for p in ideal], [p[1] for p in ideal], "--x", color=INK2, label="ideal hot slot, r copies",
                ms=4)
        ax.plot([1], [1], "s", color=INK, ms=5, label="Opera", zorder=4)
        ax.set_xlim(1.02, 0.42)
        ax.set_title(f"{n} racks, u = 6", loc="left")
        ax.set_xlabel("Direct coverage")
    axes[0].set_ylabel("Hot circuits per cycle\n(Opera = 1)")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.16), fontsize=6.2,
               handlelength=1.6, columnspacing=0.8)
    fig.tight_layout(w_pad=0.4)
    save(fig, "sr_tradeoff.pdf")


def fig_sr_heatmap():
    rows = read("results/seriesrotor/small/summary.csv")
    v = {(r["config"], r["workload"]): float(r["vs_opera"]) * 100 for r in rows
         if r["size"] == "r24" and r["vs_opera"] != ""}
    configs = [("rand96-c90", "menu, $c_{min}$=0.9 (fallback)"), ("rand96-c75", "menu (random), $c_{min}$=0.75"),
               ("shiftrot-c75", "menu (shift), $c_{min}$=0.75"), ("rand96-c50+hold", "menu $c_{min}$=0.5 + hold"),
               ("stoprotor-s2", "Opera + StopRotor hold"),
               ("ideal-r6", "ideal hot slot, r=6"), ("ideal-r6-dw24", "ideal r=6 + direct-wait 24"),
               ("ideal-r3-dw24", "ideal r=3 + direct-wait 24"), ("ideal-r2-dw24", "ideal r=2 + direct-wait 24"),
               ("hybrid", "hybrid (5 rotors + static)"), ("hybrid-dw60", "hybrid + direct-wait 60"),
               ("opera-s2-dw24", "Opera + direct-wait 24"), ("opera-s2-dw240", "Opera + direct-wait 240")]
    wls = [("hotmatch-6x5MB", "hot match\n6x5MB"), ("hotmatch-6x40MB", "hot match\n6x40MB"),
           ("hotmatch-1x20MB", "hot match\n1x20MB"), ("hotmatch1+dm25", "hot match\n+DM 25%"),
           ("hotracks3+dm25", "3 hot racks\n+DM 25%"), ("hotderange-6x5MB", "hot\nderange"),
           ("mispredict-hotmatch-6x5MB", "mis-\npredicted"), ("host-f75-5MB", "random\nhosts"),
           ("shuffle", "shuffle"), ("datamining25", "Data-\nmining"), ("websearch5", "Web-\nsearch")]
    M = np.array([[v.get((c, w), np.nan) for w, _ in wls] for c, _ in configs])
    cmap = LinearSegmentedColormap.from_list("div", ["#1f5fae", "#7fb0e8", "#efefef", "#f29a8f", "#b71f20"])
    fig, ax = plt.subplots(figsize=(FULL_W, 2.55))
    ax.imshow(np.clip(M, -50, 50), cmap=cmap, vmin=-50, vmax=50, aspect="auto")
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            x = M[i, j]
            if np.isnan(x):
                continue
            ax.text(j, i, "0" if round(x) == 0 else f"{x:+.0f}", ha="center", va="center", fontsize=6.3,
                    color="white" if abs(x) > 35 else INK)
    ax.set_xticks(range(len(wls)))
    ax.set_xticklabels([w[1] for w in wls], fontsize=6.4)
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(configs)))
    ax.set_yticklabels([c[1] for c in configs], fontsize=6.6)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    for y in (3.5, 4.5, 8.5, 10.5):
        ax.axhline(y, color="white", lw=2.5)
    save(fig, "sr_heatmap.pdf")


if __name__ == "__main__":
    fig_hold_schedule()
    fig_stop_sweep()
    fig_stop_all()
    fig_sr_tradeoff()
    fig_sr_heatmap()
