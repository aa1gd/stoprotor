"""SST config: RotorNet in fluid mode (PLAN steps 1.3+; design docs/design/rotorsim.md §6).

Normally invoked through rotortools.fluid.run_fluid(); usable directly too:
  sst --add-lib-path=sst/rotorsim/build configs/rotornet/fluid.py --model-options="\
      --schedule S.sched --demand D.csv --cycles 4 --outdir OUT [--bulk direct] [--link-rate 10Gb/s]"
Runs for exactly `cycles` RotorNet matching cycles (N_m x slot) and reports received bytes
per cycle (by send time) in OUT/rack<r>_rx.csv.
"""
import argparse
import sys

import sst
from rotortools.schedule import read_schedule

BULK = {"direct": "rotorsim.DirectOnly", "rotorlb": "rotorsim.RotorLB"}
LINK_LATENCY = "250ns"  # rack<->switch; 500 ns ToR-to-ToR (Opera Sec 5)

p = argparse.ArgumentParser()
p.add_argument("--schedule", required=True)
p.add_argument("--demand", required=True)
p.add_argument("--stored", default="", help="optional initial two-hop state CSV: rack,src,dst,bytes")
p.add_argument("--cycles", type=int, required=True)
p.add_argument("--outdir", required=True)
p.add_argument("--bulk", choices=sorted(BULK), default="direct")
p.add_argument("--link-rate", default="10Gb/s")
p.add_argument("--verbose", type=int, default=0)
p.add_argument("--trace", type=int, default=0, help="1 = write JSONL trace records to outdir")
a = p.parse_args(sys.argv[1:])

sched = read_schedule(a.schedule)
sw0 = sched.switches[0]
if any(sw.offset_ns or sw.dwell_ns != sw0.dwell_ns or len(sw.matchings) != len(sw0.matchings)
       for sw in sched.switches):
    sys.exit("fluid.py expects a RotorNet schedule (lockstep switches, offset 0)")
cycle_ns = sw0.dwell_ns * len(sw0.matchings)
sst.setProgramOption("stop-at", f"{a.cycles * cycle_ns}ns")

switches = []
for s in range(len(sched.switches)):
    sw = sst.Component(f"switch{s}", "rotorsim.RotorSwitch")
    sw.addParams({"id": s, "schedule_file": a.schedule, "trace": a.trace, "outdir": a.outdir})
    switches.append(sw)

for r in range(sched.n_racks):
    rack = sst.Component(f"rack{r}", "rotorsim.Rack")
    rack.addParams({"id": r, "schedule_file": a.schedule, "link_rate": a.link_rate,
                    "report_interval": f"{cycle_ns}ns", "outdir": a.outdir, "verbose": a.verbose,
                    "trace": a.trace})
    traffic = rack.setSubComponent("traffic", "rotorsim.DemandMatrixTraffic")
    traffic.addParams({"demand_file": a.demand, "stored_file": a.stored})
    rack.setSubComponent("bulk", BULK[a.bulk])
    for s, sw in enumerate(switches):
        sst.Link(f"r{r}_s{s}").connect((rack, f"uplink{s}", LINK_LATENCY), (sw, f"port{r}", LINK_LATENCY))
