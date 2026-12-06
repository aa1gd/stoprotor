"""StopRotor evaluation harness (PLAN 5.6/5.7; docs/stoprotor-runbook.md).

One run = one workload x one load x one StopRotor configuration (or plain Opera). Each workload has
experiments/stoprotor/<workload>/run.py + params.yaml; they all call `main_for` here.

* Full scale: the authors' 108-rack / 648-host topology file and timing (as in PLAN 3.6), with the
  authors' flow files for Datamining (Fig 7), Websearch (Fig 9) and the shuffle (Fig 8), and our
  generated elephant workload (`workloads.elephant_flows`).
* `--quick`: a 24-rack, 6-switch Opera (our generator) with generated flows: seconds per run, for
  Godwin's laptop and the smoke tests.

Configurations are listed by name per tier in params.yaml (`standard_configs`, `parse_config`),
e.g. `sum-n1-w1+ha+hb` = policy 4 with RotorLB changes 1 and 2, `sum-n3-nobump`, `sum-n1-X15MB`. Results
(resumable): results/stoprotor/<workload>/{runs.csv, per_size.csv, hops.csv, <workload>.png};
raw FCT / stops / slices files under raw/ (gitignored).
"""

from __future__ import annotations

import argparse
import json
import re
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
from rotortools import operasim
from rotortools.fctstats import per_size
from rotortools.packet import run_packet
from rotortools.fluid import build_library
from rotortools.workloads import (elephant_flows, generate_flows, load_workload, opera_sim_dir, read_htsim,
                                  shuffle_flows)

SIZES_CSV = {"datamining": "datamining.csv", "websearch": "websearch.csv"}
X_LABELS = {700_000: "0.7MB", 15_000_000: "15MB", 100_000_000: "100MB", 1_000_000_000: "1GB"}


# --------------------------------------------------------------------------- configurations
CHANGE_TAGS = {"hold_aware": "ha", "held_boost": "hb"}   # RotorLB changes for holds (design doc §8)


def parse_config(name: str, wait_lookahead: int = 0) -> dict:
    """run_packet `stoprotor` options from a configuration name (docs/stoprotor-runbook.md §1):

        <metric>-n<k>[-nobump][-X<size>][-w<weight>][+ha][+hb]

    metric = sum | max (leftover); n = most switches held; -nobump = bumping off (default on);
    -X = min leftover (a size in X_LABELS, e.g. 15MB, or bytes); -w = wait weight (policy 4,
    waiting over `wait_lookahead` other matchings, 0 = all); +ha / +hb = changes 1 / 2 (§8).
    """
    base, *tags = name.split("+")
    metric, n, *rest = base.split("-")
    if metric not in ("sum", "max") or not re.fullmatch(r"n\d+", n):
        raise ValueError(f"bad StopRotor config name {name!r}")
    cfg = {"policy": "leftover", "log": 1, "metric": metric, "max_stopped": int(n[1:]), "preempt": 1}
    by_label = {v: k for k, v in X_LABELS.items()}
    for part in rest:
        if part == "nobump":
            cfg["preempt"] = 0
        elif part.startswith("X"):
            cfg["min_leftover"] = by_label.get(part[1:]) or int(part[1:])
        elif part.startswith("w"):
            cfg.update(wait_weight=float(part[1:]), wait_lookahead=wait_lookahead)
        else:
            raise ValueError(f"bad part {part!r} in StopRotor config name {name!r}")
    tag_keys = {t: k for k, t in CHANGE_TAGS.items()}
    for t in tags:
        if t not in tag_keys:
            raise ValueError(f"bad tag +{t} in StopRotor config name {name!r} (known: {sorted(tag_keys)})")
        cfg[tag_keys[t]] = 1
    return cfg


def standard_configs(p: dict) -> dict[str, tuple[set[int], dict | None]]:
    """name -> (tiers, run_packet `stoprotor` options, or None for plain Opera). PLAN 5.7.

    `configs` in params.yaml lists the StopRotor configuration names per tier (parse_config);
    `opera` runs in every tier as the reference. `extra_configs` adds runs that need other
    options (e.g. Websearch's 30 MB cutoff)."""
    tiers_of: dict[str, set[int]] = {}
    for tier, names in (p.get("configs") or {}).items():
        t = int(str(tier).removeprefix("tier"))
        for name in ["opera", *names]:
            tiers_of.setdefault(name, set()).add(t)
    out: dict[str, tuple[set[int], dict | None]] = {}
    for name, ts in tiers_of.items():
        out[name] = (ts, None if name == "opera" else parse_config(name, p.get("wait_lookahead", 0)))
    for name, cfg in (p.get("extra_configs") or {}).items():
        cfg = dict(cfg)
        t = cfg.pop("tier", 1)
        out[name] = ({int(x) for x in t} if isinstance(t, list) else {int(t)}, cfg or None)
    return out


