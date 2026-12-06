"""SST config: Opera (or any rotor schedule) in packet mode (PLAN 3.2+; design §7).

Normally invoked through rotortools.packet.run_packet(). Model options:
  --schedule S.sched --routes-dir DIR --flows F.htsim --slice-ns N --n-slices K --stop 10ms
  --outdir OUT [--hosts-per-rack 6] [--link-rate 10Gb/s] [--queue-lowlat 12000]
"""
import argparse
import os
import sys

import sst
from rotortools.schedule import read_schedule

LINK_LATENCY = "250ns"  # rack<->switch; 500 ns ToR-to-ToR (Opera Sec 5)

p = argparse.ArgumentParser()
p.add_argument("--schedule", required=True)
p.add_argument("--routes-dir", default="", help="per-rack route files (low-latency traffic); '' = none")
p.add_argument("--flows", required=True)
p.add_argument("--slice-ns", type=int, required=True)
p.add_argument("--n-slices", type=int, required=True)
p.add_argument("--stop", required=True)
p.add_argument("--stop-on-completion", action="store_true", help="end after all inter-rack flows are delivered; --stop is still the maximum")
p.add_argument("--outdir", required=True)
p.add_argument("--hosts-per-rack", type=int, default=6)
p.add_argument("--link-rate", default="10Gb/s")
p.add_argument("--queue-lowlat", type=float, default=12000)
p.add_argument("--lowlat-cutoff", type=int, default=15_000_000)
p.add_argument("--queue-high", type=float, default=12000)
p.add_argument("--ndp", type=int, default=1)
p.add_argument("--cwnd", type=int, default=20)
p.add_argument("--seed", type=int, default=1)
p.add_argument("--rlb", type=int, default=0, help="1 = bulk flows use RotorLB via an RlbMaster")
p.add_argument("--rlb-epsilon-ns", type=float, default=None,
               help="Opera: epsilon of the circuit's last slice (default slice - r, i.e. the usable circuit time)")
p.add_argument("--rlb-F", type=float, default=1.0, help="opera-sim RlbModule::_F")
p.add_argument("--trace", type=int, default=0, help="1 = per-packet trace JSONL (visualizer; small runs only)")
p.add_argument("--util-period-ns", type=int, default=0, help="> 0: per-rack downlink bytes per period")
# StopRotor (PLAN Phase 5; D18, D19; docs/design/stoprotor.md). Needs --rlb 1.
p.add_argument("--stop-policy", default="none", choices=["none", "script", "leftover"])
p.add_argument("--stop-metric", default="sum", choices=["sum", "max"])
p.add_argument("--max-stopped", type=int, default=1)
p.add_argument("--min-leftover", type=float, default=0, help="X, bytes")
p.add_argument("--wait-weight", type=float, default=0, help="w")
p.add_argument("--wait-lookahead", type=int, default=1)
p.add_argument("--leftover-scope", default="all", choices=["all", "direct"])
p.add_argument("--preempt", type=int, default=1, help="1 = bumping on")
p.add_argument("--min-rotating", type=int, default=3)
p.add_argument("--allow-below-min-rotating", type=int, default=0)
p.add_argument("--ctrl-latency-ns", type=int, default=10_000)
p.add_argument("--stopped-lowlat", default="share", choices=["share", "exclude"])
p.add_argument("--hold-aware", type=int, default=0, help="StopRotor change 1: RotorLB avoids/undoes stranding by holds")
p.add_argument("--held-boost", type=int, default=0, help="StopRotor change 2: a host may fill a held circuit")
p.add_argument("--script-switch", type=int, default=-1)
p.add_argument("--script-from-ns", type=int, default=0)
p.add_argument("--script-until-ns", type=int, default=0)
p.add_argument("--stop-log", type=int, default=0, help="1 = controller writes stops.csv and slices.csv")
p.add_argument("--live-routing", type=int, default=0, help="test: route from the live map from t = 0")
# SeriesRotor (PLAN Phase 7; docs/design/seriesrotor.md). Needs --rlb 1.
p.add_argument("--relay-needs-direct", type=int, default=0,
               help="1 = RotorLB never relays towards a rack with no direct circuit in the schedule")
p.add_argument("--direct-wait", type=int, default=0,
               help="> 0: look-ahead in slices; hosts keep for their upcoming direct circuits what those can carry")
a = p.parse_args(sys.argv[1:])
if a.stop_policy != "none" and not a.rlb:
    sys.exit("--stop-policy needs --rlb 1 (the controller lives in the RotorLB master)")

