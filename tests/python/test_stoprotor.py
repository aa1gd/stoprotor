"""StopRotor (PLAN 5.1-5.6): small-scale SST checks of the controller, holds, the four policies,
live-map routing and the hop-count accounting. 24-rack Opera (u = 6) and 8-rack Opera (u = 4),
100 us slices; a few seconds per run. Policy logic itself is unit-tested in C++
(tests/rotorsim/unit/test_stop_core.cc)."""

import shutil

import numpy as np
import pandas as pd
import pytest

from rotortools import opera as op
from rotortools import stopgraph as sg
from rotortools.workloads import elephant_flows, shuffle_flows

needs_sst = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")

SLICE_NS, R_NS, HPR = 100_000, 10_000, 6


def make_net(n, u, seed, tmp):
    lay = op.opera_layout(n, u, seed=seed, n_runs=1)
    return lay, op.to_schedule(lay, SLICE_NS, R_NS), op.write_routes(lay, tmp)


@pytest.fixture(scope="module")
def net24(tmp_path_factory):
    return make_net(24, 6, 2, tmp_path_factory.mktemp("r24"))


@pytest.fixture(scope="module")
def net8(tmp_path_factory):
    return make_net(8, 4, 2, tmp_path_factory.mktemp("r8"))


def mixed_flows(n=24):
    """Bulk permutation (20 MB) plus low-latency 100 KB flows spread over 2.4 ms."""
    rng = np.random.default_rng(3)
    perm = rng.permutation(n)
    while np.any(perm == np.arange(n)):
        perm = rng.permutation(n)
    bulk = pd.DataFrame({"src": np.arange(n) * HPR, "dst": perm * HPR + 1, "size_bytes": 20_000_000,
                         "start_ns": 10_000, "bulk": True})
    ll = pd.DataFrame({"src": np.arange(n) * HPR + 3, "dst": np.roll(np.arange(n), 5) * HPR + 2,
                       "size_bytes": 100_000, "start_ns": 20_000 + 100_000 * np.arange(n), "bulk": False})
    return pd.concat([bulk, ll], ignore_index=True)


def run(net, flows, stop, stoprotor=None, **kw):
    from rotortools.packet import run_packet
    lay, sch, routes = net
    return run_packet(sch, routes, flows, SLICE_NS, lay.n_slices, stop, rlb=True, stoprotor=stoprotor, **kw)


def totals(r, keys=("rlb_in", "rlb_rx", "rlb_queued", "rlb_committed", "no_route", "misrouted", "bulk_drops")):
    return {k: int(r.racks[k].astype(int).sum()) for k in keys}


def reconfigs(r):
    import re
    return {int(m[1]): int(m[2]) for m in re.finditer(r"ROTORSIM switch (\d+): .* reconfigurations=(\d+)", r.stdout)}


def assert_clean(r, done=True):
    t = totals(r)
    assert r.switch_drops == 0 and t["no_route"] == 0 and t["misrouted"] == 0 and t["bulk_drops"] == 0
    assert "mismatches=0" in r.stdout and "mismatches=1" not in r.stdout
    assert all(int(x) == 0 for x in __import__("re").findall(r"mismatches=(\d+)", r.stdout)), "schedule mismatch"
    if done:
        assert t["rlb_rx"] == t["rlb_in"] and t["rlb_queued"] == t["rlb_committed"] == 0