def run_matrix(p: dict, tiers: set[int], only_configs=None, only_loads=None) -> list:
    """The nominal matrix, before completed results are skipped (shared with preparation)."""
    loads = {str(k): v for k, v in p["loads"].items()}
    return [(name, cfg, load) for name, (ctiers, cfg) in standard_configs(p).items()
            if not only_configs or name in only_configs for load in loads
            if (not only_loads or load in only_loads) and tiers & ctiers & set(loads[load].get("tiers", ctiers))]


# --------------------------------------------------------------------------- network and flows
def network(p: dict, raw: Path):
    """(schedule, routes dir, slice_ns, n_slices, layout)."""
    if p.get("small"):
        s = p["small"]
        lay = op.opera_layout(s["racks"], s["switches"], seed=s.get("seed", 2), n_runs=1)
        sch = op.to_schedule(lay, s.get("slice_ns", 100_000), s.get("reconfig_ns", 10_000))
        routes = raw / "routes_small"
        if not (routes / "rack0.routes").exists():
            op.write_routes(lay, routes)
        return sch, routes, s.get("slice_ns", 100_000), lay.n_slices, lay
    topo = opera_sim_dir() / operasim.OPERA_TOPOLOGY
    lay, _ = op.load_opera_sim(topo)
    slice_ns = int(round(lay.timing_ns["slice_ns"]))
    sch = op.to_schedule(lay, slice_ns, int(round(lay.timing_ns["r_ns"])))
    routes = raw / "routes"
    if not (routes / "rack0.routes").exists():
        op.write_routes(topo, routes)
    return sch, routes, slice_ns, lay.n_slices, lay


def flows_for(p: dict, load, lcfg: dict, lay) -> pd.DataFrame:
    wl, small = p["workload"], p.get("small")
    hpr = p.get("hosts_per_rack", 6)
    if wl in ("datamining", "websearch"):
        if small:
            return generate_flows(load_workload(wl), lay.n_racks, hpr, float(load) / 100, lcfg["window_s"], p["seed"])
        f = read_htsim(operasim.published(p["opera_flows"].format(load=load))[0])
        return f[f.start_ns < lcfg["window_s"] * 1e9]
    if wl == "shuffle":
        if small:
            return shuffle_flows(lay.n_racks, hpr, p.get("flow_bytes", 100_000))
        return read_htsim(operasim.published(p["flows"])[0]).assign(bulk=True)
    if wl == "elephant":
        e = lcfg
        match = lay.per_switch[e.get("switch", 0)][e.get("matching", 0)] if e["pairing"] == "matching" else None
        return elephant_flows(lay.n_racks, hpr, e.get("frac", 1.0), int(e["size_bytes"]), p["seed"], e["pairing"], match,
                              per_rack=e.get("per_rack"))
    raise ValueError(f"unknown workload {wl!r}")


