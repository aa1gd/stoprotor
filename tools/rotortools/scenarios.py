"""Teaching scenarios for the visualizer (PLAN 2.2): traces + "what to watch for" guides.

    python3 -m rotortools.scenarios            # (re)generate viz/scenarios/{rotornet,opera}/* + index.json

Each RotorNet scenario is a small fluid run (4-8 racks, a few cycles); the Opera ones (PLAN 4.1)
are schedule-only slice traces. Facts quoted in the
guide text (drain times, throughputs, accepted amounts...) are computed from the simulation
output here, so the text cannot drift from the data. Tour stops are deep links the visualizer
turns into buttons: {label, step (0-based), rack, focus, kinds, which, text}.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from rotortools import demand as dm
from rotortools import topology as tp
from rotortools.fluid import run_fluid
from rotortools.schedule import Schedule, SwitchSchedule
from rotortools.trace import build_trace, validate

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "viz" / "scenarios"
SLOT_NS, RECONF_NS, RATE = 100_000, 10_000, 10e9
C = RATE / 8 * (SLOT_NS - RECONF_NS) * 1e-9  # bytes per circuit-slot (112.5 kB)


def _run(sched: Schedule, d: np.ndarray, bulk: str, cycles: int, desc: str, stored=None) -> dict:
    r = run_fluid(sched, d, cycles=cycles, bulk=bulk, trace=True, stored=stored)
    t = build_trace(r, sched, desc, d)
    validate(t)
    return t


def drained_slot(t: dict) -> int | None:
    """1-based slot at whose end every queue (L, N, H) is empty; None if never."""
    for st in t["steps"]:
        if all(not any(q["L"]) and not any(map(any, q["N"])) and not any(map(any, q.get("H", [[0]])))
               for q in st["queues"]["end"]):
            return st["index"] + 1
    return None


def first_step_with(t: dict, pred) -> int:
    for st in t["steps"]:
        if any(pred(x) for x in st["transfers"]):
            return st["index"]
    return 0


def kinds_in(t: dict, k: int) -> set[str]:
    return {x["kind"] for x in t["steps"][k]["transfers"]}


def check_two_hop_bound(t: dict, src: int, dst: int) -> int:
    """Largest delay (slots, counting the first-hop slot as 1) for src->dst two-hop data, FIFO:
    byte b sent indirectly in slot i is delivered in the slot where cumulative second-hop
    deliveries first reach cumulative indirect sends through b."""
    sent, got = [], []
    for st in t["steps"]:
        sent.append(sum(b for x in st["transfers"] if x["kind"] == "indirect" and x["from"] == src
                        for dd, b in x["parts"] if dd == dst))
        got.append(sum(b for x in st["transfers"] if x["kind"] == "second_hop" and x["to"] == dst
                       for ss, b in x["parts"] if ss == src))
    cs, cg = np.cumsum(sent), np.cumsum(got)
    worst = 0
    for i, amount in enumerate(sent):
        if amount <= 0:
            continue
        j = int(np.searchsorted(cg, cs[i] * (1 - 1e-9)))
        worst = max(worst, j - i + 1)
    return worst


def _mean_thr(t: dict, upto: int | None = None) -> float:
    steps = t["steps"][:upto] if upto else t["steps"]
    return float(np.mean([s["throughput_active"] for s in steps]))


def _next_direct(lay, k: int, a: int, b: int) -> tuple[int, int]:
    """(slices ahead, switch) of the next slice >= k in which some switch connects a and b."""
    for j in range(k, k + lay.n_slices):
        jj = j % lay.n_slices
        for sw in range(lay.n_switches):
            if lay.per_switch[sw][lay.matching_index(sw, jj)][a] == b:
                return j - k, sw
    raise AssertionError(f"{a}-{b} never directly connected")


def _rn_direct(lay, k: int, a: int, b: int) -> tuple[int, int]:
    """(slots ahead, switch) of the next slot >= k where some switch connects a and b."""
    for j in range(k, k + lay.n_m):
        for s, sw in enumerate(lay.per_switch):
            if sw[j % lay.n_m][a] == b:
                return j - k, s
    raise AssertionError(f"{a}-{b} never directly connected")


def _rn_two_hop(lay, k: int, a: int, b: int) -> tuple[int, int]:
    """(slots ahead, via) of the earliest RotorLB two-hop delivery: a -> via on a circuit up in
    slot k, then via -> b on a direct circuit in a later slot (ties: smallest via). Mirrors
    viz/model.js twoHop."""
    vias = sorted({sw[k % lay.n_m][a] for sw in lay.per_switch} - {-1, b})
    return min((_rn_direct(lay, k + 1, v, b)[0] + 1, v) for v in vias)


def _opera_packet_scenario(add) -> None:
    """D: an 8-rack Opera packet trace (PLAN 4.1 stage B): NDP low-latency flows, an incast that
    trims, and RotorLB bulk classified by size and by tag. Every claim is computed from the trace."""
    import pandas as pd
    from rotortools import opera as op
    from rotortools.trace import make_opera_packet_trace

    H, n_steps = 6, 48
    lay = op.opera_layout(8, 4, seed=1)
    inc = pd.DataFrame({"src": [r * H for r in range(1, 7)], "dst": 1, "size_bytes": 150_000,
                        "start_ns": 110_000, "bulk": None})                        # 6-to-1 incast
    other = pd.DataFrame({"src": [0, 2 * H + 3, 4 * H + 2, 4 * H + 2], "dst": [5 * H + 1, 6 * H + 4, 3 * H + 5, 3 * H + 4],
                          "size_bytes": [300_000, 20_000_000, 600_000, 600_000], "start_ns": [20_000, 5_000, 30_000, 30_000],
                          "bulk": [None, None, True, None]})
    t, _ = make_opera_packet_trace(lay, pd.concat([inc, other], ignore_index=True), SLOT_NS, RECONF_NS, n_steps,
                                   stop_ns=40_000_000,
                                   description="Opera packets: 8 racks, u = 4, seed 1, 100 us slices; NDP + RotorLB")
    validate(t)
    fl = {(f["src_host"], f["dst_host"], f["bytes"]): f for f in t["flows"]}
    ll = fl[(0, 5 * H + 1, 300_000)]
    big = fl[(2 * H + 3, 6 * H + 4, 20_000_000)]
    tagged, untagged = fl[(4 * H + 2, 3 * H + 5, 600_000)], fl[(4 * H + 2, 3 * H + 4, 600_000)]
    assert big["class"] == "bulk" and big["by"] == "size" and big["end_ns"] > n_steps * SLOT_NS
    assert tagged["class"] == "bulk" and tagged["by"] == "tag" and untagged["class"] == "lowlat"
    assert ll["end_ns"] < SLOT_NS * 4 and untagged["end_ns"] < tagged["end_ns"] < n_steps * SLOT_NS
    assert all(f["end_ns"] < n_steps * SLOT_NS for f in t["flows"] if f["class"] == "lowlat"), "low-latency all done"
    hops0 = [x for x in t["steps"][0]["transfers"] if x.get("flow") == ll["id"] and x["kind"] == "lowlat"]
    path_racks = {x["from"] for x in hops0} | {x["to"] for x in hops0}
    assert len(hops0) >= 2, "slice 1: the 300 KB flow takes a multi-hop expander path"
    trims = [sum(e["count"] for e in st["events"] if e["type"] == "trim") for st in t["steps"]]
    kt = int(np.argmax(trims))
    assert trims[kt] > 0
    nacks = sum(e["count"] for e in t["steps"][kt]["events"] if e["type"] == "nack")   # sent by receivers
    direct = [k for k, st in enumerate(t["steps"])
              if any(x["kind"] == "direct" and x["from"] == 2 and x["to"] == 6 for x in st["transfers"])]
    assert direct, "the 20 MB flow uses its direct circuit"
    kd = direct[0]
    linked = {sw["id"] for sw in t["steps"][kd]["switches"] for a, b in sw["pairs"] if {a, b} == {2, 6}}
    two_hop = [k for k, st in enumerate(t["steps"]) if any(x["kind"] == "indirect" and x["from"] == 2 for x in st["transfers"])]
    ki = two_hop[0]
    tag_ms, untag_ms = (tagged["end_ns"] - tagged["start_ns"]) / 1e6, (untagged["end_ns"] - untagged["start_ns"]) / 1e6
    add("4-packets-8racks.trace.json", "Opera D · Packets: low-latency, trims, and bulk (8 racks)", t,
        "A packet-level SST run of the 8-rack Opera from scenario A (NDP for low-latency flows, RotorLB for "
        f"bulk), shown for {n_steps} slices. Flows: a 300 KB flow from rack 0 to rack 5; a 6-to-1 incast of "
        "150 KB flows into rack 0; a 20 MB flow from rack 2 to rack 6 (bulk: at or above the 15 MB cutoff); and two "
        "600 KB flows from rack 4 to rack 3, one tagged bulk by the application.",
        [f"Low-latency packets (ink arrows) take this slice's expander path: in slice 1 the 300 KB flow crosses "
         f"{len(hops0)} hops (racks {sorted(path_racks)}). Uncheck 'show traffic' to see the same path in the path tool.",
         f"The incast trims packets when queues fill (red ✕ badges): {trims[kt]} trims in slice {kt + 1}, and the "
         f"receivers send {nacks} NACKs (red arrows; turn on 'ctrl') so the senders retransmit.",
         f"Bulk waits for circuits: the 20 MB flow sends directly only when a switch connects racks 2 and 6 "
         f"(first in slice {kd + 1}, on S{min(linked)}), and from slice {ki + 1} spreads two-hop via other racks "
         "(aqua, then orange second hops). It is still running at the end (FCT chart: 'running').",
         f"The FCT chart reveals flows as they finish. The tagged 600 KB bulk flow (hollow square) takes "
         f"{tag_ms:.2f} ms; the same size as low-latency takes {untag_ms:.2f} ms."],
        [{"label": "Slice 1: multi-hop path", "step": 0, "rack": 0, "dst": 5,
          "text": f"The 300 KB flow from rack 0 crosses {len(hops0)} hops this slice."},
         {"label": f"Slice {kt + 1}: trims", "step": kt, "rack": 0, "dst": 5,
          "text": f"{trims[kt]} trims at full queues; hover a ✕ badge for the flows."},
         {"label": f"Slice {kd + 1}: bulk goes direct", "step": kd, "rack": 2, "dst": 6,
          "text": f"S{min(linked)} connects racks 2 and 6: the 20 MB flow sends directly (blue)."},
         {"label": "Last slice: FCTs", "step": n_steps - 1, "rack": 4, "dst": 3,
          "text": "Every low-latency flow has finished; the 20 MB bulk flow is still running."}],
        sub="opera")


def _rotornet_connection_scenarios(add, lay8) -> None:
    """Schedule-only RotorNet traces (the connections view, no traffic): every claim is computed
    from the layout."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    from rotortools.trace import make_rotornet_schedule_trace

    def facts(lay):
        cov = tp.pair_coverage(lay)
        n = lay.n_racks
        off = ~np.eye(n, dtype=bool)
        assert (cov[off] >= 1).all(), "every pair gets a direct circuit once per cycle"
        circuits = [int(tp.slot_adjacency(lay, k).sum()) // 2 for k in range(lay.n_m)]
        islands = [connected_components(csr_matrix(tp.slot_adjacency(lay, k)), directed=False)[0]
                   for k in range(lay.n_m)]
        return circuits, islands

    # 7: the 8-rack layout of scenarios 1-6 --------------------------------------------------------
    circ, isl = facts(lay8)
    b8 = next(b for b in range(1, lay8.n_racks) if _rn_direct(lay8, 0, 0, b)[0] > 0)
    d8 = _rn_direct(lay8, 0, 0, b8)[0]
    _, v8 = _rn_two_hop(lay8, 0, 0, b8)
    full = lay8.n_switches * (lay8.n_racks // 2)
    assert circ == [16, 12] and isl == [1, 1], "slot 2 has S3 idle; both slots connected"
    t = make_rotornet_schedule_trace(lay8, SLOT_NS, RECONF_NS, cycles=2,
                                     description="RotorNet, 8 racks, 4 switches, 100 us slots (schedule only)")
    validate(t)
    add("7-connections-8racks.trace.json", "7 · Connections only: the 8-rack RotorNet (schedule only)", t,
        "The same 8 racks and 4 rotor switches as scenarios 1–6, with no traffic: just which racks each "
        "switch connects in each slot. All switches reconfigure together at the end of every slot "
        "(RotorNet Fig 3). Pick a source and destination to see the direct circuit and RotorLB's "
        "earliest two-hop route.",
        [f"Every rack pair gets a direct circuit once per {lay8.n_m}-slot cycle (Connectivity panel).",
         f"Slot 1 has {circ[0]} circuits and slot 2 has {circ[1]}: S3 is idle in slot 2, because 7 matchings "
         f"fill 8 switch-slots (fill factor 7/8; the 'Circuits up' chart).",
         "The path tool draws the direct circuit when it is up now; otherwise RotorLB's two-hop route, "
         "first hop now (solid) and second hop on a later slot's direct circuit (dashed)."],
        [{"label": f"Slot 1: two-hop 0 → {b8}", "step": 0, "rack": 0, "dst": b8,
          "text": f"Rack 0 and {b8} have no circuit now (direct in {d8} slot). The overlay shows RotorLB's "
                  f"two-hop route: first hop now via rack {v8} (solid), second hop next slot (dashed). The routes "
                  "table lists every destination."},
         {"label": "Slot 2: S3 idle", "step": 1, "rack": 0, "dst": 5,
          "text": f"Only {circ[1]} circuits: S3 has no matching this slot."}])

    # 8: the authors' 16-rack crossover layout (RotorNet Fig 8a) ------------------------------------
    lay16 = tp.crossover16_layout()
    circ, isl = facts(lay16)
    gain = {b: _rn_direct(lay16, 0, 0, b)[0] - _rn_two_hop(lay16, 0, 0, b)[0] for b in range(1, 16)}
    b16 = max(gain, key=lambda b: (gain[b], -b))
    assert gain[b16] > 0, "some destination is reached sooner by two-hop than direct"
    dd16 = _rn_direct(lay16, 0, 0, b16)[0]
    th16, v16 = _rn_two_hop(lay16, 0, 0, b16)
    t = make_rotornet_schedule_trace(lay16, SLOT_NS, RECONF_NS, cycles=2,
                                     description="RotorNet, the authors' 16-rack crossover layout (Fig 8a), "
                                                 "100 us slots (schedule only)")
    validate(t)
    add("8-connections-crossover16.trace.json",
        "8 · Connections only: the authors' 16-rack layout (schedule only)", t,
        f"The authors' own 16-rack, {lay16.n_switches}-switch matchings (their 'crossover' layout, used for "
        f"Fig 8a), with no traffic. {lay16.n_m} slots per cycle.",
        [f"Every rack pair gets a direct circuit once per cycle; circuits per slot: "
         f"{min(circ)}–{max(circ)} of {lay16.n_switches * 8}.",
         "Multi-hop through a slot's circuits: " +
         ("connected in every slot" if max(isl) == 1 else f"split in {sum(i > 1 for i in isl)} of {lay16.n_m} slots") +
         " (RotorNet does not route this way; compare with Opera, where it does)."],
        [{"label": f"Slot 1: two-hop beats direct, 0 → {b16}", "step": 0, "rack": 0, "dst": b16,
          "text": f"Rack 0's direct circuit to {b16} is {dd16} slots away, but via rack {v16} (first hop now) "
                  f"the data arrives in {th16} slot{'s' if th16 > 1 else ''}: the two-hop route RotorLB uses to "
                  "spread skewed demand."}])


def _opera_scenarios(add) -> None:
    """PLAN 4.1 (stage A): schedule-only Opera slice traces. Every number in the text is computed
    from the layout (routes = rotortools.opera.routes_bfs, which the viewer's path tool equals)."""
    from rotortools import opera as op
    from rotortools.operasim import OPERA_TOPOLOGY
    from rotortools.trace import make_opera_trace
    from rotortools.workloads import opera_sim_dir

    def path_stats(routes):
        means = [np.mean([len(h) for h in r.values()]) for r in routes]
        return min(means), max(means), max(len(h) for r in routes for h in r.values())

    # A: 8 racks, u = 4 (2 matchings per switch), 100 us slices -------------------------------
    lay = op.opera_layout(8, 4, seed=1)
    t = make_opera_trace(lay, SLOT_NS, RECONF_NS, cycles=2,
                         description="Opera, 8 racks, u = 4, seed 1, 100 us slices")
    validate(t)
    routes = op.routes_bfs(lay)
    lo, hi, mx = path_stats(routes)
    a, b = 0, 5
    ahead, sw = _next_direct(lay, 0, a, b)
    p0 = routes[0][(a, b)]
    assert len(p0) > 1 and ahead > 0, "slice 1: 0->5 is indirect; direct later"
    assert routes[ahead][(a, b)] == [sw] and lay.reconfiguring_after(ahead) != sw, "direct slice: 1 hop on it"
    add("1-slices-8racks.trace.json", "Opera A · Slices of an 8-rack Opera (schedule only)", t,
        "8 racks, u = 4 rotor switches with 2 matchings each, 100 µs slices (our generator, seed 1); 2 cycles of "
        "8 slices. The switches reconfigure one at a time, offset by one slice (Opera Fig 6), so in every slice "
        "the other 3 form an expander that carries low-latency traffic.",
        ["Exactly one switch is dashed in every slice: it reconfigures in the last 10 µs of the slice, so "
         "low-latency paths avoid it for the whole slice (the purple path never uses a dashed chord).",
         "Step through slices with the same source and destination: the low-latency path changes every slice, "
         "while the direct circuit appears once per cycle (the 'next direct circuit' countdown).",
         f"The timeline shows the expander's path length per slice: {lo:.1f}–{hi:.1f} hops on average over all "
         f"rack pairs, never more than {mx}."],
        [{"label": f"Slice 1: path avoids S{lay.reconfiguring_after(0)}", "step": 0, "rack": a, "dst": b,
          "text": f"Rack {a} to {b} takes {len(p0)} hops (via " + " and ".join(f"S{x}" for x in p0) +
                  f"); the direct {a}–{b} circuit comes in {ahead} slices on S{sw}."},
         {"label": f"Slice {ahead + 1}: direct circuit", "step": ahead, "rack": a, "dst": b,
          "text": f"Now S{sw} connects {a} and {b} directly: the path is 1 hop. Bulk traffic for {a}→{b} "
                  f"would go now."}],
        sub="opera")

    # B: the authors' 108-rack topology file ---------------------------------------------------
    lay, _ = op.load_opera_sim(opera_sim_dir() / OPERA_TOPOLOGY)
    sl, r = int(round(lay.timing_ns["slice_ns"])), int(round(lay.timing_ns["r_ns"]))
    t = make_opera_trace(lay, sl, r, description="The authors' Opera topology file: 108 racks, u = 6, 60.5 us slices")
    validate(t)
    routes = op.routes_bfs(lay)
    lo, hi, mx = path_stats(routes)
    a, b = 0, lay.n_racks - 1
    ahead, sw = _next_direct(lay, 0, a, b)
    worst = max(_next_direct(lay, 0, a, x)[0] for x in range(1, lay.n_racks))
    p0, p2 = routes[0][(a, b)], routes[2][(a, b)]
    assert p0 != p2, "the path changes between slice 1 and 3"
    add("2-authors-108racks.trace.json", "Opera B · The authors' 108-rack Opera (schedule only)", t,
        "The authors' topology file (opera-sim dynexp_N=108_k=12_1path): 108 racks, u = 6 switches with 18 "
        f"matchings each, {sl / 1000:g} µs slices, one {lay.n_slices * sl / 1e6:.3f} ms cycle of {lay.n_slices} slices.",
        [f"Mean path length is {lo:.2f}–{hi:.2f} hops in every slice and never exceeds {mx} (Opera Fig 4; "
         "Sec 4.1: 'worst case 5 hops').",
         f"Pick a far rack pair: the direct circuit can be most of a cycle away (from rack 0, up to {worst} of "
         f"{lay.n_slices} slices), which is why bulk traffic, not low-latency traffic, waits for it."],
        [{"label": f"Slice 1: {len(p0)} hops now", "step": 0, "rack": a, "dst": b,
          "text": f"Rack {a} to rack {b} takes a {len(p0)}-hop expander path in this slice; their direct circuit "
                  f"(S{sw}) is {ahead} slices ({ahead * sl / 1e6:.1f} ms) away."},
         {"label": "Slice 3: a different path", "step": 2, "rack": a, "dst": b,
          "text": f"Two slices later the expander has changed: the path is now {len(p2)} hops through different "
                  "racks and switches."}],
        sub="opera")


    # C: an unlucky 8-rack layout whose low-latency graph splits in one slice ------------------
    # Same size as A; the generator's first realization for seed 3, which opera_layout would
    # normally reject (Sec 3.3: generate and test realizations). Shows what 'no path' looks like.
    lay = op.opera_layout(8, 4, seed=3, n_runs=1, require_connected=False)
    t = make_opera_trace(lay, SLOT_NS, RECONF_NS, cycles=2,
                         description="Opera, 8 racks, u = 4, seed 3 (unchecked realization), 100 us slices")
    validate(t)
    split = [k for k in range(lay.n_slices) if len(op.slice_islands(lay, k)) > 1]
    assert len(split) == 1, "exactly one split slice per cycle"
    k = split[0]
    isl, rsw = op.slice_islands(lay, k), lay.reconfiguring_after(k)
    assert len(isl) == 2 and len(op.slice_islands(lay, k, exclude_reconfiguring=False)) == 1, \
        "the reconfiguring switch is the only bridge"
    lost = op.unreachable_pairs(isl)
    a, b = isl[0][0], isl[1][0]
    routes = op.routes_bfs(lay, allow_unreachable=True)
    assert (a, b) not in routes[k] and (a, b) in routes[k + 1]
    pk1 = routes[k + 1][(a, b)]
    fmt = lambda m: "{" + ", ".join(map(str, m)) + "}"
    add("3-split-8racks.trace.json", "Opera C · A slice with no path between some racks (schedule only)", t,
        "Same size as Opera A (8 racks, u = 4, 100 µs slices), but an unlucky random layout (seed 3) that our "
        "generator would normally reject. In one slice per cycle, the 3 switches that are not reconfiguring "
        "do not connect every rack: the low-latency graph splits into islands.",
        [f"Slice {k + 1} (and {k + 1 + lay.n_slices}): the Connectivity panel turns red. The racks split into "
         f"islands {fmt(isl[0])} and {fmt(isl[1])}, so {lost} of 28 rack pairs have no low-latency path.",
         f"Only S{rsw}, the switch reconfiguring at the end of that slice, bridges the two islands: counting "
         "its circuits too, everything is connected again. Opera's routing cannot use it, because it goes "
         "down before the slice ends.",
         "The timeline's 'no path' chart is zero in every other slice. Stopping or failing a rotor "
         "(StopRotor) can produce the same picture."],
        [{"label": f"Slice {k + 1}: no path {a} → {b}", "step": k, "rack": a, "dst": b,
          "text": f"Racks {a} and {b} are in different islands: every rack in {fmt(isl[1])} is marked ✕ "
                  f"(no path from rack {a}). S{rsw}'s dashed circuits are the only links between the islands."},
         {"label": f"Slice {k + 2}: reconnected", "step": k + 1, "rack": a, "dst": b,
          "text": f"One slice later S{rsw} holds a new matching and another switch is reconfiguring; "
                  f"the graph is connected again and {a} → {b} takes {len(pk1)} hop{'s' if len(pk1) > 1 else ''}."}],
        sub="opera")


def build(out: Path = OUT) -> list[dict]:
    """Regenerate every scenario into `out` (default viz/scenarios); returns the index entries."""
    lay8 = tp.rotornet_layout(8, 4)
    s8 = tp.to_schedule(lay8, SLOT_NS, RECONF_NS)
    entries = []

    def add(fname, title, trace, summary, watch, tour, sub="rotornet"):
        (out / sub).mkdir(parents=True, exist_ok=True)
        (out / sub / fname).write_text(json.dumps(trace, separators=(",", ":")))
        entries.append({"file": f"{sub}/{fname}", "title": title, "summary": summary,
                        "watch": watch, "tour": tour})

    # 1 ---------------------------------------------------------------- uniform: one-hop optimal
    d = dm.uniform(8, 1 * C)
    t = _run(s8, d, "rotorlb", 2, "Uniform: every rack pair has 1 circuit-slot of data; RotorLB")
    n_ind = sum(x["bytes"] for s in t["steps"] for x in s["transfers"] if x["kind"] == "indirect")
    assert n_ind == 0 and drained_slot(t) == 2, "uniform claims"
    assert t["steps"][1]["throughput_active"] < t["steps"][0]["throughput_active"], "S3 idle in slot 2"
    add("1-uniform.trace.json", "1 · Uniform traffic: one-hop is already optimal", t,
        "8 racks, 4 rotor switches (2 slots per cycle; switch S3 is idle in slot 2, the "
        "'fill factor' 7/8). Every rack has exactly one circuit-slot of data for every other rack.",
        [f"Every byte goes direct (blue): RotorLB sends {n_ind} bytes indirectly, because each "
         "destination's queue already fills its own circuit, so receivers have no spare buffer "
         "to accept two-hop traffic (bufferavail = 0).",
         f"Everything is delivered by the end of slot {drained_slot(t)} — one full matching cycle, "
         "since each pair is connected exactly once per cycle.",
         "Throughput per slot equals the fraction of circuits that exist: S3 is idle in slot 2, "
         "so slot 2 delivers less than slot 1."],
        [{"label": "Slot 1: all direct", "step": 0, "rack": 0, "text": "Only blue arrows: one per circuit."},
         {"label": "Slot 2: S3 idle", "step": 1, "rack": 0,
          "text": "One of the four switches has no matching this slot, so fewer circuits (fill factor)."}])

    # 2/3 ------------------------------------------------------- permutation: direct vs RotorLB
    d = dm.permutation(8, 1, 4 * C)
    cyc = 5
    td = _run(s8, d, "direct", cyc, "Permutation (rack i -> i+1, 4 circuit-slots each); one-hop only")
    tr = _run(s8, d, "rotorlb", cyc, "Permutation (rack i -> i+1, 4 circuit-slots each); RotorLB")
    dd, dr = drained_slot(td), drained_slot(tr)
    assert kinds_in(td, 0) == {"direct"} and abs(_mean_thr(td, 4) - 1 / 8) < 1e-9, "one-hop claims"
    assert "indirect" in kinds_in(tr, 0) and "second_hop" in kinds_in(tr, 1) and dr < dd, "RotorLB claims"
    add("2-permutation-direct.trace.json", "2 · Permutation, one-hop only: the skew problem", td,
        "Each rack sends 4 circuit-slots only to its neighbour (rack i -> i+1). With one-hop "
        "forwarding a rack can only use the single circuit to that neighbour, once per cycle.",
        [f"Each rack sends one blue arrow per cycle; its other circuits sit idle. Throughput "
         f"averages {_mean_thr(td, 4):.3f}: one of each rack's 4 uplinks, in one of the 2 slots "
         "of each cycle (1/8).",
         f"It takes {dd or '> ' + str(2 * cyc)} slots ({(dd or 2 * cyc) // 2} cycles) to drain — "
         "compare with scenario 3."],
        [{"label": "Slot 1: one circuit busy per rack", "step": 0, "rack": 0, "focus": True,
          "text": "Rack 0 only talks to rack 1, so only that circuit carries data."},
         {"label": "Slot 2: rack 0 is idle", "step": 1, "rack": 0, "focus": True,
          "text": "Rack 0 is not connected to rack 1 this slot: nothing to send."}])
    add("3-permutation-rotorlb.trace.json", "3 · Same permutation with RotorLB: two-hop load balancing", tr,
        "Same demand as scenario 2, but RotorLB offers spare capacity on every circuit to its "
        "peers and relays their traffic one extra hop (Valiant load balancing).",
        [f"Slot 1 already has aqua arrows: racks forward their neighbour-bound traffic through "
         "every connected rack (new indirect).",
         "From slot 2 on, orange arrows deliver that stored traffic on its second hop — never in "
         "the same slot it arrived (look at H vs N in the rack panel).",
         f"The same {d.sum() / C:.0f} circuit-slots of traffic are delivered in {dr} slots instead of "
         f"{dd} with one-hop (peak throughput {max(s['throughput_active'] for s in tr['steps']):.2f} vs "
         f"{max(s['throughput_active'] for s in td['steps']):.3f})."],
        [{"label": "Slot 1: rack 0 spreads its traffic", "step": 0, "rack": 0, "focus": True,
          "kinds": ["direct", "indirect"],
          "text": "Rack 0 sends direct to rack 1 and indirect (aqua) to its other peers, as accepted."},
         {"label": "Slot 1, slot end: held two-hop data", "step": 0, "rack": 2, "which": "end",
          "text": "Rack 2's H bars: data it accepted this slot, forwardable only from the next slot."},
         {"label": "Slot 2: second hops", "step": 1, "rack": 1, "focus": True, "kinds": ["second_hop"],
          "text": "Orange arrows into rack 1 carry rack 0's traffic that went through intermediates."}])

    # 4 ----------------------------------------------------------- the paper's Fig 5 worked example
    s4 = Schedule(4, [SwitchSchedule(SLOT_NS, RECONF_NS, 0, [[1, 0, 3, 2], [2, 3, 0, 1], [3, 2, 1, 0]])])
    d = np.zeros((4, 4))
    d[0, 1], d[0, 2], d[1, 2], d[1, 3] = 0.75 * C, 0.25 * C, 1 * C, 1 * C
    stored = [(0, 3, 1, 0.25 * C), (0, 3, 2, 0.5 * C)]  # rack R1 holds two-hop data for R2, R3
    t = _run(s4, d, "rotorlb", 1, "RotorNet paper Fig 5: R1..R4 = racks 0..3; slot 1 connects R1<->R2",
             stored=stored)
    acc = next(m for m in t["steps"][0]["rlb"] if m["kind"] == "accept" and m["from"] == 0 and m["to"] == 1)
    a3, a4 = acc["alloc"][2] / C, acc["alloc"][3] / C
    assert abs(a3 - 0.25) < 1e-12 and abs(a4 - 0.75) < 1e-12, "Fig 5: R1 accepts 0.25 for R3, 0.75 for R4"
    p1 = {(x["kind"], x["from"], x["to"]): x["bytes"] / C for x in t["steps"][0]["transfers"]}
    assert abs(p1[("second_hop", 0, 1)] - 0.25) < 1e-12 and abs(p1[("direct", 0, 1)] - 0.75) < 1e-12, "Fig 5 phase 1"
    add("4-paper-fig5.trace.json", "4 · RotorNet paper Fig 5 worked example (racks 0-3 = R1-R4)", t,
        "Replays Fig 5 / Sec 5.2. R1 (rack 0) starts with 0.75 local + 0.25 stored for R2 and "
        "0.25 local + 0.5 stored for R3; R2 (rack 1) has 1 unit each for R3 and R4. Slot 1 "
        "connects R1<->R2. Units: 1 = one circuit-slot.",
        ["Phase 1: R1 fills its circuit to R2 with the 0.25 stored (orange) + 0.75 local (blue).",
         f"Phase 2: R2 offers 1 unit each for R3 and R4. R1 can buffer only 1 - 0.75 = 0.25 more "
         f"for R3, so it accepts {a3:.2f} for R3 and {a4:.2f} for R4 (rack panel, RotorLB table).",
         "Phase 3: R2 forwards exactly that (aqua arrow 1 -> 0, parts: R3 0.25, R4 0.75)."],
        [{"label": "Slot 1 · R1's view", "step": 0, "rack": 0,
          "text": "Rack 0's RotorLB table: 'we accept' 1.00 from rack 1 = 0.25 (R3) + 0.75 (R4)."},
         {"label": "Slot 1 · R1 at slot end", "step": 0, "rack": 0, "which": "end",
          "text": "H bars at rack 0: the 0.25 for R3 and 0.75 for R4 just received from R2."}])

    # 5 ------------------------------------------------- elephant flow + background: delivery bound
    d = dm.random_binary(8, 10, 5, 0.25 * C)
    d[0, 5] = 6 * C
    t = _run(s8, d, "rotorlb", 4, "Elephant: rack 0 -> rack 5 with 6 circuit-slots, plus 10 small (0.25) pairs")
    k_ind = first_step_with(t, lambda x: x["kind"] == "indirect" and x["from"] == 0
                            and any(dst == 5 for dst, _ in x.get("parts", [])))
    vias = sorted({x["to"] for s in t["steps"] for x in s["transfers"]
                   if x["kind"] == "indirect" and x["from"] == 0 and any(dst == 5 for dst, _ in x["parts"])})
    n_m = t["meta"]["n_m"]
    worst = check_two_hop_bound(t, 0, 5)
    assert 1 < worst <= n_m + 1, f"elephant two-hop delay {worst} slots exceeds N_m + 1"
    add("5-elephant.trace.json", "5 · One elephant flow + light background: bounded two-hop delivery", t,
        "Rack 0 has 6 circuit-slots for rack 5 (one-hop alone would need 6 cycles = 12 slots); "
        "10 random pairs carry 0.25 each.",
        [f"RotorLB relays the elephant through racks {', '.join(map(str, vias))} (aqua from rack 0, "
         "parts 'dst 5').",
         f"Every relayed byte reaches rack 5 within {worst} slots of its first hop, inside the "
         f"N_m + 1 = {n_m + 1} slot bound (orange arrows into rack 5, src 0).",
         f"All traffic is delivered by slot {drained_slot(t)} instead of 12."],
        [{"label": "Elephant leaves rack 0", "step": k_ind, "rack": 0, "focus": True, "kinds": ["direct", "indirect"],
          "text": "Direct to rack 5 when connected, otherwise indirect through accepting peers."},
         {"label": "Arrivals at rack 5", "step": min(k_ind + 1, len(t["steps"]) - 1), "rack": 5, "focus": True,
          "kinds": ["direct", "second_hop"], "text": "Second hops (orange) deliver the relayed elephant data."}])

    # 6 ------------------------------------------------------------------------ sandbox (mixed)
    d = dm.permutation(8, 1, 3 * C) + dm.random_binary(8, 12, 7, 1.5 * C)
    t = _run(s8, d, "rotorlb", 4, "Mixed: permutation (3 circuit-slots) + 12 random pairs (1.5)")
    add("6-mixed.trace.json", "6 · Sandbox: permutation + random pairs", t,
        "A busier mix to explore freely: click racks, toggle traffic kinds, and compare slot start vs end.",
        ["Use 'show only transfers touching the selected rack' to follow one rack.",
         f"Everything drains by slot {drained_slot(t)}."],
        [])

    _rotornet_connection_scenarios(add, lay8)
    _opera_scenarios(add)
    _opera_packet_scenario(add)
    (out / "index.json").write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n")
    return entries


if __name__ == "__main__":
    for e in build():
        print(f"{e['file']:40s} {e['title']}")
