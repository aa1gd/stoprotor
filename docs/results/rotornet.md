# RotorNet replication results (PLAN step 1.6)

All results come from our SST simulator (`rotorsim`) in fluid mode, using **the authors' own
matchings** (the "crossover" layouts from their Matlab drivers). Our RotorLB matches the
authors' `RotorLB.m` per cycle to within 7e-11 (step 1.4). Paper values are read from the
published figures (`docs/papers/RotorNet.pdf`), so they are approximate (about ±0.01).
Deviations are numbered as in [`deviations.md`](../deviations.md).

Each figure can be regenerated with one command (inside the container):

| Figure | Command | Runtime (i7-1260P laptop) |
|---|---|---|
| 8a | `python3 experiments/rotornet/fig8a/run.py` | 3.5 min (2,325 jobs, 4 workers) |
| 9, 11 | `python3 experiments/rotornet/fig9_fig11/run.py` | 82 min (432 runs at 256 racks, 2 workers, ≤ 1.4 GB each) |
| 8b/c | `python3 experiments/rotornet/fig8bc/run.py` | seconds (reuses the Fig 9/11 runs) |

Add `--quick` for a smoke-sized version. Outputs go to `results/rotornet/<figure>/`, as CSV
tables plus PNG plots.

---

## Fig 8a — RotorLB throughput vs. traffic density (N_R = 16, N_m = 4)

![Fig 8a reproduction](../../results/rotornet/fig8a/fig8a.png)

