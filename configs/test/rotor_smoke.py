"""SST config for the rotorsim skeleton test (PLAN step 1.1).

Usage (inside the container, from the repo root):
  sst --add-lib-path=sst/rotorsim/build configs/test/rotor_smoke.py \
      --model-options="configs/test/two_rack.sched 350us 1"
  model options: <schedule file> <stop time> [late_probe 0|1] [verbose 0|1]
"""
import sys

import sst
from rotortools.schedule import read_schedule

LINK_LATENCY = "250ns"  # rack<->switch; 500 ns ToR-to-ToR (Opera Sec 5)

args = sys.argv[1:]
sched_path, stop_at = args[0], args[1]
late_probe = int(args[2]) if len(args) > 2 else 0
verbose = int(args[3]) if len(args) > 3 else 0

sched = read_schedule(sched_path)
sst.setProgramOption("stop-at", stop_at)

switches = []
for s in range(len(sched.switches)):
    sw = sst.Component(f"switch{s}", "rotorsim.RotorSwitch")
    sw.addParams({"id": s, "schedule_file": sched_path, "verbose": verbose})
    switches.append(sw)

for r in range(sched.n_racks):
    rack = sst.Component(f"rack{r}", "rotorsim.Rack")
    rack.addParams({"id": r, "schedule_file": sched_path, "probes": 1, "late_probe": late_probe,
                    "verbose": verbose})
    for s, sw in enumerate(switches):
        sst.Link(f"r{r}_s{s}").connect((rack, f"uplink{s}", LINK_LATENCY),
                                      (sw, f"port{r}", LINK_LATENCY))
