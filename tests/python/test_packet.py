"""PLAN step 3.2: packet mode (links, queues, priority, slice-aware source routing)."""

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from rotortools import opera as op
from rotortools import workloads as wl

pytestmark = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")
OPERA_FILE = Path("/opt/opera-sim/topologies/dynexp_N=108_k=12_1path.txt")
SLICE, RECONF, HPR = 100_000, 10_000, 6
HDR = 64                            # NDP header on every data packet (opera-sim ACKSIZE)
SER_MS = (1500 + HDR) * 8 / 10e9 * 1e3   # one full NDP packet (1500 B payload) at 10 Gb/s
PROP_MS = 500e-6                    # 500 ns per ToR-to-ToR hop (Opera Sec 5)


def wire_ms(payload):
    return (payload + HDR) * 8 / 10e9 * 1e3


@pytest.fixture(scope="module")
def opera24(tmp_path_factory):
    lay = op.opera_layout(24, 6, seed=2, n_runs=1)
    return lay, op.to_schedule(lay, SLICE, RECONF), op.write_routes(lay, tmp_path_factory.mktemp("routes24"))


def test_routes_are_valid_shortest_paths_avoiding_the_reconfiguring_switch(opera24):
    lay, _, _ = opera24
    routes = op.routes_bfs(lay)
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import shortest_path
    for k, table in enumerate(routes):
        dist = shortest_path(csr_matrix(lay.slice_adjacency(k)), unweighted=True)
        for (s, d), path in table.items():
            assert lay.reconfiguring_after(k) not in path
            x = s
            for sw in path:                         # walk the circuits of slice k
                x = lay.per_switch[sw][lay.matching_index(sw, k)][x]
                assert x >= 0
            assert x == d and len(path) == dist[s, d]


def test_single_packet_latency_is_analytic(opera24):
    """PLAN 3.2 acceptance: latency = hops x (serialization + propagation), plus the two
    host <-> ToR serializations: (hops + 2) * ser(1500 + 64 B) + hops * 0.5 us."""
    from rotortools.packet import run_packet
    _, sch, rd = opera24
    rng = np.random.default_rng(7)
    n = 40
    src = rng.integers(0, 24 * HPR, n)
    dst = (src + HPR * rng.integers(1, 24, n)) % (24 * HPR)          # always another rack
    start = np.sort(rng.integers(0, 4_700_000, n)) // 50_000 * 50_000 + 20_000  # 1 packet in flight at a time
    flows = pd.DataFrame({"src": src, "dst": dst, "size_bytes": 1500, "start_ns": start})
    r = run_packet(sch, rd, flows, SLICE, 24, stop="5ms")
    assert len(r.fct) == n and r.switch_drops == 0
    expected = (r.fct.hops + 2) * SER_MS + r.fct.hops * PROP_MS
    np.testing.assert_allclose(r.fct.fct_ms, expected, atol=1e-9)
    assert set(r.fct.hops) >= {1, 2, 3}


def test_no_packet_ever_enters_a_reconfiguring_rotor(opera24):
    """PLAN 3.2 acceptance: Poisson low-latency traffic over two full cycles (every slice and
    every reconfiguration); large queues so only rotor behavior is tested."""
    from rotortools.packet import run_packet
    _, sch, rd = opera24
    ws = wl.load_workload("websearch")
    flows = wl.generate_flows(ws, 24, HPR, load=0.05, duration_s=0.0045, seed=3)
    flows = flows[flows.size_bytes < 2_000_000]                      # keep the run small
    from rotortools.packet import CONFIG  # noqa: F401  (import check)
    r = run_packet(sch, rd, flows, SLICE, 24, stop="15ms", queue_lowlat=1e12)
    assert r.switch_drops == 0, "a packet hit a non-ACTIVE rotor"
    assert (r.racks.misrouted.astype(int) == 0).all() and (r.racks.no_route.astype(int) == 0).all()
    assert len(r.fct) == len(flows), "every flow completes"
    # store-and-forward pipeline lower bound: every NDP packet carries min(flow, 1500) B + 64 B;
    # all of them cross the host NIC, then the last crosses (hops + 1) more links
    payload = np.minimum(r.fct.bytes, 1500)
    npkts = np.ceil(r.fct.bytes / payload)
    min_fct = (npkts + r.fct.hops + 1) * wire_ms(payload) + r.fct.hops * PROP_MS
    assert (r.fct.fct_ms >= min_fct - 1e-9).all()


@pytest.mark.skipif(not OPERA_FILE.exists(), reason="needs opera-sim")
def test_authors_routes_import_and_run(tmp_path):
    lay, _ = op.load_opera_sim(OPERA_FILE)
    routes = op.routes_from_opera_sim(OPERA_FILE)
    # the authors' paths are shortest paths in our slice graphs and avoid the reconfiguring switch
    for k in (0, 1, 50, 107):
        for (s, d), path in list(routes[k].items())[::97]:
            assert lay.reconfiguring_after(k) not in path
            x = s
            for sw in path:
                x = lay.per_switch[sw][lay.matching_index(sw, k)][x]
            assert x == d
    rd = op._write_route_files(routes, 108, tmp_path / "routes")
    from rotortools.packet import run_packet
    sch = op.to_schedule(lay, 60_500, 10_000)
    flows = pd.DataFrame({"src": [0, 100, 300, 600], "dst": [647, 5, 20, 1], "size_bytes": 1500,
                          "start_ns": [1000, 700_000, 3_000_000, 6_400_000]})
    r = run_packet(sch, rd, flows, 60_500, 108, stop="7ms")
    assert len(r.fct) == 4 and r.switch_drops == 0
    np.testing.assert_allclose(r.fct.fct_ms, (r.fct.hops + 2) * SER_MS + r.fct.hops * PROP_MS, atol=1e-9)
