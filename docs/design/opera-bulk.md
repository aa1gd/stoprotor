# Opera bulk transport (RotorLB in packet mode): design for PLAN step 3.4

Status: **implemented** in step 3.4 (§6 lists what changed during implementation). Written from a close reading of the authors' implementation
(opera-sim `src/opera/rlb.cpp`, `rlbmodule.cpp`, commit `c098613`). There is one decision for
reviewers (§5). It does not block anything else.

## 1. What Opera's bulk path must do (paper, Sec 4.2.2 and 4.3)

- **Classification.** Flows of at least 15 MB are *bulk*. They are sent only over **one-hop or
  two-hop circuit paths**, never multi-hop expander paths. Applications can also tag flows as
  bulk; the shuffle workload (Fig 8) does this for 100 KB flows.
- **Admission.** Bulk is coordinated with the circuit state: a host releases bulk data only
  when its ToR's circuit to the right rack is up.
- **RotorLB.** RotorNet's offer/accept two-hop load balancing, "extended to work with offset
  reconfigurations".
- **Losses.** Bulk sits below low-latency traffic in priority. When a burst of low-latency
  packets delays bulk packets past their circuit window, the ToR drops them and NACKs the
  sender, which retransmits them later. There is no RTO-driven throttling.

## 2. How opera-sim actually implements it

The implementation is **per host and centralized**, which is different from the per-rack,
distributed RotorLB we validated for RotorNet (step 1.4).

