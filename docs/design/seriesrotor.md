# SeriesRotor: a demand-aware Opera built from two rotors in series

Design note for the idea in [`NEWPLAN.md`](../../NEWPLAN.md) (Godwin, 2026-12-06). The
step-by-step plan, with acceptance criteria, is Phase 7 of [`PLAN.md`](../../PLAN.md).
"SeriesRotor" is a working name.

Revised 2026-12-06 after Godwin's correction. The first version wrongly assumed the second
switch had to be fully programmable.

---

## 1. The idea

- **A unit is two rotors in series.** The network has u units, one per ToR uplink, as Opera has
  u rotor switches.
- **The fast rotor A** cycles through its N_m pairings during the run, with Opera's timing and
  offsets.
- **The selector rotor B** sits between the ToRs and A. It has a **menu of K settings**, fixed in
  hardware like any rotor's matchings.
  - With duplex fiber, a setting is a relabeling P of A's ports. So unit s, with B on setting b,
    shows the pairings {P_b⁻¹ A_k P_b : k = 0 … N_m − 1}.
- **The menu is large enough that the unit, as a whole, covers every pairing:** for every rack
  pair (i, j), some setting gives (i, j) a direct circuit in A's cycle.
  - This is the "covers all possibilities" property. It needs only K ≥ ⌈(N − 1)/N_m⌉ ≈ u
    settings.
- **B is set once, when the run starts.** A selection algorithm reads the traffic, picks one
  setting per unit, and nothing changes after traffic starts flowing.
  - The goal is that one of A's pairings, in one or more units, closely resembles the hot pairs.
    More direct one-hop circuits for hot pairs means less two-hop Valiant routing.
  - Setting several units to cover the same hot pairs multiplies their direct bandwidth.
- **The selection must not set every unit the same,** or the network loses full connectivity.
  "Randomness" must be measured once B is set.

## 2. Feedback

### 2.1 What is good about it

- **It goes after the right weakness.** In Isabel's full-scale runs (D26), Opera's real cost on
  concentrated traffic is RotorLB's two-hop tax. On `matching-f100-100MB`, Opera needs 182 ms
  against an 80 ms NIC bound, about the 50% that two-hop routing allows. Holding a switch
  (StopRotor) recovered only 3%.
- **It is static during a run, so it avoids StopRotor's losses.** Those came from dynamics:
  holds strand relayed data, shift phases, and delay waiting traffic. A frozen B has none of
  these. If it loses, it loses only through its topology, and graph analysis predicts that
  before any simulation.
- **"Worst case = Opera" can be guaranteed by construction.** Design the menu so that one
  combination of settings, the **Opera combination**, gives exactly a full factorization: every
  pair once per cycle, which is Opera. The selection algorithm then falls back to it whenever
  no other combination is predicted to win. Section 3.1 gives a menu with this property.
- **It is cheap to simulate.** B is frozen before traffic starts, so a run is Opera with a
  different schedule file. SST needs only small, default-off RotorLB options (section 3.8, D28, D29).

### 2.2 Points to watch

**(a) The menu covers every pair, but not every pattern.** Every hot pair has some setting that
covers it. But a whole hot pattern, for example a random hot matching of N/2 pairs, is usually
**split across many settings**. The algorithm must pick one setting per unit, so each unit
collects only the hot pairs that happen to share a setting. I measured this with the menu of
section 3.1 (identical units, K = N/2 settings), on 20 random hot matchings. "Hot circuits"
counts circuits per cycle on hot pairs, relative to Opera's one per pair:

| Racks / units | Coverage kept 100% (the Opera combination) | ≥ 90% | ≥ 75% | ≥ 50% | Any coverage |
|---|---|---|---|---|---|
| 8 / 4 | 1.00× | 1.00× | 1.59× | 2.04× | 2.35× |
| 24 / 6 | 1.00× | 1.24× | 1.58× | 1.95× | 2.27× |
| 108 / 6 | 1.00× | 1.15× | 1.31× | 1.52× | 1.67× |

So for a random hot matching, the gain comes from giving up direct coverage of other pairs.
It is well below the ideal of u copies (6×).

What changes this:
- **A larger or differently built menu.** Random relabelings with K ≈ 100 should collect about
  2 to 3 times more hot pairs per setting at 24 racks than the menu above (from binomial
  maxima; to be measured).
- **Hot sets with structure.** A few very hot racks, or traffic that follows a pattern the menu
  was designed for.

**The menu's size and construction is the main design question,** so it is the core of step
7.1.

**(b) The gain on hot traffic is capped at about 1/N_m.** A unit's pairings are disjoint, and a
relabeling keeps them disjoint. So one unit gives a hot pair at most one circuit per cycle,
and u units give it at most u. For a rack whose whole demand goes to hot partners, the
throughput bound is

  r/N + (1 − r/N)/2 = ½ + r/(2N)

