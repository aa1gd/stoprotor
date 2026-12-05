# StopRotor: design and implementation (PLAN Phase 5, steps 5.1–5.6)

Status: **implemented at small scale** (December 2026). Full-scale runs (5.7) have not been
made. Decisions: D18 (scope), D19 (implementation). Departures from the plan's wording are
listed in §7.

StopRotor is Opera with a controller that may keep a rotor switch on its current matching
instead of letting it reconfigure, while bulk traffic is still queued for that matching's
circuits. NoStop is plain Opera, and with no hold ever made it is bit-identical to `main`.

## 1. Where the pieces live

| Piece | File | What it does |
|---|---|---|
| Held schedule | `sst/rotorsim/schedule.{h,cc}` | `addHold(s, start)`: switch s stays on its matching for one more dwell, starting where its reconfiguration would have begun. `phaseAt`, `upUntil`, `peerAt` and `numHeldAt` account for holds. |
| Circuit states | `sst/rotorsim/circuitState.h` | `ACTIVE`, `RECONFIGURING`, `STOPPED`. |
| Policy | `sst/rotorsim/stopCore.{h,cc}` | `rotorsim::stop::Policy::decide`: SST-free, unit-tested in `tests/rotorsim/unit/test_stop_core.cc`. |
| Controller | `sst/rotorsim/rlbMasterComponent.{h,cc}` | `controlRound()`, run by the existing `RlbMaster` after each slice's RotorLB decision. Sends `ROTOR_HOLD` to the switch and every rack, and writes `stops.csv` and `slices.csv`. |
| Switch | `sst/rotorsim/rotorSwitch.{h,cc}` | Optional `ctrl` port; adds the hold to its own schedule. A hold that arrives after its start is fatal. |
| Live routing | `sst/rotorsim/liveRoutes.{h,cc}`, `rack.cc`, `packetEngine.cc` | After a rack's first hold, low-latency routes come from BFS on the slice's live graph instead of the route files. |
| Python mirror | `tools/rotortools/stopgraph.py` | `HeldSchedule`, `replay_holds` (rebuild the run's schedule from `stops.csv`), per-slice hop statistics, and the standalone connectivity sweep. |
| Workloads | `tools/rotortools/workloads.py` | `elephant_flows` (contrived workload), `shuffle_flows`. |
| Harness | `tools/rotortools/stopexp.py`, `experiments/stoprotor/*/` | Run matrix, resumable `runs.csv`, tables and plots. See `docs/stoprotor-runbook.md`. |

## 2. Holds: the unit of stopping

A **hold** keeps switch s on matching m for exactly one more dwell D (= u slices), starting at
the moment s would have started reconfiguring. Holding again at the end of that dwell extends
it. After the last hold, s reconfigures and continues its normal sequence of matchings, so its
whole timeline is shifted by (number of holds) × D.

Why whole dwells (D19):
- Opera's offset schedule has exactly one switch reconfiguring per slice. Shifting a switch by
  a whole dwell keeps it in the same slot of that rotation, so **two switches never reconfigure
  in the same slice**, and low-latency routing keeps u − 1 usable switches in every slice.
  `tests/python/test_stoprotor.py` asserts `n_reconfiguring ≤ 1` in every slice.
- RotorLB's commit arithmetic (which circuit to commit to in which tick) does not change: a
  held switch is simply "still up", so RotorLB keeps committing to the held circuits each tick.
- A switch's state at any time is a pure function of its list of hold start times, so the
  switch, every rack and the controller each keep a copy of the schedule and agree without
  further messages. Racks and switches compare schedules at the end of the run
  (`mismatches=0`).

The PLAN wording "resumes when its leftover traffic reaches 0" therefore becomes "is not held
again at the next boundary". A held switch can resume at most one dwell after its traffic
finishes (600 µs at full scale with 100 µs slices).

## 3. The decision round

The controller decides **one slice ahead**. At the start of slice k, after RotorLB has read
the racks' queue reports for that slice, `controlRound` looks at every switch whose up time
ends inside slice k (it is "due"). For each, the policy decides: hold, or rotate. A hold is
added to the controller's schedule and sent as `ROTOR_HOLD` to the switch and to every rack,
arriving `ctrl_latency` = 10 µs later. That is well before the switch would start
reconfiguring at the end of the slice (slice − r = 90 µs; 50.5 µs with the authors' file
timing).

### What the controller sees (`SwitchView`)

The racks' per-slice RotorLB reports carry, for every destination, queued direct (local) and
relayed (nonlocal) bytes, plus the largest single flow of each. From these the controller
computes, for each due switch s with current matching m:

- `leftover_sum(s)`: bulk bytes queued, in both directions, for the rack pairs m connects;
- `leftover_max(s)`: the largest single flow among those;
- `waiting(s)`: bulk bytes queued for the rack pairs of s's next `wait_lookahead` matchings
  (≤ 0 = all of s's other matchings). Waiting always counts direct **and** relayed bytes (§6).

`leftover_scope = all` (default) counts direct and relayed bytes in leftover; `direct` counts
only direct bytes.

### The policy (`stopCore`)

One rule with parameters; the four PLAN policies are settings of it (D18):

| PLAN step | Setting |
|---|---|
| 5.2 naive | `max_stopped = 1`, X = 0, w = 0 |
| 5.3 top n | `max_stopped = n` |
| 5.4 threshold | `min_leftover = X` |
| 5.5 waiting traffic | `wait_weight = w` |

- **Eligible:** leftover > 0, leftover ≥ X, and leftover ≥ w · waiting.
- **Ranked by** score = leftover − w · waiting (ties by switch id).
- **Slots:** at most `max_stopped` switches held, not counting a switch already marked to
  release. By default `max_stopped ≤ u − min_rotating` (`min_rotating = 3`, from the
  proposal); `allow_below_min_rotating = 1` lifts that, for connectivity studies.
- **Bumping (`preempt`):**
  - `on`: when the slots are full, a due switch that outranks the weakest held switch takes a
    slot, and the weakest is marked to release. It rotates at its own next boundary (holds are
    whole dwells), so for up to one dwell both are held. Only one bump may be in progress at a
    time, so at most `max_stopped + 1` switches are ever held. Without that rule a chain of
    bumps held every switch (`max_held` reached 5–6 with n = 1).
  - `off`: a held switch keeps its slot until its own boundary, where it is re-evaluated like
    any due switch.

With offset reconfiguration, at most one switch is due per slice, so "the top n" emerges over
consecutive slices rather than in one sort.

## 4. Routing while switches are held

- **Bulk (RotorLB)** needs no change: a held switch's circuits stay up, so the racks keep
  committing to them.
- **Low latency:** a rack keeps using the static per-slice route files (D12) until it receives
  its first hold. From then on, at each slice T it computes BFS routes on that slice's live
  graph, with the same tie-breaking as `rotortools.opera.routes_bfs` (checked: with live
  routing forced on from t = 0 and no holds, FCTs equal the route-file run exactly). A switch
  is in the graph if it is up for the whole slice. With `stopped_lowlat = exclude`, a held
  switch is left out, so its circuits are reserved for bulk.
- Packets are source-routed at the first ToR (as before), and stamped with the number of
  switches held at that moment.

## 5. Outputs

| File | Written by | Contents |
|---|---|---|
| `stops.csv` | controller (`log=1` or any policy) | One row per due switch per round: `t_ps, switch, matching, hold, eligible, leftover_sum, leftover_max, waiting, score, n_held_after, why`. |
| `slices.csv` | controller | One row per slice: `t_ps, n_held, n_reconfiguring`, and mean hops, max hops and unreachable pairs of the live graph for both `share` and `exclude`. |
| `rack<i>_hops.txt` | each rack | Histogram of `(switches held when routed, rack hops)` over low-latency data packets delivered. |
| stdout | controller, switches | `ROTORSIM controller: holds= bumps= max_held= slices_by_held={...}`; each switch's `holds=`. |

`rotortools.packet.PacketResult` exposes these as `stops`, `slices`, `hops`, `controller` and
`switch_holds`.

**Connectivity** (Godwin: mean hops against n) comes from two places that agree exactly
(tested): the simulator's per-slice `slices.csv`, and the standalone sweep
`experiments/stoprotor/connectivity/` (random sets of n stopped switches at random slices).
At 24 racks / u = 6: with `share` the mean stays at about 2.0 hops for n = 0–5. With `exclude`
it is 2.1, 2.3, 2.9 and 4.1 hops for n = 0–3, and at n = 3, 16% of rack pairs have no
low-latency path.

## 6. Small-scale findings (24 racks / u = 6 and 8 racks / u = 4)

StopRotor has **not** beaten Opera in any small-scale case so far:
- one 20 MB flow, 8 racks: Opera 21.4 ms; naive `sum` 24.9 ms, `max` 24.5 ms;
- contrived elephants on one matching (24 racks, 5 MB per host): Opera 11.50 ms mean,
  naive `sum` n = 1 13.28 ms;
- shuffle (24 racks, all 11 quick configs): mean FCT from 5% lower (`sum-n1-X15MB`) to 2%
  higher (`-nobump`), but p99 3–28% higher in every config that holds;
- elephants, all quick configs: the best is `sum-n1-X15MB` with host pairing, 0.7% lower mean
  (12.49 vs 12.58 ms); every config with n = 3 or bumping off is 21–40% slower;
- Datamining and Websearch at quick scale have no bulk flow that completes (or none at all), so
  they only exercise the mechanics: low-latency p99 is within 1% of Opera's.

Why: RotorLB's two-hop routing already uses nearly all of the network's two-hop capacity, so
a long direct circuit adds little. Worse, a hold breaks RotorLB's delivery bound: data relayed
through an intermediate rack waits there for that rack's circuit to the destination, and if
that circuit is on one of the held switch's *other* matchings, it is delayed by every hold.
`leftover_scope = direct` was tried and does not help. Policy 4 with w = 1 and waiting
counted over all of the switch's other matchings declines exactly these holds and matches
Opera (35.3 ms vs 35.4 ms on 20 MB elephants), but no setting beats it with plain RotorLB. With
the RotorLB changes of §8, policy 4 does (10% on one elephant per rack).

This is the investigation PLAN 5.6 asks for before any full-scale run. Whether to proceed to
5.7 as planned, or first change the mechanism (e.g. proposal step 4: fill a held switch's
circuits with relayed data first), is Godwin's call.

## 7. Departures from the plan's wording

- **No separate `RotorController` component, no `stop` SubComponent.** The controller lives
  in `RlbMaster`, which already has the global queue view and runs once per slice; the
  policies are parameters (`stop_policy = none | script | leftover`). Same behavior, one fewer
  component and link set (D19).
- **Holds are whole dwells** (§2), so resume happens at a dwell boundary, not the instant
  leftover reaches 0.
- **Waiting counts relayed bytes too,** whatever `leftover_scope` says, so policy 4 can see
  stranded relayed data. The experiments use `wait_lookahead = 0` (all other matchings); the
  SST default is 1, as in the plan.
- **Trace output:** the trace format reserves `STOPPED` (`docs/trace-format.md`), but Opera
  packet traces still draw the static schedule, so they don't show holds. That is part of 5.8
  (optional visualizer scenario); the trace schema version is unchanged.

## 8. RotorLB changes for holds (changes 1 and 2; Godwin, 2026-12-04)

The §6 investigation found two reasons a hold can't help: data relayed through a middle rack gets
stranded, and a host may put only 1/u of its NIC on any circuit, held or not. Two options fix
them. Both are **off by default**, so Opera and the §6 results are unchanged.

| Option | What it does | Where |
|---|---|---|
| `hold_aware` (change 1) | `Schedule::pairDelayed(a, b)` is true when every circuit joining racks a and b belongs to a held switch whose held matching is a different one. **Prevent:** RotorLB's phase 2 gives no room at a middle host for a final destination whose second hop is delayed. **Repair:** when a rack learns of a hold, and whenever a relayed packet arrives or is requeued, data whose second hop is delayed moves from the nonlocal to the local queue, so RotorLB relays it again over a rotating switch (a packet can then take 3 rack hops). Counter: `rlb_rerelayed`. | `schedule.cc`, `rlbMaster.cc` (phase 2), `rack.cc` (`onHold`), `packetEngine.cc` (`rlbUnstrand`, `rlbDeliver`, `rlbRequeue`) |
| `held_boost` (change 2) | When RotorLB commits for a held circuit, a host may use up to the whole circuit (`u × max_pkts`, the NIC's capacity over the circuit's life) instead of `max_pkts` = 1/u. The rack pair's total stays at one circuit: stored relayed data first, then direct traffic shared by host, then two-hop proposals with what is left. The commit message carries a rate multiplier (`seq = u`), and the host sends those packets at full NIC rate. | `rlbMaster.cc` (phase 1), `rlbMasterComponent.cc`, `packetEngine.cc` (`onCommit`) |

Set them per run as `stoprotor={"hold_aware": 1, "held_boost": 1}`, or for a whole experiment with
`matrix.rlb_changes` in `params.yaml` (config names get `+ha`, `+hb`).

**Result** (24 racks / u = 6; exactly one 20 MB elephant in each of the 22 racks that switch 2's
matching 1 pairs; the hold starts when that matching comes up). Mean FCT, with the max in
brackets:

| Config | No changes | Change 1 only | Changes 1 + 2 |
|---|---|---|---|
| Opera | 24.45 (26.11) ms | — | — |
| Hold that matching for the whole run | **no flow finishes** (8,420 packets stuck) | 26.19 ms | 22.09 (22.57) ms |
| Policy 4 (`sum`, w = 1, all other matchings) | 26.41 ms | 26.33 ms | **21.96 (22.54) ms: 10% below Opera, max 14% below** |
| `sum-n1` (naive) | 26.82 ms | 33.58 ms | 28.64 ms |

- Change 1 removes stranding but doesn't speed anything up by itself; change 2 makes the speed-up.
- Policy 4 is needed: the naive policy holds whichever switch is due, so each hold strands data
  and change 1 re-relays it, again and again (`rlb_rerelayed` 114,000–124,000).
- With 6 elephants per rack (capacity-bound, §6), changes 1 + 2 give 1–2% (policy 4: 34.97 vs
  35.23 ms).
- **Not yet at the bound.** Line rate would give about 17 ms. 47% of bytes are still relayed,
  and 195,000 packets expire at the NIC: the boosted commitment runs at full rate while RotorLB
  keeps committing the same host's 1/u share on the other u − 1 circuits, so the NIC is
  oversubscribed about 2× and the extra is requeued. The next step is a NIC-aware boost: while a
  host has a boosted commitment, reduce its capacity on the other circuits by the same amount.

Tests: `test_rlb_master.cc` (boost caps, hold-aware acceptance, 300 random boosted cases),
`test_stop_core.cc` (`pairDelayed`), `test_hold_aware_and_held_boost_one_elephant_per_rack`.
