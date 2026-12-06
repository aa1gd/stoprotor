# Design Decisions

Non-obvious choices and the reasoning behind them. Newest at the bottom.

## D1 (2026-11-10) — One SST element library for RotorNet, Opera, and StopRotor
RotorNet, Opera and StopRotor are parameter modes of the same `rotorsim` components, so StopRotor
is an incremental change (as the proposal intends) and all three are compared on identical code.

## D2 (2026-11-10) — Electrical baselines from the authors' opera-sim (htsim)
The 3:1 folded Clos and u=7 expander baselines are taken from the authors' own simulator rather than
reimplemented in SST, given the 11/23 replication deadline. Risk: cross-simulator differences; mitigated
by cross-validating our SST Opera against opera-sim Opera (PLAN step 3.5).

## D3 (2026-11-10) — Static, build-free web visualizer driven by a trace file
Runs in any browser on Fedora and Windows without installing toolchains, and decouples visualization
from the simulator (works for RotorNet, Opera, and StopRotor traces alike).

## D4 (2026-11-10) — Wrapper scripts call `podman run` / `docker run` directly; no compose
Neither `podman-compose` nor `docker-compose` is installed on Godwin's Fedora machine, and Podman
needs flags Docker rejects (`--userns=keep-id`). `scripts/dev.sh` (Linux) and `scripts/dev.ps1`
(Windows) detect the engine and add the right flags, so the only host requirement is Podman or
Docker. Supersedes the `compose.yaml` mentioned in the original plan.

## D5 (2026-11-10) — SST-core built without MPI; SST-elements optional
All runs are single-machine, where SST's thread parallelism (`sst -n <threads>`) suffices. Dropping
MPI keeps the image small and avoids `mpirun` inside containers. SST-elements (merlin etc.) is not
needed by our own `rotorsim` library, so it is behind `BUILD_SST_ELEMENTS=1` to keep default builds fast.

## D6 (2026-11-10) — Plain-text `rotorsim-schedule 1` file is the single source of truth for circuits
Every RotorSwitch and Rack loads the same file (Python writes it, C++ parses it; both validate).
This models the papers' "all ToRs know the global schedule" (Opera Sec 3.5). It also avoids a C++
JSON dependency and keeps schedules diffable. Details are in `docs/design/rotorsim.md` §3.

## D7 (2026-11-10) — Network-specific Rack behavior lives in SST SubComponent slots
The slots are `traffic`, `bulk`, `lowlat`, and `transport`, added in the step that first needs
each one. RotorNet, Opera, and StopRotor are chosen by which implementations the Python config
loads into the slots, which satisfies decision 1 of PLAN.md without branching inside one class.

## D8 (2026-11-10) — Fluid mode is slot-synchronous and mirrors `RotorLB.m`'s loop order
One DataEvent carries a whole slot's bytes. Offer/accept follow the reference's phase order, and
a rack waits for offers from all connected peers before allocating, so that per-cycle results
can match the authors' model within 1% (PLAN 1.4). Within-slot timing is only modeled in
packet mode.

## D9 (2026-11-10) — Design review answers (Godwin), `docs/design/rotorsim.md` §12
1. **A resumed StopRotor rotor carries on from where it stopped.** It finishes its dwell,
   then takes its next matching, so its timeline shifts by the stop duration. This lets
   several Opera switches reconfigure in the same slice, so Phase 5 routing must be computed
   from the live rotor map rather than from static per-slice tables.
2. **Hosts are modeled inside `Rack`**, as the proposal says; simpler is preferred.
3. **The RotorNet visualizer steps one timeslot at a time.** Fluid mode's
   one-event-per-slot granularity is sufficient.

## D10 (2026-11-10) — Visualizer: plain ES modules + SVG, pure data layer tested with Node
`viz/model.js` holds all trace-to-view logic as pure functions (deterministic stepping by
construction) and is unit-tested with `node --test` in the container (`nodejs` added to the image);
`viz/app.js` only renders. `viz/package.json` (`"type": "module"`) lets Node load the same files the
browser does. Colors follow the dataviz reference palette by *traffic category* across the whole UI:
direct = blue, stored/second-hop = orange, new indirect = aqua (queues use the same mapping: L, N, H).

