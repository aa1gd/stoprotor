# `rotorsim` — SST element library design (PLAN step 1.1)

Status: **approved** by Godwin on 2026-11-10. The answers to the open questions are
recorded in §12 and in `docs/decisions.md` D9.

## 1. Goals

One SST element library simulates **RotorNet**, **Opera**, and **StopRotor** as *modes of
the same code* (PLAN decision 1). Requirements, in priority order:

1. **Match the authors' reference models.**
   - Fluid-mode RotorLB must reproduce `RotorLB.m` (`/opt/rotornet`) per cycle, within 1%,
     on identical matchings and demands (PLAN 1.4).
   - Packet-mode Opera must agree with `opera-sim` FCT distributions within about 20%
     (PLAN 3.5).
2. **Make StopRotor a small delta.** The rotor schedule must be changeable at runtime by a
   controller. RotorNet and Opera are the special case "nobody ever stops a rotor".
3. **Be observable.** Every run can emit a per-slot trace for the step-through visualizers
   (PLAN 1.5, 2, 4).
4. **Be laptop-friendly.** Tests start at 2–8 racks and finish in seconds (CLAUDE.md
   resource rules).

## 2. Components and wiring

```
           uplink0  uplink1 ... uplink(u-1)         one Rack per ToR (hosts are inside it)
  Rack r  ───┬────────┬──────────┬────
             │        │          │          links: Rack.uplink<s>  <->  RotorSwitch<s>.port<r>
         switch0  switch1 ... switch(u-1)   latency: 250 ns each side => 500 ns ToR-to-ToR
             │        │          │                   (Opera Sec 5: 500 ns per hop, 100 m fiber)
  Rack r' ───┴────────┴──────────┴────

  (Phase 5) RotorController ── ctrl link ── each RotorSwitch, and ── map link ── each Rack
```

| Component | Role | Notes |
|---|---|---|
| `rotorsim.RotorSwitch` | Bufferless circuit switch with one port per rack | Walks its matching list on a fixed timeline. A packet entering port *i* leaves on port `matching[i]` with zero added delay. If the switch isn't `ACTIVE`, the packet is **dropped and counted** (a drop is a bug signal for RotorNet and Opera). At every state change it sends a `CircuitEvent` to each rack. |
| `rotorsim.Rack` | ToR plus its hosts, as one component (per the proposal) | Contains: traffic sources, host NICs, ToR queues, forwarding, RotorLB, low-latency routing, and transport. |
| `rotorsim.RotorController` | Phase 5 only | Holds the global rotor-state map, handles stop/resume, and distributes the map to racks with a configurable latency. |

Rack behavior that differs between networks lives in **SST SubComponent slots**, so a mode
is selected in the Python config. Slot implementations reach the rack's queues, links, schedule,
and circuit capacity through the `RackContext` interface (`sst/rotorsim/rackContext.h`).
Slots are added in the step that first needs them:

| Slot | Implementations (step) | Purpose |
|---|---|---|
| `traffic` | `DemandMatrixTraffic` (1.3), `FlowFileTraffic` (1.6/3.x) | What the hosts want to send. Flow files use the opera-sim format, so `rotortools.workloads` output feeds both simulators. |
| `bulk` | `DirectOnly` (1.3), `RotorLB` (1.4), `RotorLB-Opera` (3.4), StopRotor variants (5.x) | How bulk traffic uses circuits. |
| `lowlat` | `None` (RotorNet), `ExpanderRouting` (3.2) | Multi-hop routing over the current topology slice. |
| `transport` | `Ideal` (fluid), `NDP` (3.3) | Low-latency end-to-end protocol. |

## 3. Time model and the schedule

