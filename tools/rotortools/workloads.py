"""Datacenter workloads: flow-size distributions and Poisson flow arrivals (PLAN step 0.4).

Faithful to the Opera authors' generator (opera-sim, Figure7_datamining/*/traffic_gen/
generate_traffic.m and write_to_htsim_file.m):

* Flow sizes are **discrete**: a uniform draw u maps to the smallest table size whose CDF is
  >= u, so sizes only take values listed in the CSV (no interpolation).
* Mean flow size = sum(size_i * (cdf_i - cdf_{i-1})).
* Offered load is relative to aggregate host-link capacity (Opera Sec 5.1):
  lambda_network = n_hosts * load * link_rate_Bps / mean_flow_size  [flows/s].
* Arrivals are one network-wide Poisson process; each flow picks a (src, dst) host pair
  uniformly among all **inter-rack** pairs.
* htsim flow files: "<src> <dst> <bytes> <start_ns>", hosts 0-indexed, **no trailing newline**.

Flow-size CDFs come from opera-sim's Figure1_traffic/ (in the container at
$OPERA_SIM/Figure1_traffic): Datamining [Greenberg et al., VL2], Websearch [Alizadeh et al.,
DCTCP], and Facebook Hadoop inter-rack [Roy et al.].

CLI example (inside the container):
    python3 -m rotortools.workloads --workload datamining --racks 8 --hosts-per-rack 6 \
        --load 0.1 --duration 0.01 --seed 1 -o flows.htsim
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

LINK_RATE_BPS = 10e9  # Opera Sec 5: 10 Gb/s host and ToR links

# Workload name -> CSV file in opera-sim/Figure1_traffic
WORKLOAD_FILES = {
    "datamining": "datamining.csv",
    "websearch": "websearch.csv",
    "hadoop": "FB_Hadoop_Inter_Rack_FlowCDF.csv",
}


def opera_sim_dir() -> Path:
    return Path(os.environ.get("OPERA_SIM", "/opt/opera-sim"))


@dataclass(frozen=True)
class FlowSizeCDF:
    """Discrete flow-size distribution given as (size_bytes, cumulative_probability) points."""

    name: str
    sizes: np.ndarray  # int64 bytes, strictly increasing
    cdf: np.ndarray  # float, nondecreasing, ends at 1.0

    @classmethod
    def from_csv(cls, path: str | Path, name: str | None = None) -> "FlowSizeCDF":
        data = np.loadtxt(path, delimiter=",", ndmin=2)
        sizes = data[:, 0].astype(np.int64)
        cdf = data[:, 1].astype(float)
        if np.any(np.diff(sizes) <= 0):
            raise ValueError(f"{path}: flow sizes must be strictly increasing")
        if np.any(np.diff(cdf) < 0) or not np.isclose(cdf[-1], 1.0):
            raise ValueError(f"{path}: CDF must be nondecreasing and end at 1")
        return cls(name or Path(path).stem, sizes, cdf)

    @property
    def pmf(self) -> np.ndarray:
        """Probability of each table size (first entry gets cdf[0], usually 0)."""
        return np.diff(self.cdf, prepend=0.0)

    def mean_bytes(self) -> float:
        """Mean flow size, as computed by the authors: sum(size_i * (cdf_i - cdf_{i-1}))."""
        return float(np.sum(self.sizes * self.pmf))

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        """Draw n flow sizes: smallest table size with cdf >= u (authors' `find(cdf-u>=0,1)`)."""
        u = rng.random(n)
        idx = np.searchsorted(self.cdf, u, side="left")
        return self.sizes[np.minimum(idx, len(self.sizes) - 1)]


def load_workload(name: str, base_dir: str | Path | None = None) -> FlowSizeCDF:
    if name not in WORKLOAD_FILES:
        raise KeyError(f"unknown workload {name!r}; choose from {sorted(WORKLOAD_FILES)}")
    base = Path(base_dir) if base_dir else opera_sim_dir() / "Figure1_traffic"
    return FlowSizeCDF.from_csv(base / WORKLOAD_FILES[name], name=name)


def arrival_rate(cdf: FlowSizeCDF, n_hosts: int, load: float,
                 link_rate_bps: float = LINK_RATE_BPS) -> float:
    """Network-wide Poisson flow arrival rate [flows/s] for an offered `load` in (0, 1]."""
    return n_hosts * load * (link_rate_bps / 8.0) / cdf.mean_bytes()


def generate_flows(cdf: FlowSizeCDF, n_racks: int, hosts_per_rack: int, load: float,
                   duration_s: float, seed: int,
                   link_rate_bps: float = LINK_RATE_BPS) -> pd.DataFrame:
    """Poisson flows over `duration_s` seconds. Columns: src, dst, size_bytes, start_ns.

    Hosts are 0-indexed; host h is in rack h // hosts_per_rack. Every flow is inter-rack.
    """
    if n_racks < 2:
        raise ValueError("need at least 2 racks for inter-rack traffic")
    if not 0 < load <= 1:
        raise ValueError("load must be in (0, 1]")
    rng = np.random.default_rng(seed)
    n_hosts = n_racks * hosts_per_rack
    lam = arrival_rate(cdf, n_hosts, load, link_rate_bps)

    # Network-wide Poisson process: draw a generous batch of exponential gaps, keep < duration.
    starts = np.empty(0)
    expected = lam * duration_s
    while starts.size == 0 or starts[-1] < duration_s:
        batch = int(expected + 10 * np.sqrt(expected) + 10)
        gaps = rng.exponential(1.0 / lam, batch)
        offset = starts[-1] if starts.size else 0.0
        starts = np.concatenate([starts, offset + np.cumsum(gaps)])
    starts = starts[starts < duration_s]
    n = starts.size

    sizes = cdf.sample(rng, n)

    # Uniform over inter-rack (src, dst) pairs: every source has the same number of valid
    # destinations, so draw src uniformly, then dst uniformly among hosts outside src's rack.
    src = rng.integers(0, n_hosts, n)
    other = rng.integers(0, n_hosts - hosts_per_rack, n)
    src_rack_first = (src // hosts_per_rack) * hosts_per_rack
    dst = np.where(other >= src_rack_first, other + hosts_per_rack, other)

    return pd.DataFrame({
        "src": src.astype(np.int64),
        "dst": dst.astype(np.int64),
        "size_bytes": sizes.astype(np.int64),
        "start_ns": np.round(starts * 1e9).astype(np.int64),
    })


def elephant_flows(n_racks: int, hosts_per_rack: int, frac: float, size_bytes: int, seed: int,
                   pairing: str = "host", matching: list[int] | None = None, start_ns: int = 0,
                   per_rack: int | None = None) -> pd.DataFrame:
    """StopRotor's contrived workload (PLAN 5.6; Godwin: "a majority of servers are sending large
    consistent flows to another server"). A fraction `frac` of hosts (chosen at random) each send one
    flow of `size_bytes`, tagged bulk, to a fixed partner host in another rack, all at `start_ns`.

    pairing:
      * "host": partners from a random host derangement across racks.
      * "rack": a random rack derangement; host i of rack A sends to host i of rack perm[A], so
        demand is concentrated on N rack pairs.
      * "matching": like "rack", but the rack pairs are those of `matching` (peer list of one
        switch matching, -1 = idle): the best case for StopRotor, where holding one switch on that
        matching gives every hot rack pair a direct circuit.
    per_rack: instead of a random fraction `frac` of all hosts, exactly this many random hosts in
    every (eligible) rack send (`frac` is then ignored).
    Every receiver gets at most one elephant, so the network core, not a receiver's downlink, is
    the bottleneck. Seeded and deterministic. Columns: src, dst, size_bytes, start_ns, bulk."""
    if not 0 < frac <= 1:
        raise ValueError("frac must be in (0, 1]")
    rng = np.random.default_rng(seed)
    n_hosts = n_racks * hosts_per_rack
    if pairing == "matching":
        if matching is None or len(matching) != n_racks:
            raise ValueError("pairing='matching' needs the matching's peer list")
        peer = np.asarray(matching)
        hosts = np.array([h for h in range(n_hosts) if peer[h // hosts_per_rack] >= 0])
    else:
        hosts = np.arange(n_hosts)
    if per_rack is not None:
        if not 1 <= per_rack <= hosts_per_rack:
            raise ValueError("per_rack must be in [1, hosts_per_rack]")
        racks = np.unique(hosts // hosts_per_rack)
        senders = np.sort(np.concatenate([r * hosts_per_rack + rng.choice(hosts_per_rack, per_rack, replace=False)
                                          for r in racks]))
    else:
        senders = np.sort(rng.choice(hosts, size=max(1, int(round(frac * len(hosts)))), replace=False))
    local = senders % hosts_per_rack
    if pairing == "host":
        # A random host derangement across racks: every receiver gets at most one elephant.
        while True:
            perm = rng.permutation(n_hosts)
            if not np.any(perm // hosts_per_rack == np.arange(n_hosts) // hosts_per_rack):
                break
        dst = perm[senders]
    elif pairing in ("rack", "matching"):
        if pairing == "rack":
            rperm = rng.permutation(n_racks)
            while np.any(rperm == np.arange(n_racks)):
                rperm = rng.permutation(n_racks)
        else:
            rperm = peer
        dst = rperm[senders // hosts_per_rack] * hosts_per_rack + local  # host i of A -> host i of B
    else:
        raise ValueError(f"unknown pairing {pairing!r} (host | rack | matching)")
    return pd.DataFrame({"src": senders.astype(np.int64), "dst": dst.astype(np.int64),
                         "size_bytes": np.int64(size_bytes), "start_ns": np.int64(start_ns), "bulk": True})


def shuffle_flows(n_racks: int, hosts_per_rack: int, size_bytes: int = 100_000, spread_ns: int = 0,
                  seed: int = 1) -> pd.DataFrame:
    """All-to-all shuffle (Opera Fig 8): every host sends `size_bytes` (tagged bulk) to every host
    in other racks, starting together (or uniformly over `spread_ns`)."""
    rng = np.random.default_rng(seed)
    n = n_racks * hosts_per_rack
    src, dst = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    keep = (src // hosts_per_rack) != (dst // hosts_per_rack)
    src, dst = src[keep], dst[keep]
    start = rng.integers(0, spread_ns, len(src)) if spread_ns else np.zeros(len(src), dtype=np.int64)
    return pd.DataFrame({"src": src.astype(np.int64), "dst": dst.astype(np.int64), "size_bytes": np.int64(size_bytes),
                         "start_ns": start.astype(np.int64), "bulk": True})


def offered_load(flows: pd.DataFrame, n_hosts: int, duration_s: float,
                 link_rate_bps: float = LINK_RATE_BPS) -> float:
    """Realized load: total bytes / (duration * aggregate host-link capacity)."""
    return float(flows["size_bytes"].sum()) / (duration_s * n_hosts * link_rate_bps / 8.0)


def write_htsim(flows: pd.DataFrame, path: str | Path) -> None:
    """Write an opera-sim/htsim flow file (sorted by start time, no trailing newline). An optional
    boolean column `bulk` adds rotorsim's 5th column ("bulk"/"lowlat"), which overrides the size
    classifier (application tagging, Opera Sec 4.2.2); opera-sim itself reads only 4 columns. A
    missing value (None / NaN) in `bulk` leaves that flow untagged (size classifier)."""
    f = flows.sort_values("start_ns", kind="stable")
    lines = [f"{s} {d} {b} {t}" for s, d, b, t in
             f[["src", "dst", "size_bytes", "start_ns"]].itertuples(index=False)]
    if "bulk" in f.columns:
        lines = [line if pd.isna(tag) else f"{line} {'bulk' if tag else 'lowlat'}" for line, tag in zip(lines, f["bulk"])]
    Path(path).write_text("\n".join(lines))


def read_htsim(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path, sep=r"\s+", header=None,
                     names=["src", "dst", "size_bytes", "start_ns"], dtype=np.int64)
    return df


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Generate an htsim flow file for a workload.")
    p.add_argument("--workload", choices=sorted(WORKLOAD_FILES), required=True)
    p.add_argument("--racks", type=int, required=True)
    p.add_argument("--hosts-per-rack", type=int, default=6)
    p.add_argument("--load", type=float, required=True, help="fraction of host-link capacity")
    p.add_argument("--duration", type=float, required=True, help="seconds of arrivals")
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("-o", "--output", required=True)
    a = p.parse_args(argv)
    cdf = load_workload(a.workload)
    flows = generate_flows(cdf, a.racks, a.hosts_per_rack, a.load, a.duration, a.seed)
    write_htsim(flows, a.output)
    n_hosts = a.racks * a.hosts_per_rack
    print(f"{a.workload}: {len(flows)} flows, seed {a.seed}, target load {a.load:.3f}, "
          f"realized load {offered_load(flows, n_hosts, a.duration):.3f} -> {a.output}")


if __name__ == "__main__":
    main()
