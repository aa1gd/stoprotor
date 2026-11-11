"""PLAN step 3.4: Opera bulk transport (RotorLB in packet mode, opera-sim's RlbMaster port;
docs/design/opera-bulk.md). Small cases only: 24-rack Opera (u = 6, 100 us slices) and the
authors' 16-rack RotorNet crossover layout."""

import shutil

import numpy as np
import pandas as pd
import pytest

from rotortools import opera as op
from rotortools import topology as tp
from rotortools.workloads import read_htsim, write_htsim

needs_sst = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")

N, U, HPR, SLICE_NS, R_NS = 24, 6, 6, 100_000, 10_000
GOODPUT = 10e9 * 1436 / 1500                         # RLB packet: 1436 B payload + 64 B header
DUTY = (U * SLICE_NS - R_NS) / (U * SLICE_NS)        # usable circuit time per dwell


@pytest.fixture(scope="module")
def opera24(tmp_path_factory):
    lay = op.opera_layout(N, U, seed=2, n_runs=1)
    return op.to_schedule(lay, SLICE_NS, R_NS), op.write_routes(lay, tmp_path_factory.mktemp("routes"))


def run(net, flows, stop, **kw):
    from rotortools.packet import run_packet
    sch, routes = net
    return run_packet(sch, routes, flows, SLICE_NS, N, stop, rlb=True, **kw)


def rlb_totals(r):
    keys = ("rlb_in", "rlb_rx", "rlb_sent", "rlb_stored", "rlb_nacks", "rlb_expired", "rlb_queued", "rlb_committed",
            "bulk_drops", "flows_done")
    return {k: int(r.racks[k].astype(int).sum()) for k in keys}


def assert_conserved(t, done):
    """Every RLB packet is in exactly one place: delivered, queued at a host (local or stored
    two-hop), committed to a circuit but not yet sent, or in flight. Two independent views of
    'in flight' must agree: from the queue state, and from the send/arrive/requeue event counts
    (requeued = NACKed at the ToR, or expired in the host NIC before it could make its circuit)."""
    inflight_from_queues = t["rlb_in"] - t["rlb_rx"] - t["rlb_queued"] - t["rlb_committed"]
    inflight_from_events = (t["rlb_sent"] - t["rlb_rx"] - t["rlb_stored"] - t["rlb_nacks"]
                            - t["rlb_expired"])
    assert inflight_from_queues == inflight_from_events >= 0
    assert t["bulk_drops"] == 0
    if done:
        assert t["rlb_rx"] == t["rlb_in"] and t["rlb_queued"] == t["rlb_committed"] == 0
        assert inflight_from_events == 0


# --------------------------------------------------------------------------- no SST needed
def test_flow_file_bulk_tag_round_trips(tmp_path):
    flows = pd.DataFrame({"src": [0, 7], "dst": [9, 1], "size_bytes": [100_000, 20_000_000],
                          "start_ns": [5, 0], "bulk": [True, False]})
    write_htsim(flows, tmp_path / "f.htsim")
    assert (tmp_path / "f.htsim").read_text().splitlines() == ["7 1 20000000 0 lowlat", "0 9 100000 5 bulk"]
    write_htsim(flows.drop(columns="bulk"), tmp_path / "g.htsim")     # opera-sim's 4 columns
    assert read_htsim(tmp_path / "g.htsim").shape == (2, 4)


# --------------------------------------------------------------------------- SST
@needs_sst
def test_lone_bulk_flow_runs_near_line_rate(opera24):
    """PLAN 3.4: a lone 100 MB bulk flow. Its steady-state rate (marginal rate between a 100 MB and
    a 200 MB run, which removes the ~2-cycle pipeline fill of two-hop data) is at least 90% of the
    rate available to one host: goodput x circuit duty x (N - 1)/N (one of the N matchings per
    cycle connects the rack to itself and is idle). Measured: 95% (91% without the (N-1)/N)."""
    fct = {}
    for size in (100_000_000, 200_000_000):
        flows = pd.DataFrame({"src": [8], "dst": [100], "size_bytes": [size], "start_ns": [10_000]})
        r = run(opera24, flows, f"{size // 1_000_000 + 30}ms")
        t = rlb_totals(r)
        assert len(r.fct) == 1 and r.switch_drops == 0
        assert_conserved(t, done=True)
        assert t["rlb_stored"] > 0.9 * t["rlb_in"], "almost everything goes two-hop (1 direct circuit in N)"
        fct[size] = r.fct.fct_ms.iloc[0] * 1e-3
    marginal = 100e6 * 8 / (fct[200_000_000] - fct[100_000_000])
    available = GOODPUT * DUTY * (N - 1) / N
    assert marginal >= 0.9 * available, f"{marginal / 1e9:.2f} Gb/s vs {available / 1e9:.2f}"
    assert 100e6 * 8 / fct[100_000_000] >= 0.8 * available     # end to end, fill included