# --------------------------------------------------------------------------- no SST
def test_elephant_workload_unique_receivers_and_pairings():
    lay = op.opera_layout(24, 6, seed=2, n_runs=1)
    for pairing in ("host", "rack", "matching"):
        f = elephant_flows(24, HPR, 0.75, 1_000_000, seed=4, pairing=pairing, matching=lay.per_switch[2][1])
        assert f.dst.is_unique and (f.src // HPR != f.dst // HPR).all() and f.bulk.all()
        if pairing == "matching":
            m = np.asarray(lay.per_switch[2][1])
            assert (m[f.src // HPR] == f.dst // HPR).all()
    a = elephant_flows(24, HPR, 0.75, 1, seed=4)
    assert a.equals(elephant_flows(24, HPR, 0.75, 1, seed=4)), "seeded"
    s = shuffle_flows(4, 2)
    assert len(s) == 8 * 6 and s.bulk.all()


def test_standalone_sweep_matches_opera_at_n0_and_share_stays_flat():
    """n = 0 equals Opera's own slice graphs (op.path_length_hist); with stopped circuits shared,
    stopping removes no links, so the mean hop count stays close to n = 0; excluding them raises it."""
    lay = op.opera_layout(24, 6, seed=2, n_runs=1)
    df = sg.stopped_hops_sweep(lay, [0, 1, 2, 3], samples=3, seed=1)
    s = sg.summarize_sweep(df, 24).set_index(["mode", "n_stopped"])
    h = op.path_length_hist(lay)
    opera_mean = sum(k * c for k, c in h.items() if k > 0) / sum(c for k, c in h.items() if k > 0)
    assert s.loc[("share", 0), "mean_hops"] == pytest.approx(opera_mean)
    for n in (1, 2, 3):
        assert abs(s.loc[("share", n), "mean_hops"] - opera_mean) < 0.2
        assert s.loc[("exclude", n), "mean_hops"] > s.loc[("exclude", n - 1), "mean_hops"] or \
            s.loc[("exclude", n), "unreachable_frac"] > 0


def test_held_schedule_mirrors_cpp():
    lay = op.opera_layout(8, 4, seed=2, n_runs=1)
    sch = op.to_schedule(lay, SLICE_NS, R_NS)
    hs = sg.HeldSchedule(sch)
    D = 4 * SLICE_NS * 1000
    end = hs.up_until(1, 0)
    hs.add_hold(1, end)
    assert hs.phase_at(1, end).state == "STOPPED" and hs.up_until(1, 0) == end + D
    assert hs.phase_at(1, end + D).state == "RECONFIGURING"
    with pytest.raises(ValueError):
        hs.add_hold(1, end + 1)


# --------------------------------------------------------------------------- SST
@needs_sst
@pytest.mark.parametrize("metric", ["sum", "max"])
@pytest.mark.parametrize("threads", [1, 2])
def test_largest_flow_uses_post_commit_queues(net8, metric, threads):
    """D24: one flow reproduced max > sum when commitments only reduced sum.

    Check the real report/commit path (not just the pure FIFO accounting helper).
    """
    lay, _, _ = net8
    rack = next(r for r, peer in enumerate(lay.per_switch[2][0]) if peer >= 0)
    peer = lay.per_switch[2][0][rack]
    flows = pd.DataFrame({"src": [rack * HPR], "dst": [peer * HPR + 1],
                          "size_bytes": [2_000_000], "start_ns": [10_000], "bulk": [True]})
    r = run(net8, flows, "20ms", {"policy": "leftover", "metric": metric,
                                 "preempt": 0, "log": 1}, stop_on_completion=True, threads=threads)
    assert len(r.fct) == 1
    assert (r.stops.leftover_max <= r.stops.leftover_sum).all()
    assert (r.stops.loc[r.stops.leftover_sum == 0, "leftover_max"] == 0).all()
    # At 0.5 ms, the source reported 1069 packets, then 81 were assigned elsewhere.
    row = r.stops[(r.stops.t_ps == 500_000_000) & (r.stops.switch == 2)].iloc[0]
    assert row.leftover_sum == 988 * 1436
    assert row.leftover_max == row.leftover_sum
    assert_clean(r)


@needs_sst
def test_nostop_identical_and_live_routing_matches_route_files(net24):
    """5.1: with policy none the controller only logs, and nothing changes; live-map BFS routing
    (forced from t = 0) picks exactly the routes in the route files."""
    flows = mixed_flows()
    base = run(net24, flows, "40ms")
    logged = run(net24, flows, "40ms", {"policy": "none", "log": 1})
    live = run(net24, flows, "40ms", {"policy": "none", "live_routing": 1})
    assert len(base.fct) == len(flows)
    assert base.fct.equals(logged.fct) and base.fct.equals(live.fct)
    assert logged.controller["holds"] == 0 and (logged.slices.n_held == 0).all()
    assert_clean(base)


@needs_sst
def test_scripted_stop_holds_and_shifts_by_whole_dwells(net24):
    """5.1: hold switch 2 at its boundaries in [1, 3) ms. Its circuits stay up on the same matching,
    its reconfigurations drop by one per hold (the timeline shifts by whole dwells, so no two
    switches ever reconfigure in one slice), bytes are conserved, no packet uses a reconfiguring
    switch, and racks and switches agree on the schedule. Per-slice hop counts from the
    simulator equal the standalone replay (rotortools.stopgraph) exactly."""
    lay, sch, _ = net24
    flows = mixed_flows()
    base = run(net24, flows, "60ms")
    cfg = {"policy": "script", "script_switch": 2, "script_from_ns": 1_000_000, "script_until_ns": 3_000_000, "log": 1}
    r = run(net24, flows, "60ms", cfg)
    holds = r.stops[r.stops.hold == 1]
    assert len(holds) >= 3 and set(holds.switch) == {2} and r.switch_holds == len(holds) == r.controller["holds"]
    rb, rs = reconfigs(base), reconfigs(r)
    assert rs[2] == rb[2] - len(holds) and all(rs[s] == rb[s] for s in rs if s != 2)
    assert r.slices.n_reconfiguring.max() <= 1
    assert set(r.slices.n_held) <= {0, 1}
    assert_clean(r)
    assert len(r.fct) == len(flows)
    hs = sg.replay_holds(sch, r.stops, SLICE_NS)
    slice_ps = SLICE_NS * 1000
    for row in r.slices.iloc[::3].itertuples():   # every third slice (speed)
        py = sg.slice_stats(hs, int(row.t_ps), slice_ps)
        assert py["n_held"] == row.n_held
        assert py["mean_hops_share"] == pytest.approx(row.mean_hops_share)
        assert py["mean_hops_exclude"] == pytest.approx(row.mean_hops_exclude)
        assert py["unreachable_exclude"] == row.unreachable_exclude


@needs_sst
@pytest.mark.parametrize("metric", ["sum", "max"])
def test_naive_single_stop_8_racks(net8, metric):
    """5.2 on Opera's 8-rack, 4-switch example: one 20 MB flow. Some switch is held while the flow's
    data is queued; at most n + 1 = 2 are held (one bump in progress); holds stop once the flow is
    done. FCT vs Opera is reported, not asserted (at this scale it is ~15% slower: see the PR)."""
    flows = pd.DataFrame({"src": [0], "dst": [6 * 7 + 1], "size_bytes": [20_000_000], "start_ns": [10_000]})
    base = run(net8, flows, "60ms")
    r = run(net8, flows, "60ms", {"policy": "leftover", "metric": metric, "max_stopped": 1, "log": 1})
    assert len(r.fct) == 1 and r.controller["holds"] > 0 and r.controller["max_held"] <= 2
    end_ps = (r.fct.start_ms.iloc[0] + r.fct.fct_ms.iloc[0]) * 1e9
    last_hold = r.stops[r.stops.hold == 1].t_ps.max()
    assert last_hold < end_ps
    assert_clean(r)
    print(f"naive {metric}: FCT {r.fct.fct_ms.iloc[0]:.2f} ms vs Opera {base.fct.fct_ms.iloc[0]:.2f} ms, "
          f"{r.controller['holds']} holds")


@needs_sst
def test_top_n_cap_bumping_threshold_and_weight(net24):
    """5.3-5.5 invariants on the bulk permutation: never more than n held (bumping off) or n + 1
    (bumping on, one bump in progress); every hold was eligible; X above every leftover and a huge
    w both mean no holds and the same result as Opera; X = 0 and w = 0 equal the plain policy."""
    flows = mixed_flows()
    base = run(net24, flows, "80ms")
    for n, preempt in ((2, 0), (3, 1)):
        r = run(net24, flows, "80ms", {"policy": "leftover", "metric": "max", "max_stopped": n, "preempt": preempt,
                                       "log": 1})
        cap = n if not preempt else n + 1
        assert 0 < r.controller["max_held"] <= cap and r.slices.n_held.max() <= cap
        h = r.stops[r.stops.hold == 1]
        assert (h.eligible == 1).all() and (h.leftover_max > 0).all()
        if not preempt:
            assert r.controller["bumps"] == 0
        assert_clean(r)
    plain = run(net24, flows, "80ms", {"policy": "leftover", "metric": "sum", "log": 1})
    x0 = run(net24, flows, "80ms", {"policy": "leftover", "metric": "sum", "min_leftover": 0, "wait_weight": 0, "log": 1})
    assert plain.fct.equals(x0.fct) and plain.stops.equals(x0.stops)
    for extra in ({"min_leftover": 1e12}, {"wait_weight": 1e9}):
        r = run(net24, flows, "80ms", dict({"policy": "leftover", "metric": "sum", "log": 1}, **extra))
        assert r.controller["holds"] == 0 and r.fct.equals(base.fct)
    xs = run(net24, flows, "80ms", {"policy": "leftover", "metric": "sum", "min_leftover": 30e6, "log": 1})
    h = xs.stops[xs.stops.hold == 1]
    assert (h.leftover_sum >= 30e6).all() and (xs.stops[(xs.stops.hold == 0) & (xs.stops.why == "below X")]
                                                .leftover_sum < 30e6).all()
    w = run(net24, flows, "80ms", {"policy": "leftover", "metric": "sum", "wait_weight": 1, "wait_lookahead": 0,
                                   "log": 1})
    h = w.stops[w.stops.hold == 1]
    assert (h.leftover_sum >= h.waiting).all()


@needs_sst
def test_lowlat_packet_hops_equal_live_bfs(net24):
    """5.3: every low-latency packet takes a shortest path of the live graph. One-packet flows
    between many rack pairs, each starting 30 us into its own slice, while switch 2 is held
    with stopped_lowlat = exclude (so the paths differ from Opera's). The simulator's histogram
    of (switches held, rack hops) equals the BFS distances from the standalone replay."""
    from collections import Counter
    lay, sch, _ = net24
    n, slice_ps = lay.n_racks, SLICE_NS * 1000
    rng = np.random.default_rng(7)
    k = np.arange(2, 60)                     # slices 2..59 (0.2-6 ms), around the hold
    a = rng.integers(0, n, len(k))
    b = (a + rng.integers(1, n, len(k))) % n
    flows = pd.DataFrame({"src": a * HPR, "dst": b * HPR + 1, "size_bytes": 1000,
                          "start_ns": k * SLICE_NS + 30_000, "bulk": False})
    cfg = {"policy": "script", "script_switch": 2, "script_from_ns": 500_000, "script_until_ns": 4_000_000,
           "log": 1, "stopped_lowlat": "exclude"}
    r = run(net24, flows, "20ms", cfg)
    assert_clean(r, done=False)
    assert len(r.fct) == len(flows)
    hs = sg.replay_holds(sch, r.stops, SLICE_NS)
    want = Counter()
    for kk, src, dst in zip(k, a, b):
        T = int(kk) * slice_ps
        nb = sg.slice_neighbors(hs, T, slice_ps, exclude_held=True)
        dist, frontier = {int(src): 0}, [int(src)]
        while frontier:
            nxt = []
            for x in frontier:
                for _, y in nb[x]:
                    if y not in dist:
                        dist[y] = dist[x] + 1
                        nxt.append(y)
            frontier = nxt
        want[(hs.n_held_at(T + 35_000_000), dist[int(dst)])] += 1
    got = Counter({(int(x.n_held), int(x.hops)): int(x.pkts) for x in r.hops.itertuples()})
    assert got == want
    assert any(nh == 1 for nh, _ in got), "some packets were routed during the hold"


@needs_sst
def test_exclude_mode_reserves_held_circuits(net24):
    """stopped_lowlat = exclude: low-latency packets routed while a switch is held never use it,
    so their mean hop count is at least that of packets routed with nothing held."""
    flows = mixed_flows()
    cfg = {"policy": "script", "script_switch": 2, "script_from_ns": 500_000, "script_until_ns": 4_000_000, "log": 1}
    r = run(net24, flows, "60ms", dict(cfg, stopped_lowlat="exclude"))
    assert_clean(r)
    h = r.hops.groupby("n_held").apply(lambda g: (g.hops * g.pkts).sum() / g.pkts.sum())
    assert set(h.index) >= {0, 1} and h[1] >= h[0] - 0.05
    assert len(r.fct) == len(flows)


@needs_sst
def test_contrived_matching_workload_runs(net24):
    """5.6: the contrived elephant workload at small scale, Opera vs naive StopRotor (reported)."""
    lay = net24[0]
    flows = elephant_flows(24, HPR, 1.0, 5_000_000, seed=1, pairing="matching", matching=lay.per_switch[2][1])
    base = run(net24, flows, "60ms")
    r = run(net24, flows, "60ms", {"policy": "leftover", "metric": "max", "leftover_scope": "direct", "log": 1})
    assert len(base.fct) == len(r.fct) == len(flows)
    assert_clean(r)
    print(f"elephant matching 5 MB: Opera mean {base.fct.fct_ms.mean():.2f} ms, StopRotor {r.fct.fct_ms.mean():.2f} ms")


@needs_sst
def test_hold_aware_and_held_boost_one_elephant_per_rack(net24):
    """Changes 1 and 2 (docs/design/stoprotor.md §8). One 20 MB elephant per rack, all on one of
    switch 2's matchings. Holding that matching for the whole run strands relayed data at
    intermediates (no flow finishes); hold_aware re-relays it (every flow finishes). With
    held_boost too, policy 4 beats Opera (22.3 vs 25.2 ms mean at the time of writing)."""
    lay, sch, _ = net24
    k1 = next(k for k in range(lay.n_slices) if lay.matching_index(2, k) == 1 and lay.matching_index(2, k - 1) != 1)
    flows = elephant_flows(24, HPR, 1.0, 20_000_000, seed=1, pairing="matching", matching=lay.per_switch[2][1],
                           start_ns=k1 * SLICE_NS, per_rack=1)
    hold = {"policy": "script", "script_switch": 2, "script_from_ns": k1 * SLICE_NS + 1, "script_until_ns": 10**9,
            "log": 1}
    base = run(net24, flows, "300ms")
    stuck = run(net24, flows, "300ms", hold)
    assert len(stuck.fct) == 0 and totals(stuck)["rlb_queued"] > 0, "without hold_aware the hold strands data"
    fixed = run(net24, flows, "300ms", dict(hold, hold_aware=1))
    assert len(fixed.fct) == len(flows) and int(fixed.racks.rlb_rerelayed.astype(int).sum()) > 0
    assert_clean(fixed)
    p4 = run(net24, flows, "300ms", {"policy": "leftover", "metric": "sum", "wait_weight": 1, "wait_lookahead": 0,
                                     "log": 1, "hold_aware": 1, "held_boost": 1})
    assert len(p4.fct) == len(flows) and p4.switch_drops == 0
    assert p4.fct.fct_ms.mean() < 0.95 * base.fct.fct_ms.mean()
    print(f"1 elephant/rack: Opera {base.fct.fct_ms.mean():.2f} ms, policy 4 + changes 1, 2 {p4.fct.fct_ms.mean():.2f} ms")
