"""Tests for rotortools.lp (Fig 8a baselines)."""

import numpy as np
import pytest

from rotortools import demand as dm
from rotortools.lp import packet_switch_bw, rotornet_lp_bw

N, NS, NM = 16, 4, 4
CIRCUIT = 1 / NS


def test_packet_switch_uniform_and_permutation_saturate_all_ports():
    assert packet_switch_bw(dm.uniform(N)) == N
    assert packet_switch_bw(dm.permutation(N, 3)) == N


def test_packet_switch_single_flow_and_hotspot():
    d = np.zeros((N, N)); d[0, 1] = 1
    assert packet_switch_bw(d) == 1
    d = np.zeros((N, N)); d[1:, 0] = 1          # incast: everyone -> rack 0
    assert packet_switch_bw(d) == 1


def test_rotornet_lp_uniform_equals_fill_factor():
    """Uniform demand: every arc carries its own pair's traffic -> 240 * 1/4 per cycle / 4 = 15."""
    assert rotornet_lp_bw(dm.uniform(N), CIRCUIT, NM) == pytest.approx(15.0)


def test_rotornet_lp_single_flow_uses_all_paths():
    """One flow can use its direct arc plus 14 two-hop paths, but the source's 15 out-arcs cap it:
    15 * 1/4 per cycle / 4 = 0.9375 units per slot, vs 1/16 for one-hop."""
    d = np.zeros((N, N)); d[0, 1] = 1
    assert rotornet_lp_bw(d, CIRCUIT, NM) == pytest.approx(15 / 16)


def test_rotornet_lp_permutation_is_at_least_half_of_ideal():
    """Two-hop VLB on a permutation achieves half (Sec 3.3); the LP can do at least that."""
    bw = rotornet_lp_bw(dm.permutation(N, 1), CIRCUIT, NM) / packet_switch_bw(dm.permutation(N, 1))
    assert 0.5 * 15 / 16 - 1e-9 <= bw <= 15 / 16 + 1e-9