where r is the number of hot circuits per cycle (Opera: r = 1). The best case is r = u, which
gives +1/N_m over Opera's ½:

| Size | N_m | Best case (r = u) |
|---|---|---|
| 8 racks / 4 units | 2 | +50% |
| 24 / 6 | 4 | +25% |
| 108 / 6 (Opera) | 18 | +5.6% |

With the measured r of (a), the gains are much smaller. At 24 racks, r = 1.58 gives +2.3% in
the throughput bound.

This confirms Godwin's intuition that **small N_m is the key knob.** At a fixed number of ToR
uplinks, though, N_m shrinks only by adding hardware or by giving up full direct coverage.
The bound is for throughput. At moderate load the gain may show up instead as shorter flow
completion times for hot flows, which only simulation measures.

**(c) Units set to different, uncoordinated settings lose direct coverage.** If each unit's
setting is a relabeling unrelated to the others, the units' pairings overlap at random. Only
about 1 − (1 − 1/u)^u ≈ 66% of pairs then ever get a direct circuit (measured: 70%, 67% and
66% at 8, 24 and 108 racks). The menu therefore has to be **designed jointly across units**,
with an Opera combination, as in 3.1. The selection algorithm trades coverage against hot
circuits explicitly, using the metrics of section 4.

**(d) A structured menu may make each slice a weaker expander.** Opera's factorization is
random (Kempe swaps) because random slice graphs are good expanders for low-latency traffic.
The menu of 3.1 uses a structured (cyclic) factorization so that relabelings can map one unit
onto another. The per-slice hop counts may therefore be worse than Opera's, even in the Opera
combination. This is measured in 7.1, and the menu is changed if it matters.

**(e) Hot traffic is a demand matrix, not a matching.** The selection algorithm works on the
demand matrix D and its direct-serviceable bytes. It never needs an explicit hot matching.

**(f) Physical costs to note in the paper, not to simulate.**
- Two optical switches in series roughly double insertion loss.
- Choosing B's setting needs the traffic in advance (historical traffic). Our tests include
  traffic that doesn't match the prediction.

### 2.3 Baseline at equal hardware: one static circuit switch instead of one rotor

