"""PLAN step 1.3: rotor switching + one-hop direct forwarding in fluid mode, run in SST.

One-hop analytics (RotorNet Sec 3.2, 7.2). Each circuit carries C = rate * (dwell - reconfig)
per slot, and each rack pair is directly connected once per cycle of N_m slots. Normalized
to an ideal packet switch (N_R racks x N_sw uplinks x rate):
  * uniform saturated demand:   throughput = fill_factor * duty
  * k heavy rack pairs:          throughput = k * duty / (N_R * N_sw * N_m)
      (so a permutation, k = N_R, gives uniform / (N_R - 1))
"""

import shutil

import numpy as np
import pytest

from rotortools import demand as dm
from rotortools import topology as tp
from rotortools.fluid import run_fluid

pytestmark = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")

SLOT, RECONF = 100_000, 10_000  # ns -> duty 0.9
DUTY = (SLOT - RECONF) / SLOT


def sched(n, s, slot=SLOT, reconf=RECONF):
    return tp.to_schedule(tp.rotornet_layout(n, s), slot, reconf)


@pytest.mark.parametrize("n,s", [(8, 7), (8, 4), (16, 4)])
def test_uniform_equals_fill_times_duty(n, s):
    """PLAN 1.3 acceptance (within 1%; observed exact)."""
    r = run_fluid(sched(n, s), dm.uniform(n), cycles=3)
    expected = tp.fill_factor(n, s) * DUTY
    np.testing.assert_allclose(r.throughput, expected, rtol=0.01)
    np.testing.assert_allclose(r.throughput_active, tp.fill_factor(n, s), rtol=1e-9)
    assert r.conservation_error() < 1e-12


def test_uniform_crossover16_matches_authors_fill_factor():
    s = tp.to_schedule(tp.crossover16_layout(), SLOT, RECONF)
    r = run_fluid(s, dm.uniform(16), cycles=2)
    np.testing.assert_allclose(r.throughput_active, 15 / 16, rtol=1e-9)  # RotorLB.m uniform = 0.9375


def test_uniform_is_fair_across_pairs():
    r = run_fluid(sched(8, 4), dm.uniform(8), cycles=2)
    per_pair = r.rx.groupby(["rack", "src"])["bytes"].sum()
    assert len(per_pair) == 8 * 7
    assert per_pair.max() == pytest.approx(per_pair.min(), rel=1e-12)


@pytest.mark.parametrize("n,s", [(8, 7), (16, 4)])
def test_permutation_collapses_to_one_over_n_minus_1(n, s):
    """PLAN 1.3 acceptance: one-hop's weakness under skewed traffic."""
    uni = run_fluid(sched(n, s), dm.uniform(n), cycles=2).throughput.mean()
    perm = run_fluid(sched(n, s), dm.permutation(n, shift=3), cycles=2).throughput
    np.testing.assert_allclose(perm, uni / (n - 1), rtol=0.01)


@pytest.mark.parametrize("k,seed", [(5, 1), (40, 2), (100, 3)])
def test_random_sparse_demand_matches_one_hop_formula(k, seed):
    n, s = 16, 4
    lay = tp.rotornet_layout(n, s)
    r = run_fluid(tp.to_schedule(lay, SLOT, RECONF), dm.random_binary(n, k, seed), cycles=2)
    np.testing.assert_allclose(r.throughput, k * DUTY / (n * s * lay.n_m), rtol=1e-9)


def test_duty_cycle_parameter_is_respected():
    r = run_fluid(sched(8, 7, slot=200_000, reconf=50_000), dm.uniform(8), cycles=2)
    np.testing.assert_allclose(r.throughput, 0.75, rtol=1e-9)


def test_finite_demand_drains_and_is_conserved():
    """Small demand finishes in the first cycle; nothing is lost or duplicated."""
    d = dm.uniform(8, bytes_per_pair=50_000)  # < one circuit's 112.5 kB per slot
    r = run_fluid(sched(8, 7), d, cycles=2)
    assert r.delivered_per_cycle[0] == pytest.approx(d.sum())
    assert r.delivered_per_cycle[1] == 0
    assert r.conservation_error() == 0
    assert (r.summary[["queued_local", "queued_nonlocal"]].to_numpy() == 0).all()
