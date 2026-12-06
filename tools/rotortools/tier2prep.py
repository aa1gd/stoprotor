"""Prepare 24 new Tier 2 cases with four copied Opera baselines; never run SST."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pandas as pd
import numpy as np
import yaml
from rotortools import experiment as ex, stopexp

WORKLOADS = ("elephant", "shuffle", "datamining", "websearch")


def sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(baseline_root: Path, out_root: Path) -> dict:
    baseline_root, out_root = baseline_root.resolve(), out_root.resolve()
    if out_root.exists() or baseline_root in out_root.parents:
        raise ValueError("Preparation requires a fresh directory outside the baseline tree")
    original = json.loads((baseline_root / "manifest.json").read_text(encoding="utf-8-sig"))
    if original.get("state") != "completed" or not original.get("stop_on_completion"):
        raise ValueError("Require completed full-scale completion-mode baseline results")
    copies, rows, pending, baselines, parameter_hashes = [], {}, [], [], {}
    for wl in WORKLOADS:
        parameter_file = ex.REPO / f"experiments/stoprotor/{wl}/params.yaml"
        parameter_hashes[wl] = sha(parameter_file)
        if original["parameter_sha256"][wl] != parameter_hashes[wl]:
            raise ValueError(f"Baseline parameter mismatch: {wl}")
        p = yaml.safe_load(parameter_file.read_text())
        matrix = stopexp.run_matrix(p, {2})
        reference = [(n, c, l) for n, c, l in matrix if n == "opera"]
        new_cases = [(n, c, l) for n, c, l in matrix if n != "opera"]
        if len(reference) != 1 or len(new_cases) != 6:
            raise ValueError(f"Expected one baseline and six new cases for {wl}")
        load = reference[0][2]
        src_dir = baseline_root / f"stoprotor/{wl}/completion"
        saved = pd.read_csv(src_dir / "runs.csv")
        baseline = saved[(saved.config == "opera") & (saved.load.astype(str) == load)].copy()
        if len(baseline) != 1:
            raise ValueError(f"Missing/duplicate Opera baseline: {wl}@{load}")
        row = baseline.iloc[0]
        if not (row.flows > 0 and row.flows_done == row.flows and row.flows_unfinished == 0
                and row.termination_reason == "all_flows_completed" and bool(row.stop_on_completion)
                and row.switch_drops == 0 and row.no_route == 0):
            raise ValueError(f"Incomplete or invalid baseline: {wl}@{load}")
        tag = f"opera@{load}"
        termination = json.loads((src_dir / f"raw/termination_{tag}.json").read_text())
        if not (termination["reason"] == "all_flows_completed" and termination["stop_on_completion"]
                and termination["flows_expected"] == termination["flows_completed"] == row.flows
                and termination["flows_unfinished"] == 0):
            raise ValueError(f"Baseline termination mismatch: {wl}@{load}")
        fct = pd.read_csv(src_dir / f"raw/fct_{tag}.csv")
        if len(fct) != row.flows or not np.isfinite(fct.fct_ms).all() or (fct.fct_ms < 0).any():
            raise ValueError(f"Baseline FCT mismatch: {wl}@{load}")
        baseline["result_origin"] = "reused_tier1"
        baseline["baseline_source_commit"] = original["source_commit"]
        baseline["baseline_source_root"] = str(baseline_root)
        rows[wl] = baseline
        files = []
        for prefix, suffix in [("fct", ".csv"), ("termination", ".json"), ("util", ".csv"),
                               ("stops", ".csv.gz"), ("slices", ".csv.gz"), ("hops", ".csv"),
                               ("racks", ".csv"), ("stdout", ".txt")]:
            src = src_dir / f"raw/{prefix}_{tag}{suffix}"
            if src.exists():
                rel = f"stoprotor/{wl}/completion/raw/{src.name}"
                digest = sha(src)
                copies.append((src, rel, digest))
                files.append(dict(path=rel, source=str(src), sha256=digest))
        baselines.append(dict(workload=wl, load=load, config="opera", source_commit=original["source_commit"],
                              files=files, diagnostics_reused=(src_dir / f"raw/racks_{tag}.csv").exists()))
        loads = {str(k): v for k, v in p["loads"].items()}
        for name, cfg, load in new_cases:
            c = loads[load]
            pending.append(dict(workload=wl, load=load, config=name, options=cfg,
                                maximum_ms=c.get("stop_ms") or (c["window_s"] + c["drain_s"]) * 1000))
    if len(pending) != 24 or len(baselines) != 4:
        raise ValueError("Tier 2 matrix must contain 24 new cases and four reused baselines")
    git = ["git", "-c", f"safe.directory={ex.REPO}", "-C", str(ex.REPO)]
    commit = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(git + ["diff", "--name-only", "HEAD"], text=True).strip():
        raise ValueError("Commit preparation changes before creating a launchable results directory")
    out_root.mkdir(parents=True)
    for src, rel, digest in copies:
        dst = out_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if sha(src) != digest or sha(dst) != digest:
            raise RuntimeError(f"Baseline copy verification failed: {src}")
    for wl, baseline in rows.items():
        baseline.to_csv(out_root / f"stoprotor/{wl}/completion/runs.csv", index=False)
    manifest = dict(state="prepared_only", full_tier2_started=False, source_commit=commit,
                    baseline_source_root=str(baseline_root), baseline_source_commit=original["source_commit"],
                    tier=2, stop_on_completion=True, jobs=5, container_memory="24g",
                    new_case_count=24, reused_baseline_count=4, parameter_sha256=parameter_hashes,
                    baselines=baselines, pending_cases=pending,
                    inputs=original.get("inputs", []), reference_commit=original.get("reference_commit"))
    (out_root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (out_root / "pending-cases.csv").write_text(pd.DataFrame(pending).drop(columns="options").to_csv(index=False))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--out-root", type=Path, required=True)
    args = parser.parse_args()
    manifest = prepare(args.baseline_root, args.out_root)
    print(f"Prepared {manifest['new_case_count']} new cases with {manifest['reused_baseline_count']} reused baselines.")
    print("No simulations launched. Use this output root with run_all.py --tier 2 --stop-on-completion.")


if __name__ == "__main__":
    main()
