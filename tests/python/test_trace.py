"""PLAN step 1.5: trace output. Schema validity plus internal consistency of the replay."""

import copy
import shutil

import jsonschema
import numpy as np
import pytest

from rotortools import demand as dm
from rotortools import topology as tp
from rotortools.fluid import run_fluid
from rotortools.trace import build_trace, make_trace, validate

pytestmark = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")

SLOT, RECONF = 100_000, 10_000
C = 10e9 / 8 * (SLOT - RECONF) * 1e-9


@pytest.fixture(scope="module")
def traced_8rack():
    """8 racks / 4 switches (one idle padding slot), RotorLB, finite permutation-plus-random
    demand so queues fill, indirect, and drain within the run."""
    sched = tp.to_schedule(tp.rotornet_layout(8, 4), SLOT, RECONF)
    d = dm.permutation(8, 1, 3 * C) + dm.random_binary(8, 12, 7, 1.5 * C)
    res = run_fluid(sched, d, cycles=4, bulk="rotorlb", trace=True)
    return res, sched, d, build_trace(res, sched, "test", d)


def test_8_rack_trace_validates_against_schema(traced_8rack):
    """PLAN 1.5 acceptance."""
    *_, tr = traced_8rack
    validate(tr)
    assert tr["format"] == "rotorsim-trace" and tr["version"] == 1
    assert len(tr["steps"]) == 4 * 2  # cycles x N_m


def test_schema_rejects_malformed_traces(traced_8rack):
    *_, tr = traced_8rack
    bad = copy.deepcopy(tr)
    bad["steps"][0]["switches"][0]["state"] = "SPINNING"
    with pytest.raises(jsonschema.ValidationError):
        validate(bad)
    bad = copy.deepcopy(tr)
    bad["steps"][0]["transfers"].append({"switch": 0, "from": 0, "to": 1, "kind": "teleport", "bytes": 1})
    with pytest.raises(jsonschema.ValidationError):
        validate(bad)


def test_switch_states_follow_the_schedule(traced_8rack):
    _, sched, _, tr = traced_8rack
    n_m = tr["meta"]["n_m"]
    for st in tr["steps"]:
        assert [s["id"] for s in st["switches"]] == list(range(4))
        for s in st["switches"]:
            assert s["matching"] == st["index"] % n_m
            peer = sched.switches[s["id"]].matchings[s["matching"]]
            assert s["pairs"] == [[a, b] for a, b in enumerate(peer) if b > a]


def test_queues_are_continuous_between_steps(traced_8rack):
    *_, tr = traced_8rack
    for prev, nxt in zip(tr["steps"], tr["steps"][1:]):
        for e, s in zip(prev["queues"]["end"], nxt["queues"]["start"]):
            np.testing.assert_allclose(e["L"], s["L"], atol=1e-6)
            # two-hop data held at the end of a slot becomes forwardable (N) next slot
            np.testing.assert_allclose(np.add(e["N"], e["H"]), s["N"], atol=1e-6)
            assert not np.any(s["H"])


def test_per_step_queue_changes_equal_transfers(traced_8rack):
    """Within a slot: L drops by what was sent direct + new-indirect; N drops by what was
    sent on its second hop; H grows by what arrived indirect."""
    *_, tr = traced_8rack
    n = tr["meta"]["n_racks"]
    for st in tr["steps"]:
        for r in range(n):
            start, end = st["queues"]["start"][r], st["queues"]["end"][r]
            sent_L = np.zeros(n)
            served_N = np.zeros((n, n))
            got_H = np.zeros((n, n))
            for t in st["transfers"]:
                if t["from"] == r and t["kind"] == "direct":
                    sent_L[t["to"]] += t["bytes"]
                if t["from"] == r and t["kind"] == "indirect":
                    for dst, b in t["parts"]:
                        sent_L[dst] += b
                if t["from"] == r and t["kind"] == "second_hop":
                    for src, b in t["parts"]:
                        served_N[src, t["to"]] += b
                if t["to"] == r and t["kind"] == "indirect":
                    for dst, b in t["parts"]:
                        got_H[t["from"], dst] += b
            np.testing.assert_allclose(np.subtract(start["L"], end["L"]), sent_L, atol=1e-6)
            np.testing.assert_allclose(np.subtract(start["N"], end["N"]), served_N, atol=1e-6)
            np.testing.assert_allclose(end["H"], got_H, atol=1e-6)


def test_delivered_matches_simulator_and_bytes_are_conserved(traced_8rack):
    res, _, d, tr = traced_8rack
    n_m = tr["meta"]["n_m"]
    per_cycle = [sum(sum(st["delivered"]) for st in tr["steps"][c * n_m:(c + 1) * n_m])
                 for c in range(res.cycles)]
    np.testing.assert_allclose(per_cycle, res.delivered_per_cycle, rtol=1e-12)
    last = tr["steps"][-1]["queues"]["end"]
    queued = sum(np.sum(q["L"]) + np.sum(q["N"]) + np.sum(q["H"]) for q in last)
    assert sum(per_cycle) + queued == pytest.approx(d.sum(), rel=1e-12)
    assert sum(per_cycle) > 0 and any(t["kind"] == "indirect" for st in tr["steps"] for t in st["transfers"])


def test_offers_and_accepts_are_recorded(traced_8rack):
    *_, tr = traced_8rack
    st = tr["steps"][0]
    offers = [x for x in st["rlb"] if x["kind"] == "offer"]
    accepts = [x for x in st["rlb"] if x["kind"] == "accept"]
    circuits = sum(len(s["pairs"]) for s in st["switches"])
    assert len(offers) == len(accepts) == 2 * circuits  # one each way per circuit
    assert all(len(o["L"]) == 8 and o["capacity"] >= 0 for o in offers)


def test_direct_only_trace_has_no_indirection():
    tr = make_trace(8, 7, "uniform", "direct", cycles=1, amount_slots=0.5)
    validate(tr)
    kinds = {t["kind"] for st in tr["steps"] for t in st["transfers"]}
    assert kinds == {"direct"}
    assert all(not st["rlb"] for st in tr["steps"])


def test_crossover16_trace_validates():
    tr = make_trace(None, None, "permutation:3", "rotorlb", cycles=1, crossover16=True)
    validate(tr)
    assert tr["meta"]["n_racks"] == 16 and len(tr["steps"]) == 4
