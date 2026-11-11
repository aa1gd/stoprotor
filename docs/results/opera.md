# Opera replication results (PLAN steps 3.1 and 3.6)

Paper values are read from the published figures (`docs/papers/Opera.pdf`), so they are
approximate (about ±0.02). Deviations are numbered as in [`deviations.md`](../deviations.md).

| Figure | Command | Runtime (i7-1260P laptop) |
|---|---|---|
| 4 | `python3 experiments/opera/fig4/run.py` | 14 s |
| Cross-validation (3.5) | `python3 experiments/opera/xval/run.py` | 6 min (opera-sim 117 s + 180 s, ≤ 2.0 GB; rotorsim 18 s + 35 s) |

---

## Fig 4 — path-length CDF of the 648-host networks

![Fig 4 reproduction](../../results/opera/fig4/fig4.png)

**Setup.**
- **Opera:** 108 racks, u = 6 rotor switches. The path lengths are all-pairs shortest
  ToR-to-ToR hop counts in each slice's routing graph (the u − 1 switches that are not
  reconfiguring at the end of the slice, Sec 4.1), pooled over the 108 slices of a cycle.
  We show both the authors' topology file (`dynexp_N=108_k=12_1path.txt`) and our own
  generator (decision D11, seed 1).
- **u = 7 expander:** the authors' file `expander_N=130_u=7_ecmp.txt`.
- **3:1 folded Clos** (k = 12): 2 hops inside a pod, 4 across pods.

| Network | Hops ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 | ≤ 5 |
|---|---|---|---|---|---|
| Opera, paper | ≈ 0.03 | ≈ 0.20 | ≈ 0.65 | ≈ 1.0 | 1.0 (Sec 4.1: "worst case 5 hops") |
| Opera, **authors' file** | **0.046** | **0.214** | **0.643** | **0.985** | **1.000** |
| Opera, **our generator** | **0.046** | **0.214** | **0.644** | **0.985** | **1.000** |
| u = 7 expander, paper | ≈ 0.04 | ≈ 0.33 | ≈ 0.95 | 1.0 | |
| u = 7 expander, **ours** | **0.054** | **0.333** | **0.920** | **1.000** | |
| 3:1 Clos, paper | 0 | ≈ 0.08 | ≈ 0.08 | 1.0 | |
| 3:1 Clos, **ours** | **0** | **0.075** | **0.075** | **1.000** | |

**Verdict: reproduced.** Opera's paths are slightly longer than the static expander's
(which has one more uplink in every slice), and much shorter on average than the Clos's.
Our generator's CDF equals the authors' file to within 0.001.

Every slice is connected, every rack pair is directly connected once per cycle, and the
imported schedule matches the authors' file exactly (all 324 subslices × 648 ports).
The cycle is 10.8 ms with the paper's 100 µs slices, and 6.534 ms with the file's 60.5 µs
slices (deviation #10, to be decided in step 3.6).

## Cross-validation against opera-sim (PLAN step 3.5)

![Cross-validation](../../results/opera/xval/xval.png)

**Setup.** Both simulators get identical inputs:
- the authors' topology file (108 racks, 648 hosts, 60.5 µs slices, label-switched paths);
- one flow file: Poisson Websearch arrivals over 50 ms, seed 1, at 1% and 5% load (207 and
  1,061 flows), simulated to 100 ms;
- a 15 MB bulk cutoff, NDP with cwnd 20 and 8-packet queues, and RotorLB with ε = 48.8 µs.

Flows are matched one to one by (src, dst, bytes, start). **All 1,268 flows complete in both
simulators.**

| Load | Flow size | Flows | Median FCT: ours / opera-sim (ms) | Ratio | p99 FCT: ours / opera-sim (ms) | Ratio |
|---|---|---|---|---|---|---|
| 1% | < 10 KB | 24 | 0.014 / 0.016 | 0.83 | 0.016 / 0.020 | 0.81 |
| 1% | 10–100 KB | 87 | 0.044 / 0.046 | 0.95 | 0.087 / 0.087 | 1.00 |
| 1% | 0.1–1 MB | 28 | 0.426 / 0.423 | 1.01 | 0.981 / 1.034 | 0.95 |
| 1% | 1–15 MB | 62 | 2.858 / 2.868 | 1.00 | 9.10 / 9.11 | 1.00 |
| 1% | ≥ 15 MB (bulk) | 6 | 33.36 / 33.36 | 1.00 | 39.51 / 39.51 | 1.00 |
| 5% | < 10 KB | 168 | 0.015 / 0.019 | 0.80 | 0.053 / 0.053 | 1.00 |
| 5% | 10–100 KB | 418 | 0.056 / 0.061 | 0.93 | 0.206 / 0.189 | 1.09 |
| 5% | 0.1–1 MB | 184 | 0.553 / 0.559 | 0.99 | 1.16 / 1.23 | 0.95 |
| 5% | 1–15 MB | 261 | 3.24 / 3.28 | 0.99 | 11.6 / 11.9 | 0.97 |
| 5% | ≥ 15 MB (bulk) | 30 | 37.7 / 38.3 | 0.98 | 52.6 / 53.6 | 0.98 |

**Verdict: agrees within 20% in every bucket.**
- Medians and p99s for flows of 10 KB and up are within 9%.
- Bulk FCTs at 1% load are identical to the microsecond.
- The smallest bucket is 17–20% faster in ours. This is a constant offset: opera-sim adds 2.0–4.5 µs
  to every isolated small flow. Our small flows equal the analytic store-and-forward minimum
  (step 3.3 test). The root cause in opera-sim is not pinned down.
- The offset is irrelevant at 10 KB and above.
- The SST run is 5–6× faster than opera-sim (35 s vs 180 s at 5%).
