"""Two slide plots that show where our replication differs from the papers.

1. RotorNet Fig 8a: our RotorLB curve with the paper's values (read off the published
   figure, docs/results/rotornet.md) overlaid as markers.
2. Opera Fig 9: p99 FCT ratio of ours to the authors' published opera-sim runs (5-path
   topology) per flow size and load, plus ours vs opera-sim rebuilt here on the same 1-path
   topology (5% load), which shows the gap is the topology file (deviations #4, #14).

Reads only committed CSVs; writes PNGs to results/slides/. Run inside the container:
    python3 experiments/slides/replication_diffs.py
"""
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "slides"

OURS = "#2a78d6"     # our results
PAPER_C = "#eb6834"  # paper values


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def style(ax):
    ax.grid(True, color="#dddddd", linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def rotornet_fig8a():
    s = rows(ROOT / "results/rotornet/fig8a/summary.csv")
    d = [float(r["density"]) for r in s]
    # Paper values read off RotorNet Fig 8a (±0.01), as tabulated in docs/results/rotornet.md.
    pd = [0.004, 0.046, 0.087, 0.129, 0.171, 0.212, 0.504, 0.754, 1.0]
    p_rlb = [0.94, 0.67, 0.61, 0.58, 0.57, 0.57, 0.69, 0.81, 0.9375]

    fig, ax = plt.subplots(figsize=(7, 4.6), dpi=160)
    ax.plot(d, [float(r["rel_rotorlb"]) for r in s], color=OURS, lw=2.2, label="RotorLB, ours")
    ax.plot(pd, p_rlb, "o", mfc="none", mec=PAPER_C, mew=1.8, ms=8, label="RotorLB, paper")
    ax.set_xlim(0, 1)
    ax.set_ylim(0.3, 1.08)
    ax.set_xlabel("Traffic density")
    ax.set_ylabel("Relative throughput")
    ax.set_title("RotorNet Fig 8a: ours (blue) vs paper (orange)")
    style(ax)
    ax.legend(frameon=False, loc="upper center", ncol=2, fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "rotornet_fig8a_overlay.png")
    plt.close(fig)


def opera_fig9_ratio():
    c = rows(ROOT / "results/opera/fig9/compare_opera.csv")
    pc = [r for r in rows(ROOT / "results/opera/published_check/summary.csv") if r["case"] == "fig9_5"]

    fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=160)
    colors = {"1": "#2a78d6", "5": "#eb6834", "10": "#1baa7a"}
    for load, col in colors.items():
        rs = [r for r in c if r["load"] == load]
        stat = "mean" if load == "1" else "p99"
        ax.plot([float(r["size"]) for r in rs], [float(r["ratio"]) for r in rs], "o-", color=col,
                lw=1.8, ms=5, label=f"{load}% load ({stat}), vs authors' published 5-path run")
    ax.plot([float(r["size"]) for r in pc],
            [float(r["ours"]) / float(r["opera-sim (container)"]) for r in pc], "D--",
            color="#333333", mfc="white", lw=1.6, ms=5,
            label="5% load (p99), vs opera-sim on the same 1-path topology")
    ax.axhline(1.0, color="#999999", lw=1)
    ax.set_xscale("log")
    ax.set_ylim(0.5, 1.8)
    ax.set_xlabel("Flow size (bytes)")
    ax.set_ylabel("FCT ratio, ours ÷ authors")
    ax.set_title("Opera Fig 9 (Websearch): the gap is the topology file")
    style(ax)
    ax.legend(frameon=False, fontsize=8.5, loc="upper right")
    fig.tight_layout()
    fig.savefig(OUT / "opera_fig9_ratio.png")
    plt.close(fig)


def opera_fig7_simple():
    """Opera Fig 7 at one load (25%): p99 FCT vs flow size, Opera (ours, authors) vs baselines."""
    LOAD = "25"
    rs = [r for r in rows(ROOT / "results/opera/fig7/per_size.csv") if r["load"] == LOAD and r["stat_ms"]]

    def series(name):
        pts = sorted((float(r["size"]), float(r["stat_ms"])) for r in rs if r["network"] == name)
        return [x for x, _ in pts], [y for _, y in pts]

    fig, ax = plt.subplots(figsize=(7.5, 4.8), dpi=160)
    for name, label, col, ls in [
        ("3:1 folded Clos, opera-sim (authors)", "Traditional network (3:1 Clos)", "#999999", "-"),
        ("u=7 expander, opera-sim (authors)", "Static expander network", "#999999", "--"),
    ]:
        x, y = series(name)
        ax.plot(x, y, color=col, ls=ls, lw=2.0, label=label)
    x, y = series("Opera, rotorsim (ours)")
    ax.plot(x, y, color=OURS, lw=2.4, label="Opera, ours")
    x, y = series("Opera, opera-sim (authors)")
    ax.plot(x, y, "o", mfc="none", mec=PAPER_C, mew=1.6, ms=6.5, label="Opera, authors")

    ax.axvline(15e6, color="#bbbbbb", lw=1, ls=":")
    ax.text(16e6, 1.3e-2, "bulk flows\n(≥ 15 MB)", fontsize=8.5, color="#666666")
    ax.text(1.35e3, 0.11, "short flows finish\n~30× faster on Opera", fontsize=9.5, color="#333333",
            va="center")
    ax.annotate("", xy=(1.1e3, 0.013), xytext=(1.1e3, 0.40),
                arrowprops=dict(arrowstyle="<->", color="#777777"))
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xticks([1e3, 1e6, 1e9], ["1 KB", "1 MB", "1 GB"])
    ax.set_xlabel("Flow size")
    ax.set_ylabel("Flow completion time, 99th pct. (ms)")
    ax.set_title("Opera Fig 7: Datamining traffic at 25% load (lower is better)")
    style(ax)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.tight_layout()
    fig.savefig(OUT / "opera_fig7_simple.png")
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    rotornet_fig8a()
    opera_fig9_ratio()
    opera_fig7_simple()
    print("wrote", *sorted(p.name for p in OUT.glob("*.png")))
