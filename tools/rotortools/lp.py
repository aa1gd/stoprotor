"""Linear-program baselines for RotorNet throughput (RotorNet Sec 7.1, 7.2, Fig 8a).

The authors' LP results for Fig 8a (LP_PsBW_N16_93.mat, LP_RotorBW_N=16_93.mat) are not in their
repository, so both baselines are recomputed here. Units match RotorLB.m: one rack can send 1
unit per slot (so an N-rack network carries at most N units per slot).

* packet_switch_bw(D): ideal non-blocking packet switch ("a single nonblocking crosspoint fabric
  ... per-port bandwidth assigned by a linear program solver configured to maximize
  throughput"). Each rack sends <= 1 and receives <= 1 per slot; only pairs with demand carry
  traffic. Maximum total = the fractional bipartite matching LP, whose optimum is integral, so it
  equals the maximum bipartite matching size of D's support.

* rotornet_lp_bw(D, circuit): upper bound for RotorNet "if we had perfect knowledge of the
  network-wide traffic demand, and indirect traffic was not restricted to a maximum of two hops"
  (Sec 7.2). Steady state over one matching cycle: every ordered rack pair (i, j) has a direct
  circuit for one slot per cycle with capacity `circuit` (= 1/N_sw units); buffering lets flow
  wait between hops, so a cycle is a complete digraph with arc capacity `circuit`. Maximize the
  total rate of a multicommodity flow over pairs with demand (commodities aggregated by source,
  which is exact). Returns units per slot (per-cycle flow / N_m).
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching


def packet_switch_bw(d: np.ndarray) -> float:
    support = csr_matrix((np.asarray(d) > 0).astype(np.int8))
    match = maximum_bipartite_matching(support, perm_type="column")
    return float(np.count_nonzero(match >= 0))


def rotornet_lp_bw(d: np.ndarray, circuit: float, n_m: int,
                   pair_capacity: np.ndarray | None = None) -> float:
    """Max total multicommodity throughput (units per slot) over one RotorNet cycle.

    pair_capacity[i, j] = number of (switch, slot) circuits i->j per cycle (default 1 for all
    i != j, as in every RotorNet layout); arc capacity = pair_capacity * circuit.
    """
    d = np.asarray(d)
    n = d.shape[0]
    if pair_capacity is None:
        pair_capacity = 1 - np.eye(n)
    arcs = [(i, j) for i in range(n) for j in range(n) if i != j and pair_capacity[i, j] > 0]
    a_idx = {a: k for k, a in enumerate(arcs)}
    na = len(arcs)
    sources = [s for s in range(n) if np.any(d[s] > 0)]
    pairs = [(s, t) for s in sources for t in range(n) if d[s, t] > 0]
    # variables: f[s_k, arc] for each source s_k, then x[pair] (delivered rate per pair)
    nf = len(sources) * na
    nv = nf + len(pairs)
    rows, cols, vals = [], [], []
    b_eq = []
    r = 0
    # conservation for commodity s at node v:  out(v) - in(v) = sum_t x[s,t] if v == s,
    #                                                         = -x[s,v]     if (s,v) is a pair
    for k, s in enumerate(sources):
        for v in range(n):
            for (i, j), ai in a_idx.items():
                if i == v:
                    rows.append(r); cols.append(k * na + ai); vals.append(1.0)
                elif j == v:
                    rows.append(r); cols.append(k * na + ai); vals.append(-1.0)
            for p, (ps, pt) in enumerate(pairs):
                if ps != s:
                    continue
                if v == s:
                    rows.append(r); cols.append(nf + p); vals.append(-1.0)
                elif v == pt:
                    rows.append(r); cols.append(nf + p); vals.append(1.0)
            b_eq.append(0.0)
            r += 1
    a_eq = coo_matrix((vals, (rows, cols)), shape=(r, nv)).tocsr()
    # arc capacity shared by all commodities
    rows, cols, vals = [], [], []
    for ai, (i, j) in enumerate(arcs):
        for k in range(len(sources)):
            rows.append(ai); cols.append(k * na + ai); vals.append(1.0)
    a_ub = coo_matrix((vals, (rows, cols)), shape=(na, nv)).tocsr()
    b_ub = np.array([pair_capacity[i, j] * circuit for i, j in arcs])
    c = np.zeros(nv)
    c[nf:] = -1.0  # maximize total delivered
    res = linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq, bounds=(0, None), method="highs")
    if res.status != 0:
        raise RuntimeError(f"LP failed: {res.message}")
    return -res.fun / n_m
