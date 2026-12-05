# `rotorsim-trace` format (version 1)

A trace is a slot-by-slot replay of one simulation, made for the step-through visualizers
(PLAN Phases 2 and 4). It is a single JSON document. Its schema is
[`trace-format.schema.json`](trace-format.schema.json). `rotortools.trace.validate()`
checks a document against it, and so does any JSON Schema 2020-12 validator.

**Versioning.** `version` changes on any *breaking* change. New optional fields may be added
without a bump. The visualizer must check `format == "rotorsim-trace"` and a supported
`version`.

## Making a trace

```bash
# inside the container (scripts/dev.sh shell), from the repo root:
python3 -m rotortools.trace --racks 8 --switches 4 --demand permutation:1 \
    --bulk rotorlb --cycles 3 -o trace.json
#   --demand uniform | permutation[:shift] | random:<n_flows>:<seed> | file:<csv>
#   --amount 3        demand per nonzero rack pair, in circuit-slots (finite -> queues drain)
#   --crossover16     the RotorNet authors' 16-rack matchings instead of --racks/--switches
#   --bulk direct     one-hop only (no offers/accepts, no indirection)
```

From Python: `rotortools.trace.make_trace(...)`, or `run_fluid(..., trace=True)` followed by
`build_trace(result, schedule)`.

**Keep traces small.** They grow with racks² × steps, so 8 to 16 racks and a few cycles is
the intended size. An 8-rack, 6-slot trace is about 65 KiB.

## Units and conventions

- All amounts are **bytes**. Times are **ns** from the start of the simulation.
- Racks and switches are 0-indexed.
- Matrices are `[row][column]`. **`N` and `H` are `[original source][final destination]`.**
- `meta.circuit_bytes` is what one circuit carries in one slot:
  `link_rate × (slot − reconfig)`. Dividing by it gives "circuit-slots", the natural unit
  for drawing queue bars.

## Top level

| Field | Meaning |
|---|---|
| `format`, `version` | `"rotorsim-trace"`, `1` |
| `meta` | `network` (`rotornet`, `opera`, `stoprotor`), `mode` (`fluid`, `packet`), `step` (`slot` or `slice`), `n_racks`, `n_switches`, `n_m` (slots per cycle), `cycles`, `slot_ns`, `reconfig_ns`, `link_rate_bps`, `circuit_bytes`, `bulk` (`direct` or `rotorlb`), `description` |
| `schedule.switches[s]` | Copy of the rotorsim schedule: `dwell_ns`, `reconfig_ns`, `offset_ns`, and `matchings[m][rack] = peer` (−1 = idle) |
| `demand` | Initial rack-to-rack demand matrix, `[src][dst]` (or `null`) |
| `steps[]` | One per slot, in time order |

## A step (one RotorNet matching slot)

Time runs `t_start_ns` → circuits up → `t_active_end_ns` → reconfiguring → `t_end_ns`.

| Field | Meaning |
|---|---|
| `index`, `cycle`, `slot_in_cycle` | Step number, matching cycle, and position within the cycle |
| `switches[]` | One entry per switch: `state` (`ACTIVE`, or `STOPPED` in Phase 5), `matching` index, and `pairs` (the circuits up, as `[a, b]` with `a < b`; empty = idle padding slot) |
| `queues.start[r]` | Rack *r* **before** it sends anything this slot: `L[dst]` (local traffic), `N[src][dst]` (stored two-hop traffic, forwardable now), and `H` (always 0 here) |
| `queues.end[r]` | Rack *r* when the circuits go down: `L`, `N`, and `H[src][dst]` (two-hop traffic that **arrived this slot**; it can't be forwarded until next slot) |
| `transfers[]` | What crossed a circuit this slot (see below) |
| `rlb[]` | RotorLB control messages (see below); empty for `bulk: direct` |
| `delivered[r]` | Bytes that reached their final destination *r* this slot (direct plus second hop) |
| `throughput_active` | `Σ delivered / (n_racks × n_switches × circuit_bytes)`, i.e. the slot's throughput relative to circuit-up capacity (RotorLB.m's normalization) |
| `drops[]` | Traffic that hit a non-`ACTIVE` switch: `{switch, from}`. **Should be empty**; a drop is a bug signal |

