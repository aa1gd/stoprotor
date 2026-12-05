#!/usr/bin/env bash
# PLAN step 1.1: build the rotorsim element library and run skeleton scenarios (~1 s total).
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo"
make -s -C sst/rotorsim

echo "rotorlb core unit tests (incl. RotorNet Fig 5 worked example):"
unit="$(mktemp -d)"
g++ -std=c++17 -O2 -Wall -Wextra -Isst/rotorsim sst/rotorsim/rotorlbCore.cc \
    tests/rotorsim/unit/test_rotorlb_core.cc -o "$unit/test_rotorlb_core"
"$unit/test_rotorlb_core" | sed 's/^/  /'
echo "integer fair shares for Opera packet-mode RotorLB:"
g++ -std=c++17 -O2 -Wall -Wextra -Isst/rotorsim sst/rotorsim/rlbInt.cc tests/rotorsim/unit/test_rlb_int.cc -o "$unit/test_rlb_int"
"$unit/test_rlb_int" | sed 's/^/  /'
echo "Opera packet-mode RotorLB master decisions:"
g++ -std=c++17 -O2 -Wall -Wextra -Isst/rotorsim sst/rotorsim/rlbInt.cc sst/rotorsim/rlbMaster.cc \
    tests/rotorsim/unit/test_rlb_master.cc -o "$unit/test_rlb_master"
"$unit/test_rlb_master" | sed 's/^/  /'
echo "StopRotor: schedule holds, live-map routing, stop policies (PLAN 5.1-5.5):"
g++ -std=c++17 -O2 -Wall -Wextra -Isst/rotorsim sst/rotorsim/schedule.cc sst/rotorsim/stopCore.cc sst/rotorsim/liveRoutes.cc \
    tests/rotorsim/unit/test_stop_core.cc -o "$unit/test_stop_core"
"$unit/test_stop_core" | sed 's/^/  /'
run() { sst --add-lib-path=sst/rotorsim/build configs/test/rotor_smoke.py --model-options="$*" 2>&1; }

python3 - "$(run configs/test/two_rack.sched 350us 1)" "$(run configs/test/four_rack.sched 600us 0)" \
          "$(run configs/test/four_rack_offset.sched 400us 0)" <<'PY'
import re, sys

def parse(out):
    racks, sw = {}, {}
    for line in out.splitlines():
        m = re.match(r"ROTORSIM rack (\d+): circuits_up=(\d+) probes_tx=\d+ probes_rx=(\d+) "
                     r"from=\{([^}]*)\} mismatches=(\d+) misdelivered=(\d+)", line)
        if m:
            frm = dict(tuple(map(int, kv.split(":"))) for kv in m[4].split(",") if kv)
            racks[int(m[1])] = dict(up=int(m[2]), rx=int(m[3]), frm=frm, mis=int(m[5]), bad=int(m[6]))
        m = re.match(r"ROTORSIM switch (\d+): forwarded=(\d+) dropped=(\d+) reconfigurations=(\d+)", line)
        if m:
            sw[int(m[1])] = dict(fwd=int(m[2]), drop=int(m[3]), reconf=int(m[4]))
    return racks, sw

fails = []
def check(name, cond, detail=""):
    print(f"  [{'ok' if cond else 'FAIL'}] {name} {detail}")
    if not cond: fails.append(name)

# 1) 2 racks, 1 switch, 350 us: circuits up at 0,100,200,300 us; late probes hit reconfig 3x each.
racks, sw = parse(sys.argv[1])
print("two_rack (PLAN 1.1 acceptance: 2 racks, 1 switch):")
check("runs to completion with both racks + switch reporting", len(racks) == 2 and len(sw) == 1)
check("4 circuit-ups and 4 probes per rack", all(r["up"] == 4 and r["rx"] == 4 for r in racks.values()),
      str({k: (v["up"], v["rx"]) for k, v in racks.items()}))
check("probes arrive from the peer", racks[0]["frm"] == {1: 4} and racks[1]["frm"] == {0: 4})
check("late probes dropped during the 3 reconfigurations (90,190,290 us)", sw[0]["drop"] == 6 and sw[0]["reconf"] == 3, str(sw[0]))
check("switch schedule == rack schedule copies", all(r["mis"] == 0 and r["bad"] == 0 for r in racks.values()))

# 2) 4 racks, 1 switch, 3 matchings, 600 us = 2 cycles: each rack hears each peer twice.
racks, sw = parse(sys.argv[2])
print("four_rack (1 switch, round-robin over K4's 3 matchings, 2 cycles):")
check("every rack hears every other rack exactly twice",
      all(r["frm"] == {p: 2 for p in range(4) if p != k} for k, r in racks.items()),
      str({k: v["frm"] for k, v in racks.items()}))
check("no drops; reconfiguration starts at 90,190,...,590 us = 6", sw[0]["drop"] == 0 and sw[0]["reconf"] == 6, str(sw[0]))
check("no schedule mismatches", all(r["mis"] == 0 for r in racks.values()))