- **SST time base is 1 ps.** Parameters are given in ns or with units (`"100us"`).
- **Per-switch timeline.** Switch *s* has a matching list `M_s[0..k_s-1]`, a dwell time `D`
  (time per matching, *including* reconfiguration), a reconfiguration time `r`, and an
  offset `o_s`. For time *t*, with floored division and modulo:

  ```
  q   = floor((t - o_s) / D)        index = q mod k_s
  pos = (t - o_s) - q*D             ACTIVE if pos < D - r, else RECONFIGURING
  ```

  - **RotorNet:** every switch has `o_s = 0`, so all switches reconfigure together
    (RotorNet Fig 3/4). `D = slot`, and the duty cycle is `(D - r)/D`.
  - **Opera:** `o_s = s · slice`, `D = u · slice`, and `slice = ε + r = 90 + 10 µs`
    (Opera Sec 4.1, Fig 6). Exactly one switch reconfigures per slice.
  - **StopRotor:** the controller can hold a switch in `STOPPED` (the circuit stays up and
    the matching index stays the same). **When it resumes, it carries on from where it
    stopped** (§12, Q1, decided). It finishes the current dwell and then advances to the
    next matching, so its timeline shifts by the stop duration. In the code this is a new
    epoch: `o_s += stop duration`. Consequence: under Opera offsets, two switches can now
    reconfigure in the same slice. Phase 5 must therefore compute routes from the *live*
    map, excluding every switch that's reconfiguring, rather than from the static per-slice
    tables.
- **Schedule file** (`rotorsim-schedule 1`). This is the single source of truth: every
  component loads the same file. This models the paper's assumption that ToRs know the
  global schedule through PTP synchronization (Opera Sec 3.5). The file is written by
  `rotortools.schedule` (step 1.2 adds the generators):

  ```
  rotorsim-schedule 1
  racks 4
  switches 1
  # switch <id> dwell_ns <D> reconfig_ns <r> offset_ns <o> matchings <k>
  switch 0 dwell_ns 100000 reconfig_ns 10000 offset_ns 0 matchings 3
  1 0 3 2        # matching 0: peer of rack 0,1,2,3   (-1 = port idle this matching)
  2 3 0 1
  3 2 1 0
  ```

  The C++ `Schedule` class validates each matching: it must be an involution, so if *i*
  sees *j* then *j* sees *i*, and it must have the right length. It answers
  `phaseAt(switch, t)` and `peerAt(switch, rack, t)`. Later steps add
  `nextDirect(src, dst, t)` for RotorLB and Opera bulk, and the per-slice graph for Opera
  routing.
- **CircuitEvent notifications vs. the schedule.** Racks get the same facts two ways:
  - from the schedule they hold (needed to plan ahead, for RotorLB offers and Opera
    routing tables);
  - from the switch's `CircuitEvent`s (local truth, like the transceiver signal in Opera
    Sec 3.5).

  The skeleton checks that the two always agree. For StopRotor, racks update their
  schedule copy from the controller's map messages. The `CircuitEvent`s keep each rack
  honest if a map update arrives late.

## 4. Events

| Event | Fields | Sent |
|---|---|---|
| `CircuitEvent` | `switch_id, matching_index, peer (-1 if none), state, until_ps` | Switch → every rack, at each state change |
| `DataEvent` | `kind, tclass, flow_id, src/dst/via rack, src/dst host, bytes, seq, created_ps, hops, vec` | Rack → switch → rack |

- **`DataEvent.kind`:** `PROBE`, `DATA`, `HEADER` (NDP trimmed), `PULL`, `ACK`, `NACK`,
  `RLB_OFFER`, `RLB_ACCEPT`.
- **`tclass`:** `LOWLAT` or `BULK`.
- **`bytes` is a `double`.** In fluid mode one event carries a fractional amount of bytes
  for a whole slot (§6). In packet mode it carries an integer packet size.
- **`vec`** carries RotorLB offer and accept vectors (one entry per destination rack).
- **`via`** is the intermediate rack for two-hop traffic (−1 for direct).

Both events serialize with `SST_SER`, so multi-rank runs remain possible later.

## 5. Inside a Rack

```
hosts ─► traffic slot ─► local queues L[dst]       (bulk; RotorNet Fig 5 "L")
                       ─► low-latency queues        (Opera; priority over bulk)
received 2-hop data   ─► non-local queues N[dst]    (RotorNet Fig 5 "N"; held until next slot)
uplink<s> egress: priority queue (control > low-latency > bulk), serialized at link rate
downlinks: delivery to hosts (packet mode: host NIC rate; fluid mode: instantaneous)
```

**Outputs:**
- Per-flow completion records, in **opera-sim's `FCT src dst bytes fct_ms start_ms`
  format**, so the analysis code works on both simulators' output.
