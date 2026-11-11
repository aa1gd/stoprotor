"""PLAN 4.1 stage B: packet traces for the visualizer (rotortools.trace.build_packet_trace).

One small traced Opera run (8 racks, u = 4, 100 us slices) with an incast that forces NDP trims,
two plain low-latency flows, and two bulk flows (one by the size classifier, one by an application
tag). The trace must describe the run exactly: tracing never changes the simulation, every hop
follows a circuit that is up, packets are conserved per rack, and the counts match the
simulator's own counters."""

import shutil
from collections import defaultdict

import numpy as np
import pandas as pd
import pytest

from rotortools import opera as op

needs_sst = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")

H, SLICE_NS, R_NS, CUTOFF, STEPS = 6, 100_000, 10_000, 1_000_000, 300


def workload() -> pd.DataFrame:
    inc = pd.DataFrame({"src": [r * H for r in range(1, 7)], "dst": 1, "size_bytes": 150_000,
                        "start_ns": 10_000, "bulk": False})                  # 6-to-1 incast: trims
    other = pd.DataFrame({"src": [0, 2 * H + 3, 4 * H + 2], "dst": [5 * H + 1, 6 * H + 4, 3 * H + 5],
                          "size_bytes": [300_000, 3_000_000, 600_000], "start_ns": [20_000, 5_000, 30_000],
                          "bulk": [False, True, True]})
    f = pd.concat([inc, other], ignore_index=True)
    return f


@pytest.fixture(scope="module")
def run():
    from rotortools.packet import run_packet
    from rotortools.trace import make_opera_packet_trace
    lay = op.opera_layout(8, 4, seed=1)
    flows = workload()
    # write_htsim writes the bulk/lowlat tag for every flow when the 'bulk' column is given
    tr, res = make_opera_packet_trace(lay, flows, SLICE_NS, R_NS, STEPS, lowlat_cutoff=CUTOFF)
    import tempfile
    from pathlib import Path
    routes = op.write_routes(lay, Path(tempfile.mkdtemp()))
    plain = run_packet(op.to_schedule(lay, SLICE_NS, R_NS), routes, flows, SLICE_NS, lay.n_slices,
                       f"{STEPS * SLICE_NS + 1_000}ns", rlb=True, lowlat_cutoff=CUTOFF)   # same stop as traced
    return lay, tr, res, plain


@needs_sst
def test_tracing_does_not_change_the_simulation(run):
    _, tr, res, plain = run
    assert res.fct.equals(plain.fct)
    assert res.racks.equals(plain.racks)
    assert len(res.fct) == len(workload()), "every flow finishes inside the traced window"


@needs_sst
def test_trace_validates_and_flows_carry_the_classifier_decision(run):
    from rotortools.trace import validate
    _, tr, res, _ = run
    validate(tr)
    fl = pd.DataFrame(tr["flows"])
    assert tr["meta"]["mode"] == "packet" and tr["meta"]["lowlat_cutoff"] == CUTOFF
    assert set(fl[fl["class"] == "bulk"].bytes) == {3_000_000, 600_000}
    assert (fl["by"] == "tag").all(), "write_htsim tags every flow when the bulk column is given"
    # end_ns = start + FCT from the simulator's own FCT files
    fct = res.fct.assign(end_ns=(res.fct.start_ms + res.fct.fct_ms) * 1e6)
    for f in tr["flows"]:
        row = fct[(fct.src == f["src_host"]) & (fct.dst == f["dst_host"]) & (fct.bytes == f["bytes"])]
        assert len(row) == 1 and abs(row.end_ns.iloc[0] - f["end_ns"]) < 1


@needs_sst
def test_every_hop_uses_a_circuit_up_in_its_slice(run):
    _, tr, _, _ = run
    for st in tr["steps"]:
        up = {(sw["id"], min(a, b), max(a, b)) for sw in st["switches"] for a, b in sw["pairs"]}
        for x in st["transfers"]:
            assert (x["switch"], min(x["from"], x["to"]), max(x["from"], x["to"])) in up, (st["index"], x)
            assert st["t_start_ns"] <= x["t_first_ns"] <= x["t_last_ns"] < st["t_end_ns"]
        assert not st["drops"], "no packet reaches a reconfiguring switch"


