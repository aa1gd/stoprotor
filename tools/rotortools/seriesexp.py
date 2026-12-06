"""SeriesRotor small-scale SST evaluation harness (PLAN 7.2/7.3; docs/design/seriesrotor.md §6).

One run = one network size x one configuration x one workload. experiments/seriesrotor/<exp>/run.py
+ params.yaml call `main_for`. Results (resumable): results/seriesrotor/<exp>/runs.csv, summary.csv,
plots; raw FCT files under raw/ (gitignored).

Configurations (params.yaml `configs`, name -> spec):
  kind: opera   -> `opera.opera_layout(n, u, layout_seed)` (Opera; the seed band is set by several seeds)
  kind: series  -> a menu (`menu: shift | random`, `K`, `hw_order`), and B's settings chosen once at
                   t = 0 by `seriesrotor.select` from the predicted demand (`c_min`, `margin`)
  kind: hybrid  -> u - 1 rotors + one static switch holding the predicted hot matching
  kind: ideal   -> the hot-only reference with `r` copies (not realizable with a fixed menu)
  stop: <StopRotor config name>   (optional) StopRotor's hold policy on top (stack-then-hold, §3.5)
Workloads (`workloads`, name -> spec): a hot part (`hot: matching | racks | derange`, `per_rack`,
`size_bytes`, `k`), an optional background (`bg: shuffle | datamining | websearch | host`), and the
prediction (`predict: oracle` = the run's own flows, or `predict_seed` = a different hot pattern).

Hot patterns are drawn from their own seed, independent of the layout (design note §6). Every
non-Opera network runs with `relay_needs_direct` (RotorLB never relays towards a rack it has no
direct circuit to; a no-op at full coverage).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

from rotortools import experiment as ex
from rotortools import opera as op
from rotortools import seriesrotor as sr
from rotortools.fluid import build_library
from rotortools.packet import run_packet
from rotortools.stopexp import parse_config
from rotortools.workloads import elephant_flows, generate_flows, load_workload, shuffle_flows

SLICE_NS, RECONFIG_NS = 100_000, 10_000        # Opera Sec 4.1 (as the StopRotor quick runs)

_menu_cache: dict = {}
_lock = threading.Lock()


# --------------------------------------------------------------------------- workloads
def hot_flows(n: int, hpr: int, w: dict, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    size = int(w["size_bytes"])
    kind = w["hot"]
    if kind == "matching":
        peer = sr.random_matching(n, rng)
    elif kind == "racks":
        peer = sr.partial_matching(n, int(w["k"]), rng)
    elif kind == "derange":
        return elephant_flows(n, hpr, w.get("frac", 1.0), size, seed, "rack", per_rack=w.get("per_rack"))
    else:
        raise ValueError(f"unknown hot pattern {kind!r}")
    return elephant_flows(n, hpr, w.get("frac", 1.0), size, seed, "matching", list(map(int, peer)),
                          per_rack=w.get("per_rack"))


def background_flows(n: int, hpr: int, w: dict, seed: int) -> pd.DataFrame:
    bg = w["bg"]
    if bg == "shuffle":
        return shuffle_flows(n, hpr, int(w.get("bg_bytes", 100_000)))
    if bg == "host":
        return elephant_flows(n, hpr, w.get("bg_frac", 0.75), int(w["bg_bytes"]), seed, "host")
    if bg in ("datamining", "websearch"):
        f = generate_flows(load_workload(bg), n, hpr, float(w["bg_load"]) / 100, float(w["bg_window_s"]), seed)
        if w.get("bg_max_bytes"):
            f = f[f.size_bytes <= int(w["bg_max_bytes"])]
        return f.assign(bulk=np.nan)
    raise ValueError(f"unknown background {bg!r}")


def flows_for(n: int, hpr: int, w: dict, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(flows, predicted flows). Column `hot` marks the hot part."""
    parts = []
    if w.get("hot"):
        parts.append(hot_flows(n, hpr, w, int(w.get("hot_seed", seed))).assign(hot=True))
    if w.get("bg"):
        parts.append(background_flows(n, hpr, w, int(w.get("bg_seed", seed + 1))).assign(hot=False))
    flows = pd.concat(parts, ignore_index=True)
    if w.get("predict_seed") is not None:      # misprediction: B set for a different hot pattern
        pred = [hot_flows(n, hpr, w, int(w["predict_seed"])).assign(hot=True)]
        if w.get("bg"):
            pred.append(flows[~flows.hot])
        predicted = pd.concat(pred, ignore_index=True)
    else:
        predicted = flows
    return flows, predicted