- SST statistics: bytes delivered direct, second-hop, and indirect; drops; queue
  high-water marks.
- An optional trace (§8).

## 6. Fluid mode: slot-synchronous RotorLB (RotorNet replication)

Goal: per-cycle equivalence with `RotorLB.m` (the authors' reference; RotorNet Algorithm 1).

- **Units.** Each uplink circuit carries `C = rate × (D − r)` bytes per slot. The reference
  normalizes a rack's total uplink capacity per slot to 1 and gives each switch link
  `linkcap = 1/NS`. So `C ↔ 1/NS`, and the conversion is a constant factor.
- **Event sequence for each slot, at the ACTIVE edge `t0`:**

| # | Rack does (at its own `t0` + latencies) | `RotorLB.m` equivalent |
|---|---|---|
| 1 | Receives `CircuitEvent(up)` on each uplink with a peer. | `con = find(m{b}(c,:))` |
| 2 | **Phase 1a:** sends stored non-local data `N[peer]` to each peer, fair-shared over the original sources, up to `C`. | `fairshare1(queues{c,2}(:,peer), R)` |
| 3 | **Phase 1b:** sends local direct data `L[peer]`, up to the remaining `C`. | direct send loop |
| 4 | Sends `RLB_OFFER` to each peer, carrying its post-phase-1 local queue vector `L[·]` and the remaining capacity on that circuit. | `offer(d,:) = queues{con(d),1}` and `R(con(d),…)` |
| 5 | **Waits until offers from *all* currently connected peers have arrived** (they arrive together, one per up circuit). It then computes the joint allocation over all senders with the reference's iterative fair-share loop and `bufferavail = C − (L + ΣN)`. | allocation `while chk==1` loop |
| 6 | Sends `RLB_ACCEPT` (an allocation vector) to each peer. | `allalloc` |
| 7 | **Phase 2:** on receiving an accept, sends `min(accept, L)` per destination as indirect data. | phase 2 loop |
| 8 | Indirect data received in this slot goes to a **holding** queue. It merges into `N` at the next slot's `t0`, so it can't be forwarded in the slot it arrived. | `queues{c,3}` → `queues{c,2}` |

- **Timing within the slot isn't modeled in fluid mode.** Each send is one `DataEvent`
  whose `bytes` is the whole amount for the slot. Only per-slot amounts matter for the
  reference comparison. The control messages ride the circuit with link latency only.
  Packet mode (§7) models serialization.
- **Determinism.** The fluid sweeps iterate racks, peers, and destinations in index
  order, in the same order as the reference loops. Floating-point tolerance matches the
  reference's `tol = 1e-8` rounding.
- **One deliberate deviation (step 1.4).** Residual sender capacity below `tol` counts as 0
  in the allocation loop. This fixes an infinite loop in `RotorLB.m` (deviation #5). On
  every case where the reference terminates, the results are identical.
- **Measured equivalence (step 1.4).** Across 15 demand matrices (saturated and draining,
  binary and real-valued), SST matches the unmodified `RotorLB.m` per cycle within 7e-11.
- **Delivery-delay statistics.** `RotorLB` drains each `N[src][dst]` FIFO by first-hop
  slot and writes `rotorlb<r>_delay.csv`, a histogram of slots from first hop to delivery,
  used for RotorNet Fig 9. Per-pair queues are stored sparsely, because a dense
  N×N `std::deque` grid needs about 10 GB at 256 racks.

## 7. Packet mode (Opera; detailed in Phase 3)

- **Links and queues:**
  - 10 Gb/s links, 1500 B MTU.
  - Per-port 12 KB data queue plus an equal header queue (NDP), with strict priority:
    control, then low-latency, then bulk (Opera Sec 4.1, 4.2.1).
  - Serialization is modeled with a per-uplink "busy until" time.
- **Low-latency routing.** Packets follow per-slice shortest-path tables that never use
  the switch reconfiguring in that slice (Opera Sec 4.1). For exact comparability, the
  tables are imported from opera-sim's `1path` topology file.
- **Bulk.** RotorLB, extended for offset reconfiguration. Hosts hold bulk data until
  their ToR polls them during a direct slot.
- **A guard against stale routes.** If a packet reaches a rotor that's no longer
  `ACTIVE`, that's a routing bug, so it's counted and reported, never silently re-routed.

## 8. Trace output (implemented in step 1.5; format: `docs/trace-format.md`)

With `trace=1` (and `outdir`), each component appends JSON lines:
- **`switch<s>.jsonl`**: every phase change (state, matching, until) and every drop.
- **`rack<r>.jsonl`**: queue snapshots (`slot_start`, `slot_end`), with `L`, `N`, and
  RotorLB's held queue `H`, plus every `send` (`direct`, `second_hop`, `indirect`, `offer`,
  `accept`).

`rotortools.trace.build_trace()` merges these into one slot-indexed `trace.json` (schema v1)
for the visualizer. A trace is for small runs only (8–16 racks).

RotorLB merges held two-hop data into `N` at **slot end** (`onSlotEnd`), as `RotorLB.m`
does, so that the snapshots are consistent: `N_start(k+1) = N_end(k) + H_end(k)`.

## 9. StopRotor hooks (Phase 5)

The pieces are already in this design, so Phase 5 needs no restructuring:
- **Switch state:** `RotorSwitch` already has a `STOPPED` state.
- **Schedule epochs:** a schedule change is an epoch, a new `(offset, start index)` from
  some time onward.
- **Map updates:** racks update their schedule copy from controller messages, with
  configurable latency, which is the proposal's step 1a "global map".
- **Stop policy:** the `bulk` slot implementations decide when to request a stop.

## 10. Parameters (initial set)

| Component | Parameter | Meaning |
|---|---|---|
| both | `id` | Rack or switch index |
| both | `schedule_file` | Path to a `rotorsim-schedule 1` file |
| Rack | `mode` | `fluid` or `packet` (default `fluid`) |
| Rack | `hosts_per_rack`, `link_rate` | Default 6 and `10Gb/s` (Opera Sec 5) |
| Rack | `trace`, `outdir` | Trace output switch and directory |
| Rack (skeleton only) | `late_probe` | Also send a probe timed to reach the switch during reconfiguration. Used to test the drop path. |

## 11. Testing plan and sizes

| Step | Test |
|---|---|
| 1.1 (this) | 2 racks, 1 switch: circuits cycle, probes cross, late probes are dropped. 4 racks, 1 switch, 3 matchings: every rack hears every other rack once per cycle. Runs in about 1 s. |
| 1.3 | Uniform demand gives `fill × duty`; permutation gives the one-hop deficit. Use 8 and 16 racks. |
| 1.4 | The Fig 5 worked example; identical per-cycle output against `RotorLB.m` (16 racks, crossover matchings); the `N_m + 1` delivery bound; byte conservation. |
| 1.6 | Paper figures. Scale is 16 racks, then 256 racks only after measuring time and memory at 16, 32, and 64. |

## 12. Questions for reviewers (answered 2026-11-10 by Godwin)

1. **StopRotor resume semantics.** When a stopped rotor resumes, should it (a) continue
   with its next matching, so its phase shifts relative to the other switches, or (b) skip
   ahead to rejoin its original timeline? Option (a) can make two Opera switches
   reconfigure at once, breaking the one-switch-per-slice guarantee. This doesn't block
   Phases 1–4.
   **→ Decided: (a), carry on from where it stopped.** The resulting phase shift is part
   of what StopRotor studies. Phase 5 routing must handle more than one switch
   reconfiguring at once (§3).
2. **Hosts inside `Rack`, not as separate components.** This follows the proposal and
   keeps event counts low. The cost is that host-level effects, such as NIC contention,
   are modeled inside the rack, not as separate components. That's fine for both papers'
   metrics (rack-level throughput and per-flow FCT). Agree?
   **→ Agreed: hosts stay inside `Rack`.**
3. **Fluid mode delivers a whole slot's bytes in one event.** This matches the reference
   and is fast, but in-slot dynamics aren't visible in the visualizer. The RotorNet
   visualizer will step per slot. Is per-slot granularity enough for the RotorNet
   visualizer?
   **→ Yes: the RotorNet visualizer steps one timeslot at a time.**
