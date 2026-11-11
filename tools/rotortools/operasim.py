"""Run the authors' opera-sim (htsim) simulators and parse their FCT output (PLAN 3.5, 3.6).

The binaries live in the container under /opt/opera-sim (commit c098613, built by the Dockerfile).
Arguments mirror the authors' run scripts (tests/opera_sim/run.sh): Opera with cwnd 20 and
8-packet queues, the 3:1 Clos and u = 7 expander with cwnd 30 and 46-packet queues.
Output lines: "FCT <src> <dst> <bytes> <fct_ms> <start_ms>" (opera-sim ndp.cpp / rlb.cpp).
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from rotortools.workloads import opera_sim_dir, write_htsim

OPERA_TOPOLOGY = "topologies/dynexp_N=108_k=12_1path.txt"
EXPANDER_TOPOLOGY = "topologies/expander_N=130_u=7_ecmp.txt"


@dataclass
class OperaSimResult:
    fct: pd.DataFrame        # src, dst, bytes, fct_ms, start_ms
    wall_s: float
    peak_mb: float | None
    stdout: str


def command(network: str, flowfile: Path, simtime_s: float, cutoff: int = 15_000_000,
            rlbflow: int = 0) -> list[str]:
    os_dir = opera_sim_dir()
    if network == "opera":
        return [str(os_dir / "src/opera/datacenter/htsim_ndp_dynexpTopology"), "-simtime", f"{simtime_s}",
                "-cutoff", str(cutoff), "-rlbflow", str(rlbflow), "-cwnd", "20", "-q", "8", "-pullrate", "1",
                "-topfile", str(os_dir / OPERA_TOPOLOGY), "-flowfile", str(flowfile)]
    if network == "clos":
        return [str(os_dir / "src/clos/datacenter/htsim_ndp_fatTree_3to1_k12"), "-simtime", f"{simtime_s}",
                "-cwnd", "30", "-strat", "perm", "-nodes", "648", "-q", "46", "-pullrate", "1",
                "-flowfile", str(flowfile)]
    if network == "expander":
        return [str(os_dir / "src/expander/datacenter/htsim_ndp_expander"), "-simtime", f"{simtime_s}",
                "-cwnd", "30", "-q", "46", "-pullrate", "1", "-VLB", "0",
                "-topfile", str(os_dir / EXPANDER_TOPOLOGY), "-flowfile", str(flowfile)]
    raise ValueError(f"unknown network {network!r}")


def parse_fct(stdout: str) -> pd.DataFrame:
    rows = [line.split()[1:6] for line in stdout.splitlines() if line.startswith("FCT ")]
    df = pd.DataFrame(rows, columns=["src", "dst", "bytes", "fct_ms", "start_ms"])
    return df.astype({"src": int, "dst": int, "bytes": int, "fct_ms": float, "start_ms": float})


def run(network: str, flows: pd.DataFrame, simtime_s: float, timeout_s: float = 3600, **kw) -> OperaSimResult:
    """Run one opera-sim simulator on `flows` (src, dst, size_bytes, start_ns) in a temp dir
    (the simulators write logout.dat into the working directory)."""
    work = Path(tempfile.mkdtemp(prefix=f"operasim_{network}_"))
    flowfile = work / "flows.htsim"
    write_htsim(flows[["src", "dst", "size_bytes", "start_ns"]], flowfile)
    cmd = ["/usr/bin/time", "-v"] + command(network, flowfile, simtime_s, **kw)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout_s)
    wall = time.time() - t0
    if proc.returncode != 0:
        raise RuntimeError(f"opera-sim {network} failed ({proc.returncode}):\n{proc.stderr[-3000:]}")
    m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", proc.stderr)
    return OperaSimResult(parse_fct(proc.stdout), wall, int(m[1]) / 1024 if m else None, proc.stdout)


# --------------------------------------------------------------------------- published results
COMMIT = "c09861386c21b5f53cfa80e5dacbbe02483d4918"
REPO_URL = "https://github.com/TritonNetworking/opera-sim"


def published_dir() -> Path:
    from rotortools.fluid import REPO
    return REPO / ".cache" / "opera-sim-fig7"   # gitignored; shared with tests/opera_sim/check_published.sh


def published(*relpaths: str) -> list[Path]:
    """Paths to files of the authors' published runs (flow files, FCT/Util outputs) at the pinned
    commit, fetching any that are missing with a sparse, blob-less git checkout (~240 MB for all
    of Figs 7-9)."""
    base = published_dir()
    missing = [r for r in relpaths if not (base / r).exists()]
    if missing:
        if not (base / ".git").exists():
            base.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout", REPO_URL, str(base)], check=True)
            subprocess.run(["git", "-C", str(base), "sparse-checkout", "set", "--no-cone"] + [f"/{r}" for r in missing], check=True)
        else:
            subprocess.run(["git", "-C", str(base), "sparse-checkout", "add"] + [f"/{r}" for r in missing], check=True)
        subprocess.run(["git", "-C", str(base), "checkout", "--quiet", COMMIT], check=True)
    return [base / r for r in relpaths]


def parse_util(stdout: str) -> pd.DataFrame:
    """'Util <fraction> <time_ms>' lines (opera-sim UtilMonitor: bytes on all ToR->host links per
    period / (hosts x link rate x period))."""
    rows = [line.split()[1:3] for line in stdout.splitlines() if line.startswith("Util ")]
    return pd.DataFrame(rows, columns=["util", "t_ms"]).astype(float)


def read_output(path: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    text = Path(path).read_text()
    return parse_fct(text), parse_util(text)