Replace one of the u rotors with a switch that holds the best hot matching for the whole run.
The other u − 1 rotors cover all pairs. That needs the same hardware as Opera, and gives the
hot pairs a fixed **1/u** of uplink capacity (SeriesRotor: r/N, at most 1/N_m), at the cost of
1/u of the uniform direct capacity. It is close to Cerberus (Griner et al., SIGMETRICS '22).

Related work to cite after checking (these citations are from memory):
- Mars (Addanki, Avin and Schmid, SIGMETRICS '23): degree vs. period in periodic networks.
- Vermilion (Addanki et al.): demand-aware periodic schedules.

---

## 3. Design

### 3.1 Menu construction (step 7.1)

**Menu M1: identical units, translation menu.**
- Use the cyclic factorization of the N racks: factor F_c pairs i with c − i (mod N), for c =
  0 … N − 1.
- Every A is the same piece of hardware: the factors c = 0 … N_m − 1.
- B's settings are the translations x → x + a, for a = 0 … K − 1. Translation by a maps F_c to
  F_{c+2a}, so setting a gives the unit the window of factors [2a, 2a + N_m).
- **Coverage:** windows at multiples of N_m together cover every c, so every pair. This is
  "covers all possibilities".
- **Opera combination:** units on windows N_m apart form a full factorization.
- **Size:** K = N/2 allows every even shift. K = u is the minimum.
- Requires N_m even. That holds for 8/4, 24/6 and 108/6.

**Menu M2: Opera's random hardware, plus random settings.**
- Unit s's A is Opera switch s.
- The menu is {identity} ∪ {K − 1 random relabelings}. The Opera combination is all-identity.
- K is swept over {u, 4u, 16u, 64u}. "Covers all possibilities" is checked per unit; it needs K
  around u·ln(N²) for random settings.
- This tests whether a large menu collects more of a random hot pattern (2.2a), at the price of
  coverage when settings differ (2.2c).

**Menu M3 (stretch):** the menu is designed for a family of traffic patterns, for example rack
groups or pods.

**Hot-only reference (not a hardware design):** a schedule built freely around the hot
pattern. It is the upper bound that shows how much the menu restriction costs.

### 3.2 Selection algorithm, run once at t = 0

- **Input:** the predicted demand D (the run's own flows, or a different-seed "history" for the
  misprediction tests).
- **Output:** one setting per unit, frozen for the run.
- **Score:** direct-served demand, Σ over pairs of min(D_ij, r_ij · c), where r_ij is the
  number of direct circuits per cycle on pair (i, j) and c is one circuit-dwell's capacity.
  From it, subtract λ × the predicted loss from coverage (the LP throughput drop for uniform
  traffic, section 4).
- **Stacking follows from the score** (Godwin, 2026-12-06: "use some rotor-pairs that contain
  the same hot-pair-like combination to double, triple, up to Nx parallel direct capacity").
  - A very hot pair, with D_ij much larger than c, keeps earning from every extra copy, so the
    search stacks units on its setting: 2×, 3×, up to u×. u is the number of units, which is
    the ceiling.
  - A mildly hot pair stops attracting copies once its demand is covered.
  - λ and c_min set how much direct coverage of other pairs the stacking may take.
- **Constraints:**
  - direct coverage ≥ c_min;
  - every slice's low-latency graph connected;
  - union graph of diameter ≤ 2, so RotorLB always has a two-hop path;
  - not all units on the same setting (Godwin).
- **Search:**
  - start from the Opera combination;
  - exhaustive over setting multisets where it fits (M1 at 24 racks: 12,376 multisets);
  - otherwise greedy (apply the best single-unit setting change, repeat until no gain), then
    local search;
  - then order the chosen settings over units for `spread` or `aligned` timing of the hot
    circuits.
- **Fallback:** the Opera combination, if no combination beats it by a margin on the predicted
  score.
- **Knobs:** c_min, λ, K, the menu, `spread | aligned`, and h (number of units that have a B;
  the rest are fixed on their Opera-combination setting).

### 3.3 What "aligned" and "spread" mean

RotorLB gives a host only 1/u of its NIC per circuit (memo, point 2):
- **aligned:** several units show the hot pairs in the same slice, so one host can use several
  circuits at once;
- **spread:** the hot pairs have some direct circuit as often as possible.

Both are tested.

**What stacking buys, and its limit.** A unit's pairings never repeat, so a unit offers a hot
pair at most one dwell per cycle. Stacking r units gives either:
- r parallel circuits for 1/N_m of the time (`aligned`), or
- one circuit for r/N_m of the time (`spread`).

The average direct capacity is r/N_m links either way: 1.5 links (15 Gb/s) at 24 racks with r =
6, but only 0.33 links at 108 racks. Parallel capacity that lasts needs the stacked units to
stop rotating (3.5).

**When stacking pays.** One very hot pair in an otherwise idle network already gets near full
rate from Opera's two-hop routing, because RotorLB spreads it over every intermediate rack.
Stacking pays when the two-hop tax costs capacity: many hot pairs at once, or background load.
The tests are built that way (section 6).

### 3.5 SeriesRotor + StopRotor: stack, then hold

SeriesRotor puts the hot pairing into r units. StopRotor (Phase 5) then holds those units on it
while the hot traffic lasts, which gives the hot pairs **r parallel direct circuits
continuously**, not for 1/N_m of the time.
- StopRotor's only full-scale win (−11%, `matching-1perrack-100MB`) came when the elephants
  happened to line up on one switch's matching. SeriesRotor creates that alignment for any
  traffic, in several units at once.
- What runs: the existing hold policies (`sum-n?-w2+ha+hb`, with n up to u − 3 by default)
  on a SeriesRotor layout. Nothing in the controller assumes Opera's matchings, to be checked
  in 7.2.
- Cost: holds of n units leave u − n rotating. That is the connectivity trade-off measured in
  Phase 5 (mean hops stay about 2.0 with held circuits shared).

### 3.7 Direct-wait RotorLB (Godwin, 2026-12-06; D29)

Godwin's request: "change the rotorlb algorithm such that packets are more likely to wait for the
good hot-pairing configuration rather than always get sent via two hop", to get around the 50%
bandwidth efficiency of two hops.

- **Opera's RotorLB** (opera-sim's `newMatching`): when a circuit comes up, a host first sends
  directly to the connected rack. It then offers *everything else* it has queued to intermediates
  for two hops, up to its capacity. A hot pair with several direct circuits coming up soon
  therefore still sends most of its bytes two-hop.
- **Option `direct_wait` = W slices:**
  - At each decision, count each rack pair's circuits whose dwell starts within the next W
    slices. All stacked copies count.
  - Keep back from two-hop what those circuits can carry for the host: count × `max_pkts`, the
    host's per-circuit share.
  - Offer only the excess to intermediates.
- **Extremes:** W = 0 is Opera. A very large W approaches direct-only (no indirection) for pairs
  that have circuits. That throws away two-hop's use of idle capacity, so W of about one cycle
  is the expected sweet spot.

### 3.8 Simulator changes

`opera.to_schedule` and `opera.routes_bfs` take any `OperaLayout`, so a chosen configuration is a
schedule file plus BFS routes. Checked in 7.2:
- RotorLB and routing accept a rack pair connected by more than one unit, in the same slice or in
  different ones (`test_seriesrotor.py`, stacked ideal-r6 run: all bytes delivered, 0 drops,
  0 no-route).
- The static-switch baseline (`hybrid_layout`) pads the rotating units' matching counts.
- StopRotor's controller and hold policies run on a SeriesRotor layout (`rand96-c50+hold`).

Two RotorLB options were added to `RlbMasterComponent`. Both default to off, so Opera and StopRotor
runs are unchanged:
- `relay_needs_direct` (D28). With coverage below 1, an intermediate may have no circuit to some
  racks, and two-hop bytes it accepted for them were stranded (0 of 36 flows finished). With this
  option, an intermediate never accepts bytes for a rack it has no circuit to.
- `direct_wait` (D29, section 3.7).

---

## 4. Measuring "randomness" once B is set

"Random" is a proxy. What Opera's randomness buys is:
- a direct circuit for every pair once per cycle;
- a good expander in every slice;
- a throughput guarantee for any traffic.

We measure those directly, from the layout alone. This takes seconds at 108 racks
(`rotortools.seriesrotor.metrics`):

| Metric | Opera | Why it matters |
|---|---|---|
| **Direct coverage**: fraction of rack pairs with ≥ 1 direct circuit per cycle | 1.0 | uniform bulk traffic |
| **Multiplicity spread**: Gini coefficient and normalized entropy of circuits per pair | Gini 0 | the single "randomness" number: 0 = Opera-uniform |
| **Two-hop reachability**: fraction of pairs with a direct circuit or a common neighbor | 1.0 | RotorLB uses at most two hops |
| **Per-slice expander**: mean and maximum hops over all slices, and disconnected slices | ≈ 2.0 mean at 24 racks | low-latency (NDP) latency |
| **Hot circuits r**, and hot direct share r/N | 1 | the upside |
| **LP throughput bounds** (`lp.rotornet_lp_bw` with `pair_capacity`) for uniform traffic, the hot demand, and 20 random permutations (mean and minimum) | reference | "worst case no worse than Opera", checked on traffic other than the test cases |

---

## 5. Hardware: switches and fibers (Opera's size, 108 racks, u = 6)

| Design | Fast rotors | Selector rotors | ToR fibers | Extra fibers | Ports vs. Opera |
|---|---|---|---|---|---|
| Opera | 6 × 108 ports | 0 | 648 | 0 | 1.0× |
| SeriesRotor, B on all units | 6 × 108 | 6 × 108, K settings each | 648 | 648 | **2.0×** |
| SeriesRotor, B on h = 2 units | 6 × 108 | 2 × 108 | 648 | 216 | 1.33× |
| Static switch + 5 rotors | 5 × 108 | 1 × 108 (fixed) | 648 | 0 | 1.0× |
| Opera with u = 12 | 12 × 108 | 0 | 1296 | 0 | 2.0× (and 12-uplink ToRs) |

Cost notes:
- A rotor's cost also grows with its number of settings. RotorNet keeps N_m small for that
  reason. A large menu (M2 with big K) therefore has a hidden cost, reported next to K.
- **Comparisons at equal ports:**
  - SeriesRotor with h = u against Opera with u = 12;
  - SeriesRotor with h = 2 against the static-switch baseline.

---

## 6. Test plan

**Sizes:**
- SST only at 8 racks/4 units and 24 racks/6 units, with `--quick` flows. Each run is under 15
  minutes, normally about a minute.
- 108 racks: graph and LP analysis only.

**Hot patterns are drawn independently of the layout.** Isabel's `matching-*` loads were aligned
to an Opera matching on purpose, to give StopRotor its best case.

| Workload | Tests | Expected |
|---|---|---|
| Hot random matching (1 elephant per rack, and all hosts per rack), 5 and 20 MB | the main case | small gain with M1 (2.2a), more with a large M2 |
| A few hot racks (each sends all its hosts to one partner) | structured hot set | several units stacked on the same pairs |
| Very hot pairs + background: 2 to 4 rack pairs with all hosts sending, plus Datamining 25% or shuffle | stacking where the two-hop tax costs capacity | stacking (and stack + hold, 3.5) beats Opera; background unharmed |
| Hot rack derangement | hot traffic that isn't a matching | between the two above |
| Mispredicted (settings chosen from a different seed) | wrong prediction | close to Opera; any loss comes from coverage |
| Shuffle 100 KB all-to-all | uniform | equal to Opera through the fallback; the cost of the other combinations is measured |
| `host-f75` random partners | unstructured | equal to Opera through the fallback |
| Datamining and Websearch `--quick` | mixed traffic, low latency | low-latency p99 within noise |
| Hot matching + Datamining 25% background | Isabel's case where StopRotor lost | gain on the elephants, background unharmed |

**"Noise"** is the spread of Opera over 3 layout seeds. The same workloads also run with
StopRotor's best rule (`sum-n1-w2+ha+hb`).