**Invariants the tests check** (`tests/python/test_trace.py`):
- `end` of step *k* equals `start` of step *k+1*, with `N_start = N_end + H_end`.
- Per rack and step, `L_start − L_end` equals direct bytes sent plus indirect bytes sent
  (by final destination).
- `N_start − N_end` equals second-hop bytes sent, and `H_end` equals indirect bytes
  received.
- Total demand equals total delivered plus the final queues.

### `transfers[]`

| `kind` | From → to | `parts` | Meaning |
|---|---|---|---|
| `direct` | source → destination | — | Local traffic sent on its one-hop path (RotorNet Fig 5 green circle) |
| `second_hop` | intermediate (`via`) → destination | `[[original source, bytes], …]` | Stored two-hop traffic delivered (red triangle) |
| `indirect` | source → intermediate (`via` = `to`) | `[[final destination, bytes], …]` | New two-hop traffic accepted by the intermediate (blue oval) |
| `lowlat` | *(reserved for Opera)* | — | A low-latency packet. `path` lists its rack hops |

Every transfer also has `switch`, the rotor switch whose circuit carried it, and `bytes`.

### `rlb[]`: RotorLB offer and accept (RotorNet Algorithm 1)

| `kind` | Fields | Meaning |
|---|---|---|
| `offer` | `from`, `to`, `switch`, `L[dst]`, `capacity` | The sender's local queues after phase 1, and the capacity left on this circuit |
| `accept` | `from` (receiver), `to` (sender), `switch`, `alloc[dst]` | How much destination-`dst` traffic the receiver will take from the sender this slot |

There is one offer and one accept in each direction per circuit per slot.

## Opera slice traces (PLAN 4.1, no version bump)

```bash
python3 -m rotortools.trace --opera --racks 8 --switches 4 --seed 1 --cycles 2 -o opera8.json
python3 -m rotortools.trace --opera-sim -o opera108.json   # the authors' 108-rack file, 60.5 us slices
```

- `meta.step = "slice"`: each step is one topology slice. `meta.n_m` is slices per cycle
  (N for Opera) and `meta.slot_ns` is the slice length.
- `meta.mode = "schedule"`: the trace has **no traffic**, only the schedule. `transfers`,
  `rlb`, `drops`, `queues.start` and `queues.end` are empty, and `delivered` is all zeros.
- `switches[]` lists every switch, with the matching it holds in this slice. Exactly one
  switch is `RECONFIGURING`. Its circuits are up until `t_active_end_ns` and go down for the
  last `reconfig_ns` of the slice. Low-latency routing avoids it for the whole slice
  (Opera Sec 4.1). The others are `ACTIVE`.
- `routes[]` is optional and only present for networks of 16 racks or fewer. It gives the
  low-latency route of every ordered rack pair in this slice, as `{src, dst, hops}`, where
  `hops` lists the rotor switch of each hop (`rotortools.opera.routes_bfs`). The viewer
  computes paths itself with the same BFS (`model.js` `slicePath`). The embedded routes are
  the test oracle for that computation (`tests/viz/model.test.mjs`).
- A pair with **no** low-latency path in a slice (the routing graph is split into
  islands) has no entry in `routes[]`. The viewer computes islands itself
  (`model.js` `connectivity`) and marks such slices; see "Connectivity" below.

### RotorNet connections-only traces

`python3 -m rotortools.trace --schedule-only --racks 8 --switches 4 -o rn8.json` (or
`--crossover16`) writes a RotorNet trace with `meta.mode = "schedule"` and `meta.step = "slot"`:
one step per slot, no traffic, and no simulation run. Every switch is `ACTIVE`, because all
RotorNet switches reconfigure together in the last `reconfig_ns` of the slot (RotorNet Fig 3).
An idle switch has no `pairs`. The viewer shows the connectivity panel, a RotorNet path tool
(the next direct circuit and RotorLB's earliest two-hop route: first hop now, second hop on a
direct circuit in a strictly later slot, `model.js` `twoHop`), circuits per slot, and a routes
table.

