#!/usr/bin/env bash
# PLAN step 0.3 fidelity check: re-run the start of the authors' Figure 7 (Datamining, 1% load)
# simulations and compare per-flow FCTs with the FCT files they published.
#   - 3:1 Clos: expected IDENTICAL (deterministic sim, no topology file) => our build is faithful.
#   - Opera: partial match only. The published results appear to come from the 5-path topology
#     (Dropbox-hosted, see opera-sim README); the repo ships only the 1-path file we use.
# Fetches just the 4 needed files (~25 MB) into .cache/opera-sim-fig7 (gitignored).
# Runtime ~2 min; Opera needs ~2 GB RAM.
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cache="$repo/.cache/opera-sim-fig7"
OS="${OPERA_SIM:-/opt/opera-sim}"
commit=c09861386c21b5f53cfa80e5dacbbe02483d4918
files=(Figure7_datamining/opera/traffic_gen/flows_1percLoad_10sec_648hosts.htsim
       Figure7_datamining/opera/sim/FCT_pfab_cwnd20_1perc.txt
       Figure7_datamining/3to1_clos/traffic_gen/flows_1percLoad_10sec_648hosts_3to1.htsim
       Figure7_datamining/3to1_clos/sim/FCT_3to1_pfab_cwnd30_1perc.txt)

if [[ ! -f "$cache/${files[3]}" ]]; then
  echo "== fetching published Figure 7 files"
  rm -rf "$cache"
  git clone --quiet --filter=blob:none --no-checkout https://github.com/TritonNetworking/opera-sim "$cache"
  git -C "$cache" sparse-checkout set --no-cone "${files[@]/#//}"
  git -C "$cache" checkout --quiet "$commit"
fi

work="$(mktemp -d)"; cd "$work"   # simulators write logout.dat into the cwd
echo "== 3:1 Clos, first 200 ms"
"$OS/src/clos/datacenter/htsim_ndp_fatTree_3to1_k12" -simtime 0.2 -cwnd 30 -strat perm -nodes 648 \
  -q 46 -pullrate 1 -flowfile "$cache/${files[2]}" > clos.txt
echo "== Opera, first 20 ms (~90 s to load topology)"
"$OS/src/opera/datacenter/htsim_ndp_dynexpTopology" -simtime 0.02 -cutoff 15000000 -rlbflow 0 \
  -cwnd 20 -q 8 -pullrate 1 -topfile "$OS/topologies/dynexp_N=108_k=12_1path.txt" \
  -flowfile "$cache/${files[0]}" > opera.txt

python3 - "$work/clos.txt" "$cache/${files[3]}" "$work/opera.txt" "$cache/${files[1]}" <<'PY'
import sys
def load(p):
    d = {}
    for line in open(p):
        if line.startswith("FCT "):
            _, s, t, b, fct, start = line.split()
            d[(s, t, b, round(float(start), 3))] = float(fct)
    return d
def compare(name, ours_p, pub_p):
    ours, pub = load(ours_p), load(pub_p)
    common = [k for k in ours if k in pub]
    same = sum(abs(ours[k] - pub[k]) <= 1e-6 * max(1.0, pub[k]) for k in common)
    print(f"{name:6s} flows compared {len(common):4d}   identical {same:4d}")
    return len(common), same
n, same = compare("clos", sys.argv[1], sys.argv[2])
compare("opera", sys.argv[3], sys.argv[4])
if n == 0 or same != n:
    sys.exit("FIDELITY FAIL: 3:1 Clos does not reproduce the published FCTs")
print("FIDELITY OK: 3:1 Clos reproduces published FCTs exactly")
PY
