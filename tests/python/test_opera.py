"""PLAN step 3.1: Opera topology, slice schedule, and expander checks."""

from pathlib import Path

import numpy as np
import pytest

from rotortools import opera as op

OPERA_FILE = Path("/opt/opera-sim/topologies/dynexp_N=108_k=12_1path.txt")
EXPANDER_FILE = Path("/opt/opera-sim/topologies/expander_N=130_u=7_ecmp.txt")
needs_file = pytest.mark.skipif(not OPERA_FILE.exists(), reason="needs opera-sim (container)")


def assert_factorization(ms, n):
    """N symmetric matchings that cover the N x N all-ones matrix exactly once (Opera Sec 3.3)."""
    cover = np.zeros((n, n), dtype=int)
    for m in ms:
        for i, p in enumerate(m):
            assert p == -1 or (p != i and m[p] == i), "matching must be symmetric"
            cover[i, i if p < 0 else p] += 1
    assert (cover == 1).all()


@pytest.mark.parametrize("n", [8, 12, 36])
def test_cyclic_factorization_and_kempe_swaps_preserve_it(n):
    ms = op.cyclic_factorization(n)
    assert len(ms) == n
    assert_factorization(ms, n)
    rng = np.random.default_rng(n)
    for _ in range(500):
        a, b = rng.choice(n, 2, replace=False)
        op.kempe_swap(ms, int(a), int(b), int(rng.integers(n)))
    assert_factorization(ms, n)


@pytest.mark.parametrize("n,u", [(8, 4), (36, 6)])
def test_generated_layout_properties(n, u):
    lay = op.opera_layout(n, u, seed=3, n_runs=2)
    assert lay.n_switches == u and lay.n_per_switch == n // u and lay.n_slices == n
    assert_factorization([m for sw in lay.per_switch for m in sw], n)
    cov = op.direct_pair_coverage(lay)
    assert (cov[~np.eye(n, dtype=bool)] == 1).all(), "every rack pair directly connected once per cycle"
    assert all(op.slices_connected(lay)), "every slice (u-1 switches) connected"


def test_one_switch_reconfigures_per_slice_and_cycle_time():
    lay = op.opera_layout(36, 6, seed=1, n_runs=1)
    sch = op.to_schedule(lay, slice_ns=100_000, reconfig_ns=10_000)
    assert [sw.offset_ns for sw in sch.switches] == [s * 100_000 for s in range(6)]
    assert {sw.dwell_ns for sw in sch.switches} == {600_000}  # u slices (Opera Sec 4.1: 6 epsilon)
    # paper's 108-rack config: 108 slices x 100 us = 10.8 ms cycle
    assert 108 * 100_000 / 1e6 == pytest.approx(10.8)
    ends = sorted((s * 100_000 + 600_000 - 10_000) % 600_000 for s in range(6))
    assert len(set(ends)) == 6, "reconfigurations are staggered: one per slice"


@needs_file
def test_import_opera_sim_topology_is_exact():
    lay, adj = op.load_opera_sim(OPERA_FILE)
    assert (lay.n_racks, lay.n_switches, lay.n_per_switch) == (108, 6, 18)
    assert lay.timing_ns["slice_ns"] == 60_500  # authors' file: 48.8 + 1.7 + 10 us (paper: 100 us)
    assert_factorization([m for sw in lay.per_switch for m in sw], 108)
    sch = op.to_schedule(lay, 60_500, 10_000)
    starts = [0, 48_800, 50_500]
    for sub in range(adj.shape[0]):  # rebuild every subslice x port from the schedule
        k, j = divmod(sub, 3)
        t = k * 60_500 + starts[j] + 1
        for s, sw in enumerate(sch.switches):
            rel = t - sw.offset_ns
            q, pos = divmod(rel, sw.dwell_ns)
            row = [-1] * 108 if pos >= sw.dwell_ns - sw.reconfig_ns else sw.matchings[q % 18]
            want = [-1 if adj[sub, r, s] == r else int(adj[sub, r, s]) for r in range(108)]
            assert row == want, (sub, s)


@needs_file
def test_fig4_path_lengths_match_paper():
    """Opera Fig 4 / Sec 4.1: CDF(<=2) ~ 0.2, CDF(<=3) ~ 0.65, worst case 5 ToR-to-ToR hops."""
    lay, _ = op.load_opera_sim(OPERA_FILE)
    h = op.path_length_hist(lay)
    assert -1 not in h, "every slice connected"
    tot = sum(h.values())
    cdf = lambda k: sum(c for v, c in h.items() if v <= k) / tot
    assert cdf(2) == pytest.approx(0.21, abs=0.03)
    assert cdf(3) == pytest.approx(0.65, abs=0.03)
    assert max(h) == 5
    e = op.expander_hist_from_file(EXPANDER_FILE)
    assert max(e) == 4 and sum(c for v, c in e.items() if v <= 2) / sum(e.values()) == pytest.approx(0.33, abs=0.03)


def test_split_layout_islands_and_tolerant_routes():
    """Connectivity helpers (viz connectivity panel; StopRotor will need the same check). The
    generator's first realization for 8 racks, u = 4, seed 3 is split in one slice; opera_layout
    rejects it unless require_connected=False."""
    lay = op.opera_layout(8, 4, seed=3, n_runs=1, require_connected=False)
    with pytest.raises(RuntimeError):
        op.opera_layout(8, 4, seed=3, n_runs=1)              # the only realization is rejected
    islands = [op.slice_islands(lay, k) for k in range(lay.n_slices)]
    split = [k for k, i in enumerate(islands) if len(i) > 1]
    assert split == [1] and islands[1] == [[0, 2, 4, 5], [1, 3, 6, 7]]
    assert op.unreachable_pairs(islands[1]) == 16 and op.unreachable_pairs(islands[0]) == 0
    assert op.path_length_hist(lay)[-1] == 2 * 16, "agrees with the shortest-path histogram"
    assert op.slice_islands(lay, 1, exclude_reconfiguring=False) == [list(range(8))]
    assert op.slices_connected(lay) == [k != 1 for k in range(lay.n_slices)]
    with pytest.raises(RuntimeError):
        op.routes_bfs(lay)
    routes = op.routes_bfs(lay, allow_unreachable=True)
    assert len(routes[1]) == 8 * 7 - 2 * 16 and (0, 1) not in routes[1] and (0, 2) in routes[1]
    assert all(len(r) == 56 for k, r in enumerate(routes) if k != 1)
