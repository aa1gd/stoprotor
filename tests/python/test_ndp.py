"""PLAN step 3.3: NDP for low-latency traffic (Opera Sec 4.2.1; ported from opera-sim ndp.cpp)."""

import shutil

import numpy as np
import pandas as pd
import pytest

from rotortools import opera as op

pytestmark = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")
HDR, RATE, PROP_MS = 64, 10e9, 500e-6


def wire_ms(payload):
    return (payload + HDR) * 8 / RATE * 1e3


@pytest.fixture(scope="module")
def net(tmp_path_factory):
    lay = op.opera_layout(24, 6, seed=2, n_runs=1)
    return op.to_schedule(lay, 100_000, 10_000), op.write_routes(lay, tmp_path_factory.mktemp("r"))


def totals(r):
    return {k: r.racks[k].astype(int).sum() for k in
            ("trims", "bounces", "rtx_nack", "rto_events", "header_drops", "pulls", "misrouted", "no_route")}


@pytest.mark.parametrize("n_senders", [20, 60])
def test_incast_delivers_everything_without_rto(net, n_senders):
    """PLAN 3.3 acceptance: static incast, all bytes delivered, zero RTO-style stalls.
    n senders x 100 KB into one host at the same instant; NDP trims at the receiver's downlink,
    NACKs, bounces when the header queue is full, and pulls at line rate."""
    from rotortools.packet import run_packet
    sch, rd = net
    src = [h for h in range(6, 24 * 6) if h % 6 != 0][:n_senders]
    flows = pd.DataFrame({"src": src, "dst": 0, "size_bytes": 100_000, "start_ns": 10_000})
    r = run_packet(sch, rd, flows, 100_000, 24, "40ms")
    t = totals(r)
    assert len(r.fct) == n_senders, "every flow completes"
    assert t["rto_events"] == 0 and t["header_drops"] == 0
    assert t["trims"] > 0 and t["rtx_nack"] > 0, "incast must actually exercise trimming + NACKs"
    assert r.switch_drops == 0 and t["misrouted"] == 0 and t["no_route"] == 0
    ideal = n_senders * np.ceil(100_000 / 1500) * wire_ms(1500)   # receiver link saturated
    assert r.fct.fct_ms.max() < ideal / 0.95, "within 5% of the receiver's line rate"


def test_small_flows_match_the_analytic_minimum(net):
    """PLAN 3.3 acceptance: an isolated flow that fits in the first window is pure pipeline:
    FCT = (packets + hops + 1) x ser(packet) + hops x prop, with packet = min(flow, 1500) + 64 B."""
    from rotortools.packet import run_packet
    sch, rd = net
    sizes = [100, 1500, 4000, 15_000, 29_000]      # 1..20 packets (first window = 20 x 1500 B)
    flows = pd.DataFrame({"src": [3, 20, 41, 77, 130], "dst": [70, 90, 3, 140, 9], "size_bytes": sizes,
                          "start_ns": [10_000, 300_000, 700_000, 1_100_000, 1_500_000]})
    r = run_packet(sch, rd, flows, 100_000, 24, "3ms")
    assert len(r.fct) == len(sizes) and totals(r)["rto_events"] == 0
    payload = np.minimum(r.fct.bytes, 1500)
    npkts = np.ceil(r.fct.bytes / payload)
    expected = (npkts + r.fct.hops + 1) * wire_ms(payload) + r.fct.hops * PROP_MS
    np.testing.assert_allclose(r.fct.fct_ms, expected, atol=1e-9)


def test_long_flow_is_pull_clocked_near_line_rate(net):
    """Beyond the first window every packet is sent on a pull paced at one MTU time, so a lone
    long flow runs at ~line rate (the pull loop adds about one RTT once)."""
    from rotortools.packet import run_packet
    sch, rd = net
    flows = pd.DataFrame({"src": [8], "dst": [100], "size_bytes": [3_000_000], "start_ns": [10_000]})
    r = run_packet(sch, rd, flows, 100_000, 24, "10ms")
    npkts = np.ceil(3_000_000 / 1500)
    line = npkts * wire_ms(1500)
    assert len(r.fct) == 1 and totals(r)["rto_events"] == 0
    assert line <= r.fct.fct_ms.iloc[0] < line * 1.05



def all_to_all(net, hosts_per_rack, **kw):
    from rotortools.packet import run_packet
    sch, rd = net
    hosts = [r * 6 + i for r in range(24) for i in range(hosts_per_rack)]
    pairs = [(s, d) for s in hosts for d in hosts if s // 6 != d // 6]
    flows = pd.DataFrame({"src": [s for s, _ in pairs], "dst": [d for _, d in pairs],
                          "size_bytes": 50_000, "start_ns": 10_000})
    r = run_packet(sch, rd, flows, 100_000, 24, "40ms", **kw)
    t = totals(r)
    assert len(r.fct) == len(pairs), "every flow completes"
    assert r.fct.bytes.sum() == 50_000 * len(pairs), "all bytes delivered"
    assert t["trims"] > 0, "all-to-all must actually exercise trimming"
    assert r.switch_drops == 0 and t["misrouted"] == 0 and t["no_route"] == 0
    return r, t


def test_all_to_all_without_rto_when_the_header_queue_holds_the_burst(net):
    """PLAN 3.3 acceptance (static all-to-all): 2 hosts in each of 24 racks start a 50 KB flow
    to each of the 46 hosts in other racks at the same instant (2208 flows; trims in the core
    and at the receivers). With a 48 KB header/control queue per port, nothing is lost:
    all bytes delivered, 0 header drops, 0 RTO stalls."""
    r, t = all_to_all(net, 2, queue_high=48_000)
    assert t["header_drops"] == 0 and t["rto_events"] == 0


def test_all_to_all_with_paper_queues_recovers_lost_control_packets(net):
    """Same burst (1 host per rack, 552 flows) with opera-sim's 12 KB header queue: when it
    overflows, ACK/NACK/PULL packets are lost (opera-sim bounces them to the receiver, which
    drops them; with its RTO compiled out such flows never finish). Our 1 ms RTO recovers them:
    all bytes delivered; the RTO fires for under 10% of flows. See docs/deviations.md #12."""
    r, t = all_to_all(net, 1)
    assert t["header_drops"] > 0
    assert 0 < t["rto_events"] < 0.1 * len(r.fct)
