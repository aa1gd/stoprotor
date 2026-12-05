"""StopRotor connectivity: low-latency hop counts as a function of how many rotors are stopped
(PLAN 5.3; Godwin 2026-12-04: "the average number of hops it takes to go from one point to another
as a function of how many rotors n stop").

Two uses:

* `HeldSchedule` mirrors the C++ `Schedule` with StopRotor holds (D19: a hold keeps a switch on its
  matching for one more dwell from where its reconfiguration would have begun; afterwards the
  switch's timeline is shifted by that dwell). `slice_stats` computes the live low-latency graph of
  one slice exactly as the simulator does (`liveRoutes.cc`), so the simulator's `slices.csv` can be
  checked against it (tests/python/test_stoprotor.py).
* `stopped_hops_sweep` is the standalone analysis (no SST, like Opera Fig 11): for n = 0..u-1
  stopped switches frozen on random matchings, the mean shortest-path hop count over all rack
  pairs and all slices of a cycle, with stopped circuits shared with low-latency traffic or
  excluded (stopped_lowlat = share | exclude).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass

import numpy as np
import pandas as pd

from rotortools.opera import OperaLayout
from rotortools.schedule import Schedule

PS = 1000  # ps per ns


@dataclass
class Phase:
    matching: int
    state: str          # ACTIVE | RECONFIGURING | STOPPED
    start_ps: int
    end_ps: int


class HeldSchedule:
    """A rotorsim schedule plus StopRotor holds (C++ Schedule::phaseAt / addHold / upUntil)."""

    def __init__(self, sch: Schedule, holds: dict[int, list[int]] | None = None):
        self.sch = sch
        self.holds: dict[int, list[tuple[int, int]]] = {s: [] for s in range(len(sch.switches))}
        for s, starts in (holds or {}).items():
            for t in sorted(starts):
                self.add_hold(s, int(t))

    def dwell_ps(self, s: int) -> int:
        return self.sch.switches[s].dwell_ns * PS

    def phase_at(self, s: int, t: int) -> Phase:
        sw = self.sch.switches[s]
        D, r = sw.dwell_ns * PS, sw.reconfig_ns * PS
        H = self.holds[s]
        before = bisect.bisect_right([h[0] for h in H], t)
        if before and t < H[before - 1][0] + D:
            st = H[before - 1][0]
            return Phase(H[before - 1][1], "STOPPED", st, st + D)
        rel = t - sw.offset_ns * PS - before * D
        q, pos = rel // D, rel % D
        start = t - pos
        m = q % len(sw.matchings)
        if pos < D - r:
            return Phase(m, "ACTIVE", max(start, 0), start + D - r)
        return Phase(m, "RECONFIGURING", max(start + D - r, 0), start + D)

    def add_hold(self, s: int, start: int) -> None:
        H = self.holds[s]
        if H and start < H[-1][0] + self.dwell_ps(s):
            raise ValueError(f"hold of switch {s} at {start} overlaps an earlier hold")
        p = self.phase_at(s, start - 1)
        if p.state == "RECONFIGURING" or p.end_ps != start:
            raise ValueError(f"hold of switch {s} at {start} ps is not at the end of an up phase")
        H.append((start, p.matching))

    def up_until(self, s: int, t: int) -> int:
        p = self.phase_at(s, t)
        if p.state == "RECONFIGURING":
            return 0
        end, starts = p.end_ps, {h[0] for h in self.holds[s]}
        while end in starts:
            end += self.dwell_ps(s)
        return end

    def held_at(self, s: int, t: int) -> bool:
        return self.phase_at(s, t).state == "STOPPED"

    def n_held_at(self, t: int) -> int:
        return sum(self.held_at(s, t) for s in range(len(self.sch.switches)))


def replay_holds(sch: Schedule, stops: pd.DataFrame, slice_ns: int) -> HeldSchedule:
    """Rebuild the simulator's held schedule from stops.csv: each hold row at slice start T holds
    its switch from the end of its up time (which ends inside [T, T + slice))."""
    hs = HeldSchedule(sch)
    for row in stops[stops.hold == 1].sort_values("t_ps").itertuples():
        hs.add_hold(int(row.switch), hs.up_until(int(row.switch), int(row.t_ps)))
    return hs


def slice_neighbors(hs: HeldSchedule, T: int, slice_ps: int, exclude_held: bool) -> list[list[tuple[int, int]]]:
    """liveRoutes.cc sliceNeighbors: switches up for the whole slice (and not held, if excluded)."""
    n = hs.sch.n_racks
    nbrs: list[list[tuple[int, int]]] = [[] for _ in range(n)]
    for s, sw in enumerate(hs.sch.switches):
        if hs.up_until(s, T) < T + slice_ps:
            continue
        if exclude_held and hs.held_at(s, T + slice_ps - 1):
            continue
        m = sw.matchings[hs.phase_at(s, T).matching]
        for r, p in enumerate(m):
            if p >= 0:
                nbrs[r].append((s, p))
    return nbrs


def hop_stats(nbrs: list[list[tuple[int, int]]]) -> tuple[float, int, int]:
    """(mean hops over reachable ordered pairs, max hops, unreachable ordered pairs)."""
    n = len(nbrs)
    total = reach = mx = unreach = 0
    for src in range(n):
        dist = [-1] * n
        dist[src] = 0
        frontier = [src]
        while frontier:
            nxt = []
            for x in frontier:
                for _, y in nbrs[x]:
                    if dist[y] < 0:
                        dist[y] = dist[x] + 1
                        nxt.append(y)
            frontier = nxt
        for d in range(n):
            if d == src:
                continue
            if dist[d] < 0:
                unreach += 1
            else:
                total += dist[d]
                reach += 1
                mx = max(mx, dist[d])
    return (total / reach if reach else 0.0), mx, unreach


def slice_stats(hs: HeldSchedule, T: int, slice_ps: int) -> dict:
    sh = hop_stats(slice_neighbors(hs, T, slice_ps, False))
    ex = hop_stats(slice_neighbors(hs, T, slice_ps, True))
    return {"t_ps": T, "n_held": hs.n_held_at(T + slice_ps - 1),
            "mean_hops_share": sh[0], "max_hops_share": sh[1], "unreachable_share": sh[2],
            "mean_hops_exclude": ex[0], "max_hops_exclude": ex[1], "unreachable_exclude": ex[2]}


# --------------------------------------------------------------------------- standalone analysis
def _adjacency(lay: OperaLayout, mats: dict[int, int]) -> list[list[tuple[int, int]]]:
    nbrs: list[list[tuple[int, int]]] = [[] for _ in range(lay.n_racks)]
    for s in sorted(mats):
        for r, p in enumerate(lay.per_switch[s][mats[s]]):
            if p >= 0:
                nbrs[r].append((s, p))
    return nbrs


def hop_stats_fast(nbrs: list[list[tuple[int, int]]]) -> tuple[float, int, int]:
    """hop_stats via scipy's unweighted shortest paths (same result, much faster at 108 racks)."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import shortest_path
    n = len(nbrs)
    rows = [r for r in range(n) for _ in nbrs[r]]
    cols = [p for r in range(n) for _, p in nbrs[r]]
    d = shortest_path(csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n)), unweighted=True)
    off = ~np.eye(n, dtype=bool)
    fin = np.isfinite(d) & off
    unreach = int((~np.isfinite(d) & off).sum())
    return (float(d[fin].mean()) if fin.any() else 0.0), (int(d[fin].max()) if fin.any() else 0), unreach