## D11 (2026-11-10) — Our random Opera generator: cyclic factorization + random Kempe swaps
The Opera paper (Sec 3.3) factors the N x N all-ones matrix into N symmetric matchings at random;
the authors' Matlab uses a randomized recursive decomposition plus "graph lifting". We start from
the cyclic factorization (matching c: i <-> c - i mod N, which covers every entry once incl. the
diagonal = idle ports) and apply 20·N² random Kempe-chain swaps (swap two colors on one connected
component of their union: always stays a valid factorization), then assign N/u matchings per switch
at random and keep the best of a few realizations by mean path length. Without the swaps the
relabeled cyclic construction is a dihedral Cayley graph with diameter 17 at N = 108; with them, the
path-length CDF equals the authors' topology file to 0.001 (Fig 4). For exact comparisons we import
the authors' file instead (`opera.load_opera_sim`).

## D12 (2026-11-10) — Packet mode: per-slice source routing, per-rack route files
As in opera-sim (label-switched paths), the first ToR picks the path for the current slice and the
packet carries it. Slice k's paths avoid the switch reconfiguring at the end of slice k. Each Rack
loads only its own routes (`rotorsim-routes 1`, ~140 kB per rack at 108 racks) instead of every rack
holding the full ~15 MB table.

## D13 (2026-11-10) — NDP: port opera-sim's packet sizing and composite queue
Payload per packet = min(flow, 1500) B with a 64 B header on the wire, for every packet of the flow
including the last (opera-sim NdpSrc); first window = 20 x 1500 B; pull pacer at one 1500 B packet
time; composite queue 640:1500 B header:data WRR with random tail/arrival trimming. Chosen so step
3.5's cross-check against opera-sim compares the same protocol.
The 1 ms RTO (opera-sim compiles its RTO out: `rtx_timer_hook` returns unless
`RESEND_ON_TIMEOUT`) is kept as a safety net, and its clock starts when a packet leaves the host
NIC, not when it is queued there: in an all-to-all burst a host's NIC queue holds over a
millisecond of first windows, which otherwise fired ~30,000 spurious timeouts.

## D14 (2026-11-10) — Opera bulk: port opera-sim's centralized per-host RotorLB
`docs/design/opera-bulk.md` §5. Bulk uses a `rotorsim.RlbMaster` component with the global view
that opera-sim's `RlbMaster` has, making per-host phase 1/2 decisions with opera-sim's integer fair
shares. We don't adapt our per-rack RotorLB from step 1.4. Reason: steps 3.5 and 3.6 compare
against opera-sim and the paper, so the algorithm must be the same. StopRotor changes *when*
circuits change, not how RLB allocates within one. The same master runs the non-hybrid RotorNet
mode: all switches at every slot.

## D15 (2026-11-11) — Opera figures: baselines and reference come from the authors' published outputs
For Figs 7–9 the u = 7 expander and 3:1 Clos curves, and the authors' Opera curve we compare
against, are read from opera-sim's published FCT/Util files (repo commit `c098613`, fetched with a
sparse checkout into `.cache/opera-sim-fig7` by `rotortools.operasim.published`). We don't re-run
opera-sim for them. Reason: the step-0.3 container build reproduces the published 3:1 Clos FCTs
exactly (202/202 flows), so re-running would spend hours of laptop time to regenerate the same
numbers. Our runs use the authors' own flow files, so every flow in our output has a counterpart
in theirs. Statistics follow their `plotter.m` (mean at 1% load, 99th percentile otherwise,
`sorted[round(p·n)]`, `rotortools.fctstats`).

## D16 (2026-11-11) — Opera visualizer: the schedule first, and the viewer computes paths
PLAN 4.1 is built in two stages. Stage A (this decision) needs only the schedule:
- slices;
- the reconfiguring switch;
- the expander of the other u − 1 switches;
- the path tool, with the current shortest path and the next direct circuit.

Stage B adds packet-level traffic from SST (low-latency packets, NDP trims and NACKs, bulk sends,
per-class queues). It needs new trace events in `PacketEngine`.

