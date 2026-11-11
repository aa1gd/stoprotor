"""Three-way check for the Opera figures (PLAN 3.6): ours vs opera-sim as built in our container vs
the authors' published opera-sim output, on the same window of the authors' own flow file.

Separates "our simulator differs from opera-sim" from "the published run differs from the code
we can build" (different build, or the unpublished 5-path topology for Fig 9, deviations #4, #14).
Per flow size: the plotter.m statistic (mean at 1% load, p99 otherwise) for all three, and the
median per-flow FCT ratio over flows matched by (src, dst, bytes, start).
Outputs: results/opera/published_check/{summary.csv, per_flow_<case>.csv}; raw/ is gitignored.

Run inside the container:  python3 experiments/opera/published_check/run.py [--cases fig7_1 ...]
(opera-sim is single-threaded and slow: tens of minutes per case; resumable per simulator).
"""

import argparse
import time

import numpy as np
import pandas as pd

from rotortools import experiment as ex
from rotortools import operasim
from rotortools.fctstats import per_size
from rotortools.operaexp import run_load, window_of
from rotortools.workloads import opera_sim_dir, read_htsim


def match(a: pd.DataFrame, b: pd.DataFrame, sa: str, sb: str) -> pd.DataFrame:
    """One-to-one by (src, dst, bytes) and start time (opera-sim prints ms with 6 decimals)."""
    a = a.assign(k=(a.start_ms * 1e3).round().astype(np.int64))
    b = b.assign(k=(b.start_ms * 1e3).round().astype(np.int64))
    m = a.merge(b, on=["src", "dst", "bytes", "k"], suffixes=(sa, sb))
    return m.drop_duplicates(["src", "dst", "bytes", "k"], keep=False)


def run_case(name: str, c: dict, p: dict, raw) -> pd.DataFrame:
    raw.mkdir(parents=True, exist_ok=True)
    load = c["load"]
    cfg = {"window_s": c["window_s"], "drain_s": c["drain_s"]}
    pp = {**p, **c}
    ours_f = raw / f"fct_{load}.csv"
    if not ours_f.exists():
        run_load(load, cfg, pp, raw)
    osim_f = raw / f"operasim_{load}.csv"
    if not osim_f.exists():
        flows = read_htsim(operasim.published(c["opera_flows"].format(load=load))[0])
        flows = flows[flows.start_ns < c["window_s"] * 1e9]
        t0 = time.time()
        r = operasim.run("opera", flows, c["window_s"] + c["drain_s"], timeout_s=8 * 3600,
                         cutoff=int(c["cutoff_bytes"]), rlbflow=int(c["rlbflow"]))
        print(f"{name}: opera-sim {len(r.fct)} / {len(flows)} flows, {(time.time() - t0) / 60:.1f} min, "
              f"peak {r.peak_mb:.0f} MB", flush=True)
        r.fct.to_csv(osim_f, index=False)
    src = {"ours": pd.read_csv(ours_f), "opera-sim (container)": pd.read_csv(osim_f),
           "published": operasim.read_output(operasim.published(c["opera_published"].format(load=load))[0])[0]}
    src = {k: window_of(v, c["window_s"]) for k, v in src.items()}
    sizes = [int(s) for s in pd.read_csv(opera_sim_dir() / "Figure1_traffic" / c["workload"], header=None)[0]]
    stat = "mean_ms" if load == 1 else "p_ms"
    out = None
    for k, v in src.items():
        s = per_size(v, sizes).set_index("size")
        col = s[[stat]].rename(columns={stat: k}).join(s.n.rename(f"n {k}"))
        out = col if out is None else out.join(col)
    pf = match(src["ours"], src["opera-sim (container)"], "_ours", "_osim")
    pf = match(pf.rename(columns={"start_ms_ours": "start_ms"}), src["published"].rename(columns={"fct_ms": "fct_ms_pub"}),
               "", "_pub")
    pf.to_csv(raw.parent / f"per_flow_{name}.csv", index=False, float_format="%.6g")
    pf = pf.assign(r_ours_osim=pf.fct_ms_ours / pf.fct_ms_osim, r_osim_pub=pf.fct_ms_osim / pf.fct_ms_pub)
    med = pf.groupby("bytes")[["r_ours_osim", "r_osim_pub"]].median().rename(
        columns=lambda x: "median per-flow " + {"r_ours_osim": "ours / container", "r_osim_pub": "container / published"}[x])
    out = out.join(med).join(pf.groupby("bytes").size().rename("n matched"))
    out.insert(0, "statistic", "mean" if load == 1 else "p99")
    return out.dropna(subset=["ours"]).assign(case=name).reset_index()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="*")
    a = ap.parse_args()
    p, out = ex.load_params(__file__)
    rows = [run_case(n, c, p, out / "raw" / n) for n, c in p["cases"].items() if not a.cases or n in a.cases]
    s = pd.concat(rows)
    s.to_csv(out / "summary.csv", index=False, float_format="%.5g")
    with pd.option_context("display.width", 250, "display.max_columns", 20):
        print(s.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