def stopped_hops_sweep(lay: OperaLayout, n_values=None, samples: int = 20, seed: int = 1) -> pd.DataFrame:
    """For n stopped switches (random set, each frozen on a random one of its matchings; `samples`
    draws per n), every slice k of a cycle: the rotating switches hold their scheduled matchings
    and the one reconfiguring at the end of slice k is skipped (if it is stopped, it does not
    reconfigure and nothing is skipped). Holds are whole dwells (D19), so stopping never makes two
    switches reconfigure in one slice. Returns one row per (n, sample, slice, mode)."""
    rng = np.random.default_rng(seed)
    u = lay.n_switches
    n_values = list(range(u)) if n_values is None else list(n_values)
    rows = []
    for n in n_values:
        for smp in range(samples if n else 1):
            stopped = set(rng.choice(u, size=n, replace=False).tolist()) if n else set()
            frozen = {s: int(rng.integers(lay.n_per_switch)) for s in stopped}
            for k in range(lay.n_slices):
                reconf = lay.reconfiguring_after(k)
                for mode in ("share", "exclude"):
                    mats = {}
                    for s in range(u):
                        if s in stopped:
                            if mode == "share":
                                mats[s] = frozen[s]
                        elif s != reconf:
                            mats[s] = lay.matching_index(s, k)
                    mean, mx, unreach = hop_stats_fast(_adjacency(lay, mats))
                    rows.append({"n_stopped": n, "sample": smp, "slice": k, "mode": mode, "mean_hops": mean,
                                 "max_hops": mx, "unreachable": unreach})
    return pd.DataFrame(rows)


def summarize_sweep(df: pd.DataFrame, n_racks: int) -> pd.DataFrame:
    """Per (mode, n): mean hop count (average over slices and samples), worst slice's mean, max
    hops, and the fraction of ordered rack pairs with no path."""
    pairs = n_racks * (n_racks - 1)
    g = df.groupby(["mode", "n_stopped"])
    return pd.DataFrame({
        "mean_hops": g.mean_hops.mean(),
        "worst_slice_mean_hops": g.mean_hops.max(),
        "max_hops": g.max_hops.max(),
        "unreachable_frac": g.unreachable.mean() / pairs,
        "worst_unreachable_frac": g.unreachable.max() / pairs,
    }).reset_index()