# --------------------------------------------------------------------------- networks
def menu_for(c: dict, n: int, u: int) -> sr.Menu:
    key = (c["menu"], c.get("K"), c.get("hw_order", "same"), n, u, c.get("menu_seed", 1), c.get("layout_seed", 2))
    with _lock:
        if key not in _menu_cache:
            if c["menu"] == "shift":
                _menu_cache[key] = sr.shift_menu(n, u, c.get("K"), c.get("hw_order", "same"), seed=c.get("menu_seed", 1))
            elif c["menu"] == "random":
                _menu_cache[key] = sr.random_menu(n, u, int(c["K"]), layout_seed=c.get("layout_seed", 2),
                                                  seed=c.get("menu_seed", 1))
            else:
                raise ValueError(f"unknown menu {c['menu']!r}")
        return _menu_cache[key]


def network(c: dict, n: int, u: int, hpr: int, predicted: pd.DataFrame) -> tuple[op.OperaLayout, dict]:
    D = sr.rack_demand(predicted, n, hpr)
    info: dict = {}
    kind = c["kind"]
    if kind == "opera":
        lay = sr.opera_baseline(n, u, c.get("layout_seed", 2))
    elif kind == "series":
        m = menu_for(c, n, u)
        cap = sr.circuit_capacity(predicted, n, hpr, u, m.n_m)
        sel = sr.select(m, D, cap, c_min=c.get("c_min", 0.0), margin=c.get("margin", 0.02),
                        objective=c.get("objective", "served"))
        lay = m.layout(sel.settings)
        info = {"menu": m.name, "K": m.K, "settings": " ".join(map(str, sel.settings)), "fallback": sel.fallback,
                "served_vs_opera": sel.served / sel.served_opera if sel.served_opera else np.nan,
                "select_method": sel.method, "lp2_vs_opera": sel.lp_ratio}
    elif kind == "hybrid":
        lay = sr.hybrid_layout(n, u, sr.hot_matching(D), seed=c.get("layout_seed", 1))
    elif kind == "ideal":
        lay = sr.ideal_layout(n, u, sr.hot_matching(D), int(c["r"]), seed=c.get("layout_seed", 1))
    else:
        raise ValueError(f"unknown config kind {kind!r}")
    return lay, info


def routes_dir(lay: op.OperaLayout, raw: Path) -> Path:
    h = hashlib.sha1(json.dumps(lay.per_switch).encode()).hexdigest()[:16]
    d = raw / "routes" / h
    with _lock:
        if not (d / "rack0.routes").exists():
            op.write_routes(lay, d)
    return d