The viewer computes paths in JavaScript instead of reading them from the trace. With 108 racks,
the routes for every pair and slice would add about 1.3M entries to the trace. The BFS uses the
same tie-breaking as `rotortools.opera.routes_bfs`, and small traces embed `routes` so a test
checks the two against each other. For the authors' 108-rack file, the simulator uses the
authors' label-switched paths, not our BFS. So in large traces the path tool shows **a**
shortest path, which may differ from the authors' choice among equal-length paths.


## D17 (2026-11-11) — Opera packet traces: per-slice aggregates from per-hop records
The simulator writes one JSONL record per rack-to-rack hop (at the sending ToR's uplink), plus
trims, NACKs, retransmissions, RotorLB requeues, completions, and a queue snapshot at every
slice start. `rotortools.trace.build_packet_trace` aggregates them per slice: low-latency data
per (flow, hop), headers per (flow, hop), control per hop, and bulk with RotorNet's
direct / indirect / second_hop meanings. The peer rack of a hop comes from the schedule (the
matching the switch holds at the departure time), so packets carry no extra fields. Tracing
is behind one branch per hook and uses no randomness, so traced and untraced runs are identical
(tested). It is meant for small runs: one record per packet hop.

Colors: bulk keeps the validated categorical slots 1–3. No fourth hue passes the palette
validator next to them (all-pairs CVD and normal-vision floors), so low-latency data is ink,
headers are dashed ink, control packets are thin gray, and trims and NACKs use the status red,
always with a ✕ and a label. The violet path overlay appears in packet traces only while traffic
is hidden, so it never sits next to the blue bulk arrows.

## D18 (2026-12-04) — Phase 5: four stop policies as settings of one `LeftoverStop` policy
Godwin set Phase 5's scope: a naive single stop, then up to n stops, then a leftover-traffic
threshold X, then a weight w on the traffic waiting for the rotor to turn. Each is run with two
meanings of "leftover traffic": the sum of the remaining bytes of unfinished flows, and the
largest single flow. All four are parameters of one `rotorsim.LeftoverStop` SubComponent in the
`stop` slot of `RotorController`. So they share code, and setting X = 0 and w = 0 reproduces the
earlier policies exactly (D1).

The design defaults (`PLAN.md` Phase 5, "Phase 5 design"):
- the whole switch stops;
- decisions are made one slice ahead, with a 10 µs controller latency (less than ε, so racks
  never route on a stale map);
- the controller has an idealized global view of bulk queues, as `RlbMaster` already does;
- racks route from the live map once anything has stopped;
- only bulk traffic counts;
- bumping (`preempt`) is an on/off option, and both settings are evaluated (Godwin);
- stopped circuits stay usable by low-latency traffic (`stopped_lowlat = share`), with
  `exclude` as an option.

Connectivity is measured as the mean multi-hop shortest-path hop count against the number of
stopped switches n (Godwin), both per slice in the simulator and in a standalone graph analysis.

Three of these are flagged in the plan for Godwin to confirm when the code is reviewed: only
bulk counts, remaining bytes rather than original sizes, and the `stopped_lowlat` default.

## D19 (2026-12-04) — StopRotor implementation: whole-dwell holds, controller inside `RlbMaster`
Design doc: `docs/design/stoprotor.md`. How Phase 5's design (D18) was built, and where it
departs from the plan's wording:
- **A stop is a hold of one whole dwell** (u slices), renewable at the next boundary. The
  switch's timeline then shifts by whole dwells, so Opera's one-reconfiguration-per-slice
  rotation is kept (two switches never reconfigure in the same slice) and RotorLB's commit
  arithmetic is unchanged. Cost: a switch resumes up to one dwell after its traffic finishes,
  not at that instant. A switch's state is a pure function of its hold list, so the switch,
  the racks and the controller keep their own copies and compare them at the end of a run.
- **The controller is part of `RlbMaster`,** not a separate `RotorController` component, and
  the policies are parameters (`stop_policy = none | script | leftover`) rather than a `stop`
  SubComponent. `RlbMaster` already has the global per-slice queue view and a once-per-slice
  tick; a second component would only copy it. The policy logic is SST-free (`stopCore.cc`)
  and unit-tested on its own.
- **Bumping allows one bump in progress at a time,** so at most `max_stopped + 1` switches are
  ever held (the bumped one for less than a dwell). Without that, a chain of bumps held every
  switch.
- **`waiting(s)` always counts relayed bytes as well as direct ones,** and the experiments
  count it over all of s's other matchings (`wait_lookahead = 0`). Holds strand relayed data
  whose second hop lies on the held switch's other matchings; policy 4 can only see that if
  waiting includes it. `leftover_scope = all | direct` chooses what leftover counts.
- **Racks switch to live BFS routing only after their first hold,** so NoStop runs are
  bit-identical to `main` (checked on 300 Datamining-sized flows and in
  `tests/python/test_stoprotor.py`).

## D20 (2026-12-04) — RotorLB changes for holds: `hold_aware` and `held_boost` (off by default)
Godwin asked for changes 1 and 2 of the five proposed after the small-scale finding that
StopRotor didn't beat Opera (`docs/design/stoprotor.md` §6, §8; memo `docs/stoprotor-memo.md`).
- **`hold_aware`:**
  - It both *prevents* stranding (RotorLB phase 2 gives no room at a middle host for
    destinations whose second hop is delayed by a hold) and *repairs* it (stranded relayed
    data moves to the rack's local queue and is relayed again).
  - Repair is needed because a hold can be decided after the data was relayed.
  - Re-relayed packets may take 3 rack hops. That is accepted: the alternative is waiting for
    the hold to end, which may be never.
- **`held_boost`:**
  - On a held circuit, a host may use the whole circuit (u × `max_pkts`), with the rack pair
    still limited to one circuit, and the host sends those packets at full NIC rate.
  - The host's commitments on its other circuits are not reduced yet, so its NIC is
    oversubscribed and the excess is requeued (`rlb_expired`). A NIC-aware version is the next
    step.
- **Both are off by default,** so Opera and all earlier StopRotor results are unchanged. The
  harness turns them on per config with the name tags `+ha` / `+hb` (D21), so results with
  and without them never mix in one `runs.csv`.

## D21 (2026-12-04) — Full-scale run list: policy 4 with changes 1 + 2, named configs
Godwin chose the slim run list after the small-scale comparison (memo `docs/stoprotor-memo.md`).
- **Tier 1** is Opera, policy 4 (n = 1, w = 1) with changes 1 + 2 for both metrics, the naive
  policy with the changes, and policy 4 without them: 4 StopRotor configs, 45 runs instead of
  121. Tier 2 holds the w, n, bumping-off and X checks; Tier 3 the other elephant pairings.
- **Why the grid was dropped:** in 84 small runs, `sum` and `max` were identical whenever
  bumping was off (only one switch is due per slice, and with X = w = 0 both ask only whether
  anything is queued); with bumping on they differed by small amounts in both directions.
  Bumping off vs on had no consistent winner with the changes. Every naive setting except
  `sum-n3-nobump+ha+hb` on one elephant per rack was slower than Opera.
- **Configs are named, not generated:** `params.yaml` lists names per tier, and
  `stopexp.parse_config` turns `<metric>-n<k>[-nobump][-X<size>][-w<w>][+ha][+hb]` into
  options. What is listed is exactly what runs and what `runs.csv` calls it. `matrix` and
  `matrix.rlb_changes` are gone.

## D22 (2026-12-05) — Optional termination after all application flows are delivered
Isabel authorized completion-based termination, with the existing simulation-time limit as a
safeguard, without changing whole-dwell holds or launching full-scale evaluations.
- `stop_on_completion` is off by default. Packet configs and the StopRotor experiment runners
  expose `--stop-on-completion`. No workload parameters or deadlines change.
- Each destination Rack counts its input inter-rack flows, including future starts, and uses
  SST's primary-component exit API to keep the simulation alive until all have arrived. SST
  coordinates the racks, including across threads; no new global controller is needed.
- Completion means delivery of all application payload, as for FCT, not draining final ACKs,
  PULLs or other control traffic. Intra-rack flows remain outside the network model.
- The maximum simulated time still ends stalled/incomplete runs. Outputs include actual end
  time, last delivery time, completion counts and `all_flows_completed` / `time_limit` reason.
- Completion-mode experiment outputs use `completion/` (or `completion-quick/`) within each
  workload's results directory so resume records cannot replace/reuse fixed-window or other-size
  runs. Fixed-duration reproduction and trace-generation behavior remains the default.
- Time-series consumers must use the observed duration. The last utilization bin can be
  partial (`duration_ms`); slice statistics remain samples, not exact held-time integrals.

## D23 (2026-12-05) — Prepare full evaluation with dataset-informed maximum times
Isabel requested the recommended maximums, serial input prefetch, a fresh results root,
and a local commit. This authorizes preparation only: full runs still await a separate go-ahead.
- Keep arrival windows, input seeds, classifiers, policies and whole-dwell holds unchanged.
  Increase only drain/stop limits: Datamining 10/25/40% ends at 2/2/3 s; Websearch 1/5/10%
  at 1.2/1.2/1.4 s; shuffle at 200 ms; dense Tier 3 elephant pairings at 1.2 s. Tier 1
  elephant limits stay 600 ms; quick Datamining remains 200 ms.
- The Websearch 30 MB control pair shares the 5% load entry, so both controls inherit its
  1.2 s maximum rather than introducing per-config timing behavior. Completion mode ends
  the controls as soon as their unchanged workload finishes.
- The 40% Datamining source-host bound is 1.717 s (one source sends two 1 GB flows), so
  the prior 0.7 s maximum could not finish every flow, even without network contention.
- Prefetch the six Datamining/Websearch inputs in one serial `operasim.published` call.
  Parallel first-use Git checkouts in that helper are not synchronized. Verify the files
  against their pinned Git blobs before launch.
- Use a fresh, versioned result root when changing limits because resume keys contain only
  config/load, not the parameter hash. Retain a manifest with input/parameter hashes and the
  local source commit. The prepared command uses a 24 GiB cap, five jobs, completion mode,
  and the existing elephant gate; it does not bypass the full-scale authorization requirement.

## D24 (2026-12-06) — Align max with the existing post-commit sum snapshot
Isabel requested an isolated accounting fix, preserving sum behavior, NIC boosting, and all
existing results. The diagnostic replay reproduced `max = 1069` packets while `sum = 988`:
the largest-flow report was not reduced by the 81-packet allocation already removed from sum.
- Keep the existing order: receive reports, allocate RotorLB commitments, then decide holds.
  Sum/waiting, allocations, random draws, NIC dispatch, and whole-dwell timing are unchanged.
- Reports additionally carry compact FIFO flow runs as integer tuples (host, final destination,
  local/nonlocal, flow ID, packet count). Adjacent same-flow runs are coalesced regardless of
  packet sequence; their FIFO flow identity is sufficient for this accounting snapshot.
- The master mirrors each queue's assigned FIFO prefix and recomputes the largest remaining
  per-queue flow. Separated runs of the same flow are counted together. Do not merely clamp
  the old maximum or subtract every commitment from whichever flow was previously largest.
- Multiple indirect grants may exhaust a queue; mirror the existing total's zero clamp and
  host empty-queue behavior rather than changing or rejecting those allocations.
- Both logged metrics now refer to post-allocation queues. For sum/Opera runs only the logged
  `leftover_max` diagnostic may change; packet results and stopping decisions must remain equal.
  The existing per-queue meaning of max (not a new network-wide per-flow aggregation) is kept.
- The report extension is internal to SST events and serialized with integer flow IDs. No
  persisted trace-schema or workload/configuration changes are required. FIFO reporting adds
  control-data processing, so full-scale runtime impact is not established by small tests.
- Old Tier 1 and replay results remain immutable. New max-policy results belong to this
  implementation version; full max reevaluation and Tier 2 are not authorized by this fix.

## D25 (2026-12-06) — Tier 2 reporting and baseline preparation
Isabel authorized plotting/diagnostic fixes, preparation of the 24 new cases with existing
Opera baselines, and quick tests only. Full Tier 2 evaluation still requires a later go-ahead.
- Plot every configuration present, not only Tier 1. Keep all seven Tier 2/Opera series;
  reuse the established palette with distinct markers/styles beyond five non-baseline series.
  Size the figure/legend so labels fit; support plots without Opera and taller all-bulk tables.
  Mark incomplete cases explicitly so censored completed-flow means are not mistaken for wins.
- Before SST work directories are removed, retain `raw/racks_<tag>.csv` and
  `raw/stdout_<tag>.txt`. Add NIC-expiration and re-relay totals to `runs.csv`. This is output
  retention only; simulation, NIC dispatch, stopping rules, seeds, and limits do not change.
- `python3 -m rotortools.tier2prep` validates and copies only the four required full-scale,
  completed Opera baselines into a fresh completion-mode results root. Record original source
  commit/root, parameter hashes, and raw-file hashes. Never move or rewrite source results.
- Use one shared nominal matrix helper for preparation and execution. Tier 2 has 28 nominal
  entries; four Opera entries are already complete in the prepared root, leaving 24 new cases.
  `--list` remains a nominal listing, not a count after resume filtering.
- Original Opera runs predate detailed diagnostic retention: missing per-rack counters/stdout
  remain explicitly unavailable rather than being invented or filled with zeros. Copied hold
  logs retain their original accounting version; do not apply new-metric checks to legacy logs.
- The prepared manifest pins the current committed code and records baseline provenance. A
  parameter-hash match alone does not establish compatibility with arbitrary model changes;
  these baseline reuses rely on the verified preservation of Opera in D24.

## D26 (2026-12-06) — Publish corrected evaluation summaries and all retained raw outputs
Isabel authorized preparing the report/CSVs/plots, fast-forwarding the parent 5.7 feature
branch, and pushing it, explicitly including large raw outputs. No PR or merge into main.
- Curated tables use nine corrected Tier 1 max cases instead of the superseded originals.
  Reused references are identified and do not inflate unique-case or simulation counts.
  Retain unknown legacy counters as missing, and label incomplete-flow statistics censored.
- Store the complete retained local-runs tree in lossless tar/gzip archives split into
  ordinary Git files of at most 48 MiB each. No raw files are downsampled or omitted.
  This follows the user's explicit raw-output publication request in place of the usual
  repository guideline to omit large raw data. Original local results are not moved or edited.
- Include per-file, per-part, and whole-archive SHA-256 hashes. A streaming verifier checks
  every original file. The restore command rejects unsafe paths, links, duplicate members,
  corrupted parts, and attempts to overwrite different local content; identical files are
  safe to keep. No Git LFS setup is required to obtain the actual archived bytes.
- Keep browsable summaries/plots separate from raw historical artifacts. Absolute paths and
  pinned source commits inside historical manifests are preserved as provenance; archived
  prepared launch scripts must not be run blindly from a newer checkout.
- Full simulation execution is complete, but published Clos/expander overlays and partner
  sign-off remain outstanding. This publication does not mark PLAN 5.7 fully accepted.

## D27 (2026-12-06) — SeriesRotor: model, menus and t = 0 selection (PLAN 7.1; Godwin's NEWPLAN.md)
Godwin's idea, as he corrected it on 2026-12-06: each unit is a fast rotor A behind a selector
rotor B. B has a fixed menu of settings that together let the unit cover every rack pair. B is
set once when the run starts, from the traffic, and is frozen while traffic flows.
- **What a setting is.** On duplex fiber, a setting is a relabeling P of A's ports: unit s
  shows P⁻¹ A_k P (`seriesrotor.relabel`). A whole configuration is just a different Opera
  schedule, so the SST code stays the same apart from D28.
- **Menus.**
  - **M1, identical units (`shift_menu`).** A is a block of a random factorization that is
    symmetric under the rack shift x → x + N_m/2 (`symmetric_factorization`). Settings are rack
    shifts. The u shifts by multiples of N_m/2 tile the factorization: that is the Opera
    combination.
    - The plain cyclic factorization has this symmetry but makes poor expanders. Mean hops per
      slice at 108 racks: 5.9 to 6.1, against Opera's 3.1. With 'same' order, some slices are
      disconnected.
    - Equivariant Kempe swaps fix this (3.118 against 3.117) and keep the symmetry. N_m must
      be even, which holds at 8/4, 24/6 and 108/6.
  - **M2, random menu (`random_menu`).** Unit s's A is Opera switch s. The settings are the
    identity (the Opera combination is exactly `opera_layout(n, u, 2)`) plus K − 1 random
    relabelings.
- **Selection score:** Σ min(D_ij, r_ij · cap). No λ term: a pair that loses its only circuit
  loses its direct bytes, so the cost of lost coverage is already in the score whenever D
  contains that traffic.
  - `cap` is one circuit-dwell per cycle over the expected run time. That time is the longest
    of: the busiest host's NIC time, the busiest rack's two-hop time, and the last arrival.
  - Copies of a pair therefore stop earning once its demand is met (stacking up to u copies,
    design note §3.2).
- **Constraints:** coverage ≥ c_min; every pair has a direct or two-hop path; every slice's
  low-latency graph is connected; not every unit on the same setting.
  - The search is exhaustive over setting multisets for identical units when there are at most
    200k of them, and greedy single-unit moves from the Opera combination otherwise.
  - It falls back to the Opera combination unless the best combination beats it by 2%
    (`margin`).
- **Prediction:** the run's own flows (oracle), or a different-seed hot pattern (misprediction).
- **Hot patterns** are drawn from their own seed, never aligned to a layout matching. This is
  unlike StopRotor's `matching-*` elephant loads.

## D28 (2026-12-06) — `relay_needs_direct`: RotorLB must not relay towards a rack it never reaches
- **Problem.** With coverage < 1, some rack pairs never get a direct circuit. Opera's RotorLB
  picks intermediates without looking at the schedule, so relayed data waits forever. Measured:
  0 of 36 flows finished (`rand96-c50-norelayfix`, 3 hot rack pairs, 24 racks).
- **Fix.** New `RlbMaster` parameter `relay_needs_direct` (default 0), passed as
  `--relay-needs-direct` and as the `relay_needs_direct` key in `run_packet`'s `stoprotor` options.
  - At start-up it marks every rack pair that has no circuit in any switch's matchings.
  - It reuses StopRotor change 1's mask (`DecideOpts.delayed`): an intermediate in rack a accepts
    no relayed data for rack b. The two masks are OR-ed when both are on.
- **Every non-Opera SeriesRotor network runs with it.** At full coverage it masks nothing:
  the Opera combination with the flag gives FCTs bit-identical to Opera
  (`test_sst_fallback_is_bit_identical_to_opera_and_stacked_layout_runs_clean`).
- **Code touched:** only `rlbMasterComponent.{h,cc}`, `configs/opera/packet.py` and
  `packet.STOPROTOR_KEYS`, each with a default-off addition. StopRotor's own files, results and
  experiments are unchanged (Godwin, 2026-12-06: "without touching the previous stoprotor code
  and results").

## D29 (2026-12-06) — Direct-wait RotorLB option (`direct_wait`)
Godwin asked (2026-12-06) for packets to wait for the hot pairing's direct circuit instead of
always going two-hop, to avoid two-hop's 50% bandwidth efficiency.
- **Default.** `RlbMaster` parameter `direct_wait` = W slices, default 0, which is Opera's
  RotorLB.
- **How it works.** At each decision the master counts, for every ordered rack pair, the circuits
  whose dwell starts within the next W slices (`countUpcoming`). Copies stacked on several units
  all count, and so do held switches, because their timelines are read through `phaseAt`.
- **What is held back.** In phase 1's two-hop proposals, a host in rack a keeps back from two-hop
  up to `upcoming(a, b) × max_pkts` packets for rack b. That is what those direct circuits can
  carry for that host, since RotorLB lets a host use at most `max_pkts` per circuit. Only the
  excess is offered to intermediates, and it is scaled down proportionally across b's hosts.
  Traffic for the circuit that is up now is unchanged (direct first, as in Opera).
- **Why a window.** Two-hop is wasteful only when the network is loaded. A finite W keeps
  two-hop's ability to use idle capacity for the excess, and a large W approaches direct-only
  (RotorNet without indirection) for pairs that have circuits.
- **Plumbing.** `--direct-wait` in `configs/opera/packet.py`, and key `direct_wait` in
  `run_packet`'s options. These are default-off additions, as with D28.
