"""SeriesRotor: a demand-aware Opera built from two rotors in series (PLAN Phase 7,
docs/design/seriesrotor.md, Godwin's NEWPLAN.md).

Model (design note §1, §3):

* u units, one per ToR uplink. Unit s = a fast rotor A_s (N_m matchings, Opera timing and offsets)
  behind a selector rotor B_s.
* B_s has a fixed menu of settings. On duplex fiber a setting is a relabeling P of A's ports: rack
  x sits on port P[x], so A's matching m appears to the racks as  m'[x] = P^-1[m[P[x]]].
* The menu covers every rack pair over its settings ("the two switches as a whole cover all
  possibilities"), and contains an *Opera combination*: one setting per unit that gives a full
  factorization, i.e. exactly an Opera network.
* B is set once, at t = 0, from the traffic (`select`), and frozen for the run.

Menus:
  * `shift_menu` (M1): identical units. A = factors 0..N_m-1 of a random factorization that is
    symmetric under the rack shift x -> x + N_m/2 (`symmetric_factorization`). Settings = rack
    shifts; the u shifts by multiples of N_m/2 tile the factorization (the Opera combination).
    Needs N_m even.
  * `random_menu` (M2): unit s's A = Opera switch s (`opera.opera_layout`), settings = identity
    (the Opera combination) + K - 1 random relabelings.

Baselines: `opera_baseline`, `hybrid_layout` (u - 1 rotors + one static switch holding the best hot
matching; Cerberus-like, design note §2.3) and `ideal_layout` (a factorization built around the hot
matching, copied r times: not realizable with a fixed menu, an upper reference).

Everything here is pure Python/numpy (seconds at 108 racks); the layouts are ordinary
`opera.OperaLayout`s, so `opera.to_schedule` / `opera.write_routes` turn them into SST input.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from math import comb

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from rotortools import opera as op
from rotortools.opera import OperaLayout

LINK_RATE_BPS = 10e9


# --------------------------------------------------------------------------- relabeling
def relabel(m, P) -> np.ndarray:
    """Matching m on A's ports seen through B's relabeling P (rack x on port P[x])."""
    m = np.asarray(m)
    P = np.asarray(P)
    Pinv = np.argsort(P)
    q = m[P]
    return np.where(q < 0, -1, Pinv[np.maximum(q, 0)])


def conjugator(A, H, rng: np.random.Generator | None = None) -> np.ndarray:
    """A permutation P with relabel(A, P) == H. A and H must have the same number of idle racks."""
    A, H = np.asarray(A), np.asarray(H)
    a_idle, h_idle = np.flatnonzero(A < 0), np.flatnonzero(H < 0)
    if len(a_idle) != len(h_idle):
        raise ValueError("A and H have different numbers of idle racks")
    a = [(i, int(A[i])) for i in range(len(A)) if 0 <= i < A[i]]
    h = [(i, int(H[i])) for i in range(len(H)) if 0 <= i < H[i]]
    if rng is not None:
        rng.shuffle(a)
    P = np.empty(len(A), dtype=np.int64)
    for (x, y), (p, q) in zip(h, a):
        if rng is not None and rng.random() < 0.5:
            p, q = q, p
        P[x], P[y] = p, q
    P[h_idle] = a_idle
    return P


def cyclic_factor(n: int, c: int) -> np.ndarray:
    i = np.arange(n)
    p = (c - i) % n
    return np.where(p == i, -1, p)


def random_matching(n: int, rng: np.random.Generator) -> np.ndarray:
    """A uniformly random perfect matching (peer list) of n (even) racks."""
    p = rng.permutation(n)
    m = np.empty(n, dtype=np.int64)
    m[p[0::2]], m[p[1::2]] = p[1::2], p[0::2]
    return m


def partial_matching(n: int, k: int, rng: np.random.Generator) -> np.ndarray:
    """k disjoint random rack pairs; every other rack idle (-1)."""
    p = rng.permutation(n)[:2 * k]
    m = -np.ones(n, dtype=np.int64)
    m[p[0::2]], m[p[1::2]] = p[1::2], p[0::2]
    return m


# --------------------------------------------------------------------------- menus
@dataclass
class Menu:
    name: str
    n: int
    u: int
    n_m: int
    settings: np.ndarray            # (u, K, n_m, n): unit s, setting b -> its N_m matchings in play order
    opera: tuple[int, ...]          # the Opera combination (one setting per unit)
    identical: bool                 # all units are the same hardware (coverage per setting is unit-independent)
    info: dict = field(default_factory=dict)
    _cover: np.ndarray | None = None

    @property
    def K(self) -> int:
        return self.settings.shape[1]

    def cover(self) -> np.ndarray:
        """(u, K, n, n) int8: 1 where unit s on setting b has a direct circuit for (i, j)."""
        if self._cover is None:
            u, K, nm, n = self.settings.shape
            c = np.zeros((u, K, n, n), dtype=np.int8)
            rows = np.arange(n)
            for s in range(u):
                for b in range(K):
                    for m in self.settings[s, b]:
                        ok = m >= 0
                        c[s, b, rows[ok], m[ok]] = 1
            self._cover = c
        return self._cover

    def layout(self, b) -> OperaLayout:
        return OperaLayout(self.n, self.u, [[list(map(int, m)) for m in self.settings[s, b[s]]] for s in range(self.u)])

    def unit_coverage(self) -> np.ndarray:
        """Per unit: fraction of rack pairs covered by some setting ("covers all possibilities")."""
        iu = np.triu_indices(self.n, 1)
        return np.array([(self.cover()[s].max(0)[iu] > 0).mean() for s in range(self.u)])


def symmetric_factorization(n: int, u: int, rng: np.random.Generator, swaps: int | None = None) -> list[np.ndarray]:
    """A random factorization of the n x n all-ones matrix (n matchings, as Opera's, idle = -1)
    that is invariant under the rack shift x -> x + N_m/2: the shift maps factor f to factor
    f + N_m (mod n). So the u shifts by multiples of N_m/2 map factors 0..N_m-1 onto the other u - 1
    blocks: identical units with those settings form the whole factorization (the Opera
    combination). Built from the cyclic factorization F_c: i <-> c - i (which has this symmetry)
    by Kempe swaps applied to a component and all its shifted images at once (equivariant), so the
    symmetry is kept while the slices become random-like expanders. Needs N_m = n/u even."""
    nm = n // u
    if n % u or nm % 2:
        raise ValueError("needs n divisible by u and N_m = n/u even")
    h = nm // 2
    ms = [cyclic_factor(n, c).copy() for c in range(n)]
    for _ in range(swaps if swaps is not None else 5 * n * n):
        a, b = (int(x) for x in rng.choice(n, 2, replace=False))
        if (a - b) % nm == 0:                       # same orbit: colour pairs would collide
            continue
        v = int(rng.integers(n))
        ma, mb = ms[a], ms[b]
        comp, stack = {v}, [v]
        while stack:
            x = stack.pop()
            for y in (ma[x], mb[x]):
                if y >= 0 and y not in comp:
                    comp.add(int(y))
                    stack.append(int(y))
        comp_arr = np.fromiter(comp, dtype=np.int64)
        for k in range(u):                          # colour pairs (a + k nm, b + k nm) are disjoint
            ak, bk = (a + k * nm) % n, (b + k * nm) % n
            xs = np.unique(np.concatenate([(comp_arr + k * h) % n, (comp_arr + (k + u) * h) % n]))
            ms[ak][xs], ms[bk][xs] = ms[bk][xs].copy(), ms[ak][xs].copy()
    return ms


def shift(m, d: int) -> np.ndarray:
    """Matching m moved by the rack shift x -> x + d (a graph automorphism; = relabel by x - d)."""
    m = np.asarray(m)
    n = len(m)
    src = (np.arange(n) - d) % n
    q = m[src]
    return np.where(q < 0, -1, (q + d) % n)


def shift_menu(n: int, u: int, K: int | None = None, hw_order: str = "same", seed: int = 1,
               swaps: int | None = None, n_runs: int = 3) -> Menu:
    """M1 (design note §3.1): identical units, shift settings. Every unit's A = factors 0..N_m-1 of
    `symmetric_factorization` (swaps=0: the plain cyclic factorization, whose slices are poor
    expanders). Setting d shifts the racks by d (B relabels A's ports by x - d). K = n/2 (every
    distinct shift, default) or u (only the Opera shifts s*N_m/2). hw_order: 'same' (every unit
    plays its matchings in the same order: units stacked on one setting show the hot pairs
    together = aligned) or 'rotated' (unit s starts at position s: stacked copies are spread).
    The best of `n_runs` factorizations by mean slice hop count is kept (as opera_layout does)."""
    if n % u:
        raise ValueError("n must be divisible by u")
    nm = n // u
    if nm % 2:
        raise ValueError("shift menu needs N_m = n/u even (Opera combination = shifts by N_m/2)")
    if K is not None and u < K < n // 2:
        raise ValueError("K must be u or n/2 for the shift menu")
    rng = np.random.default_rng(seed)
    shifts = list(range(n // 2)) if K is None or K >= n // 2 else [s * nm // 2 for s in range(u)]
    opera_combo = tuple(shifts.index(s * nm // 2) for s in range(u))
    best, best_score = None, np.inf
    for _ in range(n_runs if swaps != 0 else 1):
        fs = symmetric_factorization(n, u, rng, swaps)
        play = list(rng.permutation(nm)) if swaps != 0 else list(range(nm))
        settings = np.empty((u, len(shifts), nm, n), dtype=np.int64)
        for s in range(u):
            order = [play[(d + (s if hw_order == "rotated" else 0)) % nm] for d in range(nm)]
            for bi, dsh in enumerate(shifts):
                for d, f in enumerate(order):
                    settings[s, bi, d] = shift(fs[f], dsh)
        menu = Menu(f"shift-{hw_order}", n, u, nm, settings, opera_combo, True,
                    {"K": len(shifts), "hw_order": hw_order, "seed": seed, "swaps": swaps})
        hist = op.path_length_hist(menu.layout(opera_combo))
        score = np.inf if hist.get(-1, 0) else sum(k * c for k, c in hist.items()) / sum(hist.values())
        if best is None or score < best_score:
            best, best_score = menu, score
    return best


def random_menu(n: int, u: int, K: int, layout_seed: int = 2, seed: int = 1) -> Menu:
    """M2 (design note §3.1): unit s = Opera switch s of `opera_layout(n, u, layout_seed, n_runs=1)`
    (the layout the StopRotor quick runs use for seed 2); settings = identity + K-1 random
    relabelings. The Opera combination (all identity) is exactly that Opera layout."""
    base = op.opera_layout(n, u, seed=layout_seed, n_runs=1)
    rng = np.random.default_rng(seed)
    nm = n // u
    settings = np.empty((u, K, nm, n), dtype=np.int64)
    for s in range(u):
        perms = [np.arange(n)] + [rng.permutation(n) for _ in range(K - 1)]
        for b, P in enumerate(perms):
            for d, m in enumerate(base.per_switch[s]):
                settings[s, b, d] = relabel(m, P)
    return Menu(f"random-K{K}", n, u, nm, settings, tuple([0] * u), False,
                {"K": K, "layout_seed": layout_seed, "seed": seed})


# --------------------------------------------------------------------------- demand and capacity
def rack_demand(flows, n: int, hpr: int) -> np.ndarray:
    """D[i, j] = bytes from rack i to rack j (inter-rack only)."""
    D = np.zeros((n, n))
    np.add.at(D, (flows.src.to_numpy() // hpr, flows.dst.to_numpy() // hpr), flows.size_bytes.to_numpy())
    np.fill_diagonal(D, 0)
    return D


def circuit_capacity(flows, n: int, hpr: int, u: int, n_m: int, rate_bps: float = LINK_RATE_BPS) -> float:
    """Bytes one direct circuit (one rack pair, one unit) carries over the expected run: a circuit
    is up one dwell in N_m, for T = the longer of the busiest host's NIC time, the busiest rack's
    two-hop time (u uplinks at half rate) and the last arrival. Used to cap each pair's useful
    copies in `select` (design note §3.2)."""
    host_out = flows.groupby("src").size_bytes.sum().max()
    host_in = flows.groupby("dst").size_bytes.sum().max()
    D = rack_demand(flows, n, hpr)
    t = max(max(host_out, host_in) * 8 / rate_bps,
            max(D.sum(1).max(), D.sum(0).max()) * 8 / (u * rate_bps / 2),
            flows.start_ns.max() / 1e9)
    return rate_bps / 8 * t / n_m


# --------------------------------------------------------------------------- selection (t = 0)
def _pairs(n):
    return np.triu_indices(n, 1)


def served(r: np.ndarray, D: np.ndarray, cap: float) -> float:
    """Direct-servable bytes: sum over ordered pairs of min(D_ij, r_ij * cap)."""
    return float(np.minimum(D, r * cap).sum())


def two_hop_ok(r: np.ndarray) -> bool:
    A = (r > 0).astype(np.float32)
    reach = (A + A @ A) > 0
    np.fill_diagonal(reach, True)
    return bool(reach.all())


def slices_connected(lay: OperaLayout) -> bool:
    return all(connected_components(csr_matrix(lay.slice_adjacency(k)), directed=False)[0] == 1
               for k in range(lay.n_slices))


def two_hop_concurrency(r: np.ndarray, D: np.ndarray) -> float:
    """Max lambda such that lambda * D can be carried in one cycle over direct or two-hop paths
    (RotorLB's routes; relays only through racks with a circuit to the destination), with arc
    (i, j) carrying at most r_ij circuit-dwells. Units: D is normalized to its largest entry, so
    only ratios between layouts matter. Used to accept or reject a selection (design note §3.2)."""
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix
    n = len(D)
    Dn = D / D.max()
    arcs = {(i, j): a for a, (i, j) in enumerate(zip(*np.nonzero(r > 0)))}
    cols_arc, cols_dem = [], []          # per variable: arcs used, demand row
    dem = [(i, j) for i, j in zip(*np.nonzero(Dn > 0))]
    for d, (i, j) in enumerate(dem):
        if (i, j) in arcs:
            cols_arc.append((arcs[(i, j)],)); cols_dem.append(d)
        for k in range(n):
            if k != i and k != j and (i, k) in arcs and (k, j) in arcs:
                cols_arc.append((arcs[(i, k)], arcs[(k, j)])); cols_dem.append(d)
    nv = len(cols_arc) + 1                # + lambda (last)
    rows, cols, vals = [], [], []
    for v, used in enumerate(cols_arc):   # arc capacity rows
        for a in used:
            rows.append(a); cols.append(v); vals.append(1.0)
    na = len(arcs)
    for v, d in enumerate(cols_dem):      # -(sum of paths) + lambda * D <= 0
        rows.append(na + d); cols.append(v); vals.append(-1.0)
    for d, (i, j) in enumerate(dem):
        rows.append(na + d); cols.append(nv - 1); vals.append(float(Dn[i, j]))
    A = coo_matrix((vals, (rows, cols)), shape=(na + len(dem), nv)).tocsr()
    b = np.concatenate([[r[i, j] for (i, j) in arcs], np.zeros(len(dem))])
    c = np.zeros(nv)
    c[-1] = -1.0
    res = linprog(c, A_ub=A, b_ub=b, bounds=(0, None), method="highs")
    if res.status != 0:
        raise RuntimeError(f"two-hop LP failed: {res.message}")
    return float(-res.fun)


@dataclass
class Selection:
    settings: tuple[int, ...]
    served: float
    served_opera: float
    coverage: float
    fallback: bool
    searched: int
    method: str
    lp_ratio: float = float("nan")      # two-hop concurrency of the choice / of the Opera combination


def select(menu: Menu, D: np.ndarray, cap: float, c_min: float = 0.0, margin: float = 0.02,
           exhaustive_limit: int = 200_000, objective: str = "served", lp_candidates: int = 30) -> Selection:
    """Choose one setting per unit, once, from the demand D (bytes, rack x rack) and the circuit
    capacity `cap` (bytes per circuit over the run). Design note §3.2:

    * score = direct-servable bytes, sum min(D_ij, r_ij * cap). The cap makes a very hot pair keep
      earning from every extra copy (stacking, up to u), and a pair whose demand is already met
      stop earning; a pair that loses its only circuit loses its direct bytes.
    * constraints: coverage >= c_min, every pair has a direct or two-hop path, not every unit
      on the same setting (identical units), every slice's low-latency graph connected.
    * search: exhaustive over setting multisets for identical units when small, else greedy
      single-unit moves from the Opera combination.
    * fallback: the Opera combination unless the best beats it by `margin` (relative).
    * objective = "lp2": the served score only proposes candidates (the best `lp_candidates`
      feasible multisets, or every state on the greedy path); the one with the highest two-hop
      concurrency (`two_hop_concurrency`) wins, and the Opera combination is kept unless that is
      `margin` better than its own. The served score credits direct circuits but not the two-hop
      paths that lost coverage takes away (PLAN 7.3 finding: it kept random host traffic off the
      fallback and lost 16-29%)."""
    cov = menu.cover().astype(np.int32)
    n, u, K = menu.n, menu.u, menu.K
    iu = _pairs(n)
    r_op = cov[np.arange(u), list(menu.opera)].sum(0)
    s_op = served(r_op, D, cap)

    def feasible(r, b):
        if (r[iu] > 0).mean() < c_min - 1e-12:
            return False
        if menu.identical and len(set(b)) == 1:
            return False
        return two_hop_ok(r)

    if menu.identical and comb(K + u - 1, u) <= exhaustive_limit:
        method = "exhaustive"
        combos = np.array(list(itertools.combinations_with_replacement(range(K), u)))
        flat = cov[0].reshape(K, -1)
        R = flat[combos].sum(1)                                      # (C, n*n)
        sv = np.minimum(D.reshape(1, -1), R * cap).sum(1)
        cv = (R.reshape(len(combos), n, n)[:, iu[0], iu[1]] > 0).mean(1)
        opera_ms = np.array(sorted(menu.opera))
        close = (np.sort(combos, 1) == opera_ms).sum(1)
        order = np.lexsort((-close, -cv, -sv))
        best, cands = None, []
        want = lp_candidates if objective == "lp2" else 1
        for idx in order:
            b = tuple(int(x) for x in combos[idx])
            r = R[idx].reshape(n, n)
            if not feasible(r, b):
                continue
            # assign the multiset to unit positions so that every slice is connected
            for perm in _assignments(b, menu.opera):
                if slices_connected(menu.layout(perm)):
                    cands.append((perm, float(sv[idx]), float(cv[idx]), r))
                    break
            if len(cands) >= want:
                break
        best = cands[0][:3] if cands else None
        searched = len(combos)
    else:
        method = "greedy"
        b = list(menu.opera)
        r = r_op.copy()
        cur = (s_op, (r[iu] > 0).mean())
        forbidden: set[tuple[int, int]] = set()
        searched = 0
        cands = []
        while True:
            cand = []
            for s in range(u):
                Rs = (r - cov[s, b[s]])[None] + cov[s]               # (K, n, n)
                sv = np.minimum(D[None], Rs * cap).sum((1, 2))
                cv = (Rs[:, iu[0], iu[1]] > 0).mean(1)
                searched += K
                for k in range(K):
                    if k != b[s] and (s, k) not in forbidden and (sv[k], cv[k]) > cur:
                        cand.append((sv[k], cv[k], s, k))
            moved = False
            for sv_k, cv_k, s, k in sorted(cand, reverse=True):
                nb = b.copy()
                nb[s] = k
                nr = r - cov[s, b[s]] + cov[s, k]
                if not feasible(nr, nb) or not slices_connected(menu.layout(nb)):
                    forbidden.add((s, k))
                    continue
                b, r, cur, moved = nb, nr, (sv_k, cv_k), True
                cands.append((tuple(b), sv_k, cv_k, r.copy()))
                break
            if not moved:
                break
        best = (tuple(b), cur[0], cur[1])
    cov_op = float((r_op[iu] > 0).mean())
    if objective == "lp2":
        lam_op = two_hop_concurrency(r_op, D)
        scored = [(two_hop_concurrency(cr, D), cb, csv, ccv) for cb, csv, ccv, cr in cands if tuple(cb) != tuple(menu.opera)]
        if not scored or max(scored)[0] < lam_op * (1 + margin):
            ratio = max(scored)[0] / lam_op if scored else 1.0
            return Selection(tuple(menu.opera), s_op, s_op, cov_op, True, searched, method + "+lp2", ratio)
        lam, cb, csv, ccv = max(scored, key=lambda t: t[0])
        return Selection(tuple(cb), csv, s_op, ccv, False, searched, method + "+lp2", lam / lam_op)
    if best is None or best[1] < s_op * (1 + margin) - 1e-9:
        return Selection(tuple(menu.opera), s_op, s_op, cov_op, True, searched, method)
    return Selection(tuple(best[0]), best[1], s_op, best[2], False, searched, method)


def _assignments(multiset, opera_combo, limit: int = 2000):
    """Unit orders for a multiset of settings, starting with the one closest to the Opera
    combination (each unit keeps its Opera setting when the multiset contains it)."""
    first = [None] * len(opera_combo)
    rest = list(multiset)
    for s, a in enumerate(opera_combo):
        if a in rest:
            first[s] = a
            rest.remove(a)
    it = iter(rest)
    first = tuple(x if x is not None else next(it) for x in first)
    yield first
    seen = {first}
    for i, p in enumerate(itertools.permutations(multiset)):
        if i >= limit:
            break
        if p not in seen:
            seen.add(p)
            yield p


# --------------------------------------------------------------------------- baselines
def opera_baseline(n: int, u: int, seed: int) -> OperaLayout:
    return op.opera_layout(n, u, seed=seed, n_runs=1)


def hot_matching(D: np.ndarray, rng: np.random.Generator | None = None) -> np.ndarray:
    """Max-weight perfect matching of the symmetrized demand (networkx), ties broken at random."""
    import networkx as nx
    n = D.shape[0]
    W = D + D.T
    jitter = (rng or np.random.default_rng(0)).random((n, n)) * 1e-6
    g = nx.Graph()
    for i in range(n):
        for j in range(i + 1, n):
            g.add_edge(i, j, weight=float(W[i, j]) + 1.0 + jitter[i, j])
    m = -np.ones(n, dtype=np.int64)
    for i, j in nx.max_weight_matching(g, maxcardinality=True):
        m[i], m[j] = j, i
    return m


def hybrid_layout(n: int, u: int, H, seed: int = 1, tries: int = 20) -> OperaLayout:
    """Equal-hardware baseline (design note §2.3): u - 1 rotors whose matchings cover every pair
    (a random factorization, padded with repeats to equal length) plus one static switch that
    shows H in every dwell. Opera timing; the static switch still 'reconfigures' (to H) once per
    dwell, so routing avoids it then: a conservative model of a truly static circuit."""
    rng = np.random.default_rng(seed)
    k = u - 1
    nm = -(-n // k)
    for _ in range(tries):
        ms = op.random_factorization(n, rng)
        ms = ms + ms[:nm * k - n]
        per = [ms[i * nm:(i + 1) * nm] for i in range(k)] + [[list(map(int, H))] * nm]
        lay = OperaLayout(n, u, per)
        if slices_connected(lay):
            return lay
    raise RuntimeError("no connected hybrid layout found")


def ideal_layout(n: int, u: int, H, r: int, seed: int = 1, tries: int = 20) -> OperaLayout:
    """Hot-only reference (not realizable with a fixed menu): a random factorization relabeled to
    contain H, with H in r units (r - 1 other factors dropped, so r - 1 fewer matchings' worth of
    pairs are direct)."""
    rng = np.random.default_rng(seed)
    nm = n // u
    for _ in range(tries):
        ms = op.random_factorization(n, rng)
        k0 = next(i for i, m in enumerate(ms) if min(m) >= 0)
        P = conjugator(ms[k0], H, rng)
        ms = [list(map(int, relabel(m, P))) for m in ms]
        hot = ms.pop(k0)
        per = [ms[s * (nm - 1):(s + 1) * (nm - 1)] for s in range(u)]   # nm-1 others per unit
        spare = ms[u * (nm - 1):]                                         # u - 1 left over
        for s in range(u):
            per[s].append(hot if s < r else spare.pop() if spare else hot)
            rng.shuffle(per[s])
        lay = OperaLayout(n, u, per)
        if slices_connected(lay):
            return lay
    raise RuntimeError("no connected ideal layout found")


# --------------------------------------------------------------------------- metrics
def gini(x: np.ndarray) -> float:
    x = np.sort(np.asarray(x, dtype=float))
    if x.sum() == 0:
        return 0.0
    n = len(x)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


def metrics(lay: OperaLayout, D: np.ndarray | None = None, lp: bool = False, lp_perms: int = 10,
            seed: int = 1) -> dict:
    """'Randomness' and capacity metrics of a layout (design note §4)."""
    n = lay.n_racks
    iu = _pairs(n)
    r = op.direct_pair_coverage(lay)
    rv = r[iu]
    p = rv / rv.sum()
    nz = p[p > 0]
    h = op.path_length_hist(lay)
    pos = {k: c for k, c in h.items() if k > 0}
    out = {"coverage": float((rv > 0).mean()), "mult_gini": gini(rv),
           "mult_entropy": float(-(nz * np.log(nz)).sum() / np.log(len(rv))),
           "max_mult": int(rv.max()), "two_hop": float(two_hop_ok(r)),
           "slice_mean_hops": sum(k * c for k, c in pos.items()) / sum(pos.values()),
           "slice_max_hops": max(pos), "slice_unreachable": int(h.get(-1, 0)),
           "n_slices": lay.n_slices}
    if D is not None:
        W = D + D.T
        out["hot_circuits"] = float((W * r).sum() / W.sum())       # demand-weighted circuits per pair
    if lp:
        from rotortools import lp as lpm
        nm = lay.n_per_switch
        out["lp_uniform"] = lpm.rotornet_lp_bw(1 - np.eye(n), 1.0, nm, pair_capacity=r)
        rng = np.random.default_rng(seed)
        vals = []
        for _ in range(lp_perms):
            d = np.zeros((n, n))
            perm = rng.permutation(n)
            while np.any(perm == np.arange(n)):
                perm = rng.permutation(n)
            d[np.arange(n), perm] = 1
            vals.append(lpm.rotornet_lp_bw(d, 1.0, nm, pair_capacity=r))
        out["lp_perm_mean"], out["lp_perm_min"] = float(np.mean(vals)), float(np.min(vals))
        if D is not None:
            out["lp_hot"] = lpm.rotornet_lp_bw((D > 0).astype(float), 1.0, nm, pair_capacity=r)
    return out


def hardware(n: int, u: int, kind: str, h: int | None = None, K: int = 0) -> dict:
    """Switch ports and duplex fibers (design note §5). kind: opera | series | hybrid | ideal."""
    if kind == "series":
        hb = u if h is None else h
        return {"fast_ports": u * n, "selector_ports": hb * n, "fibers": u * n + hb * n, "menu_K": K,
                "ports_vs_opera": (u + hb) / u}
    return {"fast_ports": (u - 1) * n if kind == "hybrid" else u * n,
            "selector_ports": n if kind == "hybrid" else 0, "fibers": u * n, "menu_K": 0,
            "ports_vs_opera": 1.0}