@needs_sst
def test_bulk_permutation_with_lowlat_background_conserves_bytes(opera24):
    """Byte conservation (PLAN 3.4), mid-run and at the end: a permutation of 5 MB flows tagged
    bulk (application tagging: under the 15 MB cutoff) plus 1 MB low-latency NDP flows from the
    same hosts, which take priority and may push bulk packets past their circuit (-> RLB NACK, or
    expiry in the host NIC). Regression: before NIC expiry, this burst set off a self-sustaining
    NACK storm (177k NACKs, bulk FCT 9.6 -> 21 ms); now bulk FCT is within 15% of bulk alone."""
    rng = np.random.default_rng(3)
    perm = rng.permutation(N)
    while np.any(perm == np.arange(N)):
        perm = rng.permutation(N)
    bulk = pd.DataFrame({"src": np.arange(N) * HPR, "dst": perm * HPR + 1, "size_bytes": 5_000_000,
                         "start_ns": 10_000, "bulk": True})
    ll = pd.DataFrame({"src": np.arange(N) * HPR, "dst": np.roll(np.arange(N), 5) * HPR + 2,
                       "size_bytes": 1_000_000, "start_ns": 20_000 + 50_000 * np.arange(N), "bulk": False})
    flows = pd.concat([bulk, ll], ignore_index=True)
    mid = run(opera24, flows, "3ms")
    t = rlb_totals(mid)
    assert 0 < t["rlb_rx"] < t["rlb_in"], "stopped mid-run"
    assert_conserved(t, done=False)
    end = run(opera24, flows, "60ms")
    t = rlb_totals(end)
    assert len(end.fct) == len(flows) and end.switch_drops == 0
    assert int(end.racks.no_route.astype(int).sum()) == 0
    assert_conserved(t, done=True)
    assert t["rlb_in"] == N * int(np.ceil(5_000_000 / 1436)), "tagged 5 MB flows went to RotorLB"
    # Two-hop RotorLB vs one-hop only: a flow's direct circuit gives it one host share (1/u of the
    # NIC) for one dwell per cycle, i.e. GOODPUT/u x DUTY x u/N on average.
    one_hop = GOODPUT / U * DUTY * U / N
    rates = (end.fct.bytes * 8 / (end.fct.fct_ms * 1e-3))[end.fct.bytes == 5_000_000]
    assert rates.min() > 5 * one_hop
    assert t["rlb_nacks"] < 0.01 * t["rlb_sent"], "no NACK storm"
    alone = run(opera24, bulk, "60ms")
    assert end.fct[end.fct.bytes == 5_000_000].fct_ms.max() < 1.15 * alone.fct.fct_ms.max()


@needs_sst
def test_rotornet_mode_all_bulk_runs():
    """PLAN 3.4: the non-hybrid RotorNet mode runs: the authors' 16-rack crossover matchings, all
    4 switches reconfiguring together (200 us slots, 20 us reconfiguration, RotorNet Sec 7),
    every flow bulk (cutoff 0), no low-latency routes. The master decides for all switches
    each slot."""
    from rotortools.packet import run_packet
    lay = tp.crossover16_layout()
    sch = tp.to_schedule(lay, 200_000, 20_000)
    n = lay.n_racks
    flows = pd.DataFrame({"src": np.arange(n) * HPR, "dst": (np.arange(n) + 1) % n * HPR + 1,
                          "size_bytes": 10_000_000, "start_ns": 10_000})
    r = run_packet(sch, None, flows, 200_000, 4, "60ms", rlb=True, lowlat_cutoff=0)
    t = rlb_totals(r)
    assert len(r.fct) == n and r.switch_drops == 0
    assert_conserved(t, done=True)
    assert int(r.racks.pkts_tx.astype(int).sum()) == 0, "nothing went through the low-latency path"
    assert "rlbmaster: rounds=300 " in r.stdout                    # one round per 200 us slot
    rates = r.fct.bytes * 8 / (r.fct.fct_ms * 1e-3)
    fill = tp.fill_factor(n, 4)
    assert rates.min() > 0.5 * GOODPUT * 0.9 * fill               # RotorLB's factor-of-two floor
