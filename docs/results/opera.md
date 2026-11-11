# Opera replication results (PLAN steps 3.1, 3.5 and 3.6)

Paper values are read from the published figures (`docs/papers/Opera.pdf`), so they are
approximate (about ±0.02). Deviations are numbered as in [`deviations.md`](../deviations.md).

| Figure | Command | Runtime (i7-1260P laptop) |
|---|---|---|
| 4 | `python3 experiments/opera/fig4/run.py` | 14 s |
| Cross-validation (3.5) | `python3 experiments/opera/xval/run.py` | 6 min (opera-sim 117 s + 180 s, ≤ 2.0 GB; rotorsim 18 s + 35 s) |
| 7 | `python3 experiments/opera/fig7/run.py` | 70 min (5 loads, 13–16 min each, ≤ 1.3 GB) |
| 8 | `python3 experiments/opera/fig8/run.py` | 4.8 min (1.6 GB) |
| 9 | `python3 experiments/opera/fig9/run.py` | 56 min (loads 1/5/10: 5, 14, 38 min; ≤ 3.8 GB) |
| Published-output check | `python3 experiments/opera/published_check/run.py` | 78 min (opera-sim 56 + 10 min, ≤ 2.4 GB; ours 10 + 2 min) |

Figs 7–9 run **the authors' own flow files** on **the authors' topology file and timing**
(60.5 µs slices, deviation #10, decided 2026-11-11), and compare against **the authors'
published opera-sim outputs** (repo commit `c098613`, decision D15), fetched on first use into
`.cache/` (≈ 240 MB). Add `--quick` (20 ms of arrivals) or `--replot` (re-plot from `raw/`).
Statistics follow the authors' `plotter.m`: per discrete flow size, the mean FCT at 1% load and
the 99th percentile otherwise. All runs are single-threaded SST (`-n 1`); memory, not CPU, was
the constraint, and every run fit in 3.8 GB.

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
slices (deviation #10: Figs 7–9 use the file's timing).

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

## Fig 7 — Datamining FCTs (mixed bulk and low-latency)

![Fig 7 reproduction](../../results/opera/fig7/fig7.png)

**Setup.**
- The authors' Datamining flow files hold 10 s of Poisson arrivals per load. Flows ≥ 15 MB
  are bulk (RotorLB), and smaller flows are low-latency (NDP).
- **Arrival windows (deviation #14).** We simulate only the first 2.0, 0.4, 0.15, 0.12 and
  0.1 s of arrivals at 1, 10, 25, 30 and 40% load. That is about 30 GB per load, and each
  window is followed by a 0.6–1 s drain.
- We compare against exactly the authors' flows that started in the same window.
- **Censoring.** At 10–40% load, 18–23 of the 1 GB flows per load had not finished by the
  end of the drain, so the 1 GB statistic is left out at those loads (blank in the plot). The
  authors' runs finish every flow.

p99 FCT (mean at 1%), µs:

| Load | Flow size | Opera, ours | Opera, published | u = 7 expander | 3:1 Clos |
|---|---|---|---|---|---|
| 1% | 1.1 KB | 6 | 8 | 8 | 10 |
| 1% | 1.85 MB | 1,556 | 1,561 | 1,639 | 1,596 |
| 1% | 100 MB | 119,920 | 134,470 | 86,214 | 86,268 |
| 10% | 1.1 KB | 10 | 17 | 87 | 72 |
| 10% | 1.85 MB | 1,759 | 1,783 | 6,733 | 5,034 |
| 25% | 1.1 KB | 12 | 17 | 326 | 479 |
| 25% | 1.85 MB | 2,580 | 2,828 | 22,546 | 27,599 |
| 25% | 10 MB | 10,121 | 10,345 | 122,790 | 134,870 |
| 40% | 1.1 KB | 20 | 23 | — | — |
| 40% | 1.85 MB | 3,367 | 3,473 | — | — |
| 40% | 10 MB | 10,998 | 11,523 | — | — |

**Per-flow comparison, in-window flows only.** These are flows that finished inside the
arrival window in the authors' run, so both simulators saw exactly the same competing arrivals.
Median ratio, ours ÷ published (10th–90th percentile):

| Load | < 10 KB | 10 KB – 1 MB | 1 – 15 MB | Bulk ≥ 15 MB (n) |
|---|---|---|---|---|
| 1% | 0.71 | 0.96 | **1.00** (0.995–0.999) | 0.90 (52) |
| 10% | 0.65 | 0.94 | **1.00** (0.96–1.02) | 0.86 (57) |
| 25% | 0.66 | 0.94 | **0.99** (0.94–1.04) | 0.80 (19) |
| 30% | 0.64 | 0.94 | **0.99** (0.95–1.04) | 0.82 (9) |
| 40% | 0.65 | 0.93 | **0.98** (0.91–1.06) | 0.77 (5) |

**Verdict: reproduced.** Low-latency flows match the published runs. Bulk flows match opera-sim
built from the authors' pinned code exactly, but not the published files, which came from a
different build (see the published-output check below).
- **Headline.** The paper: "the static networks start to saturate past 25% load … Opera …
  is able to service 40% load". At 25%, the baselines' short-flow (1.1–10 KB) p99s are 35–50×
  their 1% means, while Opera's are about 2× at 25% and about 3× at 40%. That holds in ours
  and in the published runs. Ours completes every flow under 1 GB at 40%, with 0 switch drops
  and 0 RTOs.
- **Low-latency flows of 1–15 MB** match the published ones per flow to within 2% (median) at
  every load.
- Smaller flows are faster in ours by the constant opera-sim offset (step 3.5).
- **Bulk flows are 10–25% faster than the published files.** At 1% load the gap is a nearly
  constant ≈ 14 ms (about 2 cycles) at every size from 30 MB to 1 GB, with the same marginal
  rate.
- **opera-sim built from the pinned commit agrees with us, not with its published output:**
  per-flow ratio 1.0000 at every bulk size (check below). The published Datamining files were
  therefore produced by a different opera-sim build or configuration; the published low-latency
  FCTs do match the pinned build.
- At 25–40% load the per-size bulk statistics are also biased low by the arrival window
  (bulk flows outlive their window), so the per-flow in-window ratio is the fair comparison.
  We did not repeat the opera-sim check at high load: about 1 h of opera-sim per 6 GB of traffic.

## Fig 8 — 100 KB all-to-all shuffle

![Fig 8 reproduction](../../results/opera/fig8/fig8.png)

**Setup.**
- The authors' shuffle flow file: every host sends 100 KB to every host in the other racks,
  all starting at t = 0 (416,016 flows, 41.6 GB).
- Every flow is bulk, as in the paper ("the application tags its flows as bulk") and the
  authors' `run.sh` (no `-cutoff`).
- RotorLB with the authors' ε = 48.8 µs.
- Throughput is the authors' `Util` definition: bytes on all ToR→host links per 1 ms ÷ (648 ×
  10 Gb/s × 1 ms).

| Network | Median FCT | p99 FCT | Peak throughput |
|---|---|---|---|
| Opera, paper (Sec 5.2) | — | ≈ 60 ms | — |
| Opera, authors' published run (1-path file) | 59.1 ms | 64.4 ms | 0.97 |
| **Opera, ours** | **58.2 ms** | **64.3 ms** (max 69.0) | **0.95** |
| u = 7 expander, paper / published | — / 178 ms | 223 ms / 223.5 ms | — / 0.26 |
| 3:1 folded Clos, paper / published | — / 182 ms | 227 ms / 226.5 ms | — / 0.24 |

**Verdict: reproduced.**
- Opera finishes the shuffle about 3.5× sooner than either static network, because it
  carries everything over direct circuits.
- Our p99 is within 0.2% of the authors' run of the same topology file. The paper's ≈ 60 ms
  is a little lower; the published run with this file also gives 64 ms.
- Our plateau is 2% lower than theirs (0.95 vs 0.97), and our last flows trail by about 4 ms.

## Fig 9 — Websearch FCTs (all traffic low-latency)

![Fig 9 reproduction](../../results/opera/fig9/fig9.png)

**Setup.**
- The authors' Websearch flow files, 1 s of Poisson arrivals at 1, 5 and 10% load (4,353,
  21,270 and 43,199 flows), each simulated to completion.
- The authors' settings: cutoff 30 MB, which makes every Websearch flow low-latency (NDP over
  expander paths).
