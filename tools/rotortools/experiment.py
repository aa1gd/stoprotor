"""Shared helpers for experiments/<network>/<figN>/run.py scripts (PLAN 1.6+).

Plot style follows the dataviz guidance: validated categorical palette in fixed order (light
mode; checked with the skill's validate_palette.js), 2 px lines, >= 8 px markers, a legend
plus distinct marker/line style per series (never color alone), recessive grid, one y-axis.
Reference lines (bounds, analytic lines) use neutral ink, not series colors. Every figure ships
with its data as CSV (the table view).
"""

from __future__ import annotations

import multiprocessing as mp
import os
import time
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]

# Reference categorical palette, slots 1..5 (light mode), validated for these 5 slots:
# lightness/chroma/CVD/normal-vision PASS; contrast WARN -> relief via legend + markers + CSV.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
INK = "#3a3a38"        # reference lines / annotations
INK_MUTED = "#8a8a86"
SURFACE = "#fcfcfb"


def load_params(script_file: str) -> tuple[dict, Path]:
    """Read params.yaml next to run.py; return (params, results dir) and create the latter."""
    here = Path(script_file).resolve().parent
    params = yaml.safe_load((here / "params.yaml").read_text())
    rel = here.relative_to(REPO / "experiments")
    # STOPROTOR_RESULTS_DIR redirects output (used by tests so they never overwrite results/).
    root = Path(os.environ.get("STOPROTOR_RESULTS_DIR", REPO / "results"))
    out = root / rel
    out.mkdir(parents=True, exist_ok=True)
    return params, out


def parallel_map(fn, items: list, workers: int, label: str = "") -> list:
    """Map with a process pool, printing progress. Keep `workers` small (laptop RAM; CLAUDE.md)."""
    t0 = time.time()
    out = []
    with mp.get_context("spawn").Pool(workers) as pool:
        for i, r in enumerate(pool.imap(fn, items), 1):
            out.append(r)
            if i % max(1, len(items) // 20) == 0 or i == len(items):
                print(f"  {label} {i}/{len(items)}  ({time.time() - t0:.0f} s)", flush=True)
    return out


def style_axes(ax, xlabel: str, ylabel: str) -> None:
    ax.set_facecolor(SURFACE)
    ax.grid(True, color="#d9d9d4", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(INK_MUTED)
    ax.tick_params(colors=INK, labelsize=11)
    ax.set_xlabel(xlabel, color=INK, fontsize=12)
    ax.set_ylabel(ylabel, color=INK, fontsize=12)


def legend_below(ax, ncol: int = 2) -> None:
    """Legend outside the plot area so it never covers data."""
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=ncol, fontsize=9, frameon=False)


def new_figure(width: float = 6.4, height: float = 4.2):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(width, height), dpi=150)
    fig.patch.set_facecolor(SURFACE)
    return fig, ax


def save_figure(fig, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, facecolor=fig.get_facecolor())
    import matplotlib.pyplot as plt
    plt.close(fig)