On traces *with* traffic, the network panel's "show traffic" box (URL `traffic=0`) hides the
transfers so only the circuits remain.

### Connectivity (computed by the viewer, not stored)

For every slice the viewer finds the islands (connected components) of two graphs:
the **low-latency graph** (every switch except the reconfiguring one) and **all circuits**
(the reconfiguring switch included, since its circuits are up until `t_active_end_ns`). A
pair has no path in a slice if its racks are in different islands. It also counts the pairs
that no switch connects directly at any point in the trace's first cycle (`meta.n_m` steps).
Any state other than `RECONFIGURING` counts as up, so a future `STOPPED` switch is part of the
low-latency graph. Cost: one graph traversal per slice (islands), computed once when a trace
loads: about 19 ms for all 108 slices of the 108-rack trace (the all-pairs path-length chart,
which already existed, takes about 110 ms).

## Opera packet traces (`meta.mode = "packet"`, PLAN 4.1 stage B)

`rotortools.trace.make_opera_packet_trace(layout, flows, slice_ns, reconfig_ns, n_steps)` runs a
small packet-mode Opera simulation (NDP + RotorLB) with `trace=1` and merges it. **Small runs
only**: the simulator writes one JSONL record per rack-to-rack packet hop. Tracing never changes
the simulation (`tests/python/test_packet_trace.py` checks FCTs and counters are identical).

Each step is one slice, with the schedule fields of an Opera schedule trace plus:

- `transfers[]`, aggregated over the slice. Every entry has `packets`, `t_first_ns` and
  `t_last_ns` (departure times from the sending ToR).
  - `lowlat`: low-latency data of one `flow` over one hop (`bytes` = payload).
  - `header`: NDP headers of one `flow` (packets trimmed earlier on their path).
  - `ctrl`: ACK / NACK / PULL packets on one hop (`acks`, `nacks`, `pulls`).
  - `direct`, `indirect`, `second_hop`: RotorLB bulk, with the RotorNet meanings and `parts`.
- `events[]`: counts per `(type, rack, flow)`. `trim` (`where`: uplink S*k* or downlink),
  `nack` (sent by the receiver), `rtx` (`why`: nack, bounce, rto), `bounce`, `hdrop`,
  `rlb_nack` (bulk that missed its circuit at the ToR), `rlb_exp` (expired in the host NIC),
  `rlb_store` (stored at an intermediate rack), and `done` (flow completed).
- `drops[]`: packets that reached a reconfiguring rotor switch (`flow`, `kind`, `class`).
- `pkt_queues.start` / `.end`: per rack, bytes queued in the HIGH / LOW / BULK classes of each
  uplink (`up`), and summed over host NICs (`nic`) and downlinks (`down`). `ll[dst rack]` holds
  the NDP bytes the rack's hosts have not sent yet. `rl` and `rn[dst rack]` hold RotorLB packets
  waiting, local and stored two-hop.
  Racks with nothing queued anywhere are left out; the viewer reads them as empty.
- `delivered[rack]`: payload that reached its final rack.

The top-level `flows[]` lists every flow with its `class` (`lowlat` or `bulk`), `by`
(`size`: the `lowlat_cutoff` classifier, 15 MB in Opera Sec 4.2; or `tag`: an application tag
in the flow file), and `end_ns` (null = unfinished).

## Planned extensions (no version bump needed)

- **StopRotor** (Phase 5): `switches[].state = "STOPPED"`, and switches may keep a
  `matching` across steps.
  The simulator supports holds (`docs/design/stoprotor.md`), but packet traces don't record
  them yet: Opera packet traces build `switches[]` from the static schedule
  (`rotortools.trace._opera_steps`), so a run with holds would show the unshifted schedule.
  Building steps from the held schedule (`rotortools.stopgraph.replay_holds`) and emitting
  `STOPPED` is part of PLAN 5.8.