# --------------------------------------------------------------------------- one run
def run_one(p: dict, name: str, cfg: dict | None, load, lcfg: dict, raw: Path, net) -> dict:
    sch, routes, slice_ns, n_slices, lay = net
    cfg = dict(cfg) if cfg else None
    cutoff = int(cfg.pop("cutoff_bytes")) if cfg and "cutoff_bytes" in cfg else int(p.get("cutoff_bytes", 15_000_000))
    if cfg is not None and cfg.get("policy") is None:   # an extra config that only changes the cutoff
        cfg = {"policy": "none", "log": 1}
    if cfg is None:
        cfg_run = {"policy": "none", "log": 1}       # Opera; the controller only logs (n = 0 hop counts)
    else:
        cfg_run = cfg
    if p.get("stoprotor_defaults"):
        cfg_run = dict(p["stoprotor_defaults"], **cfg_run)
    flows = flows_for(p, load, lcfg, lay)
    stop_ms = lcfg.get("stop_ms") or (lcfg["window_s"] + lcfg["drain_s"]) * 1e3
    tag = f"{name}@{load}"
    work = raw / f"sst_{tag}"
    t0 = time.time()
    r = run_packet(sch, routes, flows, slice_ns, n_slices, f"{stop_ms}ms", rlb=True, lowlat_cutoff=cutoff,
                   rlb_epsilon_ns=p.get("rlb_epsilon_ns"), seed=p["seed"], util_period_ns=p.get("util_period_ns", 1_000_000),
                   workdir=work, timeout_s=12 * 3600, stoprotor=cfg_run,
                   stop_on_completion=p.get("stop_on_completion", False))
    wall = time.time() - t0
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    # Retain diagnostics before the temporary SST directory is removed. No packet tracing needed.
    r.racks.to_csv(raw / f"racks_{tag}.csv", index=False)
    (raw / f"stdout_{tag}.txt").write_text(r.stdout)
    r.fct.to_csv(raw / f"fct_{tag}.csv", index=False)
    (raw / f"termination_{tag}.json").write_text(json.dumps(r.termination, indent=2) + "\n")
    if r.util is not None:
        r.util.to_csv(raw / f"util_{tag}.csv", index=False)
    if r.stops is not None:
        r.stops.to_csv(raw / f"stops_{tag}.csv.gz", index=False)
    if r.slices is not None:
        r.slices.to_csv(raw / f"slices_{tag}.csv.gz", index=False)
    if r.hops is not None:
        r.hops.to_csv(raw / f"hops_{tag}.csv", index=False)
    if not p.get("keep_workdir"):
        shutil.rmtree(work, ignore_errors=True)
    tot = r.racks.drop(columns="rack").astype(float).sum()
    all_bulk = p["workload"] in ("shuffle", "elephant")
    bulk = r.fct.bytes >= cutoff if not all_bulk else pd.Series(True, index=r.fct.index)
    small = r.fct[~bulk]
    big = r.fct[bulk]
    row = {"config": name, "load": load, "flows": len(flows), "flows_done": len(r.fct),
           "result_origin": "simulated",
           "gbytes": round(flows.size_bytes.sum() / 1e9, 3), "wall_min": wall / 60, "peak_mb_so_far": peak,
           "lowlat_mean_ms": small.fct_ms.mean(), "lowlat_p99_ms": small.fct_ms.quantile(0.99) if len(small) else np.nan,
           "bulk_mean_ms": big.fct_ms.mean(), "bulk_p99_ms": big.fct_ms.quantile(0.99) if len(big) else np.nan,
           "bulk_max_ms": big.fct_ms.max(), "switch_drops": r.switch_drops, "rto_events": int(tot.rto_events),
           "rlb_nacks": int(tot.get("rlb_nacks", 0)), "no_route": int(tot.no_route),
           "rlb_expired": int(tot.get("rlb_expired", 0)),
           "rlb_rerelayed": int(tot.get("rlb_rerelayed", 0)),
           "max_queue_bytes": float(r.racks.max_queue_bytes.astype(float).max())}
    c = r.controller or {}
    row.update({"termination_reason": r.termination["reason"], "end_ms": r.termination["end_ms"],
                "last_completion_ms": r.termination["last_completion_ms"],
                "flows_unfinished": r.termination["flows_unfinished"],
                "stop_on_completion": r.termination["stop_on_completion"]})
    row.update({"holds": c.get("holds", 0), "bumps": c.get("bumps", 0), "max_held": c.get("max_held", 0)})
    sb = c.get("slices_by_held", {})
    total = sum(sb.values()) or 1
    row["frac_slices_held"] = 1 - sb.get(0, 0) / total
    if r.hops is not None and len(r.hops):
        h = r.hops
        for n, g in h.groupby("n_held"):
            row[f"ll_hops_n{n}"] = float((g.hops * g.pkts).sum() / g.pkts.sum())
    print(f"  {tag}: {len(r.fct)}/{len(flows)} done, wall {wall / 60:.1f} min, holds {row['holds']}, "
          f"bulk mean {row['bulk_mean_ms']:.2f} ms, low-lat p99 {row['lowlat_p99_ms']:.3f} ms", flush=True)
    return row


# --------------------------------------------------------------------------- summaries and plots
def hop_table(raw: Path) -> pd.DataFrame:
    """Per (config, load, n held): live-graph mean hop count (time-average over slices, shared and
    excluded modes) and the mean rack hops actually taken by low-latency data packets."""
    rows = []
    for f in sorted(raw.glob("slices_*.csv.gz")):
        tag = f.name[len("slices_"):-len(".csv.gz")]
        name, load = tag.rsplit("@", 1)
        s = pd.read_csv(f)
        pk = raw / f"hops_{tag}.csv"
        pk = pd.read_csv(pk) if pk.exists() else pd.DataFrame(columns=["n_held", "hops", "pkts"])
        for n, g in s.groupby("n_held"):
            q = pk[pk.n_held == n]
            rows.append({"config": name, "load": load, "n_held": int(n), "slices": len(g),
                         "graph_mean_hops_share": g.mean_hops_share.mean(),
                         "graph_mean_hops_exclude": g.mean_hops_exclude.mean(),
                         "graph_unreachable_exclude": g.unreachable_exclude.mean(),
                         "pkt_mean_hops": float((q.hops * q.pkts).sum() / q.pkts.sum()) if q.pkts.sum() else np.nan,
                         "pkts": int(q.pkts.sum())})
    return pd.DataFrame(rows)


