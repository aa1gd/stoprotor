"""Build, validate, and generate `rotorsim-trace` files for the visualizer (PLAN 1.5).

Format: docs/trace-format.md (schema: docs/trace-format.schema.json).

Simulation components write JSON lines (out/rack<r>.jsonl, out/switch<s>.jsonl) when run with
trace=1. `build_trace()` merges them into one slot-indexed document. A step is one RotorNet
matching slot.

Opera (PLAN 4.1): `make_opera_trace()` writes one step per topology slice from the schedule alone
(mode "schedule": which switch reconfigures, the expander of the other u - 1, and, for small
networks, the BFS low-latency routes as a reference for the viewer's path tool).

CLI (inside the container):
    python3 -m rotortools.trace --racks 8 --switches 4 --demand permutation:1 \
        --bulk rotorlb --cycles 3 -o trace.json
    python3 -m rotortools.trace --opera --racks 8 --switches 4 --seed 1 -o opera8.json
    python3 -m rotortools.trace --opera-sim -o opera108.json      # the authors' 108-rack file
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from rotortools import __version__
from rotortools import demand as dm
from rotortools import opera as op
from rotortools import topology as tp
from rotortools.fluid import FluidResult, run_fluid
from rotortools.schedule import Schedule

FORMAT = "rotorsim-trace"
VERSION = 1
REPO = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO / "docs" / "trace-format.schema.json"
TRANSFER_KINDS = ("direct", "second_hop", "indirect")


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _parts(vec: list[float]) -> list[list[float]]:
    return [[i, b] for i, b in enumerate(vec) if b]


def build_trace(result: FluidResult, schedule: Schedule, description: str = "",
                demand: np.ndarray | None = None) -> dict:
    """Merge a traced fluid RotorNet run into one `rotorsim-trace` v1 document."""
    out = Path(result.workdir) / "out"
    sw0 = schedule.switches[0]
    dwell_ps = sw0.dwell_ns * 1000
    n_m = len(sw0.matchings)
    n_steps = result.cycles * n_m
    n_racks, n_sw = schedule.n_racks, len(schedule.switches)
    circuit_bytes = result.link_rate_bps / 8 * (sw0.dwell_ns - sw0.reconfig_ns) * 1e-9

    def step_of(t_ps: int) -> int:
        return t_ps // dwell_ps

    steps = [{
        "index": k, "cycle": k // n_m, "slot_in_cycle": k % n_m,
        "t_start_ns": k * sw0.dwell_ns, "t_active_end_ns": k * sw0.dwell_ns + sw0.dwell_ns - sw0.reconfig_ns,
        "t_end_ns": (k + 1) * sw0.dwell_ns,
        "switches": [], "transfers": [], "rlb": [], "drops": [],
        "queues": {"start": [], "end": []},
        "delivered": [0.0] * n_racks,
    } for k in range(n_steps)]

    for s in range(n_sw):
        for rec in _read_jsonl(out / f"switch{s}.jsonl"):
            k = step_of(rec["t_ps"])
            if k >= n_steps:
                continue
            if rec["type"] == "phase" and rec["state"] in ("ACTIVE", "STOPPED"):
                peer = schedule.switches[s].matchings[rec["matching"]]
                steps[k]["switches"].append({
                    "id": s, "state": rec["state"], "matching": rec["matching"],
                    "pairs": [[a, b] for a, b in enumerate(peer) if b > a]})
            elif rec["type"] == "drop":
                steps[k]["drops"].append({"switch": s, "from": rec["from"]})

    for r in range(n_racks):
        for rec in _read_jsonl(out / f"rack{r}.jsonl"):
            k = step_of(rec["t_ps"])
            if k >= n_steps:
                continue
            st = steps[k]
            if rec["type"] in ("slot_start", "slot_end"):
                q = {"rack": r, "L": rec["L"], "N": rec["N"]}
                if "H" in rec:
                    q["H"] = rec["H"]
                st["queues"]["start" if rec["type"] == "slot_start" else "end"].append(q)
            elif rec["type"] == "send" and rec["kind"] in TRANSFER_KINDS:
                t = {"switch": rec["switch"], "from": r, "to": rec["to"], "kind": rec["kind"],
                     "bytes": rec["bytes"]}
                if rec["kind"] == "second_hop":
                    t["parts"] = _parts(rec["vec"])          # [original source, bytes]
                    t["via"] = r
                elif rec["kind"] == "indirect":
                    t["parts"] = _parts(rec["vec"][:n_racks])  # [final dst, bytes]; rest = offsets
                    t["via"] = rec["to"]
                st["transfers"].append(t)
                if rec["kind"] != "indirect":
                    st["delivered"][rec["to"]] += rec["bytes"]
            elif rec["type"] == "send" and rec["kind"] == "offer":
                st["rlb"].append({"kind": "offer", "switch": rec["switch"], "from": r, "to": rec["to"],
                                  "L": rec["vec"][:-1], "capacity": rec["vec"][-1]})
            elif rec["type"] == "send" and rec["kind"] == "accept":
                st["rlb"].append({"kind": "accept", "switch": rec["switch"], "from": r, "to": rec["to"],
                                  "alloc": rec["vec"]})

    capacity = n_racks * n_sw * circuit_bytes
    for st in steps:
        st["switches"].sort(key=lambda x: x["id"])
        for key in ("start", "end"):
            st["queues"][key].sort(key=lambda x: x["rack"])
        st["transfers"].sort(key=lambda t: (TRANSFER_KINDS.index(t["kind"]), t["from"], t["to"]))
        st["rlb"].sort(key=lambda x: (x["kind"] != "offer", x["from"], x["to"]))
        st["throughput_active"] = sum(st["delivered"]) / capacity

    return {
        "format": FORMAT,
        "version": VERSION,
        "meta": {
            "network": "rotornet", "mode": "fluid", "step": "slot",
            "description": description, "generator": f"rotortools {__version__}",
            "n_racks": n_racks, "n_switches": n_sw, "n_m": n_m, "cycles": result.cycles,
            "slot_ns": sw0.dwell_ns, "reconfig_ns": sw0.reconfig_ns,
            "link_rate_bps": result.link_rate_bps, "circuit_bytes": circuit_bytes,
            "bulk": result.bulk, "units": "bytes",
        },
        "schedule": {"switches": [
            {"id": s, "dwell_ns": sw.dwell_ns, "reconfig_ns": sw.reconfig_ns,
             "offset_ns": sw.offset_ns, "matchings": sw.matchings}
            for s, sw in enumerate(schedule.switches)]},
        "demand": demand.tolist() if demand is not None else None,
        "steps": steps,
    }


def validate(trace: dict) -> None:
    """Raise jsonschema.ValidationError if `trace` does not match the v1 schema."""
    import jsonschema
    schema = json.loads(SCHEMA_PATH.read_text())
    jsonschema.validate(trace, schema)


def parse_demand(spec: str, n: int, amount: float) -> np.ndarray:
    """'uniform' | 'permutation[:shift]' | 'random:<n_flows>:<seed>' | 'file:<csv>'."""
    kind, *args = spec.split(":")
    if kind == "uniform":
        return dm.uniform(n, amount)
    if kind == "permutation":
        return dm.permutation(n, int(args[0]) if args else 1, amount)
    if kind == "random":
        return dm.random_binary(n, int(args[0]), int(args[1]), amount)
    if kind == "file":
        return np.loadtxt(args[0], delimiter=",")
    raise ValueError(f"unknown demand spec {spec!r}")


def make_trace(n_racks: int | None, n_switches: int | None, demand: str, bulk: str, cycles: int,
               slot_ns: int = 100_000, reconfig_ns: int = 10_000, amount_slots: float = 3.0,
               crossover16: bool = False, seed: int | None = None, description: str = "") -> dict:
    """Run a small traced fluid RotorNet simulation and return the merged trace.
    `amount_slots`: demand per nonzero pair, in circuit-slots (multiples of the bytes one
    circuit carries in one slot); finite amounts make queues visibly drain."""
    layout = tp.crossover16_layout() if crossover16 else tp.rotornet_layout(n_racks, n_switches, seed)
    sched = tp.to_schedule(layout, slot_ns, reconfig_ns)
    circuit = 10e9 / 8 * (slot_ns - reconfig_ns) * 1e-9
    d = parse_demand(demand, layout.n_racks, amount_slots * circuit)
    res = run_fluid(sched, d, cycles=cycles, bulk=bulk, trace=True)
    desc = description or (f"{layout.n_racks} racks, {layout.n_switches} switches, demand {demand} "
                           f"x {amount_slots} circuit-slots, bulk {bulk}, {cycles} cycles")
    return build_trace(res, sched, desc, d)


def make_rotornet_schedule_trace(layout: "tp.RotorNetLayout", slot_ns: int, reconfig_ns: int, cycles: int = 2,
                                 description: str = "", link_rate_bps: float = 10e9) -> dict:
    """Schedule-only RotorNet trace: one step per slot, no traffic (the connections view). Every
    switch holds matching `slot` of its list and all switches reconfigure together in the last
    `reconfig_ns` of the slot (RotorNet Fig 3), so no switch is marked RECONFIGURING. An idle
    switch (padding when the matchings do not fill every switch) has no pairs."""
    sched = tp.to_schedule(layout, slot_ns, reconfig_ns)
    n, n_m = layout.n_racks, layout.n_m
    steps = []
    for k in range(cycles * n_m):
        kk = k % n_m
        sws = [{"id": s, "state": "ACTIVE", "matching": kk,
                "pairs": [[a, b] for a, b in enumerate(sw[kk]) if b > a]} for s, sw in enumerate(layout.per_switch)]
        steps.append({"index": k, "cycle": k // n_m, "slot_in_cycle": kk,
                      "t_start_ns": k * slot_ns, "t_active_end_ns": (k + 1) * slot_ns - reconfig_ns,
                      "t_end_ns": (k + 1) * slot_ns, "switches": sws, "transfers": [], "rlb": [], "drops": [],
                      "queues": {"start": [], "end": []}, "delivered": [0.0] * n, "throughput_active": 0.0})
    return {
        "format": FORMAT, "version": VERSION,
        "meta": {
            "network": "rotornet", "mode": "schedule", "step": "slot",
            "description": description, "generator": f"rotortools {__version__}",
            "n_racks": n, "n_switches": layout.n_switches, "n_m": n_m, "cycles": cycles,
            "slot_ns": slot_ns, "reconfig_ns": reconfig_ns, "link_rate_bps": link_rate_bps,
            "circuit_bytes": link_rate_bps / 8 * (slot_ns - reconfig_ns) * 1e-9,
            "bulk": "rotorlb", "units": "bytes",
        },
        "schedule": {"switches": [
            {"id": s, "dwell_ns": sw.dwell_ns, "reconfig_ns": sw.reconfig_ns, "offset_ns": sw.offset_ns,
             "matchings": sw.matchings} for s, sw in enumerate(sched.switches)]},
        "demand": None,
        "steps": steps,
    }


ROUTES_MAX_RACKS = 16      # embed per-slice routes only for small traces (n^2 entries per slice)


def _opera_steps(lay: "op.OperaLayout", slice_ns: int, reconfig_ns: int, n_steps: int) -> list[dict]:
    """One empty step per slice: every switch's matching and state (the switch reconfiguring at the
    end of the slice is RECONFIGURING), plus the embedded routes for small networks."""
    n, u, ns = lay.n_racks, lay.n_switches, lay.n_slices
    routes = op.routes_bfs(lay, allow_unreachable=True) if n <= ROUTES_MAX_RACKS else None
    steps = []
    for k in range(n_steps):
        kk = k % ns
        sws = []
        for s in range(u):
            m = lay.matching_index(s, kk)
            peer = lay.per_switch[s][m]
            sws.append({"id": s, "state": "RECONFIGURING" if s == lay.reconfiguring_after(kk) else "ACTIVE",
                        "matching": m, "pairs": [[a, b] for a, b in enumerate(peer) if b > a]})
        st = {"index": k, "cycle": k // ns, "slot_in_cycle": kk,
              "t_start_ns": k * slice_ns, "t_active_end_ns": (k + 1) * slice_ns - reconfig_ns,
              "t_end_ns": (k + 1) * slice_ns, "switches": sws, "transfers": [], "rlb": [], "drops": [],
              "queues": {"start": [], "end": []}, "delivered": [0.0] * n, "throughput_active": 0.0}
        if routes is not None:
            st["routes"] = [{"src": a, "dst": b, "hops": hops} for (a, b), hops in sorted(routes[kk].items())]
        steps.append(st)
    return steps


# DataEvent::Kind and TClass (sst/rotorsim/events.h)
PKT_DATA, PKT_HEADER, PKT_PULL, PKT_ACK, PKT_NACK = 1, 2, 3, 4, 5
PKT_KIND_NAME = {0: "probe", 1: "data", 2: "header", 3: "pull", 4: "ack", 5: "nack"}
EVENT_TYPES = ("trim", "nack", "rtx", "bounce", "hdrop", "rlb_nack", "rlb_exp", "rlb_store", "done")


def build_packet_trace(res, lay: "op.OperaLayout", slice_ns: int, reconfig_ns: int, n_steps: int,
                       lowlat_cutoff: int, hosts_per_rack: int, description: str = "",
                       link_rate_bps: float = 10e9) -> dict:
    """Merge a traced packet-mode Opera run (`run_packet(..., trace=True)`) into one trace with a
    step per slice (PLAN 4.1 stage B; docs/trace-format.md "Opera packet traces").

    Per slice: rack-to-rack hops aggregated into transfers (low-latency data per flow and hop;
    trimmed headers; ACK/NACK/PULL control; bulk RotorLB as direct / indirect / second_hop, as in
    RotorNet), events (trims, NACKs, retransmissions, RotorLB requeues, completions), switch drops,
    bytes delivered to each final rack, and per-class queue snapshots at the slice start and end.
    The peer rack of a hop is the matching its rotor switch holds at the departure time."""
    H, n, u, ns = hosts_per_rack, lay.n_racks, lay.n_switches, lay.n_slices
    out = Path(res.workdir) / "out"
    slice_ps = slice_ns * 1000
    steps = _opera_steps(lay, slice_ns, reconfig_ns, n_steps)
    circuit_bytes = link_rate_bps / 8 * (slice_ns - reconfig_ns) * 1e-9

    # flows: id = line index in the flow file the racks read (rack.cc Rack::setup)
    flows = []
    for i, line in enumerate((Path(res.workdir) / "flows.htsim").read_text().splitlines()):
        v = line.split()
        if len(v) < 4:
            continue
        src, dst, nbytes, start = int(v[0]), int(v[1]), int(v[2]), int(v[3])
        tag = v[4] if len(v) > 4 else ""
        bulk = tag == "bulk" or (tag != "lowlat" and nbytes >= lowlat_cutoff)
        flows.append({"id": i, "src_host": src, "dst_host": dst, "src": src // H, "dst": dst // H,
                      "bytes": nbytes, "start_ns": start, "class": "bulk" if bulk else "lowlat",
                      "by": "tag" if tag else "size", "end_ns": None, "hops": None})
    by_id = {f["id"]: f for f in flows}

    def peer(s: int, r: int, t_ps: int) -> int:
        k = (t_ps // slice_ps) % ns
        return lay.per_switch[s][lay.matching_index(s, k)][r]

    agg = [dict() for _ in range(n_steps)]       # per step: key -> transfer
    ev = [dict() for _ in range(n_steps)]        # per step: key -> event
    pq_start = [[None] * n for _ in range(n_steps + 1)]
    for r in range(n):
        f = out / f"rack{r}.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            d = json.loads(line)
            t, typ = d["t_ps"], d["type"]
            k = t // slice_ps
            if typ == "q":
                if k <= n_steps and t % slice_ps == 0:
                    pq_start[k][r] = {"rack": r, "up": d["up"], "nic": d["nic"], "down": d["down"],
                                      "ll": d["ll"], "rl": d["rl"], "rn": d["rn"]}
                continue
            if typ == "done":
                fl = by_id[d["f"]]
                fl["end_ns"], fl["hops"] = t / 1000, d["hops"]
            if k >= n_steps:
                continue
            if typ == "hop":
                s, kind, c = d["up"], d["k"], d["c"]
                p = peer(s, r, t)
                if p < 0:
                    raise ValueError(f"rack {r} sent on switch {s} with no circuit at {t} ps")
                tns = t / 1000
                if c == 1 and kind == PKT_DATA:                       # bulk (RotorLB)
                    fin, org = d["fin"] // H, d["org"] // H
                    if p != fin:
                        tk, part = "indirect", fin
                    elif r != org:
                        tk, part = "second_hop", org
                    else:
                        tk, part = "direct", None
                    key = (tk, s, r, p)
                    x = agg[k].setdefault(key, {"switch": s, "from": r, "to": p, "kind": tk, "bytes": 0.0,
                                                "packets": 0, "t_first_ns": tns, "t_last_ns": tns, "_parts": {}})
                    if part is not None:
                        x["_parts"][part] = x["_parts"].get(part, 0.0) + d["pay"]
                    if tk == "second_hop":
                        x["via"] = r
                    if tk == "indirect":
                        x["via"] = p
                    if p == fin:
                        steps[k]["delivered"][p] += d["pay"]
                elif kind == PKT_DATA:                                # low-latency data
                    key = ("lowlat", d["f"], s, r, p)
                    x = agg[k].setdefault(key, {"switch": s, "from": r, "to": p, "kind": "lowlat", "bytes": 0.0,
                                                "packets": 0, "flow": d["f"], "t_first_ns": tns, "t_last_ns": tns})
                    x["bytes"] += d["pay"]
                    if p == d["dst"] // H:
                        steps[k]["delivered"][p] += d["pay"]
                elif kind == PKT_HEADER:                              # trimmed: payload lost
                    key = ("header", d["f"], s, r, p)
                    x = agg[k].setdefault(key, {"switch": s, "from": r, "to": p, "kind": "header", "bytes": 0.0,
                                                "packets": 0, "flow": d["f"], "t_first_ns": tns, "t_last_ns": tns})
                    x["bytes"] += d["b"]
                else:                                                 # ACK / NACK / PULL
                    key = ("ctrl", s, r, p)
                    x = agg[k].setdefault(key, {"switch": s, "from": r, "to": p, "kind": "ctrl", "bytes": 0.0,
                                                "packets": 0, "acks": 0, "nacks": 0, "pulls": 0,
                                                "t_first_ns": tns, "t_last_ns": tns})
                    x["bytes"] += d["b"]
                    x[{PKT_ACK: "acks", PKT_NACK: "nacks", PKT_PULL: "pulls"}[kind]] += 1
                if x["kind"] in ("direct", "indirect", "second_hop"):
                    x["bytes"] += d["pay"]
                x["packets"] += 1
                x["t_first_ns"] = min(x["t_first_ns"], tns)
                x["t_last_ns"] = max(x["t_last_ns"], tns)
            elif typ in EVENT_TYPES:
                extra = d.get("why") or (("up" if d["port"] >= 2 * H else "down") if "port" in d else None)
                key = (typ, r, d["f"], extra)
                e = ev[k].setdefault(key, {"type": typ, "rack": r, "flow": d["f"], "count": 0})
                if typ == "trim":
                    e["where"] = f"uplink S{d['port'] - 2 * H}" if d["port"] >= 2 * H else "downlink"
                elif extra:
                    e["why"] = extra
                e["count"] += 1
    for s in range(u):
        f = out / f"switch{s}.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            d = json.loads(line)
            k = d["t_ps"] // slice_ps
            if d["type"] == "drop" and k < n_steps:
                drop = {"switch": s, "from": d["from"]}
                if "f" in d:
                    drop.update({"flow": d["f"], "kind": PKT_KIND_NAME.get(d["k"], "other"),
                                 "class": "bulk" if d["c"] == 1 else "lowlat"})
                steps[k]["drops"].append(drop)

    order = {"lowlat": 0, "header": 1, "ctrl": 2, "direct": 3, "indirect": 4, "second_hop": 5}
    capacity = n * u * circuit_bytes
    for k, st in enumerate(steps):
        tr = []
        for x in agg[k].values():
            parts = x.pop("_parts", None)
            if parts:
                x["parts"] = [[i, b] for i, b in sorted(parts.items())]
            tr.append(x)
        tr.sort(key=lambda x: (order[x["kind"]], x.get("flow", -1), x["from"], x["to"], x["switch"]))
        st["transfers"] = tr
        st["events"] = sorted(ev[k].values(), key=lambda e: (EVENT_TYPES.index(e["type"]), e["rack"], e["flow"]))
        st["throughput_active"] = sum(st["delivered"]) / capacity
        st["pkt_queues"] = {"start": [q for q in pq_start[k] if q and not _empty_snap(q)],
                            "end": [q for q in pq_start[k + 1] if q and not _empty_snap(q)]}
    sched = op.to_schedule(lay, slice_ns, reconfig_ns)
    return {
        "format": FORMAT, "version": VERSION,
        "meta": {
            "network": "opera", "mode": "packet", "step": "slice",
            "description": description, "generator": f"rotortools {__version__}",
            "n_racks": n, "n_switches": u, "n_m": ns, "cycles": max(1, -(-n_steps // ns)),
            "slot_ns": slice_ns, "reconfig_ns": reconfig_ns, "link_rate_bps": link_rate_bps,
            "circuit_bytes": circuit_bytes, "bulk": "rotorlb", "units": "bytes",
            "hosts_per_rack": H, "lowlat_cutoff": lowlat_cutoff,
        },
        "schedule": {"switches": [
            {"id": s, "dwell_ns": sw.dwell_ns, "reconfig_ns": sw.reconfig_ns, "offset_ns": sw.offset_ns,
             "matchings": sw.matchings} for s, sw in enumerate(sched.switches)]},
        "demand": None,
        "flows": flows,
        "steps": steps,
    }


def _empty_snap(q: dict) -> bool:
    """A rack with nothing queued anywhere: left out of pkt_queues (the viewer reads it as empty)."""
    return not (any(any(c) for c in q["up"]) or any(q["nic"]) or any(q["down"]) or any(q["ll"])
                or any(q["rl"]) or any(q["rn"]))


def make_opera_packet_trace(lay: "op.OperaLayout", flows, slice_ns: int, reconfig_ns: int, n_steps: int,
                            lowlat_cutoff: int = 15_000_000, hosts_per_rack: int = 6, description: str = "",
                            stop_ns: int | None = None, **run_kw) -> tuple[dict, "object"]:
    """Run a small traced Opera packet simulation (NDP + RotorLB) and return (trace, result).
    The simulation runs to `stop_ns`, and at least 1 us past the last step so that the queue
    snapshot at the end of the last step is taken."""
    import tempfile
    from rotortools.packet import run_packet
    routes = op.write_routes(lay, Path(tempfile.mkdtemp(prefix="routes_")))
    stop = max(stop_ns or 0, n_steps * slice_ns + 1_000)
    res = run_packet(op.to_schedule(lay, slice_ns, reconfig_ns), routes, flows, slice_ns, lay.n_slices,
                     f"{stop}ns", hosts_per_rack=hosts_per_rack, rlb=True, lowlat_cutoff=lowlat_cutoff,
                     trace=True, **run_kw)
    tr = build_packet_trace(res, lay, slice_ns, reconfig_ns, n_steps, lowlat_cutoff, hosts_per_rack, description)
    return tr, res


def make_opera_trace(lay: "op.OperaLayout", slice_ns: int, reconfig_ns: int, cycles: int = 1,
                     description: str = "", link_rate_bps: float = 10e9) -> dict:
    """Schedule-only Opera trace (PLAN 4.1): one step per slice. In slice k every switch holds
    matching `lay.matching_index(s, k)`; the switch `lay.reconfiguring_after(k)` is marked
    RECONFIGURING: its circuits are up until `t_active_end_ns` and go down for the last
    `reconfig_ns`, so low-latency routing avoids it for the whole slice (Opera Sec 4.1)."""
    n, u, ns = lay.n_racks, lay.n_switches, lay.n_slices
    sched = op.to_schedule(lay, slice_ns, reconfig_ns)
    steps = _opera_steps(lay, slice_ns, reconfig_ns, cycles * ns)
    return {
        "format": FORMAT, "version": VERSION,
        "meta": {
            "network": "opera", "mode": "schedule", "step": "slice",
            "description": description, "generator": f"rotortools {__version__}",
            "n_racks": n, "n_switches": u, "n_m": ns, "cycles": cycles,
            "slot_ns": slice_ns, "reconfig_ns": reconfig_ns, "link_rate_bps": link_rate_bps,
            "circuit_bytes": link_rate_bps / 8 * (slice_ns - reconfig_ns) * 1e-9,
            "bulk": "rotorlb", "units": "bytes",
        },
        "schedule": {"switches": [
            {"id": s, "dwell_ns": sw.dwell_ns, "reconfig_ns": sw.reconfig_ns, "offset_ns": sw.offset_ns,
             "matchings": sw.matchings} for s, sw in enumerate(sched.switches)]},
        "demand": None,
        "steps": steps,
    }


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Simulate a small RotorNet, or lay out an Opera schedule, "
                                            "and write a visualizer trace.")
    p.add_argument("--opera", action="store_true", help="Opera slice schedule from our generator (D11)")
    p.add_argument("--opera-sim", action="store_true",
                   help="Opera slice schedule from the authors' 108-rack topology file (its 60.5 us timing)")
    p.add_argument("--schedule-only", action="store_true",
                   help="RotorNet: write the connections only (no traffic, no simulation)")
    p.add_argument("--racks", type=int)
    p.add_argument("--switches", type=int)
    p.add_argument("--crossover16", action="store_true")
    p.add_argument("--seed", type=int)
    p.add_argument("--demand", default="permutation:1",
                   help="uniform | permutation[:shift] | random:<n_flows>:<seed> | file:<csv>")
    p.add_argument("--amount", type=float, default=3.0, help="demand per pair, in circuit-slots")
    p.add_argument("--bulk", choices=["direct", "rotorlb"], default="rotorlb")
    p.add_argument("--cycles", type=int, help="cycles to show (default: 3 for RotorNet, 1 for Opera)")
    p.add_argument("--slot-ns", type=int, default=100_000)
    p.add_argument("--reconfig-ns", type=int, default=10_000)
    p.add_argument("--description", default="")
    p.add_argument("-o", "--output", required=True)
    a = p.parse_args(argv)
    if a.opera_sim:
        from rotortools.workloads import opera_sim_dir
        from rotortools.operasim import OPERA_TOPOLOGY
        lay, _ = op.load_opera_sim(opera_sim_dir() / OPERA_TOPOLOGY)
        tr = make_opera_trace(lay, int(round(lay.timing_ns["slice_ns"])), int(round(lay.timing_ns["r_ns"])),
                              a.cycles or 1,
                              a.description or "The authors' Opera topology file: 108 racks, u = 6, 60.5 us slices")
        _write(tr, a.output)
        return
    if a.opera:
        if not (a.racks and a.switches):
            p.error("--opera needs --racks and --switches")
        lay = op.opera_layout(a.racks, a.switches, a.seed if a.seed is not None else 1)
        tr = make_opera_trace(lay, a.slot_ns, a.reconfig_ns, a.cycles or 1,
                              a.description or f"Opera, {a.racks} racks, u = {a.switches}, seed "
                              f"{a.seed if a.seed is not None else 1}, {a.slot_ns / 1000:g} us slices")
        _write(tr, a.output)
        return
    if not a.crossover16 and not (a.racks and a.switches):
        p.error("--racks and --switches are required unless --crossover16")
    if a.schedule_only:
        layout = tp.crossover16_layout() if a.crossover16 else tp.rotornet_layout(a.racks, a.switches, a.seed)
        tr = make_rotornet_schedule_trace(layout, a.slot_ns, a.reconfig_ns, a.cycles or 2,
                                          a.description or f"RotorNet, {layout.n_racks} racks, {layout.n_switches} "
                                          f"switches, {a.slot_ns / 1000:g} us slots (schedule only)")
        _write(tr, a.output)
        return
    tr = make_trace(a.racks, a.switches, a.demand, a.bulk, a.cycles or 3, a.slot_ns, a.reconfig_ns,
                    a.amount, a.crossover16, a.seed, a.description)
    _write(tr, a.output)


def _write(tr: dict, output: str) -> None:
    validate(tr)
    Path(output).write_text(json.dumps(tr, separators=(",", ":")))
    print(f"wrote {output}: {len(tr['steps'])} steps, "
          f"{Path(output).stat().st_size / 1024:.1f} KiB (schema v{VERSION} valid)")


if __name__ == "__main__":
    main()
