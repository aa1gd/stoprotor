"""Run packet-mode (Opera) simulations in SST and collect flow completion times (PLAN 3.2+)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from rotortools.fluid import REPO, LIB_DIR, build_library
from rotortools.schedule import Schedule, write_schedule
from rotortools.workloads import write_htsim

CONFIG = REPO / "configs" / "opera" / "packet.py"


@dataclass
class PacketResult:
    fct: pd.DataFrame          # src, dst, bytes, fct_ms, start_ms, hops
    racks: pd.DataFrame        # per-rack counters from ROTORSIM-PKT lines
    switch_drops: int
    stdout: str
    util: pd.DataFrame | None = None   # t_ms (period start), bytes: all racks' downlinks
    workdir: Path | None = None        # run directory (schedule, flows.htsim, out/ incl. trace JSONL)
    # StopRotor (PLAN Phase 5): controller decisions, per-slice live-graph hop counts, low-latency
    # data packets received by (switches held when routed, rack hops), and the controller summary.
    stops: pd.DataFrame | None = None
    slices: pd.DataFrame | None = None
    hops: pd.DataFrame | None = None
    controller: dict | None = None
    switch_holds: int = 0              # holds applied, summed over the RotorSwitches
    termination: dict | None = None    # actual end time, input/completed flows, and termination reason


# StopRotor options of run_packet(stoprotor=...) -> configs/opera/packet.py flags (D18, D19).
STOPROTOR_KEYS = {"policy": "stop-policy", "metric": "stop-metric", "max_stopped": "max-stopped",
                  "min_leftover": "min-leftover", "wait_weight": "wait-weight", "wait_lookahead": "wait-lookahead",
                  "leftover_scope": "leftover-scope",
                  "preempt": "preempt", "min_rotating": "min-rotating",
                  "allow_below_min_rotating": "allow-below-min-rotating", "ctrl_latency_ns": "ctrl-latency-ns",
                  "stopped_lowlat": "stopped-lowlat", "script_switch": "script-switch",
                  "script_from_ns": "script-from-ns", "script_until_ns": "script-until-ns", "log": "stop-log",
                  "live_routing": "live-routing", "hold_aware": "hold-aware", "held_boost": "held-boost",
                  "relay_needs_direct": "relay-needs-direct",    # SeriesRotor (PLAN 7.2)
                  "direct_wait": "direct-wait"}                  # SeriesRotor direct-wait (PLAN 7.3)


def stoprotor_flags(cfg: dict | None) -> str:
    if not cfg:
        return ""
    out = []
    for k, v in cfg.items():
        if k not in STOPROTOR_KEYS:
            raise ValueError(f"unknown StopRotor option {k!r} (known: {sorted(STOPROTOR_KEYS)})")
        out.append(f"--{STOPROTOR_KEYS[k]} {int(v) if isinstance(v, bool) else v}")
    return " " + " ".join(out)


def run_packet(schedule: Schedule, routes_dir: str | Path | None, flows: pd.DataFrame, slice_ns: int,
               n_slices: int, stop: str, hosts_per_rack: int = 6, link_rate_bps: float = 10e9,
               queue_lowlat: float = 12000, queue_high: float = 12000, ndp: bool = True,
               cwnd: int = 20, seed: int = 1, rlb: bool = False, lowlat_cutoff: int = 15_000_000,
               rlb_epsilon_ns: float | None = None, util_period_ns: int = 0, trace: bool = False, threads: int = 1, workdir: str | Path | None = None,
               timeout_s: float = 1800, stoprotor: dict | None = None,
               stop_on_completion: bool = False) -> PacketResult:
    """`stoprotor`: StopRotor controller options (keys of STOPROTOR_KEYS), e.g.
    {"policy": "leftover", "metric": "max", "max_stopped": 2, "log": 1}. Needs rlb=True.
    `stop_on_completion` ends after delivery of every input inter-rack flow (future arrivals
    included), without waiting for final control packets. `stop` remains the time limit.
    Default False preserves fixed observation windows and visualizer end snapshots."""
    build_library()
    work = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="pkt_"))
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*"):
        f.unlink()
    write_schedule(schedule, work / "schedule.sched")
    write_htsim(flows, work / "flows.htsim")
    opts = (f"--schedule {work / 'schedule.sched'} {f'--routes-dir {routes_dir} ' if routes_dir else ''}--flows {work / 'flows.htsim'} "
            f"--slice-ns {slice_ns} --n-slices {n_slices} --stop {stop} --outdir {out} "
            f"--hosts-per-rack {hosts_per_rack} --link-rate {link_rate_bps:.0f}b/s --queue-lowlat {queue_lowlat} "
            f"--queue-high {queue_high} --ndp {int(ndp)} --cwnd {cwnd} --seed {seed} --rlb {int(rlb)} --lowlat-cutoff {lowlat_cutoff}"
            + (f" --rlb-epsilon-ns {rlb_epsilon_ns}" if rlb_epsilon_ns is not None else "")
            + f" --util-period-ns {util_period_ns}" + (" --trace 1" if trace else "") + stoprotor_flags(stoprotor)
            + (" --stop-on-completion" if stop_on_completion else ""))
    env = dict(os.environ, PYTHONPATH=f"{REPO / 'tools'}:{os.environ.get('PYTHONPATH', '')}")
    proc = subprocess.run(["sst", f"--add-lib-path={LIB_DIR}"] + (["-n", str(threads)] if threads > 1 else []) + [str(CONFIG), f"--model-options={opts}"],
                          capture_output=True, text=True, timeout=timeout_s, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"sst failed ({proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    rows = []
    for f in out.glob("rack*_fct.txt"):
        for line in f.read_text().splitlines():
            v = line.split()
            rows.append({"src": int(v[1]), "dst": int(v[2]), "bytes": int(v[3]), "fct_ms": float(v[4]),
                         "start_ms": float(v[5]), "hops": int(v[7])})
    fct = pd.DataFrame(rows, columns=["src", "dst", "bytes", "fct_ms", "start_ms", "hops"])
    racks = []
    for m in re.finditer(r"ROTORSIM-PKT rack (\d+): (.*)", proc.stdout):
        d = {"rack": int(m[1])}
        for kv in m[2].split():
            k, v = kv.split("=")
            d[k] = v
        racks.append(d)
    drops = sum(int(m[1]) for m in re.finditer(r"ROTORSIM switch \d+: forwarded=\d+ dropped=(\d+)", proc.stdout))
    util = None
    if util_period_ns:
        parts = [pd.read_csv(f, sep=" ", header=None, names=["i", "bytes"]) for f in out.glob("rack*_util.txt")
                 if f.stat().st_size]
        u = pd.concat(parts).groupby("i").bytes.sum() if parts else pd.Series(dtype=float)
        util = pd.DataFrame({"t_ms": u.index * util_period_ns / 1e6, "bytes": u.values})
    res = PacketResult(fct.sort_values("start_ms").reset_index(drop=True), pd.DataFrame(racks), drops, proc.stdout,
                       util, work)
    read_stoprotor_outputs(res, out)
    records = re.findall(
        r"ROTORSIM-END rack (\d+): expected=(\d+) completed=(\d+) end_ps=(\d+) "
        r"last_completion_ps=(\d+) stop_on_completion=(\d+)", proc.stdout)
    if len(records) != schedule.n_racks:
        raise RuntimeError("missing per-rack termination records (rebuild rotorsim)")
    expected = sum(int(x[1]) for x in records)
    completed = sum(int(x[2]) for x in records)
    if completed != len(fct):
        raise RuntimeError("flow completion count disagrees with FCT output")
    res.termination = {
        "reason": "all_flows_completed" if stop_on_completion and completed == expected else "time_limit",
        "stop_on_completion": stop_on_completion,
        "end_ms": max(int(x[3]) for x in records) / 1e9,
        "last_completion_ms": max(int(x[4]) for x in records) / 1e9,
        "flows_expected": expected, "flows_completed": completed, "flows_unfinished": expected - completed,
        "time_limit": stop,
    }
    if stop_on_completion and res.util is not None:
        # Byte counters use period-start timestamps. The last period may be partial;
        # consumers must divide by its actual observed duration, not the configured limit.
        res.util["duration_ms"] = (res.termination["end_ms"] - res.util.t_ms).clip(
            lower=0, upper=util_period_ns / 1e6)
    (out / "termination.json").write_text(json.dumps(res.termination, indent=2) + "\n")
    return res


def read_stoprotor_outputs(res: PacketResult, out: Path) -> None:
    if (out / "stops.csv").exists():
        res.stops = pd.read_csv(out / "stops.csv")
    if (out / "slices.csv").exists():
        res.slices = pd.read_csv(out / "slices.csv")
    parts = [pd.read_csv(f, sep=" ", header=None, names=["n_held", "hops", "pkts"]) for f in out.glob("rack*_hops.txt")
             if f.stat().st_size]
    if parts:
        res.hops = pd.concat(parts).groupby(["n_held", "hops"], as_index=False).pkts.sum()
    m = re.search(r"ROTORSIM controller: holds=(\d+) bumps=(\d+) max_held=(\d+) slices_by_held=\{([^}]*)\}", res.stdout)
    if m:
        res.controller = {"holds": int(m[1]), "bumps": int(m[2]), "max_held": int(m[3]),
                          "slices_by_held": {int(k): int(v) for k, v in (kv.split(":") for kv in m[4].split(",") if kv)}}
    res.switch_holds = sum(int(x) for x in re.findall(r"ROTORSIM switch \d+: .* holds=(\d+)", res.stdout))
