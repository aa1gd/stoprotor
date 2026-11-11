"""Opera Fig 4: CDF of path lengths (ToR-to-ToR hops) for Opera, a u=7 expander, and a 3:1 Clos.

Opera: all-pairs shortest paths in every slice's routing graph (u - 1 active switches), pooled
over the 108 slices of a cycle; both the authors' topology file and our generator. Expander: the
authors' file. Clos: 2 hops inside a pod, 4 across pods.
Outputs: results/opera/fig4/{path_lengths.csv, fig4.png}.
"""

import pandas as pd

from rotortools import experiment as ex
from rotortools import opera as op

PAPER = {  # read off the paper's Fig 4 (approximate) and Sec 4.1 (worst case 5 hops)
    "Opera": {1: 0.03, 2: 0.20, 3: 0.65, 4: 1.00},
    "u=7 expander": {1: 0.04, 2: 0.33, 3: 0.95, 4: 1.00},
    "3:1 folded Clos": {2: 0.08, 4: 1.00},
}


def cdf(h):
    tot = sum(c for k, c in h.items() if k > 0)
    out, acc = {}, 0
    for k in range(1, 7):
        acc += h.get(k, 0)
        out[k] = acc / tot
    return out


def main():
    p, out = ex.load_params(__file__)
    imported, _ = op.load_opera_sim(p["opera_sim_topology"])
    g = p["generated"]
    ours = op.opera_layout(g["racks"], g["switches"], g["seed"], g["n_runs"])
    series = {
        "Opera (authors' topology)": op.path_length_hist(imported),
        f"Opera (our generator, seed {g['seed']})": op.path_length_hist(ours),
        "u=7 expander": op.expander_hist_from_file(p["expander_topology"]),
        "3:1 folded Clos": op.clos_hist(p["clos"]["tors"], p["clos"]["tors_per_pod"]),
    }
    for name, h in series.items():
        assert -1 not in h, f"{name}: disconnected"
    rows = []
    for name, h in series.items():
        for k, v in cdf(h).items():
            rows.append({"network": name, "hops": k, "cdf": v, "count": h.get(k, 0)})
    df = pd.DataFrame(rows)
    df.to_csv(out / "path_lengths.csv", index=False, float_format="%.6g")

    fig, ax = ex.new_figure(height=4.8)
    styles = ["-", "--", "-.", ":"]
    for i, name in enumerate(series):
        d = df[df.network == name]
        xs = [0] + list(d.hops)
        ys = [0] + list(d.cdf)
        ax.step(xs, ys, where="post", color=ex.SERIES[i], lw=2.2, ls=styles[i], label=name)
    ex.style_axes(ax, "Path length (# ToR-to-ToR hops)", "CDF")
    ax.set_xlim(0, 6); ax.set_ylim(0, 1.02)
    ax.set_title("Opera Fig 4 reproduction: 648-host networks", color=ex.INK, fontsize=12)
    ex.legend_below(ax)
    ex.save_figure(fig, out / "fig4.png")
    wide = df.pivot(index="network", columns="hops", values="cdf")
    print(wide.round(3).to_string())
    print("paper (read from figure):", PAPER)


if __name__ == "__main__":
    main()