# --------------------------------------------------------------------------- one run
def run_one(p: dict, size: str, cname: str, wname: str, raw: Path) -> dict:
    sz, c, w = p["sizes"][size], p["configs"][cname], p["workloads"][wname]
    n, u, hpr = sz["racks"], sz["switches"], p.get("hosts_per_rack", 6)
    seed = int(p.get("seed", 1))
    flows, predicted = flows_for(n, hpr, w, seed)
    t0 = time.time()
    lay, info = network(c, n, u, hpr, predicted)
    t_sel = time.time() - t0
    sch = op.to_schedule(lay, SLICE_NS, RECONFIG_NS)
    sch.validate()
    rd = routes_dir(lay, raw)
    cfg = {"policy": "none", "log": 1}
    if c.get("stop"):
        cfg = parse_config(c["stop"], p.get("wait_lookahead", 0))
    if c["kind"] != "opera" and c.get("relay_needs_direct", True):
        cfg["relay_needs_direct"] = 1
    if c.get("direct_wait"):          # RotorLB waits for upcoming direct circuits (design note §3.7)
        cfg["direct_wait"] = int(c["direct_wait"])
    tag = f"{size}_{cname}@{wname}"
    work = raw / f"sst_{tag}"
    t1 = time.time()
    r = run_packet(sch, rd, flows.drop(columns="hot"), SLICE_NS, lay.n_slices, f"{w.get('stop_ms', 300)}ms",
                   rlb=True, lowlat_cutoff=int(p.get("cutoff_bytes", 15_000_000)), seed=seed, workdir=work,
                   timeout_s=20 * 60, stoprotor=cfg, stop_on_completion=True)
    wall = time.time() - t1
    r.fct.to_csv(raw / f"fct_{tag}.csv", index=False)
    (raw / f"stdout_{tag}.txt").write_text(r.stdout)
    shutil.rmtree(work, ignore_errors=True)
    hot_keys = set(zip(flows.src[flows.hot], flows.dst[flows.hot], flows.size_bytes[flows.hot]))
    fct = r.fct.assign(hot=np.array([k in hot_keys for k in zip(r.fct.src, r.fct.dst, r.fct.bytes)], dtype=bool))
    cutoff = int(p.get("cutoff_bytes", 15_000_000))
    bg = fct[~fct.hot]
    bg_ll = bg[bg.bytes < cutoff]
    hot = fct[fct.hot]
    D = sr.rack_demand(flows, n, hpr)
    m = sr.metrics(lay, D)
    tot = r.racks.drop(columns="rack").astype(float).sum()
    c_info = r.controller or {}
    row = {"size": size, "config": cname, "workload": wname, "kind": c["kind"], "stop": c.get("stop", ""),
           "flows": len(flows), "flows_done": len(r.fct), "flows_unfinished": r.termination["flows_unfinished"],
           "hot_flows": int(flows.hot.sum()), "hot_done": len(hot),
           "hot_mean_ms": hot.fct_ms.mean(), "hot_p99_ms": hot.fct_ms.quantile(0.99) if len(hot) else np.nan,
           "hot_max_ms": hot.fct_ms.max(),
           "bg_flows": int((~flows.hot).sum()), "bg_done": len(bg), "bg_mean_ms": bg.fct_ms.mean(),
           "bg_p99_ms": bg.fct_ms.quantile(0.99) if len(bg) else np.nan,
           "bg_lowlat_mean_ms": bg_ll.fct_ms.mean(), "bg_lowlat_p99_ms": bg_ll.fct_ms.quantile(0.99) if len(bg_ll) else np.nan,
           "all_mean_ms": fct.fct_ms.mean(), "end_ms": r.termination["end_ms"],
           "termination": r.termination["reason"],
           "coverage": m["coverage"], "hot_circuits": m["hot_circuits"], "mult_gini": m["mult_gini"],
           "two_hop": m["two_hop"], "slice_mean_hops": m["slice_mean_hops"], "slice_max_hops": m["slice_max_hops"],
           "n_slices": lay.n_slices, "switch_drops": r.switch_drops, "rto_events": int(tot.rto_events),
           "no_route": int(tot.no_route), "rlb_expired": int(tot.get("rlb_expired", 0)),
           "holds": c_info.get("holds", 0), "select_s": t_sel, "wall_s": wall,
           "peak_mb_so_far": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, "seed": seed,
           **info}
    print(f"  {tag}: {len(r.fct)}/{len(flows)} done, hot mean {row['hot_mean_ms']:.2f} ms, "
          f"bg ll p99 {row['bg_lowlat_p99_ms']:.3f} ms, cov {m['coverage']:.2f}, hot circ {m['hot_circuits']:.2f}, "
          f"wall {wall:.0f} s", flush=True)
    return row


# --------------------------------------------------------------------------- summary
def summarize(runs: pd.DataFrame, opera_pattern: str = r"opera-s\d+") -> pd.DataFrame:
    """Each run against Opera's band (min..max over the opera-s* seeds) on its workload's metric:
    hot mean FCT if the workload has hot flows, else mean FCT of all flows."""
    rows = []
    for (size, wl), g in runs.groupby(["size", "workload"]):
        metric = "hot_mean_ms" if g.hot_flows.max() > 0 else "all_mean_ms"
        band = g[g.config.str.fullmatch(opera_pattern)][metric]   # plain Opera seeds only
        if band.empty:
            continue
        lo, hi, ref = band.min(), band.max(), band.mean()
        for x in g.itertuples():
            v = getattr(x, metric)
            verdict = ("incomplete" if x.flows_unfinished else "better" if v < lo else "worse" if v > hi else "within")
            rows.append({"size": size, "workload": wl, "config": x.config, "metric": metric, "value_ms": v,
                         "opera_mean_ms": ref, "opera_lo_ms": lo, "opera_hi_ms": hi,
                         "vs_opera": v / ref - 1, "verdict": verdict, "coverage": x.coverage,
                         "hot_circuits": x.hot_circuits, "bg_lowlat_p99_ms": x.bg_lowlat_p99_ms})
    return pd.DataFrame(rows)


