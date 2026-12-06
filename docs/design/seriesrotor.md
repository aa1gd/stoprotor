# SeriesRotor: a demand-aware Opera built from two rotors in series

Design note for the idea in [`NEWPLAN.md`](../../NEWPLAN.md) (Godwin, 2026-12-06). It
contains the feedback on the idea (section 1), the design we will build (section 2), how we will
measure "randomness" (section 3), hardware counts (section 4) and the test plan (section 5).
The step-by-step plan, with acceptance criteria, is Phase 7 of [`PLAN.md`](../../PLAN.md).

"SeriesRotor" is a working name.

---

## 1. Feedback on the idea

### 1.1 What is good about it

- **It goes after the right weakness.** Isabel's full-scale runs (D26,
  `docs/results/stoprotor.md`) show that Opera's real cost on concentrated traffic is RotorLB's
  two-hop tax. On `matching-f100-100MB` (every host sends 100 MB along one rack matching), Opera
  needs 182 ms. The NIC bound is 80 ms. Opera reaches about 44% of the bound, close to the 50%
  that two-hop (Valiant) routing allows. Holding a switch (StopRotor) recovered only 3%. A
  schedule that offers the hot pairs **more direct circuits** attacks that tax directly.
- **It is static, so it can't hurt in the ways StopRotor did.** StopRotor's losses came from
  dynamics: holds strand relayed data, shift phases, and delay waiting traffic. A schedule
  fixed in advance has none of these. If it loses, it loses only through its topology, and
  graph analysis can predict that before any simulation.
- **It is cheap to simulate.** The second rotor is set before the run, so the whole design is
  just a **different schedule file**. The SST code is unchanged (section 2.4), and it can be
  tested with the existing Opera mode and harness.

### 1.2 Problems, and how the design below fixes them

**(a) A second "rotor" can't cover all pairings; it has to be a slow, programmable switch.**
A rotor switch cycles through a small set of matchings fixed in hardware. For any hot pattern
H to be reachable, the second switch must be able to realize any of N! permutations. No fixed
set of rotor matchings does that. What the idea needs is a **slowly reconfigured, fully
programmable** circuit switch: a MEMS optical circuit switch (OCS) or a robotic patch panel,
set once per traffic epoch (minutes to hours). We call it **B**, and the fast rotors **A**.

**(b) In series, B relabels the rotor's ports. That is better than composing the two.**
Opera's circuits are bidirectional (the schedule is checked for symmetry, `schedule.py:43`).
Put B on duplex fiber between the ToR uplinks and rotor A's ports, so that ToR x lands on A's
port P(x). Then each matching A_k that A shows appears to the ToRs as **P⁻¹ ∘ A_k ∘ P**: a
conjugate (a relabeling), not the composition B ∘ A_k. This is the convenient form:
- Conjugation keeps matchings symmetric, and keeps one switch's matchings disjoint from each
  other.
- Every perfect matching is conjugate to every other one. So **for any hot perfect matching H
  and any perfect matching A_k of switch s, there is a P_s with P_s⁻¹ A_k P_s = H**. One B per
  switch is enough to put H into that switch's cycle. B never needs to "cover all pairings".
- **There are many such P_s:** (N/2)!·2^(N/2) for each choice of k. These free choices are what
  the algorithm optimizes (section 2.2).

**(c) "No worse than Opera" doesn't come for free. Uncoordinated B settings cost a third of the
direct pairs.** Opera's N matchings are one factorization: every rack pair gets exactly one
direct circuit per cycle. Relabel each switch independently, and the switches' matching sets
overlap at random. We measured this on our Opera layouts (scratch analysis, 20 trials each):

| Racks / switches | Opera | One switch carries H, others relabeled at random | All switches carry H |
|---|---|---|---|
| 8 / 4 | 100% of pairs ever direct | 70% | 58% |
| 24 / 6 | 100% | 67% | 61% |
| 108 / 6 | 100% | 66% | 66% |