# 3) Opera-style offsets: 2 switches, switch 1 offset by 50 us (negative-time phase math).
racks, sw = parse(sys.argv[3])
print("four_rack_offset (2 staggered switches):")
check("no schedule mismatches with offsets", all(r["mis"] == 0 and r["bad"] == 0 for r in racks.values()))
check("no drops", all(s["drop"] == 0 for s in sw.values()), str(sw))
check("every rack hears all 3 peers", all(set(r["frm"]) == {p for p in range(4) if p != k}
                                          for k, r in racks.items()))
if fails:
    sys.exit(f"ROTORSIM FAIL: {fails}")
PY

echo "generated RotorNet schedules (PLAN 1.2), 2 full cycles each:"
gen="$(mktemp -d)"
python3 -m rotortools.topology --racks 8 --switches 4 --slot-ns 100000 --reconfig-ns 10000 -o "$gen/rn8.sched" >/dev/null
python3 -m rotortools.topology --crossover16 --slot-ns 100000 --reconfig-ns 10000 -o "$gen/x16.sched" >/dev/null
python3 - "$(run "$gen/rn8.sched" 400us 0)" "$(run "$gen/x16.sched" 800us 0)" <<'PY'
import re, sys
for label, out, n in (("8 racks / 4 switches (N_m=2, 1 idle slot)", sys.argv[1], 8),
                      ("crossover16 (authors' 16-rack matchings)", sys.argv[2], 16)):
    frm, drops, mism = {}, 0, 0
    for line in out.splitlines():
        m = re.match(r"ROTORSIM rack (\d+): .* from=\{([^}]*)\} mismatches=(\d+)", line)
        if m:
            frm[int(m[1])] = dict(tuple(map(int, kv.split(":"))) for kv in m[2].split(",") if kv)
            mism += int(m[3])
        m = re.match(r"ROTORSIM switch \d+: forwarded=\d+ dropped=(\d+)", line)
        if m:
            drops += int(m[1])
    ok = (len(frm) == n and mism == 0 and drops == 0 and
          all(f == {p: 2 for p in range(n) if p != r} for r, f in frm.items()))
    print(f"  [{'ok' if ok else 'FAIL'}] {label}: every rack hears every peer exactly twice, "
          f"drops={drops}, mismatches={mism}")
    if not ok:
        sys.exit("ROTORSIM FAIL: generated schedule")
PY

echo "generated Opera schedule (PLAN 3.1): 24 racks, 6 staggered switches, one cycle:"
python3 -m rotortools.opera --racks 24 --switches 6 --seed 2 -o "$gen/opera24.sched" >/dev/null
python3 - "$(run "$gen/opera24.sched" 2400us 0)" <<'PY'
import re, sys
frm, drops, mism = {}, 0, 0
for line in sys.argv[1].splitlines():
    m = re.match(r"ROTORSIM rack (\d+): .* from=\{([^}]*)\} mismatches=(\d+)", line)
    if m:
        frm[int(m[1])] = set(int(kv.split(":")[0]) for kv in m[2].split(",") if kv)
        mism += int(m[3])
    m = re.match(r"ROTORSIM switch \d+: forwarded=\d+ dropped=(\d+)", line)
    if m:
        drops += int(m[1])
ok = len(frm) == 24 and mism == 0 and drops == 0 and all(f == set(range(24)) - {r} for r, f in frm.items())
print(f"  [{'ok' if ok else 'FAIL'}] every rack hears all 23 peers in one 2.4 ms cycle; drops={drops}, mismatches={mism}")
if not ok:
    sys.exit("ROTORSIM FAIL: opera schedule")
PY

echo "bad_asymmetric (invalid schedule must be rejected by both validators):"
bad=configs/test/bad_asymmetric.sched
# (a) Python side: rotortools.schedule.read_schedule, used by the SST config.
if out="$(run $bad 100us 0)"; then echo "  [FAIL] Python config accepted it"; exit 1; fi
grep -q "0->1 is not symmetric" <<<"$out" || { echo "  [FAIL] unexpected error: $out"; exit 1; }
echo "  [ok] Python: $(grep -o 'switch 0 matching 0: 0->1 is not symmetric' <<<"$out")"
# (b) C++ side: Schedule::load inside RotorSwitch, bypassing the Python reader.
cfg="$(mktemp --suffix=.py)"
printf 'import sst\nsw = sst.Component("s", "rotorsim.RotorSwitch")\nsw.addParams({"id": 0, "schedule_file": "%s"})\n' "$bad" > "$cfg"
if out="$(sst --add-lib-path=sst/rotorsim/build "$cfg" 2>&1)"; then echo "  [FAIL] C++ accepted it"; exit 1; fi
grep -q "matching is not symmetric" <<<"$out" || { echo "  [FAIL] unexpected error: $out"; exit 1; }
echo "  [ok] C++: $(grep -o 'bad_asymmetric.sched:[0-9]*: matching is not symmetric: rack [0-9]* -> [0-9]* but not back' <<<"$out" | head -1)"
echo "ROTORSIM OK"