| Piece | opera-sim |
|---|---|
| Queues | Every **host** has an RLB module with `local[dst host]` and `nonlocal[dst host]` packet queues (*not* per rack). |
| Who decides | One `RlbMaster` with a **global view**. At the start of every slice it handles the switch that just received a new matching (`_current_commit_queue`, cycling 0..u−1). For every rack pair (A, B) that the new circuit connects, it runs phases 1 and 2 between A's and B's **hosts**. |
| Capacity | `max_pkts = (F/u) × goodput × slot_time` per host per circuit, where `F = 1`, `slot_time = (u−1)·slice + ε` (the circuit's usable life), and `goodput = link_rate × 1436/1500`. Each host shares its NIC over the u circuits that are up at once, hence `1/u`. |
| Phase 1 (`phase1`) | Stored two-hop packets go first, at most `max_pkts/hpr` per destination host. Then **local** packets for the connected rack are fair-shared in 2-D over the hpr × hpr host pairs, subject to each host's send and receive capacity (`fairshare2d`). Each host then proposes its remaining local packets for *other* racks, fair-shared over its leftover capacity (`fairshare1d`). |
| Phase 2 (`phase2`) | Each receiving host accepts proposals up to `2·max_pkts/hpr − (its queued packets for that destination)` per final destination, within its receive capacity (`fairshare2d_2`). |
| Sending | Each host gets an ordered list of (queue, packet count) commitments, interleaved into **commit queue** `_current_commit_queue` at evenly spaced send times. Dummy packets keep the 1/u pacing. The NIC pulls from the commit queues round-robin (`NICpush`/`commit_push`), so each circuit gets 1/u of the host link. |
| Packets | RLB packets carry 1436 B of payload + 64 B header = 1500 B on the wire. (NDP packets are 1500 + 64 B.) They are source-routed over exactly one circuit, to the destination or to the intermediate rack. At the intermediate rack they wait in the *intermediate host's* `nonlocal` queue, keyed by final destination host. |
| Losses | A bulk packet that misses its circuit window is dropped at the ToR, and an RLB NACK returns it to the sender's queue. |

The integer fair-share helpers (`fairshare1d`, `fairshare2d`, `fairshare2d_2`) are integer
water-filling versions of `fairshare1.m`, applied over host matrices.

## 3. Mapping onto rotorsim

| opera-sim | rotorsim (planned) |
|---|---|
| `RlbMaster` (global oracle) | A new component, **`rotorsim.RlbMaster`**, connected to every Rack by a zero-latency control link. At each slice start, every Rack reports its hosts' RLB queue sizes; the master runs phases 1 and 2 for the switch that just got a new matching and sends each Rack its hosts' commitments. This is the same global view the authors' simulator has, made explicit as messages. |
| `RlbModule` per host | Per-host RLB state inside `PacketEngine`: `local`/`nonlocal` packet queues per destination host, plus u commit queues and the paced push into the host NIC's BULK class. |
| Integer fair shares | A port in `rotorlbCore` (`fairshare1d`, `fairshare2d`, `fairshare2d_2`) with unit tests, using the same approach as `fairshare1` in step 1.4. |
| Bulk packet routing | Source route of length 1: the uplink whose switch currently connects to the destination or intermediate rack. Arrival at the intermediate ToR goes to the host's `nonlocal` queue. |
| Window misses | If a bulk packet reaches its uplink after that circuit's active window has ended, drop it at the ToR (counted) and NACK it to the sender's queue. A packet must never enter a non-ACTIVE rotor. |
| Classifier and tagging | `lowlat_cutoff` already exists (15 MB). Add a per-flow "bulk" tag to the flow file, as an optional fifth column, for the shuffle workload. |

## 4. Tests (PLAN 3.4 acceptance, made concrete)

1. **Integer fair shares**: unit tests mirroring opera-sim's helpers.
2. **A lone 100 MB flow**: it uses its direct circuit whenever that circuit is up, achieves at
   least 90% of `goodput × (direct circuit time)`, and runs more than one circuit at a time
   only through two-hop.
3. **Byte conservation** across hosts, commit queues, and nonlocal queues.
4. **Permutation of bulk flows (one per rack)**: two-hop indirection raises throughput over
   one-hop, as in RotorNet.
5. **No packet enters a non-ACTIVE rotor**, and every flow completes.
6. **Non-hybrid RotorNet mode** (all traffic bulk, simultaneous reconfiguration) runs.
7. **Cross-check against opera-sim** on the Fig 8 shuffle at small scale (step 3.5).

## 5. Decision for reviewers

**Port opera-sim's centralized, per-host RLB faithfully (recommended), or reuse our
distributed, per-rack RotorLB from step 1.4 with offsets?**

- **Faithful port.** Steps 3.5 and 3.6 compare our Opera with opera-sim and the paper, so the
  same algorithm makes the comparison meaningful. StopRotor (Phase 5) is a change to *when
  circuits change*, which is independent of how RLB allocates within a circuit. This is the
  default unless a reviewer objects.
- **Distributed per-rack version.** Closer to the RotorNet paper's description, and reuses the
  step 1.4 code, which matches `RotorLB.m` to 7e-11. However, it is *not* what produced the
  Opera paper's numbers, so 3.5/3.6 differences would be harder to attribute.

## 6. Implementation notes (step 3.4)

- **Master timing is generic.** `rotorsim.RlbMaster` decides, at every `tick`, for each switch
  whose new matching started within that tick. In Opera that is one switch per slice (k mod u).
  In RotorNet mode (offset 0, `tick` = slot) it is all of them, and later switches see what
  earlier ones committed. Usable circuit time is `dwell − reconfiguration` in both modes, which
  for Opera equals opera-sim's `(u − 1)·slice + ε`.
- **Stale bulk expires in the host NIC** (deviation #13). Commitments fill the whole NIC, so bulk
  that falls behind low-latency traffic never catches up. Before this fix, a 1.2 ms burst of 1 MB
  NDP flows set off a self-sustaining NACK storm: 177k NACKs, and bulk FCT 9.6 → 21 ms. Now a
  bulk packet at the head of the NIC queue that can no longer reach its circuit goes straight
  back to its RLB queue. Result: 10 NACKs, and bulk FCT 10.5 ms.
- **Tagging:** an optional 5th flow-file column, `bulk` or `lowlat`, overrides the 15 MB
  classifier (`write_htsim` writes it from a boolean `bulk` column). opera-sim's 4-column files
  are unchanged.
- **Accounting:** every Rack reports `rlb_in`, `rlb_rx`, `rlb_queued`, `rlb_committed` and
  `rlb_expired`, plus the existing `rlb_sent`, `rlb_stored` and `rlb_nacks`. The conservation
  test compares two independent counts of packets in flight.