**Setup (the authors' method).**
- The crossover16 matchings, with saturated random binary demand.
- 25 densities (1, 11, …, 231, 240 heavy rack pairs out of 240), 93 random matrices each.
- RotorLB is measured in **cycle 4**.
- Relative throughput is mean(X) / mean(ideal packet switch), a ratio of means.

| Density | Paper RotorLB | **Ours** RotorLB | Paper LP | **Ours** LP | Ours one-hop | Ours RotorLB / LP |
|---|---|---|---|---|---|---|
| 0.004 (1 flow) | ≈ 0.94 | **0.938** | ≈ 0.94 | **0.938** | 0.062 | 1.000 |
| 0.046 | ≈ 0.67 | **0.679** | ≈ 0.75 | **0.698** | 0.096 | 0.972 |
| 0.087 | ≈ 0.61 | **0.610** | ≈ 0.68 | **0.640** | 0.126 | 0.953 |
| 0.129 | ≈ 0.58 | **0.578** | ≈ 0.65 | **0.611** | 0.154 | 0.946 |
| 0.171 | ≈ 0.57 | **0.561** | ≈ 0.63 | **0.592** | 0.180 | 0.947 |
| 0.212 | ≈ 0.57 | **0.565** | ≈ 0.63 | **0.592** | 0.211 | 0.954 |
| 0.504 | ≈ 0.69 | **0.696** | ≈ 0.71 | **0.705** | 0.473 | 0.987 |
| 0.754 | ≈ 0.81 | **0.812** | ≈ 0.82 | **0.821** | 0.707 | 0.989 |
| 1.0 (uniform) | 0.9375 | **0.9375** | 0.9375 | **0.9375** | 0.9375 | 1.000 |

**Verdict: reproduced.**
- **RotorLB** follows the paper's curve within about 0.01 at every density read, including
  the minimum near density 0.17 (0.561 vs ≈ 0.57) and the fill-factor endpoints.
- **Our LP is 0.03–0.05 below the paper's LP curve** at densities 0.05–0.3, and equal
  elsewhere (deviation #6). The authors' LP code and data are not in their repository, so we
  formulated it ourselves: a steady-state multicommodity max-flow over one cycle. It upper-
  bounds RotorLB everywhere: RotorLB/LP ranges from 0.946 to 1.000, matching the paper's
  "close to the ideal".
- **One-hop** (simulated) sits slightly below the paper's straight line at mid density.
  That line is an analytic approximation the authors drew; our points follow the exact
  one-hop formula validated in step 1.3.

## Fig 9 — two-hop subflow delivery time (N_R = 256, N_m = 8)

![Fig 9a reproduction](../../results/rotornet/fig9_fig11/fig9a.png) ![Fig 9b reproduction](../../results/rotornet/fig9_fig11/fig9b.png)

**Setup.**
- The authors' 256-rack crossover matchings (32 switches × 8 slots), with saturated random
  binary demand.
- The authors' 34-density grid plus the caption density 0.2, with 12 matrices per density
  and 4 cycles.
- **Delivery time is defined as in their `RotorLB_latency.m`:** slots from the first hop's
  injection, including its position within the slot, to the second hop's completion,
  including its position within the slot. Each delivered piece counts as one subflow.

| Density | Paper average | **Ours** average | Paper worst | **Ours** worst |
|---|---|---|---|---|
| ≈ 0.0 (1 flow) | ≈ 5.5 | **5.55** | ≤ 9 | **9.000** |
| 0.02 | ≈ 4 | **4.11** | ≤ 9 | **9.000** |
| 0.2 | ≈ 3.6–3.7 | **3.83** | ≤ 9 | **8.978** |
| 0.5 | ≈ 3.6–3.7 | **3.82** | ≤ 9 | **9.000** |
| 0.96 | ≈ 3.6–3.7 | **3.93** | ≤ 9 | **9.000** |

**Verdict: reproduced.**
- **No subflow ever exceeds the N_m + 1 = 9 slot bound**, at any of the 35 densities
  (432 runs, about 1e8 subflow pieces), and the bound is reached, as in the paper.
- The average is flat at about 3.8 slots above density 0.05, and higher at very low density.
  The paper's average sits about 0.15–0.2 slots lower. Plausible cause (deviation #7): within
  the delivery slot we order second hops by source, while their latency model orders them by
  first-hop batch.
- **Fig 9b** (CDF at density 0.2) shows the same near-uniform staircase over 0–8 slots, with
  the worst case rare.

## Fig 11 — per-rack buffering (N_R = 256, 100 Gb/s, 20 µs, 90% duty)

![Fig 11a reproduction](../../results/rotornet/fig9_fig11/fig11a.png) ![Fig 11b reproduction](../../results/rotornet/fig9_fig11/fig11b.png)

**Setup.**
- The same runs as Fig 9, at 100 Gb/s with a 200 µs slot (180 µs active), so one rack-slot
  is 72 MB, the authors' `sclfactor`.
- **Buffer** = a rack's stored two-hop bytes at the end of every slot.
- **"Worst case"** = max over racks and slots in a run, averaged over the 12 realizations
  (error bars show the min–max).
- **"Average"** = mean over all (rack, slot) samples.

| Density | Paper worst | **Ours** worst (min–max) | Paper average | **Ours** average |
|---|---|---|---|---|
| ≈ 0.02 (peak) | ≈ 350–400 | **361** (349–371) | ≈ 160 | **162** |
| 0.034 | ≈ 350 (bars to ≈ 400) | **348** (319–400) | ≈ 160 | **157** |
| 0.2 | ≈ 210 | **207** (201–213) | ≈ 130 | **128** |
| 0.5 | ≈ 140 | **134** (128–142) | ≈ 75 | **81** |
| 0.77 | ≈ 70 | **72** (67–79) | ≈ 35 | **37** |

Fig 11b (CDF at density 0.02) gives the buffer needed per rack for each loss target:

| Loss target | Paper | **Ours** |
|---|---|---|
| 0.1% | ≈ 345 MB | **359 MB** |
| 0.01% | ≈ 370 MB | **365 MB** |
| 0% | ≈ 400 MB | **371 MB** |

**Verdict: reproduced.**
- The peak sits near density 0.02 at about 350–400 MB.
- The worst case falls almost linearly to 0 at density 1, and the average is about half of
  it.
- Allowing loss saves little memory. The paper says about 6%; we measure 1.6% at 0.01% loss.
  Our worst case uses 12 realizations instead of 31 (deviation #9), so our extreme values are
  slightly less extreme than theirs.

## Fig 8b/c — RotorLB throughput at scale (N_R = 256, N_m = 8)

![Fig 8b reproduction](../../results/rotornet/fig8bc/fig8b.png) ![Fig 8c reproduction](../../results/rotornet/fig8bc/fig8c.png)

These come from the same runs as Figs 9/11: the authors' 34-point grid, 4 cycles, measured
in cycle 4, relative to an ideal packet switch. They use 12 realizations instead of 31, with
synthetic traffic only.

| Density | Paper (synthetic) | **Ours** |
|---|---|---|
| ≈ 0.0 (1 flow) | ≈ 1.0 | **0.996** |
| 0.015–0.025 (minimum) | ≈ 0.5 | **0.505–0.509** |
| 0.2 | ≈ 0.6 | **0.596** |
| 0.5 | ≈ 0.75 | **0.744** |
| 1.0 | ≈ 1.0 | **0.996** |

**Verdict: reproduced.** The paper reports that "RotorLB's throughput is within a factor of
two of an ideal fully-provisioned packet network independent of traffic conditions". Our
minimum is 0.505, the factor-of-two floor, near density 0.02, followed by a linear rise to the
fill factor.

## Summary

| Figure | Status | Key number (paper → ours) |
|---|---|---|
| 8a | ✅ reproduced | RotorLB minimum ≈ 0.57 → 0.561; our LP is 0.03–0.05 lower (#6) |
| 8b/c | ✅ synthetic part | Minimum ≈ 0.5 → 0.505; the commercial-trace markers are not reproducible (#1) |
| 9 | ✅ reproduced | Worst ≤ 9 slots → exactly 9.000; average ≈ 3.65 → 3.82 (#7) |
| 11 | ✅ reproduced | Peak ≈ 350–400 MB → 361 MB (worst run 400 MB); average ≈ 160 → 162 MB |
| 10, 12 | ⏳ stretch | Not done |

## Not reproduced (stretch, PLAN 1.6)

- **Fig 8b/c commercial-trace markers** (Microsoft, Facebook): the traffic-matrix heatmaps
  aren't published as data (deviation #1). Fig 8b/c also use 12 realizations instead of 31
  (deviation #9).
- **Fig 10** (FCT, flow-level, k = 4) and **Fig 12** (responsiveness): stretch items, not
  done yet.
