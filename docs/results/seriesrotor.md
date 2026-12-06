# SeriesRotor: small-scale results (PLAN Phase 7, steps 7.1–7.3)

Godwin's session, 2026-12-06. Design and feedback: [`docs/design/seriesrotor.md`](../design/seriesrotor.md);
idea: [`NEWPLAN.md`](../../NEWPLAN.md). All SST runs are 24 racks / 6 units (`r24`, 144 hosts)
or 8 racks / 4 units (`r8`), with RotorLB on. Each run took at most 144 s wall time and 0.8 GB
of memory. Across the 550 runs there were 0 switch drops and 0 no-route events.

**Summary.**
- **SeriesRotor as specified does not beat Opera.** That design is identical units with a
  selector rotor B and a menu of relabelings, set once at t = 0.
  - With full coverage, the selection finds nothing better than the Opera combination and
    falls back to it (1.0× hot circuits).
  - When coverage is allowed to drop, every hot workload at 24 racks is **16% to 128% slower**
    than Opera.
  - Both PLAN gates fired: 7.1 (no menu > 1.2× hot circuits at ≥ 90% coverage) and 7.3 for
    the menus.
- **The idea does work in a narrower form.** Change only the hot slot, not whole units, and add
  **direct-wait RotorLB** (D29). Then "ideal" stacking (hot matching on r units, everything else
  Opera) is **7–12% faster than Opera** on a hot matching with many hosts per rack. The
  static-switch hybrid with direct-wait is **4–11% faster** on hot matching, with or without
  Datamining background.
- **Those wins cost something elsewhere.** The same layouts are 15–45% slower on mispredicted,
  deranged or `host-f75` traffic. Single hot flows never gain, because they are NIC-bound. Only
  `ideal-r2-dw24` stays within ±5% almost everywhere.

## 1. Graph and LP analysis (step 7.1)

`experiments/seriesrotor/graph/run.py` → [`results/seriesrotor/graph/`](../../results/seriesrotor/graph/)
(`tradeoff.png`, `summary.csv`). Each point is a mean over 20 hot patterns drawn independently of
the layout, with very hot demand (cap = 1, so every extra copy counts).

**Hot circuits against coverage, hot matching** (r = mean copies of each hot pair; Opera = 1):

| Racks/units | Menu | c_min 1.0 | c_min 0.9 | c_min 0.75 | c_min 0 | Coverage at c_min 0 |
|---|---|---|---|---|---|---|
| 24/6 | shift (K = 12) | 1.0 | 1.0 | 1.49 | 2.07 | 0.46 |
| 24/6 | random, K = 24 | 1.0 | 1.0 | 1.77 | 2.35 | 0.68 |
| 24/6 | random, K = 384 | 1.0 | 1.0 | 2.10 | 3.31 | 0.66 |
| 108/6 | shift (K = 54) | 1.0 | 1.0 | 1.29 | 1.68 | 0.44 |
| 108/6 | random, K = 384 | 1.0 | 1.0 | 1.45 | 2.01 | 0.67 |
| 8/4 | random, K = 64 | 1.0 | 1.21 | 2.26 | 2.99 | 0.66 |

**Reference layouts (not realizable with a fixed menu):**

| Racks | Layout | r | Coverage | Mean hops per slice |
|---|---|---|---|---|
| 24 | ideal-r2 | 2 | 0.96 | 2.08 |
| 24 | ideal-r3 | 3 | 0.92 | 2.10 |
| 24 | ideal-r6 | 6 | 0.79 | 2.24 |
| 24 | hybrid | 6 (static) | 1.0 on 5 rotors | 2.13 |
| 108 | ideal-r6 | 6 | 0.95 | 3.14 |
| 108 | Opera | 1 | 1.0 | 3.12 |

**Why the menus fail.**
- Relabeling a whole unit to carry the hot matching changes all N_m matchings of that unit.
  Each extra copy displaces about 63 pairs at 24 racks.