def plot(summary: pd.DataFrame, out: Path) -> None:
    """One heatmap per size: rows = configs, columns = workloads, cell = mean FCT vs Opera (%).

    Diverging blue (faster than Opera) <-> red (slower), grey at 0; colour clipped at +-50 %, the
    number in each cell is the unclipped value.
    """
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
    if summary.empty:
        return
    cmap = LinearSegmentedColormap.from_list("bluered", ["#2166ac", "#9cc3e0", "#efefef", "#f4a582", "#b2182b"])
    for size, g in summary.groupby("size"):
        wls = list(dict.fromkeys(g.workload))
        cfgs = list(dict.fromkeys(g.config))
        t = 100 * g.pivot_table(index="config", columns="workload", values="vs_opera").reindex(index=cfgs, columns=wls)
        fig, ax = ex.new_figure(max(8, 0.75 * len(wls) + 3), max(4, 0.26 * len(cfgs) + 2.2))
        im = ax.imshow(t.clip(-50, 50).to_numpy(float), cmap=cmap, norm=TwoSlopeNorm(0, -50, 50), aspect="auto")
        for (i, j), v in np.ndenumerate(t.to_numpy(float)):
            if np.isfinite(v):
                ax.text(j, i, f"{v:+.0f}", ha="center", va="center", fontsize=6.5,
                        color="white" if abs(v) > 35 else ex.INK)
        ax.set_xticks(range(len(wls)), wls, rotation=30, ha="right", fontsize=8)
        ax.set_yticks(range(len(cfgs)), cfgs, fontsize=7.5)
        ax.tick_params(length=0)
        for sp in ax.spines.values():
            sp.set_visible(False)
        cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
        cb.set_label("mean FCT vs Opera (%), clipped at +-50", fontsize=8)
        cb.ax.tick_params(labelsize=7)
        ax.set_title(f"SeriesRotor, {size}: mean FCT of hot flows (all flows if no hot set) vs Opera; "
                     "blue = faster", color=ex.INK, fontsize=10)
        fig.tight_layout()
        fig.savefig(out / f"vs_opera_{size}.png", facecolor=fig.get_facecolor())
        plt.close(fig)


# --------------------------------------------------------------------------- driver
def main_for(script_file: str) -> None:
    ap = argparse.ArgumentParser(description="SeriesRotor small-scale evaluation (PLAN 7.3)")
    ap.add_argument("--sizes", nargs="*")
    ap.add_argument("--configs", nargs="*")
    ap.add_argument("--workloads", nargs="*")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--replot", action="store_true")
    ap.add_argument("--rerun", action="store_true", help="ignore runs.csv for the selected runs")
    a = ap.parse_args()
    p, out = ex.load_params(script_file)
    raw = out / "raw"
    raw.mkdir(exist_ok=True)
    todo = []
    for size in p["sizes"]:
        if a.sizes and size not in a.sizes:
            continue
        for cname, c in p["configs"].items():
            if a.configs and cname not in a.configs or size not in c.get("sizes", [size]):
                continue
            for wname, w in p["workloads"].items():
                if a.workloads and wname not in a.workloads or size not in w.get("sizes", [size]):
                    continue
                if wname in c.get("skip", []) or (c.get("only") and wname not in c["only"]):
                    continue
                todo.append((size, cname, wname))
    runs_csv = out / "runs.csv"
    runs = pd.read_csv(runs_csv) if runs_csv.exists() else pd.DataFrame()
    if len(runs) and not a.rerun:
        done = set(zip(runs["size"], runs.config, runs.workload))
        todo = [t for t in todo if t not in done]
    elif len(runs) and a.rerun:
        sel = set(todo)
        runs = runs[[t not in sel for t in zip(runs["size"], runs.config, runs.workload)]]
    if a.list:
        print(f"{len(todo)} runs:")
        for t in todo:
            print("  ", *t)
        return
    if not a.replot and todo:
        build_library()
        print(f"{len(todo)} runs, {a.jobs} at a time", flush=True)
        lock = threading.Lock()
        with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
            futs = {pool.submit(run_one, p, *t, raw): t for t in todo}
            for fut in as_completed(futs):
                try:
                    row = fut.result()
                except Exception as e:      # keep going; record the failure
                    print(f"  FAILED {futs[fut]}: {str(e)[:2000]}", flush=True)
                    continue
                with lock:
                    runs = pd.concat([runs, pd.DataFrame([row])], ignore_index=True)
                    runs.to_csv(runs_csv, index=False, float_format="%.5g")
    if not len(runs):
        return
    s = summarize(runs)
    if len(s):
        s.to_csv(out / "summary.csv", index=False, float_format="%.4g")
        plot(s, out)
        with pd.option_context("display.width", 250, "display.max_rows", 500):
            print(s[["size", "workload", "config", "value_ms", "vs_opera", "verdict", "coverage", "hot_circuits",
                     "bg_lowlat_p99_ms"]].round(3).to_string(index=False))
