"""Opera topologies and slice schedules (PLAN step 3.1; Opera NSDI '20 Sec 3.1, 3.3, 4.1, Fig 4, 6).

Opera: N racks, u rotor (circuit) switches; ToR uplink s connects to switch s. The N x N all-ones
matrix (diagonal included) is factored into N disjoint symmetric matchings (Sec 3.3); each switch
gets N/u of them in a random order. Switches reconfigure *offset*: switch s holds a matching for
u slices (dwell = u * slice) and switch s starts at s * slice, so exactly one switch reconfigures
per slice (Fig 6). In slice k the switch reconfiguring at its end is (k + 1) mod u; low-latency
routes sent in slice k avoid it (Sec 4.1), so the routing graph of slice k is the union of the
other u - 1 switches' current matchings. Self-loops in a matching are idle ports (-1).

* `load_opera_sim(path)`: the authors' htsim topology file (opera-sim topologies/dynexp_*.txt).
* `opera_layout(n, u, seed)`: our own random construction (cyclic factorization + random Kempe
  swaps, random assignment/order, best of `n_runs` by mean path length).
* `slice_graph`, `path_length_hist`: per-slice expander checks and Fig 4 path lengths.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, shortest_path

from rotortools.schedule import Schedule, SwitchSchedule

Matching = list[int]


@dataclass
class OperaLayout:
    n_racks: int
    n_switches: int                       # u
    per_switch: list[list[Matching]]      # per_switch[s][m] = m-th matching of switch s (-1 = idle)
    timing_ns: dict = field(default_factory=dict)  # optional, e.g. from the opera-sim file

    @property
    def n_per_switch(self) -> int:
        return len(self.per_switch[0])

    @property
    def n_slices(self) -> int:            # slices per cycle
        return self.n_per_switch * self.n_switches

    def matching_index(self, s: int, k: int) -> int:
        """Matching of switch s during slice k (switch s's m-th dwell starts at slice s + u*m)."""
        return ((k - s) // self.n_switches) % self.n_per_switch

    def reconfiguring_after(self, k: int) -> int:
        """Switch that reconfigures at the end of slice k."""
        return (k + 1) % self.n_switches

    def slice_adjacency(self, k: int, exclude_reconfiguring: bool = True) -> np.ndarray:
        n = self.n_racks
        a = np.zeros((n, n), dtype=np.int8)
        skip = self.reconfiguring_after(k) if exclude_reconfiguring else -1
        for s in range(self.n_switches):
            if s == skip:
                continue
            for r, p in enumerate(self.per_switch[s][self.matching_index(s, k)]):
                if p >= 0:
                    a[r, p] = 1
        return a


# --------------------------------------------------------------------------------- construction
def cyclic_factorization(n: int) -> list[Matching]:
    """N symmetric matchings covering the N x N all-ones matrix once: c: i <-> (c - i) mod n."""
    out = []
    for c in range(n):
        out.append([-1 if (c - i) % n == i else (c - i) % n for i in range(n)])
    return out


def kempe_swap(ms: list[Matching], a: int, b: int, v: int) -> None:
    """Swap colors a and b on the connected component of v in M_a U M_b (in place). Each vertex
    has exactly one a-incidence and one b-incidence (edge or idle/self-loop), so the result is
    still a factorization."""
    ma, mb = ms[a], ms[b]
    comp, stack = {v}, [v]
    while stack:
        x = stack.pop()
        for y in (ma[x], mb[x]):
            if y >= 0 and y not in comp:
                comp.add(y)
                stack.append(y)
    for x in comp:
        ma[x], mb[x] = mb[x], ma[x]


def random_factorization(n: int, rng: np.random.Generator, swaps: int | None = None) -> list[Matching]:
    perm = rng.permutation(n)
    base = cyclic_factorization(n)
    ms = []
    for m in base:                         # random rack relabeling
        new = [-1] * n
        for i, p in enumerate(m):
            new[perm[i]] = -1 if p < 0 else int(perm[p])
        ms.append(new)
    for _ in range(swaps if swaps is not None else 20 * n * n):
        a, b = rng.choice(n, 2, replace=False)
        kempe_swap(ms, int(a), int(b), int(rng.integers(n)))
    return [ms[i] for i in rng.permutation(n)]


def opera_layout(n: int, u: int, seed: int, n_runs: int = 3, require_connected: bool = True) -> OperaLayout:
    """Random Opera layout; best of `n_runs` realizations by mean slice path length (Sec 3.3:
    'it would be trivial to generate and test additional realizations'). Realizations whose
    low-latency graph is disconnected in some slice are rejected unless `require_connected` is
    False (then the first realization is returned as is: used to demo a split network)."""
    if n % u:
        raise ValueError("N must be divisible by u (N/u matchings per switch)")
    rng = np.random.default_rng(seed)
    best, best_score = None, np.inf
    for _ in range(n_runs):
        ms = random_factorization(n, rng)
        per = [ms[s * (n // u):(s + 1) * (n // u)] for s in range(u)]
        lay = OperaLayout(n, u, per)
        if not require_connected:
            return lay
        h = path_length_hist(lay)
        if h.get(-1, 0):                  # disconnected slice: reject
            continue
        score = sum(k * c for k, c in h.items()) / sum(h.values())
        if score < best_score:
            best, best_score = lay, score
    if best is None:
        raise RuntimeError("no connected realization found")
    return best


def to_schedule(lay: OperaLayout, slice_ns: int, reconfig_ns: int) -> Schedule:
    """Offset schedule (Opera Fig 6): dwell = u slices, switch s offset s slices."""
    return Schedule(lay.n_racks, [
        SwitchSchedule(dwell_ns=lay.n_switches * slice_ns, reconfig_ns=reconfig_ns,
                       offset_ns=s * slice_ns, matchings=[list(m) for m in lay.per_switch[s]])
        for s in range(lay.n_switches)])


# --------------------------------------------------------------------------------- opera-sim file
def load_opera_sim(path: str | Path) -> tuple[OperaLayout, np.ndarray]:
    """Parse the authors' htsim topology file (format: opera-sim src/opera/datacenter/
    dynexp_topology.cpp read_params). Returns (layout, raw adjacency [subslice, tor, uplink]).

    Line 1: hosts, downlinks, uplinks (u), ToRs. Line 2: #subslices, then the ps duration of the
    three subslices of every slice: epsilon, delta, r. Then one line per subslice: next ToR for
    every (ToR, uplink) port (-1 = reconfiguring). Label-switched paths follow (not needed here).
    """
    with open(path) as f:
        _hosts, _ndl, nul, ntor = map(int, f.readline().split())
        nsub, eps_ps, delta_ps, r_ps = map(int, f.readline().split())
        adj = np.array([list(map(int, f.readline().split())) for _ in range(nsub)]).reshape(nsub, ntor, nul)
    n_slices = nsub // 3
    per = []
    for s in range(nul):
        ms = []
        for m in range(n_slices // nul):
            k = s + nul * m                 # switch s's m-th dwell starts at slice s + u*m
            col = adj[3 * k, :, s]          # epsilon subslice of slice k
            ms.append([-1 if col[t] in (t, -1) else int(col[t]) for t in range(ntor)])
        per.append(ms)
    timing = {"epsilon_ns": eps_ps / 1000, "delta_ns": delta_ps / 1000, "r_ns": r_ps / 1000,
              "slice_ns": (eps_ps + delta_ps + r_ps) / 1000}
    return OperaLayout(ntor, nul, per, timing), adj


# --------------------------------------------------------------------------------- analysis
def path_length_hist(lay: OperaLayout, exclude_reconfiguring: bool = True) -> dict[int, int]:
    """Counts of shortest ToR-to-ToR hop counts over all slices and ordered rack pairs (Fig 4).
    Key -1 counts unreachable pairs (a disconnected slice)."""
    hist: dict[int, int] = {}
    n = lay.n_racks
    off = ~np.eye(n, dtype=bool)
    for k in range(lay.n_slices):
        d = shortest_path(csr_matrix(lay.slice_adjacency(k, exclude_reconfiguring)), unweighted=True)
        vals = d[off]
        vals = np.where(np.isinf(vals), -1, vals).astype(int)
        for v, c in zip(*np.unique(vals, return_counts=True)):
            hist[int(v)] = hist.get(int(v), 0) + int(c)
    return hist


def slices_connected(lay: OperaLayout, exclude_reconfiguring: bool = True) -> list[bool]:
    return [connected_components(csr_matrix(lay.slice_adjacency(k, exclude_reconfiguring)),
                                 directed=False)[0] == 1 for k in range(lay.n_slices)]


def slice_islands(lay: OperaLayout, k: int, exclude_reconfiguring: bool = True) -> list[list[int]]:
    """Connected components ('islands') of slice k's graph, each sorted, ordered by smallest rack.
    One island = every rack pair has a path."""
    _, lab = connected_components(csr_matrix(lay.slice_adjacency(k, exclude_reconfiguring)), directed=False)
    groups: dict[int, list[int]] = {}
    for r, c in enumerate(lab):
        groups.setdefault(int(c), []).append(r)
    return sorted(groups.values())


def unreachable_pairs(islands: list[list[int]]) -> int:
    """Unordered rack pairs with no path between them, given the islands."""
    n = sum(len(i) for i in islands)
    return n * (n - 1) // 2 - sum(len(i) * (len(i) - 1) // 2 for i in islands)


def direct_pair_coverage(lay: OperaLayout) -> np.ndarray:
    """count[i, j] = number of (switch, matching) entries connecting i and j per cycle."""
    c = np.zeros((lay.n_racks, lay.n_racks), dtype=int)
    for sw in lay.per_switch:
        for m in sw:
            for r, p in enumerate(m):
                if p >= 0:
                    c[r, p] += 1
    return c


def expander_hist_from_file(path: str | Path) -> dict[int, int]:
    """Path lengths of the authors' static u=7 expander (opera-sim topologies/expander_*.txt:
    line 1 'hosts hosts_per_rack degree racks', then the rack adjacency matrix)."""
    with open(path) as f:
        _hosts, _hpr, _deg, n = map(int, f.readline().split())
        a = np.array([list(map(int, f.readline().split())) for _ in range(n)])
    d = shortest_path(csr_matrix(a), unweighted=True)[~np.eye(n, dtype=bool)]
    vals, counts = np.unique(np.where(np.isinf(d), -1, d).astype(int), return_counts=True)
    return {int(v): int(c) for v, c in zip(vals, counts)}


def clos_hist(n_tors: int = 108, tors_per_pod: int = 9) -> dict[int, int]:
    """3:1 folded Clos (k = 12, 648 hosts): ToR-to-ToR switch hops are 2 within a pod
    (ToR-agg-ToR) and 4 across pods (ToR-agg-core-agg-ToR)."""
    same = n_tors * (tors_per_pod - 1)
    return {2: same, 4: n_tors * (n_tors - 1) - same}


def main(argv: list[str] | None = None) -> None:
    import argparse

    from rotortools.schedule import write_schedule
    p = argparse.ArgumentParser(description="Write an Opera rotorsim schedule.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--import-opera-sim", metavar="FILE", help="authors' htsim topology file (exact copy)")
    g.add_argument("--racks", type=int, help="generate: N racks (needs --switches, --seed)")
    p.add_argument("--switches", type=int, help="u")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--slice-ns", type=int, help="slice = epsilon + r (default: file timing, or 100000 = paper)")
    p.add_argument("--reconfig-ns", type=int, help="default: file timing, or 10000 = paper")
    p.add_argument("-o", "--output", required=True)
    a = p.parse_args(argv)
    if a.import_opera_sim:
        lay, _ = load_opera_sim(a.import_opera_sim)
        slice_ns = a.slice_ns or int(lay.timing_ns["slice_ns"])
        reconf = a.reconfig_ns or int(lay.timing_ns["r_ns"])
        desc = f"Opera, imported from {a.import_opera_sim}"
    else:
        if not a.switches:
            p.error("--switches is required with --racks")
        lay = opera_layout(a.racks, a.switches, a.seed)
        slice_ns, reconf = a.slice_ns or 100_000, a.reconfig_ns or 10_000
        desc = f"Opera, generated N={a.racks} u={a.switches} seed={a.seed}"
    write_schedule(to_schedule(lay, slice_ns, reconf), a.output,
                   comment=f"{desc}\nslice_ns={slice_ns} reconfig_ns={reconf} "
                           f"cycle_ms={lay.n_slices * slice_ns / 1e6}")
    print(f"{desc}: {lay.n_slices} slices x {slice_ns / 1000} us = {lay.n_slices * slice_ns / 1e6} ms cycle -> {a.output}")


if __name__ == "__main__":
    main()


# --------------------------------------------------------------------------------- route tables
def _write_route_files(routes: list[dict[tuple[int, int], list[int]]], n: int, outdir: Path) -> Path:
    """routes[k][(src, dst)] = switches; one 'rotorsim-routes 1' file per source rack."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    for s in range(n):
        lines = ["rotorsim-routes 1", f"rack {s} racks {n} slices {len(routes)}"]
        for k, table in enumerate(routes):
            for d in range(n):
                if d != s:
                    lines.append(f"{k} {d} " + " ".join(map(str, table[(s, d)])))
        (outdir / f"rack{s}.routes").write_text("\n".join(lines) + "\n")
    return outdir


def routes_bfs(lay: OperaLayout, allow_unreachable: bool = False) -> list[dict[tuple[int, int], list[int]]]:
    """Shortest paths per slice in the routing graph (u - 1 switches; Opera Sec 4.1). Ties broken
    deterministically (lowest switch id first). Each hop is the switch whose circuit carries it.
    An unreachable pair raises, unless `allow_unreachable` (then the pair is left out)."""
    n, u = lay.n_racks, lay.n_switches
    out = []
    for k in range(lay.n_slices):
        skip = lay.reconfiguring_after(k)
        nbrs = [[] for _ in range(n)]  # (switch, peer) sorted by switch
        for s in range(u):
            if s == skip:
                continue
            m = lay.per_switch[s][lay.matching_index(s, k)]
            for r, p in enumerate(m):
                if p >= 0:
                    nbrs[r].append((s, p))
        table = {}
        for src in range(n):
            prev = {src: None}
            frontier = [src]
            while frontier:
                nxt = []
                for x in frontier:
                    for s, y in nbrs[x]:
                        if y not in prev:
                            prev[y] = (x, s)
                            nxt.append(y)
                frontier = nxt
            for d in range(n):
                if d == src:
                    continue
                if d not in prev:
                    if allow_unreachable:
                        continue
                    raise RuntimeError(f"slice {k}: rack {d} unreachable from {src}")
                path, y = [], d
                while prev[y] is not None:
                    x, s = prev[y]
                    path.append(s)
                    y = x
                table[(src, d)] = path[::-1]
        out.append(table)
    return out


def routes_from_opera_sim(path: str | Path) -> list[dict[tuple[int, int], list[int]]]:
    """The authors' label-switched paths (one per pair and slice; identical for a slice's
    epsilon/delta/r subslices). Ports ndl..ndl+u-1 are uplinks -> switch = port - ndl."""
    with open(path) as f:
        _hosts, ndl, _nul, _ntor = map(int, f.readline().split())
        nsub = int(f.readline().split()[0])
        for _ in range(nsub):
            f.readline()
        routes = [dict() for _ in range(nsub // 3)]
        sub = None
        for line in f:
            v = line.split()
            if len(v) == 1:
                sub = int(v[0])
            elif v and sub % 3 == 0:
                routes[sub // 3][(int(v[0]), int(v[1]))] = [int(x) - ndl for x in v[2:]]
    return routes


def write_routes(lay_or_file, outdir: str | Path) -> Path:
    """Per-rack route files for packet mode, from an OperaLayout (BFS) or an opera-sim file."""
    if isinstance(lay_or_file, OperaLayout):
        return _write_route_files(routes_bfs(lay_or_file), lay_or_file.n_racks, Path(outdir))
    routes = routes_from_opera_sim(lay_or_file)
    n = max(s for s, _ in routes[0]) + 1
    return _write_route_files(routes, n, Path(outdir))