def per_size_table(p: dict, raw: Path, runs: pd.DataFrame) -> pd.DataFrame:
    wl = p["workload"]
    rows = []
    for row in runs.itertuples():
        f = raw / f"fct_{row.config}@{row.load}.csv"
        if not f.exists():
            continue
        fct = pd.read_csv(f)
        if wl in SIZES_CSV:
            sizes = [int(s) for s in pd.read_csv(opera_sim_dir() / "Figure1_traffic" / SIZES_CSV[wl], header=None)[0]]
        else:
            sizes = sorted(fct.bytes.unique())
        rows.append(per_size(fct, sizes).assign(config=row.config, load=row.load))
    return pd.concat(rows) if rows else pd.DataFrame()


def plot(p: dict, ps: pd.DataFrame, runs: pd.DataFrame, out: Path) -> None:
    """Plot every configuration present, including Tier 2 and runs without an Opera baseline."""
    import matplotlib.pyplot as plt
    if ps.empty or runs.empty:
        return
    wl = p["workload"]
    loads = list(dict.fromkeys(runs.load.astype(str)))
    present = set(runs.config)
    show = [c for c in standard_configs(p) if c in present]
    show += [c for c in dict.fromkeys(runs.config) if c not in show]
    unfinished = (runs.flows_unfinished if "flows_unfinished" in runs else
                  runs.flows - runs.flows_done if {"flows", "flows_done"} <= set(runs) else
                  pd.Series(0, index=runs.index))
    incomplete = set(runs.loc[unfinished.fillna(0).gt(0), "config"])
    colors, markers, styles = {}, {}, {}
    symbols = ["s", "^", "D", "v", "P", "X", "<", ">", "h", "*"]
    for i, c in enumerate(c for c in show if c != "opera"):
        colors[c] = ex.SERIES[i % len(ex.SERIES)]
        markers[c] = symbols[i % len(symbols)]
        styles[c] = ["-", "--", "-.", ":"][(i // len(symbols)) % 4]
    if "opera" in present:
        colors["opera"], markers["opera"], styles["opera"] = ex.INK, "o", "-"
    if wl in SIZES_CSV:
        ncol = min(len(show), 3)
        rows = -(-len(show) // ncol)
        height = 4.3 + 0.3 * rows
        fig, axes = plt.subplots(1, len(loads), figsize=(max(4.3 * len(loads), 3.3 * ncol), height),
                                 dpi=150, squeeze=False, sharey=True)
        axes = axes[0]
        fig.patch.set_facecolor(ex.SURFACE)
        for ax, load in zip(axes, loads):
            for c in show:
                d = ps[(ps.config == c) & (ps.load.astype(str) == load) & ps.n.gt(0)]
                if d.empty:
                    continue
                ax.plot(d["size"], d.p_ms * 1e3, styles[c], marker=markers[c], color=colors[c], lw=1, ms=5, mfc="none",
                        label=c + (" *" if c in incomplete else ""))
            ax.axvline(p.get("cutoff_bytes", 15e6), color=ex.INK_MUTED, lw=1, ls=":")
            ax.set_xscale("log"); ax.set_yscale("log")
            ex.style_axes(ax, "Flow size (bytes)", "99th pct. FCT (µs)" if ax is axes[0] else "")
            ax.set_title(f"{wl}, {load}% load", color=ex.INK, fontsize=10)
        legend = {}
        for ax in axes:
            h, labels = ax.get_legend_handles_labels()
            legend.update(zip(labels, h))
        fig.tight_layout(rect=(0, (0.3 * rows + 0.35) / height, 1, .93 if incomplete else 1))
        if legend:
            fig.legend(list(legend.values()), list(legend), loc="lower center", ncol=ncol, fontsize=9, frameon=False)
    else:
        fig, ax = ex.new_figure(max(8.0, 0.45 * runs.config.nunique() + 2), max(4.4, 0.36 * len(runs) + 1.3))
        d = runs.sort_values("bulk_mean_ms")
        y = np.arange(len(d))
        ax.barh(y, d.bulk_mean_ms, color=[colors[c] for c in d.config], height=0.6)
        ex.style_axes(ax, "Mean flow completion time (ms)", "")
        ax.set_yticks(y, [f"{c} @ {l}" + (" *" if c in incomplete else "")
                         for c, l in zip(d.config, d.load)], fontsize=8)
        ax.set_title(f"{wl}: mean FCT per configuration\n(Opera in dark)", color=ex.INK, fontsize=10)
        fig.tight_layout(rect=(0, 0, 1, .93 if incomplete else 1))
    if incomplete:
        fig.suptitle("* Incomplete run: statistics include completed flows only", fontsize=9, color=ex.INK)
    fig.savefig(out / f"{wl}.png", facecolor=fig.get_facecolor())
    plt.close(fig)


# --------------------------------------------------------------------------- driver
def main_for(script_file: str) -> None:
    ap = argparse.ArgumentParser(description="StopRotor evaluation (docs/stoprotor-runbook.md)")
    ap.add_argument("--quick", action="store_true", help="small network (24 racks), short runs")
    ap.add_argument("--stop-on-completion", action="store_true",
                    help="end when all input flows finish; existing simulation limits remain safeguards")
    ap.add_argument("--tier", type=int, nargs="*", default=None, help="tiers to run (default: params 'tiers')")
    ap.add_argument("--configs", nargs="*", help="run only these configuration names")
    ap.add_argument("--loads", nargs="*", help="run only these loads")
    ap.add_argument("--jobs", type=int, default=1, help="SST runs in parallel (desktop; watch memory)")
    ap.add_argument("--list", action="store_true", help="print the run matrix and exit")
    ap.add_argument("--replot", action="store_true")
    a = ap.parse_args()
    p, out = ex.load_params(script_file)
    if a.quick:
        p.update(p["quick"])
    p["stop_on_completion"] = a.stop_on_completion
    # Separate resume records/raw files from fixed-window runs and from the other network size.
    # Never let a quick completion run cause a full completion run to be skipped.
    if a.stop_on_completion:
        out = out / ("completion-quick" if a.quick else "completion")
        out.mkdir(parents=True, exist_ok=True)
    raw = out / "raw"
    raw.mkdir(exist_ok=True)
    tiers = set(a.tier or p.get("tiers", [1]))
    loads = {str(k): v for k, v in p["loads"].items()}
    # A load may restrict itself to some tiers (e.g. the Tier 2 sweeps run at one load only).
    # A run happens if some requested tier lists both the config and the load.
    todo = run_matrix(p, tiers, a.configs, a.loads)
    runs_csv = out / "runs.csv"
    runs = pd.read_csv(runs_csv) if runs_csv.exists() and (a.replot or not a.quick) else pd.DataFrame()
    if a.list:
        print(f"{len(todo)} runs ({p['workload']}, tiers {sorted(tiers)}):")
        for name, cfg, load in todo:
            print(f"  {name}@{load}: {cfg}")
        return
    if not a.replot:
        if len(runs):
            done = set(zip(runs.config, runs.load.astype(str)))
            todo = [t for t in todo if (t[0], t[2]) not in done]
        net = network(p, raw)
        build_library()   # once, before parallel runs (each run_packet calls make; avoid racing builds)
        print(f"{p['workload']}: {len(todo)} runs to do, {a.jobs} at a time", flush=True)
        lock = threading.Lock()

        def one(t):
            return run_one(p, t[0], t[1], t[2], loads[t[2]], raw, net)

        with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
            for fut in as_completed([pool.submit(one, t) for t in todo]):
                row = fut.result()
                with lock:
                    runs = pd.concat([runs, pd.DataFrame([row])], ignore_index=True)
                    # Reused older baselines have unknown diagnostics. Nullable integers keep
                    # those blank while preventing float_format from rounding new counters.
                    for counter in ("rlb_expired", "rlb_rerelayed"):
                        if counter in runs:
                            runs[counter] = pd.array(runs[counter], dtype="Int64")
                    runs.to_csv(runs_csv, index=False, float_format="%.5g")
    if not len(runs):
        return
    ps = per_size_table(p, raw, runs)
    if len(ps):
        ps.to_csv(out / "per_size.csv", index=False, float_format="%.5g")
    hops = hop_table(raw)
    if len(hops):
        hops.to_csv(out / "hops.csv", index=False, float_format="%.5g")
    plot(p, ps, runs, out)
    with pd.option_context("display.width", 220, "display.max_columns", 30):
        cols = [c for c in ["config", "load", "flows_done", "flows", "bulk_mean_ms", "bulk_p99_ms", "lowlat_p99_ms",
                            "flows_unfinished", "termination_reason", "end_ms",
                            "holds", "max_held", "frac_slices_held", "wall_min"] if c in runs.columns]
        print(runs[cols].round(3).to_string(index=False))
