"""Run fluid-mode RotorNet simulations in SST and summarize them (PLAN steps 1.3+).

    from rotortools import topology as tp, demand as dm
    from rotortools.fluid import run_fluid
    res = run_fluid(tp.to_schedule(tp.rotornet_layout(8, 7), 100_000, 10_000),
                    dm.uniform(8), cycles=3)
    res.throughput      # per cycle, relative to N_R * N_sw * link_rate (paper's normalization)
    res.throughput_active  # same, but relative to circuit-up time only (RotorLB.m's units)

Throughput normalization (RotorNet Sec 7.2): an ideal packet switch gives each rack its full
uplink bandwidth N_sw * link_rate all the time. RotorNet loses the matching fill factor and the
duty cycle (dwell - reconfig) / dwell, so uniform one-hop traffic gives fill * duty.
RotorLB.m models only circuit-up time, so compare it with `throughput_active` (= throughput /
duty).
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from rotortools.demand import write_csv
from rotortools.schedule import Schedule, read_schedule, write_schedule

REPO = Path(__file__).resolve().parents[2]
LIB_DIR = REPO / "sst" / "rotorsim" / "build"
CONFIG = REPO / "configs" / "rotornet" / "fluid.py"


@dataclass
class FluidResult:
    n_racks: int
    n_switches: int
    cycles: int
    cycle_s: float
    duty: float
    link_rate_bps: float
    rx: pd.DataFrame          # columns: rack (receiver), interval (cycle), src, bytes
    summary: pd.DataFrame     # one row per rack: injected, tx_data, rx_data, queued_*
    stdout: str
    delay: pd.Series | None = None  # RotorLB only: bytes by slots from first to second hop
    _n_m: int = 1
    workdir: Path | None = None      # inputs + outputs (out/rack*.csv, out/*.jsonl if traced)
    bulk: str = "direct"
    # RotorLB only:
    buffer: pd.DataFrame | None = None    # rack, slot, bytes (two-hop buffer at slot end; Fig 11)
    delivery: pd.DataFrame | None = None  # bin_lo_slots, subflows, bytes (Fig 9), all racks
    delivery_max_slots: float | None = None

    @property
    def circuit_bytes(self) -> float:
        """Bytes one circuit carries per slot: rate x (dwell - reconfig)."""
        return self.link_rate_bps / 8 * self.cycle_s / self.n_m * self.duty

    @property
    def n_m(self) -> int:
        return self._n_m

    @property
    def capacity_bytes_per_cycle(self) -> float:
        return self.n_racks * self.n_switches * self.link_rate_bps / 8 * self.cycle_s

    @property
    def delivered_per_cycle(self) -> np.ndarray:
        per = self.rx.groupby("interval")["bytes"].sum()
        return per.reindex(range(self.cycles), fill_value=0.0).to_numpy()

    @property
    def throughput(self) -> np.ndarray:
        return self.delivered_per_cycle / self.capacity_bytes_per_cycle

    @property
    def throughput_active(self) -> np.ndarray:
        return self.throughput / self.duty

    def conservation_error(self) -> float:
        """|injected - (delivered + queued)| / injected. Fluid sends are delivered within the
        same slot (500 ns), and runs stop on a cycle boundary, so nothing is in flight."""
        s = self.summary
        injected = s["injected"].sum()
        accounted = s["rx_data"].sum() + s["queued_local"].sum() + s["queued_nonlocal"].sum()
        return abs(injected - accounted) / injected if injected else 0.0


def build_library() -> None:
    subprocess.run(["make", "-s", "-C", str(REPO / "sst" / "rotorsim")], check=True)


def run_fluid(schedule: Schedule | str | Path, demand: np.ndarray | str | Path, cycles: int,
              bulk: str = "direct", link_rate_bps: float = 10e9,
              workdir: str | Path | None = None, timeout_s: float = 600,
              trace: bool = False,
              stored: list[tuple[int, int, int, float]] | None = None) -> FluidResult:
    """`stored`: optional initial two-hop state, (rack, src, dst, bytes) = N[src][dst] at rack."""
    build_library()
    work = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="fluid_"))
    work.mkdir(parents=True, exist_ok=True)

    if isinstance(schedule, Schedule):
        sched_path = work / "schedule.sched"
        write_schedule(schedule, sched_path)
        sched = schedule
    else:
        sched_path, sched = Path(schedule), read_schedule(schedule)
    if isinstance(demand, np.ndarray):
        demand_path = work / "demand.csv"
        write_csv(demand, demand_path)
    else:
        demand_path = Path(demand)
    stored_opt = ""
    if stored:
        stored_path = work / "stored.csv"
        stored_path.write_text("rack,src,dst,bytes\n" + "".join(f"{r},{s},{d},{b!r}\n" for r, s, d, b in stored))
        stored_opt = f" --stored {stored_path}"
    outdir = work / "out"
    outdir.mkdir(exist_ok=True)
    for old in [*outdir.glob("rack*.csv"), *outdir.glob("rotorlb*.csv"), *outdir.glob("*.jsonl")]:
        old.unlink()

    opts = (f"--schedule {sched_path} --demand {demand_path} --cycles {cycles} "
            f"--outdir {outdir} --bulk {bulk} --link-rate {link_rate_bps:.0f}b/s --trace {int(trace)}"
            + stored_opt)
    env = dict(os.environ, PYTHONPATH=f"{REPO / 'tools'}:{os.environ.get('PYTHONPATH', '')}")
    proc = subprocess.run(["sst", f"--add-lib-path={LIB_DIR}", str(CONFIG), f"--model-options={opts}"],
                          capture_output=True, text=True, timeout=timeout_s, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"sst failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")

    # Explicit dtypes: racks that receive nothing write a header-only file.
    rx_types = {"interval": "int64", "src": "int64", "bytes": "float64"}
    rx = pd.concat([pd.read_csv(f, dtype=rx_types).assign(rack=int(f.stem[4:-3]))
                    for f in sorted(outdir.glob("rack*_rx.csv"))], ignore_index=True)
    summary = pd.concat([pd.read_csv(f) for f in sorted(outdir.glob("rack*_summary.csv"))],
                        ignore_index=True)
    delay = None
    delay_files = sorted(outdir.glob("rotorlb*_delay.csv"))
    if delay_files:
        delay = (pd.concat([pd.read_csv(f, dtype={"delay_slots": "int64", "bytes": "float64"})
                            for f in delay_files])
                 .groupby("delay_slots")["bytes"].sum())
    buffer = delivery = delivery_max = None
    buf_files = sorted(outdir.glob("rotorlb*_buffer.csv"))
    if buf_files:
        buffer = pd.concat([pd.read_csv(f, dtype={"slot": "int64", "bytes": "float64"})
                            .assign(rack=int(f.stem[7:-7])) for f in buf_files], ignore_index=True)
        parts, delivery_max = [], 0.0
        for f in sorted(outdir.glob("rotorlb*_delivery.csv")):
            text = f.read_text().splitlines()
            delivery_max = max(delivery_max, float(text[-1].split(",")[1]))  # "# max_delivery_slots,x"
            parts.append(pd.read_csv(f, comment="#",
                                     dtype={"bin_lo_slots": "float64", "subflows": "int64", "bytes": "float64"}))
        delivery = pd.concat(parts).groupby("bin_lo_slots", as_index=False)[["subflows", "bytes"]].sum()
    sw0 = sched.switches[0]
    return FluidResult(
        n_racks=sched.n_racks, n_switches=len(sched.switches), cycles=cycles,
        cycle_s=sw0.dwell_ns * len(sw0.matchings) * 1e-9,
        duty=(sw0.dwell_ns - sw0.reconfig_ns) / sw0.dwell_ns, link_rate_bps=link_rate_bps,
        rx=rx, summary=summary, stdout=proc.stdout, delay=delay, _n_m=len(sw0.matchings),
        workdir=work, bulk=bulk, buffer=buffer, delivery=delivery, delivery_max_slots=delivery_max)