This is about 1 − (1 − 1/u)^u. A third of the pairs lose their only direct circuit, whatever
the traffic. That is a real cost on uniform traffic (shuffle) and on traffic that doesn't follow
the prediction. So "not all switches set the same" isn't the right condition. The condition is
that **the B settings are chosen jointly, to keep the union of all switches' matchings as close
to a factorization as possible.** Two reference points:
- **One common relabeling** (P_s = σ for all s) is isomorphic to Opera: zero cost. But it
  gives H only one circuit per cycle, which is what Opera already gives every pair.
- **Every extra copy of H displaces at least one matching's worth (N/2) of other pairs.** An
  idealized schedule (any factorization, ignoring the series hardware) has about one copy for
  free, because Opera uses N matching slots and a factorization of K_N needs N − 1. After that,
  each copy costs about 1/(N − 1) of direct coverage. How close a realizable choice of P_s can
  get to that bound is the main open question (step 7.1).

**(d) The gain is capped at about 1/N_m, so 24-rack tests will overstate it at 108 racks.**
Each fast rotor shows H **at most once per cycle**: its matchings are disjoint, and so are their
conjugates. So H gets at most r ≤ u direct circuits per cycle out of u·N_m = N. For a rack whose
whole demand goes to its H partner, the throughput bound is

  direct share + two-hop share = r/N + (1 − r/N)/2 = ½ + r/(2N),

against ½ for Opera. With r = u, the best case is **+1/N_m**:

| Size | N_m = N/u | Best gain on hot-matching traffic (r = u) |
|---|---|---|
| 8 racks / 4 switches | 2 | +50% |
| 24 / 6 | 4 | +25% |
| 108 / 6 (Opera's size) | 18 | **+5.6%** |

This makes **"small N" the key knob**, as Godwin expected. But at a fixed ToR radix, N_m can
only shrink in two ways:
- **More uplinks (u),** which is more hardware. Opera would get the same extra hardware in a
  fair comparison.
- **Rotors that cycle fewer matchings than full coverage needs** (u·N_m < N − 1), so some pairs
  never get a direct circuit. RotorLB still works if every pair has a common neighbor (union
  graph of diameter ≤ 2), but uniform traffic then pays the two-hop tax more often.

  This is the real trade-off of the design. The data we have can't settle it, so it gets its
  own step (7.4).

  It also points to a variant that reads Godwin's "the second rotor switches between however
  many sets of pairings needed to cover all possible pairings" literally. **B rotates slowly**
  through K settings, so that over K fast cycles every pair is covered. To serve hot traffic, B
  is **pinned** on the setting that contains H. That is StopRotor applied to the slow rotor
  (stretch, 7.4).

**(e) Hot traffic is a demand matrix, not a matching.** Real hot sets aren't perfect matchings
and aren't symmetric. A rack derangement A → B → C forms cycles that need 2 or 3 symmetric
matchings to cover. The algorithm therefore starts from the measured demand matrix D:
1. Symmetrize D.
2. Extract hot matchings greedily, by maximum-weight matching on the remaining demand.
3. Assign the hot matchings and their copy counts to switches.

**(f) More physical costs to note in the paper, not to simulate.**
- Two optical switches in series roughly double insertion loss (optical power budget).
- Reconfiguring B takes down every circuit through it, so B changes only between epochs, one
  switch at a time (like Opera's offset).
- "Historical traffic" assumes the hot pairs are stable over minutes. Our tests include traffic
  that doesn't match the prediction.

### 1.3 Strongest baseline at equal hardware: one static OCS instead of one rotor

Replace one of the u rotors with an OCS that holds H permanently. The other u − 1 rotors cover
all pairs. That needs the same number of switches and fibers as Opera. It gives H a fixed
**1/u** of every rack's uplink capacity, against **r/N** for SeriesRotor (at most 1/N_m):

| Size | Hybrid | SeriesRotor, r = u |
|---|---|---|
| 24 racks | 1/6 | 1/4 |
| 108 racks | 1/6 | 1/18 |

The hybrid's cost: uniform traffic loses 1/u of its direct capacity, and it serves only one
hot matching. It is close to Cerberus (Griner et al., SIGMETRICS '22), which mixes static,
rotor and demand-aware switches. SeriesRotor has to beat the hybrid, or match it with a smaller
loss on uniform traffic, to be worth the second layer.

Other work to cite and check: Mars (Addanki, Avin, Schmid, SIGMETRICS '23) on the degree vs.
period trade-off in periodic networks, and Vermilion (Addanki et al.) on demand-aware periodic
schedules. These citations are from memory. Verify them before the paper.

---

## 2. Design

### 2.1 Model

- **u fast rotor switches A_s,** each with N_m = N/u hardwired matchings, exactly as in Opera:
  same timing, same offset schedule, same factorization at the A ports.
- **u slow switches B_s,** one in front of each A_s. B_s is a rack-to-port relabeling P_s, set
  per traffic epoch and constant during a run. The variant "B on only h of the u switches" has
  P_s = σ (common) on the other switches.
- **Switch s therefore shows the matchings {P_s⁻¹ A_{s,k} P_s : k = 0 … N_m − 1}.** The schedule
  written for SST is Opera's, with these relabeled matchings.

### 2.2 Algorithms for choosing the P_s (step 7.1)

| Name | What it does | Purpose |
|---|---|---|
| `opera` | P_s = identity | the baseline |
| `iso` | one random σ for every switch | must equal Opera in every metric (test of the pipeline) |
| `naive` | per switch: pick k, solve P_s⁻¹A_kP_s = H with random free choices | NEWPLAN as written; expected to show the coverage loss |
| `search` | as `naive`, then local search over each P_s **inside the stabilizer of H**: swap two H edges' images, or flip one edge's endpoints. Both moves keep P_s⁻¹A_kP_s = H. Simulated annealing on the objective below. Also searches over k (which dwell shows H) and over which switches carry H. | the real algorithm |
| `ideal` | a factorization of K_N built to contain H, with H copied r times in place of r − 1 other matchings. Ignores the series hardware. | an upper bound: how much the hardware constraint costs |
| `hybrid` | u − 1 rotors covering all pairs, plus one static OCS holding H | the equal-hardware baseline (section 1.3) |

**Objective for `search`:** maximize direct coverage. Subject to:
- r copies of H, at their chosen dwells;
- every slice's low-latency graph connected;
- union graph of diameter ≤ 2 (RotorLB).

Tie-breaks: lower mean per-slice hop count, then a flatter multiplicity distribution.

**Knobs:**
- r: copies of H, at most u.
- placement: `spread` (H's dwells staggered so that some switch is on H as often as possible)
  or `aligned` (several switches on H at once). This matters because RotorLB gives a host only
  1/u of its NIC per circuit (memo, point 2), so simultaneous copies add per-host bandwidth.
- h: number of switches that have a B.
- the number of hot matchings taken from D.

### 2.3 Hot-pattern extraction from D

1. S = D + Dᵀ.
2. Repeat: M = max-weight matching of S (networkx 2.8.8 is in the container). Subtract M's
   weight, and stop when M's weight is below a fraction θ of the total.
3. Give the hot matchings copies in proportion to their weight, subject to r ≤ u in total (each
   switch carries at most one hot matching per dwell slot that it conjugates).

### 2.4 The simulator needs no new code

`opera.to_schedule` and `opera.routes_bfs` already take any `OperaLayout`. So a relabeled
layout gives a schedule and BFS route tables without touching SST. Two things to verify
(7.2):
- **Duplicate pairs:** RotorLB and the routing must accept a rack pair connected by more than
  one switch, in the same slice or in different ones. Nothing in the code assumes otherwise
  (only symmetry is checked), but no test covers it yet.
- **The hybrid baseline needs unequal matching counts per switch:** N_m = 1 for the OCS and
  about (N − 1)/(u − 1) for the rotors. `opera_layout` requires N divisible by u. The
  generalization will pad with repeated matchings, so that every switch still has the same
  dwell count.

---

## 3. Measuring "randomness"

"Random" is a proxy. What Opera's randomness buys is (i) a direct circuit for every pair once
per cycle, (ii) a good expander in every slice, and (iii) a throughput guarantee for any
traffic. We measure those directly. All metrics are computed from the layout alone, in seconds
at 108 racks (`rotortools.seriesrotor.metrics`):

| Metric | Opera's value | Why it matters |
|---|---|---|
| **Direct coverage**: fraction of rack pairs with ≥ 1 direct circuit per cycle | 1.0 | uniform bulk traffic, one-hop RotorLB |
| **Multiplicity spread**: distribution of circuits per pair, its Gini coefficient, and normalized entropy | all 1, Gini 0 | the "randomness" figure Godwin asked for: 0 = Opera-uniform |
| **Two-hop reachability**: pairs with a direct circuit or a common neighbor in the cycle's union graph | 1.0 | RotorLB uses at most two hops |
| **Per-slice expander**: mean and maximum hop count over all slices, disconnected slices (reuses `opera.path_length_hist` and `stopgraph`) | ≈ 2.0 mean at 24 racks | low-latency (NDP) latency |
| **Hot direct share**: circuits per cycle on hot pairs ÷ N | 1/N | the upside |
| **Throughput bounds** (LP, `lp.rotornet_lp_bw` with `pair_capacity`): (1) uniform all-to-all, (2) the hot pattern, (3) mean and minimum over 20 random permutations | the reference values | "worst case no worse than Opera", checked on random traffic, not just one test |

---

## 4. Hardware: switches and fibers

Counted in switch ports and duplex fiber runs, at Opera's size (108 racks, u = 6):

| Design | Fast rotors | Slow OCS / patch panels | ToR-side fibers | Extra fibers | Total ports vs. Opera |
|---|---|---|---|---|---|
| Opera | 6 × 108 ports | 0 | 648 | 0 | 1.0× |
| SeriesRotor, B on all switches | 6 × 108 | 6 × 108 | 648 | 648 (B → A) | **2.0×** ports, 2.0× fibers |
| SeriesRotor, B on h = 2 switches | 6 × 108 | 2 × 108 | 648 | 216 | 1.33× |
| Hybrid (1 static OCS + 5 rotors) | 5 × 108 | 1 × 108 | 648 | 0 | 1.0× |
| Opera with more uplinks (u = 12) | 12 × 108 | 0 | 1296 | 0 | 2.0× (and 12-uplink ToRs) |

B on every switch doubles the hardware, and that is not "the same ballpark". Two ways keep the
design close to Opera's cost:
- **h = 2 to 3 B switches:** 1.33 to 1.5×, and r ≤ h copies.
- **Passive patch panels:** if B is reset only by hand or robot, only the fiber count goes up.

The evaluation reports performance against this cost axis, and compares at equal ports:
- SeriesRotor (h = u) against Opera with u = 12;
- SeriesRotor (h = 2) against the hybrid.

---

## 5. Test plan, in short

Everything runs at the small sizes used for StopRotor (8 racks/4 switches, 24 racks/6 switches,
`--quick` flows). Each simulation is under 15 minutes, normally about a minute.

The 108-rack size is covered by graph and LP analysis only, plus at most one SST run if it fits
in 15 minutes.

**Hot patterns are drawn independently of the layout.** Isabel's `matching-*` loads were aligned
to an Opera matching on purpose, to give StopRotor its best case. Here that alignment would
hand SeriesRotor a free copy.

| Workload | Tests | Expected |
|---|---|---|
| Hot symmetric matching (1 elephant per rack, and all 6 hosts per rack), 5 / 20 MB | the upside | series beats Opera, about +25% at 24 racks with r = 6 |
| Hot rack derangement (`rack` pairing) | hot traffic that isn't a matching | smaller gain; needs ≥ 2 hot matchings |
| Hot pattern mispredicted (schedule built for H, traffic on H′) | wrong prediction | close to Opera; the loss comes from coverage |
| Shuffle 100 KB all-to-all | uniform traffic | within noise of Opera only with `search`, not `naive` |
| `host-f75` random partners | unstructured | within noise of Opera |
| Datamining / Websearch `--quick` | low-latency and mixed traffic | low-latency p99 within noise of Opera |
| Hot matching + Datamining background | Isabel's case where StopRotor lost | gain on the elephants, background unharmed |

**"Noise" is measured, not assumed:** Opera is run on 3 layout seeds, and its spread sets the
band for "no worse than Opera". The same workloads also run with StopRotor's best rule
(`sum-n1-w2+ha+hb`), so the two ideas are compared directly.