- The ideal layout changes one matching and displaces 12.
- Holes in coverage break the two-hop paths that carry most hot bytes (about 75% under RotorLB).
  The LP shows this:

**LP throughput at 24 racks** (concurrent flow, hot matching):

| Layout | Hot traffic | Worst of 20 random permutations | Uniform |
|---|---|---|---|
| Opera | 72 | 72 | 138 |
| Menus at c_min ≤ 0.75 | 65–67 | 55–66 | 138 |
| ideal-r6 | 83 | 60.6 | 140 |
| hybrid | 81.6 | 64.5 | 139 |

## 2. SST runs (steps 7.2, 7.3)

`experiments/seriesrotor/small/run.py` → [`results/seriesrotor/small/`](../../results/seriesrotor/small/)
(`runs.csv`, `summary.csv`, `vs_opera_r24.png`, `vs_opera_r8.png`). Each cell of the heatmap is
the mean FCT of the hot flows (all flows for non-hot workloads) relative to the mean of the
Opera layout seeds (seeds 2–4 at r24; 2, 4, 5 at r8). The Opera seeds differ by ≤ 1%.

**Config names:**
- `shiftrot-cX`, `rand96-cX`: SeriesRotor menus at c_min = X.
- `ideal-rR`: hot matching on R units.
- `hybrid`: 5 rotors + 1 static switch holding the hot matching.
- `-dwW`: direct-wait with a window of W slices. One cycle at r24 is 24 slices.

![r24](../../results/seriesrotor/small/vs_opera_r24.png)

**Selected rows, r24, % vs Opera** (negative = faster):

| Config | hotmatch 6x5MB | hotmatch 6x40MB | hotmatch1 + dm25 | hotracks3 + dm25 | hotmatch 1x20MB | hotderange | mispredict hotmatch | host-f75 | shuffle |
|---|---|---|---|---|---|---|---|---|---|
| rand96-c90 (fallback) | 0 | 0 | 0 | −1 | 0 | −1 | 0 | 0 | 0 |
| rand96-c75 | +31 | +24 | +24 | +16 | +46 | +32 | +39 | +16 | 0 |
| shiftrot-c75 | +26 | +20 | +25 | +26 | +42 | +38 | +37 | +16 | 0 |
| rand96-c50+hold | +30 | +28 | +19 | +30 | +56 | +44 | +60 | +29 | 0 |
| stoprotor-s2 (Opera + hold) | 0 | +5 | 0 | +11 | 0 | +33 | 0 | 0 | 0 |
| ideal-r6 | −2 | −6 | +1 | +7 | +13 | +24 | +43 | +20 | +6 |
| ideal-r6-dw24 | **−12** | −7 | 0 | +5 | +9 | +19 | +40 | +20 | +10 |
| ideal-r6-dw48 | −11 | −9 | −3 | +3 | +7 | +19 | +39 | +15 | +9 |
| ideal-r3-dw24 | −7 | −4 | 0 | −3 | +3 | +10 | +17 | +4 | −3 |
| ideal-r2-dw24 | −3 | −1 | −1 | −1 | +1 | +8 | +13 | 0 | −5 |
| hybrid | +15 | −9 | −1 | −1 | +5 | +33 | +41 | +23 | +10 |
| hybrid-dw60 | −4 | **−11** | −6 | **−7** | +4 | +19 | +34 | +15 | +6 |
| opera-s2-dw24 | 0 | 0 | 0 | −1 | 0 | 0 | 0 | −1 | −3 |
| opera-s2-dw240 | +156 | +24 | +41 | +46 | +71 | +162 | +156 | +133 | −3 |

**Observations.**
- **Fallback is exact.** At c_min ≥ 0.9 the selection returns the Opera combination, and the FCTs
  are bit-identical to Opera (pytest). The fallback is never worse than Opera, which meets
  Godwin's worst-case rule.
  - At c_min ≤ 0.75 the cheap score still chooses stacking on `host-f75` (+16% to +29%).
  - The LP objective (`objective: lp2`) predicts a ratio of 1.02–1.04 there, so it does not fall
    back either. **Unresolved.**