@needs_sst
def test_lowlat_packets_are_conserved_per_rack(run):
    """For every low-latency flow and every relay rack: data packets in - data packets out =
    packets trimmed there (a trimmed packet leaves as a header). At the destination rack, data in
    = the flow's packets + retransmissions that arrived, minus trims at the downlink."""
    _, tr, _, _ = run
    flows = {f["id"]: f for f in tr["flows"]}
    d_in, d_out, trims = defaultdict(int), defaultdict(int), defaultdict(int)
    for st in tr["steps"]:
        for x in st["transfers"]:
            if x["kind"] == "lowlat":
                d_out[(x["flow"], x["from"])] += x["packets"]
                d_in[(x["flow"], x["to"])] += x["packets"]
        for e in st["events"]:
            if e["type"] == "trim":
                trims[(e["flow"], e["rack"], e.get("where", "").startswith("uplink"))] += e["count"]
    n_trims = sum(trims.values())
    assert n_trims > 0, "the incast trims packets"
    for fid, f in flows.items():
        if f["class"] != "lowlat":
            continue
        npk = -(-f["bytes"] // 1500)
        for r in range(tr["meta"]["n_racks"]):
            if r in (f["src"], f["dst"]):
                continue
            assert d_in[(fid, r)] - d_out[(fid, r)] == trims[(fid, r, True)], (fid, r)
        sent = d_out[(fid, f["src"])]
        rtx = sum(e["count"] for st in tr["steps"] for e in st["events"] if e["type"] == "rtx" and e["flow"] == fid)
        # every packet enters the source ToR once, plus once per retransmission; one trimmed in the
        # source's own uplink queue leaves as a header
        assert sent + trims[(fid, f["src"], True)] == npk + rtx, f"flow {fid}"
        relay_trims = sum(c for (g, r, _up), c in trims.items() if g == fid and r not in (f["src"], f["dst"]))
        assert d_in[(fid, f["dst"])] == sent - relay_trims, f"flow {fid}"


@needs_sst
def test_trims_nacks_and_retransmissions_match_the_counters(run):
    _, tr, res, _ = run
    ev = defaultdict(int)
    for st in tr["steps"]:
        for e in st["events"]:
            ev[e["type"]] += e["count"]
    tot = res.racks.drop(columns="rack").astype(int).sum()
    assert ev["trim"] == tot.trims and ev["nack"] == tot.nacks
    assert ev["rtx"] == tot.rtx_nack + tot.rtx_rto + tot.bounce_rx
    assert ev["done"] == tot.flows_done == len(workload())
    assert ev["rlb_store"] == tot.rlb_stored and ev["rlb_nack"] == tot.rlb_nacks and ev["rlb_exp"] == tot.rlb_expired


@needs_sst
def test_bulk_hops_and_deliveries_match_rotorlb(run):
    """Bulk keeps RotorNet's kinds: every RotorLB packet that leaves a ToR is a direct, indirect
    (to an intermediate rack, then stored) or second_hop transfer; stored = indirect; delivered to
    the final rack = direct + second_hop = rlb_rx packets."""
    _, tr, res, _ = run
    tot = res.racks.drop(columns="rack").astype(int).sum()
    pk = defaultdict(int)
    by = defaultdict(float)
    for st in tr["steps"]:
        for x in st["transfers"]:
            if x["kind"] in ("direct", "indirect", "second_hop"):
                pk[x["kind"]] += x["packets"]
                by[x["kind"]] += x["bytes"]
                if x["kind"] != "direct":
                    assert sum(b for _, b in x["parts"]) == x["bytes"]
    assert pk["direct"] + pk["indirect"] + pk["second_hop"] == tot.rlb_sent - tot.rlb_nacks - tot.rlb_expired
    assert pk["indirect"] == tot.rlb_stored > 0 and pk["direct"] + pk["second_hop"] == tot.rlb_rx
    assert by["direct"] + by["second_hop"] == tot.rlb_rx * 1436


@needs_sst
def test_delivered_and_queue_snapshots(run):
    """delivered = payload reaching its final rack; queues start and end empty; a slice's end
    snapshot is the next slice's start."""
    _, tr, _, _ = run
    steps = tr["steps"]
    total = sum(sum(st["delivered"]) for st in steps)
    lowlat = sum(x["bytes"] for st in steps for x in st["transfers"]
                 if x["kind"] == "lowlat" and x["to"] == next(f for f in tr["flows"] if f["id"] == x["flow"])["dst"])
    bulk = sum(x["bytes"] for st in steps for x in st["transfers"] if x["kind"] in ("direct", "second_hop"))
    assert total == pytest.approx(lowlat + bulk)
    def empty(snap):
        return all(not np.any(q["up"]) and not any(q["nic"]) and not any(q["down"]) and not any(q["ll"])
                   and not any(q["rl"]) and not any(q["rn"]) for q in snap)
    assert steps[0]["pkt_queues"]["start"] == [], "nothing queued at t = 0 (empty racks are left out)"
    assert all(not empty([q]) for st in steps for q in st["pkt_queues"]["start"]), "only non-empty racks are kept"
    assert empty(steps[-1]["pkt_queues"]["end"])
    assert any(not empty(st["pkt_queues"]["start"]) for st in steps)
    for a, b in zip(steps, steps[1:]):
        assert a["pkt_queues"]["end"] == b["pkt_queues"]["start"]
