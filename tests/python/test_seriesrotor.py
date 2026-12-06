"""SeriesRotor (PLAN 7.1/7.2; docs/design/seriesrotor.md): menus, selection, metrics, and SST runs."""

import numpy as np
import pandas as pd
import pytest

from rotortools import opera as op
from rotortools import seriesrotor as sr
from rotortools.packet import run_packet
from rotortools.workloads import elephant_flows

N, U, HPR = 24, 6, 6


@pytest.fixture(scope="module")
def shift24():
    return sr.shift_menu(N, U)


@pytest.fixture(scope="module")
def rand24():
    return sr.random_menu(N, U, 24)


def test_conjugator_maps_any_matching_onto_any_other():
    rng = np.random.default_rng(3)
    for _ in range(20):
        A, H = sr.random_matching(N, rng), sr.random_matching(N, rng)
        P = sr.conjugator(A, H, rng)
        assert np.array_equal(sr.relabel(A, P), H)
    A = sr.cyclic_factor(N, 4)                 # 2 idle racks
    H = sr.relabel(A, rng.permutation(N))
    assert np.array_equal(sr.relabel(A, sr.conjugator(A, H, rng)), H)


@pytest.mark.parametrize("menu", ["shift24", "rand24"])
def test_menu_layouts_valid_covering_and_opera_combination(menu, request):
    m = request.getfixturevalue(menu)
    rng = np.random.default_rng(1)
    for _ in range(5):                         # any combination is a valid (symmetric) schedule
        b = tuple(int(x) for x in rng.integers(m.K, size=U))
        op.to_schedule(m.layout(b), 100_000, 10_000).validate()
    assert m.unit_coverage().min() >= (1.0 if menu == "shift24" else 0.95)  # "covers all possibilities"
    met = sr.metrics(m.layout(m.opera))
    assert met["coverage"] == 1.0 and met["mult_gini"] == 0.0 and met["slice_unreachable"] == 0
    assert met["slice_mean_hops"] < 1.05 * sr.metrics(sr.opera_baseline(N, U, 2))["slice_mean_hops"]


def test_random_menu_opera_combination_is_the_stoprotor_quick_layout(rand24):
    assert rand24.layout(rand24.opera).per_switch == op.opera_layout(N, U, seed=2, n_runs=1).per_switch


def test_shift_menu_units_play_disjoint_matchings(shift24):
    for b in range(shift24.K):
        c = shift24.cover()[0, b].astype(int)
        assert c.max() == 1                    # a relabeling keeps one unit's matchings disjoint


def test_select_falls_back_to_opera_on_uniform_demand(shift24, rand24):
    D = 1e5 * (1 - np.eye(N))
    for m in (shift24, rand24):
        s = sr.select(m, D, cap=1e6, c_min=0.0)
        assert s.fallback and s.settings == tuple(m.opera)


def test_select_respects_c_min_and_never_sets_every_unit_the_same(shift24):
    rng = np.random.default_rng(5)
    H = sr.random_matching(N, rng)
    D = np.zeros((N, N))
    D[np.arange(N), H] = 1e9
    for c_min in (0.9, 0.75, 0.5, 0.0):
        s = sr.select(shift24, D, cap=1e6, c_min=c_min)
        assert s.coverage >= c_min - 1e-9
        assert len(set(s.settings)) > 1
        assert sr.slices_connected(shift24.layout(s.settings))


