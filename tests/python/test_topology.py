"""Tests for rotortools.topology RotorNet generators (PLAN step 1.2)."""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from rotortools import topology as tp
from rotortools.schedule import read_schedule, write_schedule

REPO = Path(__file__).resolve().parents[2]


def assert_valid_matching(peer, n):
    assert len(peer) == n
    for r, p in enumerate(peer):
        assert p == -1 or (0 <= p < n and p != r and peer[p] == r), (r, p, peer)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 8, 15, 16, 64, 256])
def test_circle_factorization_is_a_1_factorization(n):
    ms = tp.circle_factorization(n)
    assert len(ms) == (n - 1 if n % 2 == 0 else n)
    cover = np.zeros((n, n), dtype=int)
    for peer in ms:
        assert_valid_matching(peer, n)
        if n % 2 == 0:
            assert -1 not in peer, "even n: every matching must be perfect"
        else:
            assert peer.count(-1) == 1, "odd n: exactly one idle rack per matching"
        for r, p in enumerate(peer):
            if p >= 0:
                cover[r, p] += 1
    off = ~np.eye(n, dtype=bool)
    assert (cover[off] == 1).all(), "every ordered pair exactly once (pairwise disjoint + complete)"
    assert (np.diag(cover) == 0).all()


@pytest.mark.parametrize("n_racks,n_sw,expected", [
    (16, 4, 0.9375),        # RotorNet Fig 8a / Sec 7.2
    (256, 32, 255 / 256),   # RotorNet Fig 8b (N_m = 8)
    (8, 7, 1.0),
    (8, 4, 7 / 8),
])
def test_fill_factor(n_racks, n_sw, expected):
    layout = tp.rotornet_layout(n_racks, n_sw)
    assert layout.fill_factor == pytest.approx(expected)
    assert tp.fill_factor(n_racks, n_sw) == pytest.approx(expected)
    assert layout.n_m == -(-(n_racks - 1) // n_sw)


@pytest.mark.parametrize("n_racks,n_sw,seed", [(16, 4, None), (16, 4, 3), (256, 32, None), (10, 3, 7)])
def test_layout_covers_every_pair_once_per_cycle(n_racks, n_sw, seed):
    layout = tp.rotornet_layout(n_racks, n_sw, seed)
    assert len(layout.per_switch) == n_sw
    assert all(len(sw) == layout.n_m for sw in layout.per_switch), "switches must stay in lockstep"
    for sw in layout.per_switch:
        for peer in sw:
            assert_valid_matching(peer, n_racks)
    cover = tp.pair_coverage(layout)
    off = ~np.eye(n_racks, dtype=bool)
    assert (cover[off] == 1).all()


def test_seed_changes_layout_deterministically():
    a, b, c = (tp.rotornet_layout(16, 4, s) for s in (1, 1, 2))
    assert a.per_switch == b.per_switch and a.per_switch != c.per_switch


def test_crossover16_structure():
    lay = tp.crossover16_layout()
    assert lay.n_racks == 16 and lay.n_switches == 4 and lay.n_m == 4
    assert lay.fill_factor == pytest.approx(15 / 16)
    degrees = [int(tp.slot_adjacency(lay, k).sum(axis=1)[0]) for k in range(4)]
    assert degrees == [4, 4, 4, 3]  # same as the Octave reference test
    assert lay.per_switch[3][3] == [-1] * 16, "switch 3 idle in slot 4 (identity term removed)"
    cover = tp.pair_coverage(lay)
    assert (cover[~np.eye(16, dtype=bool)] == 1).all()


@pytest.mark.skipif(shutil.which("octave-cli") is None, reason="needs Octave (container)")
def test_crossover16_identical_to_authors_octave_matchings(tmp_path):
    """Union per slot must equal m{a} from the authors' construction, evaluated by Octave."""
    out = tmp_path / "m.csv"
    tools = REPO / "tools" / "rotornet_ref"
    subprocess.run(["octave-cli", "--norc", "--quiet", "--eval",
                    f"addpath('{tools}'); m = rotornet_matchings16(); "
                    f"csvwrite('{out}', [m{{1}}; m{{2}}; m{{3}}; m{{4}}]);"],
                   check=True, capture_output=True, timeout=120)
    ref = np.loadtxt(out, delimiter=",").astype(int).reshape(4, 16, 16)
    lay = tp.crossover16_layout()
    for k in range(4):
        np.testing.assert_array_equal(tp.slot_adjacency(lay, k), ref[k], err_msg=f"slot {k + 1}")


def test_schedule_roundtrip_and_timing(tmp_path):
    sch = tp.to_schedule(tp.rotornet_layout(8, 4), slot_ns=200_000, reconfig_ns=20_000)
    assert all(sw.offset_ns == 0 and sw.dwell_ns == 200_000 for sw in sch.switches)
    p = tmp_path / "r.sched"
    write_schedule(sch, p)
    assert read_schedule(p) == sch


def test_cli(tmp_path, capsys):
    out = tmp_path / "x.sched"
    tp.main(["--crossover16", "--slot-ns", "200000", "--reconfig-ns", "20000", "-o", str(out)])
    assert "fill=0.9375" in capsys.readouterr().out
    assert read_schedule(out).n_racks == 16


def test_crossover256_matches_dense_matrix_construction():
    """The 256-rack layout (built by composing permutations) equals the authors' formula evaluated
    with dense matrices exactly as their Matlab does: m{a} = mc{a} + sum_b (prod_c mc{c}) mc{a}."""
    n, nmatch, combos = 256, *tp._CROSSOVER[256]

    def mc(a):
        m = np.zeros((n, n), dtype=np.int64)
        for b in range(1, n // 2**a + 1):
            for c in range(2**a):
                m[(2**a) * b - c - 1, (2**a) * b - ((2**a - 1) - c) - 1] = 1
        return m

    base = {a: mc(a) for a in range(1, 9)}
    lay = tp.crossover_layout(256)
    assert lay.n_switches == 32 and lay.n_m == 8
    for a in range(1, nmatch + 1):
        m = base[a].copy()
        for cb in combos:
            t = np.eye(n, dtype=np.int64)
            for c in cb:
                t = t @ base[c]
            m += t @ base[a]
        np.fill_diagonal(m, 0)
        np.testing.assert_array_equal(tp.slot_adjacency(lay, a - 1), m, err_msg=f"slot {a}")
    cover = tp.pair_coverage(lay)
    assert (cover[~np.eye(n, dtype=bool)] == 1).all()
