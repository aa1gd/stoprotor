"""Teaching scenarios for the visualizer (PLAN 2.2): traces + "what to watch for" guides.

    python3 -m rotortools.scenarios            # (re)generate viz/scenarios/rotornet/* + index.json

Each scenario is a small fluid RotorNet run (4-8 racks, a few cycles). Facts quoted in the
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


def build(out: Path = OUT) -> list[dict]:
    """Regenerate every scenario into `out` (default viz/scenarios); returns the index entries."""
    lay8 = tp.rotornet_layout(8, 4)
    s8 = tp.to_schedule(lay8, SLOT_NS, RECONF_NS)
    entries = []

    def add(fname, title, trace, summary, watch, tour):
        (out / "rotornet").mkdir(parents=True, exist_ok=True)
        (out / "rotornet" / fname).write_text(json.dumps(trace, separators=(",", ":")))
        entries.append({"file": f"rotornet/{fname}", "title": title, "summary": summary,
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

    (out / "index.json").write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n")
    return entries


if __name__ == "__main__":
    for e in build():
        print(f"{e['file']:40s} {e['title']}")
