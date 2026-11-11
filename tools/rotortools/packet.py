"""Run packet-mode (Opera) simulations in SST and collect flow completion times (PLAN 3.2+)."""

from __future__ import annotations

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


def run_packet(schedule: Schedule, routes_dir: str | Path | None, flows: pd.DataFrame, slice_ns: int,
               n_slices: int, stop: str, hosts_per_rack: int = 6, link_rate_bps: float = 10e9,
               queue_lowlat: float = 12000, queue_high: float = 12000, ndp: bool = True,
               cwnd: int = 20, seed: int = 1, rlb: bool = False, lowlat_cutoff: int = 15_000_000,
               rlb_epsilon_ns: float | None = None, util_period_ns: int = 0, trace: bool = False, threads: int = 1, workdir: str | Path | None = None,
               timeout_s: float = 1800) -> PacketResult:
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
            + f" --util-period-ns {util_period_ns}" + (" --trace 1" if trace else ""))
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
    return PacketResult(fct.sort_values("start_ms").reset_index(drop=True), pd.DataFrame(racks), drops, proc.stdout,
                        util, work)
