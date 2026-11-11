"""SST config: Opera (or any rotor schedule) in packet mode (PLAN 3.2+; design §7).

Normally invoked through rotortools.packet.run_packet(). Model options:
  --schedule S.sched --routes-dir DIR --flows F.htsim --slice-ns N --n-slices K --stop 10ms
  --outdir OUT [--hosts-per-rack 6] [--link-rate 10Gb/s] [--queue-lowlat 12000]
"""
import argparse
import sys

import sst
from rotortools.schedule import read_schedule

LINK_LATENCY = "250ns"  # rack<->switch; 500 ns ToR-to-ToR (Opera Sec 5)

p = argparse.ArgumentParser()
p.add_argument("--schedule", required=True)
p.add_argument("--routes-dir", required=True)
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
a = p.parse_args(sys.argv[1:])

sched = read_schedule(a.schedule)
sst.setProgramOption("stop-at", a.stop)
switches = []
for s in range(len(sched.switches)):
    sw = sst.Component(f"switch{s}", "rotorsim.RotorSwitch")
    sw.addParams({"id": s, "schedule_file": a.schedule})
    switches.append(sw)
for r in range(sched.n_racks):
    rack = sst.Component(f"rack{r}", "rotorsim.Rack")
    rack.addParams({
        "id": r, "schedule_file": a.schedule, "mode": "packet", "outdir": a.outdir,
        "link_rate": a.link_rate, "host_rate": a.link_rate, "hosts_per_rack": a.hosts_per_rack,
        "queue_bytes_lowlat": a.queue_lowlat, "slice": f"{a.slice_ns}ns", "n_slices": a.n_slices,
        "routes_file": f"{a.routes_dir}/rack{r}.routes", "flow_file": a.flows,
        "lowlat_cutoff": a.lowlat_cutoff, "queue_bytes_ctrl": a.queue_high, "ndp": a.ndp,
        "ndp_cwnd": a.cwnd, "seed": a.seed})
    for s, sw in enumerate(switches):
        sst.Link(f"r{r}_s{s}").connect((rack, f"uplink{s}", LINK_LATENCY), (sw, f"port{r}", LINK_LATENCY))