sched = read_schedule(a.schedule)
u = len(sched.switches)
r_ns = sched.switches[0].reconfig_ns
dwell_ns = sched.switches[0].dwell_ns
# Usable circuit time = dwell - reconfiguration. Opera: (u - 1) * slice + epsilon (opera-sim
# RlbModule _slot_time); RotorNet (dwell = one slot): the slot's active time.
rlb_slot_ns = dwell_ns - r_ns if a.rlb_epsilon_ns is None else dwell_ns - a.slice_ns + a.rlb_epsilon_ns
rate_Bps = float(a.link_rate.replace("Gb/s", "")) * 1e9 / 8 if a.link_rate.endswith("Gb/s") else float(a.link_rate.rstrip("b/s")) / 8
max_pkts = int((a.rlb_F / u) * (rate_Bps / 1500) * rlb_slot_ns * 1e-9)  # opera-sim RlbModule::_max_pkts
sst.setProgramOption("stop-at", a.stop)
switches = []
for s in range(len(sched.switches)):
    sw = sst.Component(f"switch{s}", "rotorsim.RotorSwitch")
    sw.addParams({"id": s, "schedule_file": a.schedule, "trace": a.trace, "outdir": a.outdir,
                  "verbose": int(os.environ.get("ROTORSIM_SW_VERBOSE", "0"))})  # debug: log drops
    switches.append(sw)
master = None
if a.rlb:
    master = sst.Component("rlbmaster", "rotorsim.RlbMaster")
    master.addParams({"schedule_file": a.schedule, "hosts_per_rack": a.hosts_per_rack, "max_pkts": max_pkts, "seed": a.seed,
                      "tick": f"{a.slice_ns}ns"})
    master.addParams({"stop_policy": a.stop_policy, "stop_metric": a.stop_metric, "max_stopped": a.max_stopped,
                      "min_leftover": a.min_leftover, "wait_weight": a.wait_weight,
                      "wait_lookahead": a.wait_lookahead, "leftover_scope": a.leftover_scope, "preempt": a.preempt, "min_rotating": a.min_rotating,
                      "allow_below_min_rotating": a.allow_below_min_rotating,
                      "ctrl_latency": f"{a.ctrl_latency_ns}ns", "script_switch": a.script_switch,
                      "script_from": f"{a.script_from_ns}ns", "script_until": f"{a.script_until_ns}ns",
                      "outdir": a.outdir if (a.stop_log or a.stop_policy != "none") else "",
                      "hold_aware": a.hold_aware, "held_boost": a.held_boost})
    if a.relay_needs_direct:
        master.addParams({"relay_needs_direct": 1})
    if a.direct_wait:
        master.addParams({"direct_wait": a.direct_wait})
    if a.stop_policy != "none":
        for s, sw in enumerate(switches):
            sst.Link(f"ctl_s{s}").connect((master, f"switch{s}", "1ns"), (sw, "ctrl", "1ns"))
for r in range(sched.n_racks):
    rack = sst.Component(f"rack{r}", "rotorsim.Rack")
    rack.addParams({
        "id": r, "schedule_file": a.schedule, "mode": "packet", "outdir": a.outdir,
        "link_rate": a.link_rate, "host_rate": a.link_rate, "hosts_per_rack": a.hosts_per_rack,
        "queue_bytes_lowlat": a.queue_lowlat, "slice": f"{a.slice_ns}ns", "n_slices": a.n_slices,
        "routes_file": f"{a.routes_dir}/rack{r}.routes" if a.routes_dir else "", "flow_file": a.flows,
        "stop_on_completion": int(a.stop_on_completion),
        "lowlat_cutoff": a.lowlat_cutoff, "queue_bytes_ctrl": a.queue_high, "ndp": a.ndp,
        "ndp_cwnd": a.cwnd, "seed": a.seed, "rlb_slot": f"{rlb_slot_ns}ns", "uplink_latency": LINK_LATENCY,
        "rlb_max_pkts": max_pkts, "util_period": f"{a.util_period_ns}ns", "trace": a.trace,
        "stopped_lowlat": a.stopped_lowlat, "live_routing": a.live_routing, "hold_aware": a.hold_aware})
    if master is not None:
        sst.Link(f"r{r}_rlb").connect((rack, "rlb", "1ns"), (master, f"rack{r}", "1ns"))
    for s, sw in enumerate(switches):
        sst.Link(f"r{r}_s{s}").connect((rack, f"uplink{s}", LINK_LATENCY), (sw, f"port{r}", LINK_LATENCY))
