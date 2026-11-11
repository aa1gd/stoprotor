#!/usr/bin/env bash
# PLAN step 0.3 smoke test: run the authors' opera-sim (htsim) simulators on 3 hand-written flows.
# Flow file format (opera-sim README): <src_host> <dst_host> <bytes> <start_ns>
#   1.5 KB and 100 KB flows (low-latency in Opera) and a 20 MB flow (>= 15 MB => Opera bulk/RotorLB).
# Checks every flow completes (an "FCT src dst bytes fct_ms start_ms" line) and reports runtime +
# peak memory for each simulator. Parameters mirror the authors' Figure 7 run.sh scripts.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
flows="$here/flows_tiny.htsim"
OS="${OPERA_SIM:-/opt/opera-sim}"
out="$(mktemp -d)"
cd "$out"   # the simulators write logout.dat into the working directory
nflows=$(grep -c . "$flows")
simtime=0.05   # seconds: 20 MB at 10 Gb/s ~ 16 ms, plus up to one 10.8 ms Opera cycle of waiting

run() {  # name, command...
  local name="$1"; shift
  /usr/bin/time -v "$@" > "$out/$name.txt" 2> "$out/$name.time"
  local done peak wall
  done=$(grep -c '^FCT ' "$out/$name.txt" || true)
  peak=$(awk -F': ' '/Maximum resident/ {printf "%.0f MB", $2/1024}' "$out/$name.time")
  wall=$(awk -F': ' '/Elapsed \(wall/ {print $2}' "$out/$name.time")
  printf '%-10s flows completed %s/%s   wall %s   peak RSS %s\n' "$name" "$done" "$nflows" "$wall" "$peak"
  grep '^FCT ' "$out/$name.txt" | sed 's/^/    /'
  [[ "$done" == "$nflows" ]] || { echo "OPERA-SIM FAIL: $name"; exit 1; }
}

run opera    "$OS/src/opera/datacenter/htsim_ndp_dynexpTopology" -simtime $simtime -cutoff 15000000 \
             -rlbflow 0 -cwnd 20 -q 8 -pullrate 1 \
             -topfile "$OS/topologies/dynexp_N=108_k=12_1path.txt" -flowfile "$flows"
run clos3to1 "$OS/src/clos/datacenter/htsim_ndp_fatTree_3to1_k12" -simtime $simtime -cwnd 30 \
             -strat perm -nodes 648 -q 46 -pullrate 1 -flowfile "$flows"
run expander "$OS/src/expander/datacenter/htsim_ndp_expander" -simtime $simtime -cwnd 30 -q 46 \
             -pullrate 1 -VLB 0 -topfile "$OS/topologies/expander_N=130_u=7_ecmp.txt" -flowfile "$flows"
echo "OPERA-SIM OK"