- **Direct-wait helps only where there are several direct circuits to wait for.**
  - On plain Opera it is neutral at W = 24 (one cycle), and shuffle is 3% faster.
  - Larger windows hurt badly: W = 240 is up to +160%. Hosts give up two-hop capacity that is
    idle now, to wait for circuits that are busy later.
  - The best windows are 24–48 slices for ideal-r6 and 30–60 for the hybrid.
- **The "50% two-hop tax" gain is real but small.** ideal-r6 has 6× the direct circuits on the
  hot pairs, yet the best gain is 12%.
  - A host's direct share per circuit is capped at `max_pkts` (1/u of its NIC). So a single
    hot flow per rack (1x20MB, 1x100MB) is NIC-bound and gains nothing.
  - Only many hosts per hot rack (6x5MB, 6x40MB) can fill the stacked circuits.
- **Stack-then-hold** (`rand96-c50+hold`) does not rescue the menus. Holding stacked units makes
  the coverage holes last longer.
- **r8** (`vs_opera_r8.png`): the same pattern. hybrid is −12% on hotmatch-6x40MB; menus are +1%
  to +75% on hot workloads; the fallback is exact.

## 3. Hardware (108 racks, u = 6; `seriesrotor.hardware`)

| Design | Fast rotor ports | Selector ports | Fibers | Ports vs Opera |
|---|---|---|---|---|
| Opera | 648 | 0 | 648 | 1.0 |
| SeriesRotor, full menu (K = 54) | 648 | 648 | 1296 | 2.0 |
| SeriesRotor, B on h = 2 units | 648 | 216 | 864 | 1.33 |
| Hybrid (5 rotors + 1 static switch) | 540 | 108 | 648 | 1.0 |
| Ideal (one reprogrammable hot slot per unit) | 648 | 0 | 648 | 1.0 (needs a rotor whose one matching is programmable) |

## 4. Gates and recommendation

- **7.1 gate: failed.** No menu reaches more than 1.2× hot circuits at ≥ 90% coverage at 24
  racks (all 1.0×). At 8 racks, random-64 reaches 1.21×.
- **7.3 gate:**
  - **Failed for SeriesRotor menus.** No menu config beats Opera on any hot workload.
  - **Passed for the narrower variants:** `ideal-rR-dwW` and `hybrid-dwW` beat Opera's band on
    hot matchings.
- PLAN says to stop and report here, before 7.4 (cycle-length knob) and 7.5.
- **Recommendation: a "programmable hot slot" design.**
  - Each rotor keeps Opera's matchings, but one matching per unit, or a static switch, is
    reprogrammed at t = 0 to the hot matching.
  - Run it with direct-wait RotorLB (W ≈ one cycle).
  - Stack r = 2–3, not 6: `ideal-r3-dw24` gains 4–7% on hot matchings and stays within +4% on shuffle and
    `host-f75`, but is +10% on derangements and +13% to +17% when mispredicted.
  - The hardware is Opera's, if a rotor can host one programmable matching. Otherwise use the
    hybrid, which has Opera's port count.
  - Suggested next steps:
    - a selection rule for r from the demand, with a fallback to r = 1 (Opera);
    - a repeat at 108 racks in analysis, where ideal-r6 keeps 95% coverage.

## Reproduce

```
scripts/dev.sh run python3 experiments/seriesrotor/graph/run.py
scripts/dev.sh run python3 experiments/seriesrotor/small/run.py --jobs 4     # all 550 runs; finished runs are cached in runs.csv
scripts/dev.sh run python3 experiments/seriesrotor/small/run.py --replot
scripts/dev.sh run python3 -m pytest -q tests/python/test_seriesrotor.py
```