def test_select_stacks_units_on_a_very_hot_pair(shift24):
    """Design note §3.2: the demand cap makes the search stack copies only while they are useful."""
    # a pair that two different settings cover: then all u units can carry it without every unit
    # being on the same setting (which select forbids: Godwin's connectivity rule)
    per_setting = shift24.cover()[0].sum(0)
    i, j = (int(x) for x in np.argwhere(np.triu(per_setting >= 2))[0])
    cap = 1e6
    for demand, want in ((10 * U * cap, U - 1), (2 * cap, 2)):
        D = np.zeros((N, N))
        D[i, j] = D[j, i] = demand
        s = sr.select(shift24, D, cap=cap, c_min=0.0, margin=0.0)
        lay = shift24.layout(s.settings)
        r = op.direct_pair_coverage(lay)
        # very hot: at least u - 1 copies (all u only if the network stays connected: here two
        # settings alone fail the two-hop / per-slice connectivity checks); 2 x cap: exactly 2
        assert r[i, j] >= want if demand > 2 * cap else r[i, j] == want, (demand, r[i, j])
        assert sr.two_hop_ok(r) and sr.slices_connected(lay)


def test_hybrid_and_ideal_baselines():
    rng = np.random.default_rng(2)
    H = sr.random_matching(N, rng)
    hy = sr.hybrid_layout(N, U, H)
    assert all(list(m) == list(H) for m in hy.per_switch[-1])           # the static switch holds H
    rot = sr.metrics(op.OperaLayout(N, U - 1, hy.per_switch[:-1]))
    assert rot["coverage"] == 1.0                                        # u - 1 rotors cover all pairs
    for r in (1, 2, 6):
        idl = sr.ideal_layout(N, U, H, r)
        c = op.direct_pair_coverage(idl)
        assert c[np.arange(N), H].min() == r                             # H in r units
        assert sr.metrics(idl)["coverage"] >= 1 - (r - 1) * (N / 2) / (N * (N - 1) / 2) - 1e-9


def test_hardware_counts():
    assert sr.hardware(108, 6, "opera")["fibers"] == 648
    s = sr.hardware(108, 6, "series", K=54)
    assert s["selector_ports"] == 648 and s["ports_vs_opera"] == 2.0
    assert sr.hardware(108, 6, "series", h=2)["ports_vs_opera"] == pytest.approx(4 / 3)
    assert sr.hardware(108, 6, "hybrid")["ports_vs_opera"] == 1.0


# --------------------------------------------------------------------------- SST (PLAN 7.2)
def _run(lay, flows, stoprotor, tmp_path, name):
    sch = op.to_schedule(lay, 100_000, 10_000)
    routes = tmp_path / f"routes_{name}"
    op.write_routes(lay, routes)
    return run_packet(sch, routes, flows, 100_000, lay.n_slices, "300ms", rlb=True, seed=1,
                      workdir=tmp_path / name, stoprotor=stoprotor, stop_on_completion=True)


def test_sst_fallback_is_bit_identical_to_opera_and_stacked_layout_runs_clean(rand24, tmp_path):
    rng = np.random.default_rng(11)
    H = sr.random_matching(N, rng)
    flows = elephant_flows(N, HPR, 1.0, 5_000_000, seed=11, pairing="matching", matching=list(map(int, H)),
                           per_rack=6)
    base = _run(op.opera_layout(N, U, seed=2, n_runs=1), flows, {"policy": "none", "log": 1}, tmp_path, "opera")
    fb = _run(rand24.layout(rand24.opera), flows, {"policy": "none", "log": 1, "relay_needs_direct": 1},
              tmp_path, "fallback")
    cols = ["src", "dst", "bytes", "fct_ms"]
    pd.testing.assert_frame_equal(base.fct[cols].sort_values(cols[:2]).reset_index(drop=True),
                                  fb.fct[cols].sort_values(cols[:2]).reset_index(drop=True))
    # H in all 6 units (some slices carry the same pair on several units at once), coverage < 1
    st = _run(sr.ideal_layout(N, U, H, 6), flows, {"policy": "none", "log": 1, "relay_needs_direct": 1},
              tmp_path, "stacked")
    assert len(st.fct) == len(flows) and st.fct.bytes.sum() == flows.size_bytes.sum()
    assert st.switch_drops == 0
    tot = st.racks.drop(columns="rack").astype(float).sum()
    assert tot.no_route == 0
