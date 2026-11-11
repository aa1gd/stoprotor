# Opera replication results (PLAN steps 3.1 and 3.6)

Paper values are read from the published figures (`docs/papers/Opera.pdf`), so they are
approximate (about ±0.02). Deviations are numbered as in [`deviations.md`](../deviations.md).

| Figure | Command | Runtime (i7-1260P laptop) |
|---|---|---|
| 4 | `python3 experiments/opera/fig4/run.py` | 14 s |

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