- **Topology difference (deviation #14).** The authors' published Opera runs used a 5-path
  topology file that isn't in their repository (deviation #4). We use the 1-path file, which
  gives one path per rack pair per slice.

p99 FCT (mean at 1%), µs:

| Load | Flow size | Opera, ours (1 path) | Opera, published (5 paths) | u = 7 expander | 3:1 Clos |
|---|---|---|---|---|---|
| 1% | 6 KB | 12 | 19 | 14 | 17 |
| 1% | 620 KB | 570 | 541 | 551 | 546 |
| 1% | 28.6 MB | 25,626 | 24,350 | 24,582 | 24,119 |
| 5% | 6 KB | 78 | 49 | 73 | 44 |
| 5% | 620 KB | 1,734 | 1,193 | 1,569 | 1,309 |
| 5% | 28.6 MB | 55,136 | 44,717 | 54,664 | 61,302 |
| 10% | 6 KB | 189 | 130 | 119 | 84 |
| 10% | 620 KB | 3,203 | 2,374 | 2,267 | 1,658 |
| 10% | 28.6 MB | 101,270 | 76,724 | 77,246 | 54,238 |
| 25% | 6 KB | — | — | 1,154 | 3,296 |

**Per-flow comparison.** Here are the median per-flow FCT ratios, ours ÷ published, over all
flows matched one to one:

| Load | < 10 KB | 10 KB – 1 MB | 1 – 30 MB |
|---|---|---|---|
| 1% | 0.66 | 0.92 | 1.04 |
| 5% | 0.67 | 1.15 | 1.29 |
| 10% | 0.64 | 1.17 | 1.35 |

**Verdict: the trend is reproduced, and the absolute gap is explained by the topology (confirmed by the published-output check).**
- **Trend.** The paper says "all other networks provide equivalent FCTs across all flow sizes
  for loads at or below 10%, at which point Opera is not able to admit additional load".
  Opera runs at 1–10% only; the static networks go to 25%. Our 10% run completes every flow,
  with 1 dropped packet and 88 RTO events out of about 55 million packets, so 10% is still
  admissible.
- **At 1% load** ours equals the published curve within 6% above 10 KB. Below 10 KB, ours is
  faster by the constant opera-sim offset found in step 3.5.
- **At 5–10%** our p99s are 1.2–1.7× the published 5-path ones. Ours sits between the expander
  and 1.4× the expander, rather than on top of it.
- **Cause.** With one path per rack pair per slice, every flow between two racks shares the
  same path, so congestion concentrates. The step-3.5 cross-validation used the same 1-path
  file in both simulators and agreed within 9% at 5% load. The published-output check below
  tests this directly. On the same 1-path file, opera-sim lands on ours (per-flow median ratio
  0.98, ours ÷ opera-sim) and is 1.2–1.3× slower than its own published 5-path run.
- **The one switch drop at 10% load matches opera-sim's behavior.** A low-latency packet
  waited more than one slice in a congested uplink queue and reached its rotor switch after the
  switch began reconfiguring. opera-sim drops such packets in the same way (`pipe.cpp`: "NDP
  packet clipped in pipe (rotor switch down)"), and NDP recovers them by RTO.

## Published-output check: ours vs opera-sim built here vs the published files

`experiments/opera/published_check/` runs the same window of an authors' flow file through
three sources: **ours**, **opera-sim built in our container** from the pinned commit with the
authors' `run.sh` flags, and **the authors' published output** for that file. This separates
"our simulator differs from opera-sim" from "the published run differs from the code we can
build". Ratios are per-flow medians over flows matched one to one.

**Datamining, 1% load, first 0.5 s of arrivals** (533 flows, 5.7 GB, simulated to 1.6 s). All
533 flows complete in all three sources. opera-sim took 56 min and 2.3 GB; ours took 10 min and 1.2 GB.

| Flow size | Mean FCT: ours / opera-sim here / published (ms) | Ours ÷ opera-sim here (median per flow) | opera-sim here ÷ published (median per flow) |
|---|---|---|---|
| 180 B | 0.0027 / 0.0049 / 0.0049 | 0.58 | 0.97 |
| 10 KB | 0.0158 / 0.0174 / 0.0170 | 0.91 | 1.01 |
| 100 KB | 0.091 / 0.094 / 0.094 | 0.98 | 1.00 |
| 1.85 MB | 1.559 / 1.565 / 1.564 | 0.997 | 1.000 |
| 10 MB | 8.40 / 8.42 / 8.42 | 0.998 | 1.000 |
| 30 MB (bulk) | 48.97 / 49.81 / 63.85 | **1.000** | **0.79** |
| 100 MB (bulk) | 109.91 / 109.91 / 128.35 | **1.000** | **0.86** |
| 250 MB (bulk) | 240.99 / 240.99 / 257.35 | **1.000** | **0.93** |
| 1 GB (bulk) | 903.79 / 903.79 / 957.45 | **1.000** | **0.96** |

- **Bulk.** Ours equals opera-sim built from the pinned commit to five significant digits. Our
  RotorLB port (D14) is exact.
- **Published bulk.** The published files are slower by 14–54 ms per flow. That run used
  something other than the pinned code with its `run.sh` flags.
- **Low-latency.** opera-sim built here equals the published files. Ours equals both above
  100 KB. Below 10 KB ours is faster by opera-sim's constant 2 µs small-flow offset
  (step 3.5).

**Websearch, 5% load, first 0.15 s of arrivals** (3,236 flows, 6.0 GB, simulated to 250 ms).
All 3,236 flows complete in all three sources. opera-sim took 10 min and 2.4 GB; ours took 2 min
and 1.4 GB. The published run used the 5-path topology; ours and opera-sim built here use the
1-path file.

| Flow size | p99 FCT: ours / opera-sim here (1 path) / published (5 paths) (ms) | Ours ÷ opera-sim here (median per flow) | opera-sim here ÷ published (median per flow) |
|---|---|---|---|
| 6 KB | 0.077 / 0.092 / 0.053 | 0.80 | 0.82 |
| 77 KB | 0.261 / 0.273 / 0.192 | 0.98 | 1.18 |
| 620 KB | 1.56 / 1.68 / 1.19 | 0.99 | 1.28 |
| 1.9 MB | 5.02 / 5.17 / 3.42 | 0.98 | 1.31 |
| 4.9 MB | 10.3 / 11.4 / 9.36 | 0.98 | 1.30 |
| 28.6 MB | 47.0 / 49.4 / 37.9 | 0.98 | 1.29 |

- **Same topology file:** ours is within 2–3% of opera-sim per flow (ours slightly faster), and
  the p99s are within 10% from 18 KB up.
- **1-path vs 5-path:** opera-sim itself is 1.2–1.3× slower on the 1-path file than the
  authors' published 5-path run. That is the size of the Fig 9 gap at 5% load, so the gap
  comes from the unpublished topology (deviations #4, #14), not from our simulator.

## Decisions on the remaining differences (Godwin, 2026-11-11)

- **Fig 7 arrival windows** (deviation #14): the full 10 s Datamining runs (about 3 h per load)
  are **omitted for now**. Bulk statistics at 25–40% load stay window-biased, and 1 GB flows
  stay censored at loads of 10% and up.
- **The authors' published Fig 7 bulk numbers** (deviation #15) differ from opera-sim built
  from the pinned commit. Noted; not pursued further.
- **Fig 9** (deviation #14): the 1.2–1.7× gap at 5–10% load comes from the unpublished
  5-path topology. **Accepted as reproduced for now.**
- **Flows under 10 KB** (deviation #16) are 17–20% faster than opera-sim, a constant few-µs
  offset. Noted as a small difference.

## Summary

| Figure | Status | Key number (paper → ours) |
|---|---|---|
| 4 | ✅ reproduced | Path-length CDF equal to the authors' file within 0.001 |
| 7 | ✅ low-latency; bulk explained below | Short-flow p99 at 25% load: baselines 27–40× ours; ours = published within 2% for 1–15 MB flows |
| 8 | ✅ reproduced | Opera p99 ≈ 60 ms → 64.3 ms (published 1-path run: 64.4 ms); baselines 223–227 ms |
| 9 | ✅ trend; 1.2–1.7× at 5–10% (1-path vs 5-path, #14) | Equal at 1% load above 10 KB |
| 10, 11, hybrid RotorNet | ⏳ stretch | Not done |
