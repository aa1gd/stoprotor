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
a = p.parse_args(sys.argv[1:])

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
for r in range(sched.n_racks):
    rack = sst.Component(f"rack{r}", "rotorsim.Rack")
    rack.addParams({
        "id": r, "schedule_file": a.schedule, "mode": "packet", "outdir": a.outdir,
        "link_rate": a.link_rate, "host_rate": a.link_rate, "hosts_per_rack": a.hosts_per_rack,
        "queue_bytes_lowlat": a.queue_lowlat, "slice": f"{a.slice_ns}ns", "n_slices": a.n_slices,
        "routes_file": f"{a.routes_dir}/rack{r}.routes" if a.routes_dir else "", "flow_file": a.flows,
        "lowlat_cutoff": a.lowlat_cutoff, "queue_bytes_ctrl": a.queue_high, "ndp": a.ndp,
        "ndp_cwnd": a.cwnd, "seed": a.seed, "rlb_slot": f"{rlb_slot_ns}ns", "uplink_latency": LINK_LATENCY,
        "rlb_max_pkts": max_pkts, "util_period": f"{a.util_period_ns}ns", "trace": a.trace})
    if master is not None:
        sst.Link(f"r{r}_rlb").connect((rack, "rlb", "1ns"), (master, f"rack{r}", "1ns"))
    for s, sw in enumerate(switches):
        sst.Link(f"r{r}_s{s}").connect((rack, f"uplink{s}", LINK_LATENCY), (sw, f"port{r}", LINK_LATENCY))
