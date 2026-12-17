# Progress Log

Newest entries at the bottom. One entry per completed (or abandoned) `PLAN.md` step.

Format:
```
## YYYY-MM-DD — P<phase>.<step> <step name>
- **Author/session:** <who ran it>
- **PR:** #<n>
- **Done:** ...
- **Evidence:** test output / plots / numbers vs. paper
- **Follow-ups:** ...
```

---

## 2026-11-10 — P0.1 Repo scaffolding and project plan
- **Author/session:** Godwin (Claude Code)
- **PR:** #1
- **Done:** Wrote `PLAN.md` (phased roadmap with acceptance criteria and reference parameters
  extracted from the RotorNet and Opera papers), `CLAUDE.md` (workflow conventions), README,
  `.gitattributes` (LF endings for cross-platform), `.gitignore`, decision/deviation logs; moved
  papers and proposal into `docs/papers/`.
- **Evidence:** n/a (documentation only).
- **Follow-ups:** Partner to review plan; next step is P0.2 (container image with SST 16.0.0).

## 2026-11-10 — P0.2 Container image with SST
- **Author/session:** Godwin (Claude Code)
- **PR:** #2
- **Done:**
  - `docker/Dockerfile`:
    - Ubuntu 24.04 with SST-core 16.0.0 built from the release tarball. The SHA-256 is
      pinned and MPI is disabled.
    - Optional SST-elements 16.0.0 via `BUILD_SST_ELEMENTS=1`.
    - Runs as non-root user `dev`, replacing Ubuntu's default UID-1000 user.
  - Wrappers `scripts/dev.sh` (Podman/Docker on Linux) and `scripts/dev.ps1` (Windows),
    with `build | shell | test | run <cmd>`. There's no compose, because none is
    installed on Fedora (D4).
  - Smoke test `tests/smoke/`: a two-component `smoketest` element library that
    ping-pongs `StringEvent`s over a 10 ns link. Run it with `tests/run_all.sh`.
- **Evidence:**
  - `scripts/dev.sh test` on Fedora 45 / Podman 6.1.3 (rootless, SELinux enforcing):
    - prints `SST-Core Version (16.0.0)`;
    - each pinger receives 5/5 messages and the simulation ends at exactly 100 ns;
    - `ALL TESTS PASSED`.
  - Build outputs on the host are owned by UID 1000, not root.
  - The image is 1.17 GB.
  - `dev.ps1` was exercised under PowerShell 7 in a container with a stub engine:
    argument passthrough (`sst -n 4 ...`), `build -WithElements`, `test`, `help`, and the
    usage error all behave correctly. It has not yet been run on real Windows.
- **Findings:**
  - `sst-register` fails in a fresh container because no config file is writable. We use
    the stateless `sst --add-lib-path=<dir>` instead.
  - SST 16 renamed `Clock::Handler2` back to `Clock::Handler`, and `Handler2` is
    deprecated until SST 17.
  - **Incident:** building the optional SST-elements with `make -j16` ran the 16 GB
    laptop out of memory. The kernel OOM killer fired at 18:15:40 and GNOME restarted.
    Fixes:
    - `make` parallelism is now about one job per 2 GB of free RAM (`BUILD_JOBS`).
    - The wrappers cap every container and build at `STOPROTOR_MEM=8g`.
    - `CLAUDE.md` gained a "Resource limits and test sizing" section: start with the
      smallest case and ask before heavy runs.
  - After the fix, the main image rebuilt with `make -j4` in 10.3 min (i7-1260P), and the
    smoke test passed.
- **Follow-ups:**
  - Isabel to run `.\scripts\dev.ps1 build` and `test` on Windows 11.
  - The SST-elements variant (`--with-elements`) is **untested**. Nothing in the plan
    needs it. If someone tries it, keep it at 8 GB and 4 or fewer jobs.
  - Next step is P0.3 (opera-sim reference simulator).

## 2026-11-10 — P0.3 Reference simulator (opera-sim / htsim)
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase0/0.3-opera-sim`
- **Done:**
  - The Dockerfile adds opera-sim at commit `c098613…` (sparse, blobless checkout: only
    the source, topologies, and CDFs).
  - It builds Opera (`htsim_ndp_dynexpTopology`), the 3:1 Clos
    (`htsim_ndp_fatTree_3to1_k12`, `…_6to1_hybrid`), and the u=7 expander
    (`htsim_ndp_expander`) with g++ 13.
  - It also adds `time` to the image for `/usr/bin/time -v`.
  - Tests:
    - `tests/opera_sim/run.sh`: 3 tiny flows on each network; part of `tests/run_all.sh`.
    - `tests/opera_sim/check_published.sh`: the fidelity check against the published
      Fig 7 results.
- **Evidence:**
  - Tiny flows (1.5 KB, 100 KB, 20 MB) complete on all 3 networks. The 20 MB flow takes
    16.7 ms on the Clos and the expander (line rate at 10 Gb/s) and 24.4 ms on Opera
    (bulk waits for direct circuits).
  - **3:1 Clos reproduces the authors' published Fig 7 1%-load FCTs exactly: 202/202
    flows.** So the build is faithful.
- **Findings:**
  - **Flow files that end in a newline crash all opera-sim simulators** (undefined
    behavior in the loader). We patched the loader to skip blank lines (deviation #3).
  - **Opera's published FCTs match our run for only 4/12 early flows** (the others are
    off by a few µs). The paper used a 5-path topology file hosted on Dropbox, and that
    link now returns HTML rather than the file. We use the repo's 1-path file
    (deviation #4).
  - **Resources:** opera-sim Opera needs **about 1.9 GB and 87 s just to load the
    108-rack topology**. The Clos and expander runs take less than 1 s and less than
    20 MB.
  - The simulators write `logout.dat` into the current directory, so run them from a
    scratch directory.
- **Follow-ups:**
  - Python port of the Matlab plotting, moved to 3.6 (pending approval).
  - Optionally ask the authors for the 5-path topology file.
  - Next step: P0.4.

## 2026-11-10 — P0.5 RotorNet reference model (authors' Matlab RotorLB under Octave)
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase0/0.5-rotornet-ref`
- **Why:** this step was added at Godwin's request, so that we have the authors' original
  RotorLB to implement in SST and compare against.
- **Done:**
  - The image adds GNU Octave 8.4 and `TritonNetworking/rotornet` at `1ac89e5`.
  - `tools/rotornet_ref/rotornet_matchings16.m` holds the authors' 16-rack crossover
    matchings, copied with attribution.
  - `tools/rotornet_ref/run_rotorlb16.m` runs their unmodified `RotorLB.m` on any 16×16
    demand CSV and writes the throughput for each cycle.
  - `tests/rotornet_ref/run.sh` is part of `run_all.sh`.
- **Evidence:**
  - Matchings: per-slot degrees are 4, 4, 4, 3; all 240 ordered pairs are covered exactly
    once; and the matchings are symmetric.
  - Uniform demand gives 0.9375 in every cycle.
  - Permutation demand gives per-cycle values of 0.40, 0.45, 0.52, 0.58, 0.50, 0.42, with
    a steady-state mean of 0.494.
  - Each run takes about 0.4 s.
- **Findings:**
  - The repo has **no saved .mat results**, so the figures must be regenerated. Fig 8a's
    LP-bound data isn't included either, so we compute the LP ourselves in step 1.6.
  - The authors' drivers use `parpool`/`parfor`, so we wrote our own drivers.
  - RotorLB throughput under permutation **oscillates from cycle to cycle**. Our SST
    version should reproduce this per-cycle behavior, not just the mean.
  - Octave adds about 740 MB, so the image is now 2.05 GB. The rebuild took 9.5 min,
    mostly apt downloads.
- **Plan changes (approved by Godwin):**
  - Added this step as 0.5 and renumbered CI to 0.6.
  - Steps 1.2 and 1.4 now require identical-schedule comparison against the reference.
  - The Matlab plotting port moved from 0.3 to 3.6.
- **Follow-ups:**
  - P0.4 (Python tooling) is next.
  - The other figures' models (Fig 9 delivery time, Fig 11 buffering, Fig 12
    responsiveness) are at `/opt/rotornet/Figure*/` for use in step 1.6.

## 2026-11-10 — P0.4 Python tooling, workloads, and tests
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase0/0.4-python-tooling`
- **Done:**
  - The image adds Ubuntu-packaged numpy, scipy, pandas, matplotlib, networkx, pyyaml, and
    pytest. `PYTHONPATH=/work/tools`, so edits to `rotortools` need no rebuild.
  - New package `tools/rotortools` with `workloads.py`, which:
    - loads the Datamining, Websearch, and FB Hadoop flow-size CDFs from opera-sim;
    - samples discrete flow sizes, network-wide Poisson arrivals at a target load, and
      uniform inter-rack host pairs, following the authors' `generate_traffic.m`;
    - reads and writes htsim flow files, 0-indexed with no trailing newline;
    - provides a CLI (`python3 -m rotortools.workloads`).
  - `tests/python/` (14 pytest tests) is the first stage of `tests/run_all.sh`.
- **Evidence:**
  - All 14 tests pass in 0.4 s.
  - The KS distance between sampled and source CDF is < 0.01 for all 3 workloads, using
    200k samples.
  - **Arrival-rate formula versus the authors' data:** their published 1%-load Datamining
    file has 10,383 flows. Our formula predicts 10,304 ± 102.
  - Mean flow sizes:
    - Datamining: 7.86 MB
    - Hadoop: 4.87 MB
    - Websearch: 1.88 MB
  - A generated Websearch file at 108 racks ran in opera-sim's 3:1 Clos, and 101/101 flows
    completed.
  - The image is 2.45 GB; the rebuild took 31 s because the earlier layers were cached.
- **Follow-ups:**
  - Phase 0 is complete apart from the optional 0.6 (CI and prebuilt image).
  - Next step: P1.1 (rotorsim design note and SST element skeleton).

## 2026-11-10 — P1.1 Design note and element-library skeleton
- **Author/session:** Godwin (Claude Code)
- **PR:** #6
- **Done:**
  - `docs/design/rotorsim.md`: components, wiring, time model, schedule format, events,
    rack internals, fluid-mode RotorLB semantics mapped line by line to `RotorLB.m`,
    packet mode, trace, StopRotor hooks, parameters, test plan, and 3 open questions.
  - `sst/rotorsim/`:
    - `Schedule` parser and validator;
    - `RotorSwitch` (timeline from the schedule, `CircuitEvent`s to racks, bufferless
      forwarding, drops when not `ACTIVE`, SST statistics);
    - `Rack` skeleton (sends a probe on each circuit-up, cross-checks switch notifications
      against its own schedule copy);
    - `DataEvent` and `CircuitEvent`.
  - `tools/rotortools/schedule.py`: reads and writes the schedule format.
  - `configs/test/`: 4 schedules and the `rotor_smoke.py` SST config.
  - `tests/rotorsim/run.sh` (in `run_all.sh`) and `tests/python/test_schedule.py`.
- **Evidence:** all suites pass, including 23 pytest tests. The rotorsim scenarios take
  0.6 s and cover:
  - 2 racks, 1 switch over 350 µs: circuit-ups at 0, 100, 200, 300 µs; 4 probes each;
    every late probe dropped during the 3 reconfigurations; 0 mismatches between switch
    notifications and rack schedule copies;
  - 4 racks over K4's 3 matchings for 2 cycles: each rack hears each peer exactly twice,
    with no drops;
  - 2 staggered switches (Opera-style offset): 0 mismatches and no drops;
  - an asymmetric matching, rejected by both the Python and the C++ validators.
- **Findings:**
  - SST 16 puts `Statistic<T>` in `SST::Statistics`.
  - The SST Python config can import `rotortools`, because `PYTHONPATH` is honored.
- **Review:** Godwin approved the design and answered §12 (D9):
  - a stopped rotor carries on from where it stopped;
  - hosts stay inside `Rack`;
  - the visualizer steps per timeslot.
- **Follow-ups:** next is P1.2 (RotorNet matching and schedule generators).

## 2026-11-10 — P1.2 RotorNet matching and schedule generator
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase1/1.2-rotornet-schedules`
- **Done:** `tools/rotortools/topology.py` provides:
  - `circle_factorization(n)`: a 1-factorization of K_n. Odd n gets one idle rack per
    matching.
  - `rotornet_layout(N_R, N_sw, seed)`: consecutive matchings per switch, padded with idle
    matchings so that all switches stay in lockstep; the seed shuffles matching order and
    rack labels.
  - `crossover16_layout()`: the authors' exact Fig 8a matchings. Each of their four
    permutation terms becomes one switch; switch 3 is idle in slot 4.
  - `to_schedule()` (offset 0, RotorNet Fig 3), `fill_factor()`, and a CLI:
    `python3 -m rotortools.topology`.
- **Evidence:** 22 new pytest tests:
  - 1-factorization for n = 2 to 256 (every ordered pair exactly once);
  - fill factor 0.9375 for (16, 4) and 255/256 for (256, 32);
  - layouts cover every pair once per cycle;
  - **crossover16 equals, slot by slot, the adjacency produced by the authors' Octave
    construction.**

  SST runs (`tests/rotorsim/run.sh`) over 2 cycles: 8 racks with 4 switches, and
  crossover16. Every rack hears every peer exactly twice, with no drops and no mismatches.
  Scale check: one cycle of 256 racks and 32 switches takes 0.78 s and 124 MB peak.
- **Notes:**
  - Each component parses its own copy of the schedule (about 70 MB of the 124 MB at 256
    racks). If memory becomes a problem, share one copy per process.
  - `RotorLB.m` visits peers in increasing rack index (`find`); SST RotorLB (1.4) must
    iterate in the same order.
- **Follow-ups:** next is P1.3 (rotor switching and one-hop direct forwarding in fluid mode).

## 2026-11-10 — P1.3 Rotor switching and one-hop direct forwarding (fluid mode)
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase1/1.3-direct-forwarding`
- **Done:**
  - SubComponent slots (D7), through a new `RackContext` interface:
    - `traffic`, implemented by `DemandMatrixTraffic` (one row of an N×N byte CSV,
      injected at t = 0);
    - `bulk`, implemented by `DirectOnly`: on circuit-up, send `min(L[peer], C)` with
      `C = rate × (dwell − reconfig)`.
  - `Rack` changes:
    - it now owns the `L` and `N` queues and records received bytes per cycle (by send
      time);
    - it writes `rack<r>_rx.csv` and `rack<r>_summary.csv`;
    - probes are now opt-in (`probes=1`) for the skeleton tests.
  - New config and Python modules:
    - `configs/rotornet/fluid.py`: the SST config for fluid-mode RotorNet;
    - `tools/rotortools/demand.py`: uniform, permutation, and random-binary demand
      matrices (the authors' style);
    - `tools/rotortools/fluid.py`: `run_fluid()` runs SST and returns per-cycle throughput
      (paper normalization, and "active" normalization for comparison with `RotorLB.m`)
      plus a byte-conservation check.
- **Evidence:** 12 new SST-backed pytest tests, about 1.2 s in total; 57 pytest tests
  overall.
  - Uniform throughput equals `fill × duty` **exactly**: 0.9 for (8, 7), 0.7875 for
    (8, 4), and 0.84375 for (16, 4). Crossover16 in active units gives 0.9375, the same
    as `RotorLB.m`.
  - Permutation throughput equals uniform / (N_R − 1) exactly: 0.12857 and 0.05625.
  - Random sparse demand matches the one-hop formula `k · duty / (N_R · N_sw · N_m)`.
  - The duty-cycle parameter is respected (0.75).
  - Finite demand drains; byte conservation error is 0.
  - Scale: 256 racks with uniform demand for 2 cycles gives 0.89648 (= 255/256 × 0.9),
    in 1.7 s with 262 MB peak.
- **Fix found by the tests:** racks that receive nothing write header-only CSVs, so pandas
  needs explicit dtypes.
- **Follow-ups:** next is P1.4 (RotorLB, matching `RotorLB.m` per cycle).

## 2026-11-10 — P1.4 RotorLB (two-hop indirection with offer/accept)
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase1/1.4-rotorlb`
- **Done:**
  - `sst/rotorsim/rotorlbCore.{h,cc}`: an SST-free, line-by-line port of the authors'
    `fairshare1.m` and the RotorLB.m allocation step.
  - `rotorsim.RotorLB` bulk policy, in fluid mode and slot-synchronous (design §6). Each
    slot it:
    - merges last slot's two-hop arrivals;
    - runs phase 1a (stored two-hop data) and phase 1b (direct);
    - sends offers, then a joint allocation, then accepts, then indirect forwarding in
      increasing peer order.
  - `Rack` changes: lockstep slot-start detection (`onSlotStart`), per-original-source
    accounting for second-hop data, and forwarding `finish()` to slots, because SST calls
    `finish()` only on top-level components.
  - New `DataEvent` kind `RLB_INDIRECT`.
  - Delay histogram output (`rotorlb<r>_delay.csv`).
  - Octave batch driver `tools/rotornet_ref/run_rotorlb16_batch.m`.
- **Evidence:**
  - **Fig 5 worked example reproduced exactly:** R1 accepts 0.25 for R3 and 0.75 for R4
    (C++ unit test, part of `tests/rotorsim/run.sh`).
  - **SST RotorLB vs. the authors' unmodified RotorLB.m** on the crossover16 matchings over
    6 cycles, for 15 demand matrices: saturated uniform, 3 permutations, the authors'
    density sweep (1–231 heavy flows), and finite draining demands. The worst per-cycle
    difference is **6.9e-11** (target: 1%). This includes the permutation oscillation
    0.398, 0.453, 0.516, 0.578, 0.500, 0.422.
  - Delivery bound: with 64 racks and 8 switches (N_m = 8), and at 256 racks, every
    two-hop byte arrives 1 to 8 slots after its first hop, which is within N_m + 1 slots.
    Only rounding dust below 1e-6 is later.
  - Byte conservation holds to < 1e-12.
  - RotorLB on permutation traffic is more than 6× one-hop. On uniform traffic it is
    identical to one-hop and needs no indirection.
  - 256 racks with RotorLB: 4 cycles take about 13 s and 1.3 GB.
- **Findings:**
  - **The authors' RotorLB.m can loop forever.** A floating-point residue in a sender's
    capacity is re-offered endlessly, which we reproduced under Octave. We fixed it by
    treating residual capacity below `tol` as 0, plus an iteration guard (deviation #5).
    Identical results wherever the original terminates.
  - **Memory:** the first version of the delay bookkeeping (a dense 256×256 grid of
    `std::deque` per rack) hit the 8 GB container cap. The cap killed the run safely; the
    bookkeeping is now sparse.
- **Follow-ups:** next is P1.5 (trace output for the visualizer).

## 2026-11-10 — P1.5 Trace output for the visualizer
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase1/1.5-trace`
- **Done:**
  - Trace format v1: `docs/trace-format.md` (semantics, invariants, CLI) and
    `docs/trace-format.schema.json` (JSON Schema 2020-12, strict). It already allows the
    `STOPPED` state, Opera slices, and `lowlat` packets with a `path`.
  - C++: `trace=1` on `Rack` and `RotorSwitch` writes JSONL:
    - switch phases and drops;
    - rack queue snapshots at slot start and end (L, N, H);
    - every direct, second-hop, and indirect transfer, and every offer and accept.

    New helper `jsonl.h`.
  - New `onSlotEnd()` hook. RotorLB now merges held two-hop data at slot end, as
    `RotorLB.m` does, which makes snapshots consistent. Results are unchanged: the
    reference comparison still passes.
  - `rotortools.trace`: `build_trace()`, `validate()`, `make_trace()`, and a CLI.
    `run_fluid(trace=True)`.
  - The image adds `python3-jsonschema`.
- **Evidence:** 9 new tests (`tests/python/test_trace.py`):
  - an 8-rack trace (4 switches, RotorLB, finite demand, 4 cycles) **validates against
    the schema**, and the schema rejects malformed traces;
  - switch states follow the schedule;
  - queues are continuous across steps;
  - per-slot queue changes equal the transfers;
  - delivered bytes match the simulator's receive records, and bytes are conserved;
  - each circuit has offers and accepts in both directions;
  - a direct-only trace has no indirection;
  - a crossover16 trace validates.

  An 8-rack, 6-slot trace is 65 KiB.
- **Follow-ups:**
  - Next is P1.6 (RotorNet replication experiments).
  - Its 256-rack sweeps are heavy, so measure at 16, 32, and 64 racks first and ask
    before any run over about 10 min or 4 GB.

## 2026-11-10 — P2.1 Step-through visualizer app
- **Author/session:** Godwin (Claude Code). Built in a separate worktree while the P1.6
  256-rack sweep ran.
- **PR:** see branch `phase2/2.1-visualizer`
- **Done:** `viz/` is a static app (HTML, ES modules, and SVG; no build step, no CDN):
  - **Network view:** racks on a circle; the circuits up this slot as chords labelled with
    their switch; transfers as arrows sized by bytes and colored by kind (direct, second
    hop, new indirect). Click a legend entry to hide a kind. A "selected rack only" focus
    mode shows one rack's transfers.
  - **Panels:**
    - rotor switch panel: state, matching, pairs, and idle padding slots;
    - rack panel: L, N, and H queue bars per destination at slot start or end, plus the
      RotorLB offers and accepts with each peer;
    - timeline: throughput and queued bytes per slot (click to jump);
    - transfers table (the table view).
  - **Interaction:**
    - controls: first, back, play/pause, forward, last, speed, slider, and keys
      (←/→, space, Home/End);
    - hover tooltips everywhere;
    - URL parameters (`trace`, `step`, `rack`, `focus`, `kinds`, `which`) give deep links;
    - a scenario dropdown (`viz/scenarios/index.json`) and an "Open trace…" file picker,
      which works from `file://`.
  - `scripts/dev.sh viz` and `dev.ps1 viz` serve it at http://localhost:8080.
  - The image adds `nodejs`.
  - `viz/scenarios/rotornet/dev-8rack.trace.json` is the development trace (8 racks,
    4 switches, RotorLB).
- **Evidence:**
  - `tests/viz/model.test.mjs` (in `run_all.sh`):
    - views are identical stepping forward, backward, or by random jumps, and out-of-range
      steps clamp;
    - every displayed quantity (delivered, throughput, circuits, transfers, L/N/H totals and
      per-destination rows, RotorLB message counts, timeline series) equals `trace.json`.
  - A one-off rendered-DOM check in headless Chrome: the transfers table rows, their
    circuit-slot values, and the clock match `trace.json` for slots 1, 2, and 6.
  - Screenshots were reviewed for layout.
- **Follow-ups:** P2.2 (teaching scenarios with "what to watch for" notes) and P2.3 (docs
  with screenshots).

## 2026-11-10 — P2.2 Teaching scenarios (awaiting sign-off) and P2.3 Usage docs
- **Author/session:** Godwin (Claude Code), in the visualizer worktree while the P1.6 sweep ran.
- **PR:** see branch `phase2/2.2-scenarios`
- **Done:**
  - **Six scenarios** in `viz/scenarios/rotornet/`, built by `rotortools/scenarios.py`:
    1. uniform traffic (one-hop is optimal);
    2. a permutation with one-hop only;
    3. the same permutation with RotorLB;
    4. the RotorNet paper's Fig 5 worked example;
    5. an elephant flow plus background traffic (delivery bound);
    6. a mixed sandbox.

    Each has a summary, a "what to watch for" list, and tour stops (deep links).
  - **Visualizer:**
    - a guide panel with tour buttons;
    - "nice" axis ticks, because 0.25 used to print as "0.3";
    - the trace URL is kept in the address bar.
  - **Simulator:** `DemandMatrixTraffic.stored_file` and `RackContext::enqueueStored`
    preload two-hop state, and `run_fluid(stored=...)` passes it through. This is needed to
    replay Fig 5, where R1 starts with stored traffic.
  - **Docs:** `docs/visualizer.md` (usage on Fedora and Windows, how to read the screen,
    controls, deep links, making traces) with 3 screenshots.
- **Evidence:**
  - Every number in a guide is computed from its simulation, and every qualitative claim is
    asserted at generation. Examples:
    - Fig 5: R1 accepts exactly 0.25 for R3 and 0.75 for R4, and phase 1 sends 0.25 stored
      plus 0.75 local;
    - scenarios 2 and 3: one-hop drains in 8 slots, RotorLB in 3;
    - scenario 5: elephant two-hop delay is at most 2 slots, within N_m + 1 = 3.
  - `tests/python/test_scenarios.py`: the traces validate, the tour stops are in range, and
    regenerating gives files identical to the committed ones.
  - `node --test tests/viz/`: 21 tests over all six traces.
- **Needs:** Godwin or Isabel to step through each scenario and sign off (PLAN 2.2).
- **Signed off:** Godwin, 2026-11-11 ("the visualizer looks good").

## 2026-11-10 — P1.6 RotorNet replication experiments
- **Author/session:** Godwin (Claude Code)
- **PR:** see branch `phase1/1.6-rotornet-figures`
- **Done:**
  - Experiments (one directory per figure, `params.yaml` plus `run.py`, CSV and PNG output
    under `results/rotornet/`):
    - `fig8a`: 16 racks, 93 realizations × 25 densities;
    - `fig9_fig11`: 256 racks, 12 × 36 densities; one sweep produces Figs 9 and 11;
    - `fig8bc`: reuses the `fig9_fig11` runs.
  - Supporting code:
    - `rotortools.lp` computes the ideal packet switch (bipartite matching) and our RotorNet
      LP bound; the authors' LP data isn't published.
    - `topology.rotornet_crossover(256)` gives the authors' exact 256-rack matchings.
    - RotorLB now records the per-slot two-hop buffer (Fig 11) and the fine-grained subflow
      delivery time per `RotorLB_latency.m` (Fig 9).
    - `rotortools.experiment` provides plot style (validated palette, legend below the
      plot), parallel map, and `STOPROTOR_RESULTS_DIR`.
    - `tests/experiments/run.sh` smoke-runs every experiment.
  - `docs/results/rotornet.md` puts the paper's values next to ours.
- **Evidence** (details in `docs/results/rotornet.md`):
  - **Fig 8a:** RotorLB minimum 0.561 vs ≈ 0.57; endpoints 0.9375. RotorLB/LP is 0.946–1.0.
    Our LP is 0.03–0.05 below the paper's LP at density 0.05–0.3 (#6).
  - **Fig 9:** no subflow exceeds N_m + 1 = 9 slots at any density (worst = 9.000). The
    average is 3.82 vs ≈ 3.65 (#7).
  - **Fig 11:** worst-case peak 361 MB at density 0.02 (paper ≈ 350–400), falling linearly;
    average 162 MB vs ≈ 160.
  - **Fig 8b/c:** minimum 0.505 (the factor-of-two floor) near density 0.02, linear rise to
    0.996.
- **Resources:**
  - Fig 8a takes 3.5 min with 4 workers.
  - The 256-rack sweep took 82 min with 2 workers at ≤ 1.4 GB each. Godwin approved this
    run, as required for runs over 10 min.
- **Not done (optional stretch):** Fig 10 (flow-level FCT) and Fig 12 (responsiveness).

## 2026-11-10 — P3.1 Opera topology and slice schedule
- Author/session: Godwin (Claude Code), worktree while the P1.6 sweep ran.
- Done: `tools/rotortools/opera.py`: `load_opera_sim` (authors' htsim topology file: 108 racks,
  6 switches x 18 matchings, 324 subslices), `opera_layout` (our generator, D11), `to_schedule`
  (offset Opera schedule: dwell u slices, switch s offset s slices), per-slice routing graphs (u - 1
  switches), connectivity / path-length / pair-coverage analysis, CLI `python3 -m rotortools.opera`.
  `experiments/opera/fig4/` (results in `results/opera/fig4/`, 14 s). The PLAN's
  `rotortools.topology.opera(N, u, seed)` lives in its own module as `rotortools.opera.opera_layout`.
- Evidence: imported schedule reproduces **all 324 subslices x 648 ports exactly**; all 108 slices
  connected; every pair directly connected once per cycle; path-length CDF {1: 0.046, 2: 0.214,
  3: 0.643, 4: 0.985, 5: 1.0} vs paper Fig 4 ≈ {0.03, 0.20, 0.65, 1.0} and Sec 4.1 "worst case 5
  hops"; our generator: identical within 0.001; u=7 expander {0.054, 0.333, 0.92, 1.0} vs ≈ {0.04,
  0.33, 0.95, 1.0}; 3:1 Clos {2: 0.075, 4: 1.0}. SST: one 6.534 ms cycle of the imported Opera:
  every rack hears all 107 peers, 0 drops, 0 mismatches, 0.19 s. Cycle = 10.8 ms at 100 µs slices.
- Finding: authors' file uses 60.5 µs slices, not the paper's 100 µs (deviation #10).

## 2026-11-10 — P3.2 Packet mode
- Done: `PacketEngine` (Rack `mode=packet`): host NIC / downlink / uplink ports with serialization,
  strict priority, byte limits; per-slice source routing from per-rack route files (our BFS or the
  authors' label-switched paths: identical across a slice's ε/δ/r subslices, avoiding switch
  (k+1) mod u); htsim flow files in, opera-sim-format FCTs out; `configs/opera/packet.py`,
  `rotortools.packet.run_packet`.
- Evidence: single-packet latency = (hops + 2) x serialization + hops x 500 ns exactly (40 random
  packets, 1–4 hops); BFS routes are valid shortest paths avoiding the reconfiguring switch; Poisson
  Websearch over two cycles: 0 switch drops (no packet into a non-ACTIVE rotor), 0 misroutes, all
  flows complete; the authors' imported routes run in SST with analytic latency.

## 2026-11-10 — P3.3 NDP
- Done: NDP ported from opera-sim (D13): composite queues with trimming, NDP source/sink, per-host
  pull pacer, return-to-sender (deviation #11), 1 ms RTO as a safety net.
- Evidence: incast 20 and 60 senders x 100 KB into one host: all delivered, **0 RTO events**, 0 header
  drops, last FCT within 2.5% of the receiver's line rate; isolated flows of 1–20 packets: FCT equals
  the store-and-forward minimum exactly; a lone 3 MB flow runs within 5% of line rate.
- Fallback decision (PLAN 3.3): not needed — NDP works.
- All-to-all (PLAN acceptance): 24 racks, synchronized 50 KB flows between all hosts in different
  racks. Every byte is delivered. With 48 KB header queues there are 0 header drops and 0 RTOs
  (2208 flows). With the paper's 12 KB header queues, control packets are lost and the RTO
  recovers them: 52 RTO events across 552 flows (deviation #12).
- Fix found on the way: the RTO clock now starts at NIC departure. Before, 2 hosts per rack
  produced 31,239 spurious RTO events and a 7.6 ms max FCT; now 308 RTO events and 4.8 ms.
- **Decision (Godwin, 2026-11-11):** deviation #12 accepted, option (a). Experiments keep the
  paper's 12 KB header queues, and the RTO recovers control packets lost in a synchronized
  all-to-all. The zero-RTO all-to-all check uses 48 KB header queues.

## 2026-11-10 — P3.4 Bulk transport and flow classification
- Author/session: Godwin (Claude Code).
- Done: RotorLB bulk transport in packet mode, ported from opera-sim (D14, design note
  `docs/design/opera-bulk.md`):
  - integer fair shares (`rlbInt`) and the per-host phase 1/2 master (`rlbMaster`), both with
    C++ unit tests;
  - the `rotorsim.RlbMaster` component, generalized to any reconfiguration pattern (Opera offsets
    or RotorNet's simultaneous reconfiguration);
  - per-host local and nonlocal queues, commit slots, per-circuit deadlines, ToR NACKs and NIC
    expiry (deviation #13);
  - the 15 MB classifier (`lowlat_cutoff`) and application tagging (5th flow-file column);
  - conservation counters.
- Evidence (`tests/python/test_bulk.py`, 24-rack Opera, u = 6, 100 µs slices):
  - **Lone bulk flow:** steady-state rate is 95% of the rate available to one host
    (goodput × circuit duty × (N−1)/N). The end-to-end 100 MB FCT is 8.21 Gb/s, which includes
    about 2 cycles of two-hop pipeline fill. At 108 racks the steady state is 97% of
    goodput × duty (scratch run, 12 s, 1.2 GB).
  - **Byte conservation:** holds mid-run and at the end. Two independent in-flight counts agree.
  - **Bulk with low-latency background:** bulk FCT is within 15% of bulk alone, with fewer than
    1% NACKs.
  - **Two-hop vs one-hop:** a bulk permutation runs more than 5× the analytic one-hop rate.
  - **Non-hybrid RotorNet mode** (authors' crossover16 matchings, 4 switches, 200 µs slots, every
    flow bulk): a permutation completes with 0 switch drops and conservation holds.
- Interpretation to review: PLAN's "lone 100 MB flow achieves at least 90% of line rate over its
  direct slots" is tested as the steady-state rate against the rate RotorLB can use. A lone flow
  sends almost everything two-hop: only 1 circuit in N is direct.

## 2026-11-10 — P3.5 Cross-validation against opera-sim
- Author/session: Godwin (Claude Code).
- Done:
  - `rotortools.operasim` runs the authors' Opera, Clos and expander binaries with their
    run-script settings and parses their FCT lines. It will be reused for the 3.6 baselines.
  - `experiments/opera/xval/` runs identical inputs (the authors' topology file and one flow
    file) through both simulators and compares FCT per size bucket.
  - `run_packet(rlb_epsilon_ns=...)` reproduces opera-sim's RLB slot of (u−1)·slice + ε.
- Evidence (`docs/results/opera.md`): Websearch at 1% and 5% load, 1,268 flows, all complete in
  both simulators.
  - Medians and p99s agree within 9% for flows ≥ 10 KB.
  - Bulk FCTs are identical at 1% load.
  - Flows < 10 KB are 17–20% faster in ours, a constant 2–4.5 µs that opera-sim adds to every
    small flow. Ours equals the analytic minimum.
- Runtime: about 6 minutes total. opera-sim takes 117 s and 180 s at ≤ 2.0 GB; our SST takes
  18 s and 35 s.

## 2026-11-11 — P3.6 Opera replication experiments (Figs 7, 8, 9)
- Author/session: Godwin (Claude Code). Full-scale runs approved by Godwin; they ran overnight
  one at a time under `STOPROTOR_MEM=5g`.
- Done:
  - `rotortools.operasim.published` fetches the authors' published flow files and outputs
    (sparse checkout, `.cache/`).
  - `rotortools.fctstats` ports `plotter.m` (per-size mean / p99, Matlab percentile).
  - `rotortools.operaexp` runs a figure's loads with resumable `runs.csv`, censors sizes with
    unfinished flows, and adds a per-flow comparison limited to flows that finished inside the
    arrival window.
  - Packet-mode `Util` sampler (opera-sim's ToR→host definition).
  - `experiments/opera/{fig7,fig8,fig9,published_check}/`; Opera Fig 7 and Fig 9 `--quick` in
    the smoke tests.
  - Deviation #10 decided (the file's 60.5 µs timing), deviation #14, D15.
- Evidence (`docs/results/opera.md`):
  - **Fig 8:** p99 64.3 ms; the authors' published run of the same file gives 64.4 ms; the
    paper says ≈ 60 ms vs 223–227 ms for the baselines. Peak throughput 0.95 vs 0.97.
  - **Fig 7:** at 25% the baselines' short-flow p99s are 35–50× their 1% means, while Opera's
    are about 2× (about 3× at 40%). Low-latency 1–15 MB flows match the published ones per flow
    within 2% at every load. Bulk is 10–25% faster than the published files, but the
    published-output check shows ours equals opera-sim built from the pinned commit exactly
    (ratio 1.0000, 30 MB–1 GB). The published bulk numbers come from a different build.
  - **Fig 9:** at 1% load ours matches the published runs within 6% above 10 KB. At 5–10%,
    our p99s are 1.2–1.7× the published ones. opera-sim itself on our 1-path file is 1.2–1.3×
    its published 5-path run, and ours is within 2–3% of it, so the gap is the unpublished
    topology. 10% load completes (Opera's limit, per the paper).
  - 0 switch drops and 0 RTOs in every run except Fig 9 at 10%: 1 drop and 88 RTOs out of
    about 55M packets. The drop matches opera-sim's own behavior (`pipe.cpp` drops NDP packets
    reaching a reconfiguring rotor).
  - Tests: 142 pytest passed; smoke tests include Opera Fig 7 and Fig 9 `--quick`.
- Runtime: Fig 7 70 min (≤ 1.3 GB); Fig 8 4.8 min (1.6 GB); Fig 9 56 min (≤ 3.8 GB);
  published-output check 78 min (opera-sim ≤ 2.4 GB).
- Left over:
  - **Stretch:** Figs 10, 11, and the hybrid RotorNet curves.
  - **Optional:** a longer Fig 7 run at high load to get bulk statistics without window bias
    (about 3 h per load for 10 s of arrivals).

## 2026-11-11 — P4.1 Opera visualizer, stage A (schedule; PR open for sign-off)
- Author/session: Godwin (Claude Code), overnight.
- Done:
  - `rotortools.trace.make_opera_trace` and the CLI `--opera` / `--opera-sim` write one step
    per slice (mode `schedule`). Exactly one switch is `RECONFIGURING` per slice; small traces
    embed the BFS routes.
  - Viewer (`viz/model.js`): `slicePath` (BFS with the simulator's tie-breaking),
    `nextDirect`, `pathLengths`, and slice-aware series.
  - Viewer (`viz/app.js`): slice clock; reconfiguring circuits dashed; path tool panel and
    overlay (click sets the source, shift-click sets the destination); a routes table as the
    table view; a path-length timeline; and a large-network layout (108 racks).
  - Two scenarios: an 8-rack Opera (u = 4) and the authors' 108-rack file.
- Evidence:
  - Node: 35 viz tests pass. The JS path equals the simulator's routes for all 56 pairs in all
    16 slices, never uses the reconfiguring switch, and every hop is an up circuit.
    `nextDirect` is the first slice with the circuit.
  - pytest: the trace's matchings and up/down states equal the rotorsim schedule at mid-slice
    and in the last r of each slice. The authors' 108-rack trace validates (406 KiB).
  - Headless-Chrome screenshots of both Opera scenarios and a RotorNet scenario
    (unchanged).
  - 108-rack path length: mean 3.05–3.17 hops per slice, max 5 (the paper says worst case
    5).
- Left: stage B (packet tracing) and Godwin's sign-off on the look.


## 2026-11-11 — P4.1 stage A, follow-up: network key and connectivity (Godwin's requests)
- Author/session: Godwin (Claude Code).
- Done:
  - A key for the Opera network view: circuit, reconfiguring circuit (dashed), path, source,
    destination, relay, and (when the trace has a split slice) racks with no path.
  - Connectivity, computed by the viewer for every slice (`model.js` `connectivity`,
    `neverDirect`). It shows the islands of the low-latency graph and of all up circuits,
    and the pairs that never get a direct circuit in a cycle. A Connectivity panel uses ✓/✕
    with labels. Racks with no path from the source get a red dashed ring and a ✕. The path
    tool explains a missing path, and a timeline chart counts pairs with no path per slice.
  - `rotortools.opera`: `slice_islands`, `unreachable_pairs`; `opera_layout(...,
    require_connected=False)`; `routes_bfs(..., allow_unreachable=True)` (used by traces).
  - Scenario **Opera C**: the generator's first realization for 8 racks, u = 4, seed 3 (which
    it normally rejects). Slice 2 of each cycle splits into {0, 2, 4, 5} and {1, 3, 6, 7}
    (16 of 28 pairs with no path); only the reconfiguring switch S2 bridges them.
- Evidence:
  - Node: 47 viz tests pass. Islands partition the racks, the routes embedded in small traces
    are present exactly for the reachable pairs, Opera A and B are connected in every slice,
    and C splits once per cycle.
  - Hand-made 4-rack case: islands, `slicePath` = null, and `neverDirect` = 2.
  - pytest: 148 pass, including the new islands/tolerant-routes test. The committed scenarios
    equal the generator's output.
  - Headless-Chrome screenshots of C at the split slice and of B.
  - Cost: islands for all 108 slices of the 108-rack trace take 19 ms, computed once at load.

## 2026-11-11 — P4.1 stage A, follow-up: RotorNet connections-only view (Godwin's request)
- Author/session: Godwin (Claude Code).
- Done:
  - `rotortools.trace.make_rotornet_schedule_trace`, plus the CLI `--schedule-only`: a
    RotorNet trace with no traffic.
  - In the viewer, RotorNet schedule traces get the connectivity panel (direct coverage per
    cycle, circuits this slot, and multi-hop islands for comparison with Opera), a RotorNet
    path tool (`model.js` `twoHop`: RotorLB's earliest two-hop route, drawn solid now and
    dashed later), a circuits-per-slot chart, and a routes table.
  - A "show traffic" box on every trace with traffic, so the connections-only view stays
    available once Opera packet traces (stage B) arrive.
  - Scenarios 7 (the 8-rack layout of scenarios 1–6) and 8 (the authors' 16-rack crossover
    layout; it shows a pair where two-hop beats waiting for the direct circuit). Their claims
    are asserted by `rotortools.scenarios`.
- Evidence:
  - Node: 58 viz tests pass. `twoHop` equals a brute-force search over every slot and pair in
    both traces, including the tie-break.
  - pytest: 151 pass. The new trace's matchings and up/down states equal the rotorsim schedule,
    and the CLI output validates.
  - Screenshots: scenarios 7 and 8, and scenario 3 with traffic hidden.

## 2026-11-11 — P4.1 stage B: Opera packet traces in the visualizer
- Author/session: Godwin (Claude Code).
- Done:
  - **SST (`PacketEngine`):** an optional trace (rack `trace=1`). It records hops, trims,
    NACKs, retransmissions (NACK / bounce / RTO), header drops and bounces, RotorLB requeues
    (missed circuit, expired in the NIC), stored two-hop packets, completions, and a per-slice
    queue snapshot. Switch drops now name the packet. Wired through
    `configs/opera/packet.py --trace` and `run_packet(trace=True)`.
  - **Python:** `rotortools.trace.build_packet_trace` / `make_opera_packet_trace` (D17). Schema
    additions are optional: transfer kinds header and ctrl, `events`, `pkt_queues`,
    top-level `flows`. `write_htsim` can tag only some flows.
  - **Viewer:**
    - low-latency, header and control arrows, with NACK labels and ✕ trim badges;
    - bulk drawn in the RotorNet kinds;
    - a per-class rack panel (NDP bytes waiting, RotorLB local and stored) and a ToR port class
      table;
    - queued-bytes timeline;
    - an FCT chart revealed as flows finish, with the cutoff line and the classifier decision
      (filled = by size, hollow = by tag);
    - a packet table of transfers and events.
  - **Scenario Opera D:** 8 racks; a multi-hop 300 KB flow, a 6-to-1 incast (117 trims and 117
    NACKs in slice 2), a 20 MB bulk flow (direct and two-hop; still running), and 600 KB bulk by
    tag vs low-latency (4.17 vs 0.53 ms). All claims are asserted at generation.
- Evidence:
  - pytest: 159 pass. `test_packet_trace.py` checks:
    - FCTs and counters are identical with tracing on;
    - every hop uses a circuit that is up;
    - low-latency packets are conserved per relay rack (in − out = trims);
    - source sends = packets + retransmissions;
    - trims, NACKs, retransmissions and RotorLB counts equal the simulator's counters;
    - bulk hops = sent − requeued, and stored = indirect;
    - delivered = payload reaching the final rack;
    - queues start and end empty.
  - Node: 70 pass. Opera D rack panel rows and port table equal the snapshots, the queued
    series equals the snapshot totals, and the FCT chart reveals each flow exactly at completion.
  - Headless-Chrome screenshots of Opera D (slices 2, 7, 48), Opera A, and RotorNet scenario 3
    (unchanged).
- Signed off by Godwin (2026-11-11): "opera d is good. the new features are good." 4.1 ticked.
  Next: PLAN 4.2 (teaching scenarios; Opera D covers part of its scenario 2).

## 2026-11-11 — P4.2 Opera teaching scenarios (PR open for sign-off)
- Author/session: Godwin (Claude Code).
- Done:
  - **Opera E (#1, Fig 5):** a schedule-only trace on `opera_layout(8, 4, seed=455)`, found by
    search so that the paper's stated Fig 5 facts hold (deviation #17). Slice 4 is Fig 5a
    (0 → 5 → 7 via S3, S1); slice 8 is Fig 5b (S1 connects 0 and 7).
  - **Opera F (#2):** host 0 starts 100 KB and 20 MB flows to rack 7 in slice 4. The small flow
    takes Fig 5a's path and finishes in 89 µs. The 20 MB flow never uses a multi-hop path:
    RotorLB sends it to intermediates, and directly only while 0–7 is up.
  - **Opera G (#3):** in slice 2 the reconfiguring S2 holds the 0–1 circuit. A 60 KB
    low-latency flow goes 4 hops around it and still finishes inside the slice (58 µs).
  - **Opera H (#4):** 16 slices on the authors' 108-rack topology. Twelve 100 KB flows finish in
    89–94 µs over 2–5 hops, and 20 MB of bulk is spread two-hop to 16 intermediate racks. The
    trace is 372 KiB; regeneration takes about 14 s and peaks at 663 MB.
- Fixes found by H (a trace shorter than a cycle):
  - `neverDirect` and `nextDirect` now read the full schedule (`model.js` `switchesAt`).
  - Packet runs go 1 µs past the last step so its end snapshot exists. This was missing
    before, so the "queues end empty" test could pass vacuously.
  - Racks with nothing queued are left out of the trace.
  - Large networks show only destinations with data in the rack panel.
- Evidence:
  - pytest: 163 pass.
  - Node: 104 pass, including a test that the schedule reproduces every traced step and H's
    never-direct and end-snapshot checks.
  - Headless-Chrome screenshots of E, F, G, and H.
- Also: `docs/learn-rotornet-opera.md`, a guide to learning both papers with the visualizer,
  ending in StopRotor planning questions.
- Signed off by Godwin (2026-11-11): "i sign off on e-h." 4.2 ticked; Phase 4 is done.
  Next: Phase 5 (expand the StopRotor outline and confirm it with both partners).

## 2026-11-11 — Visualizer: thinner transfer lines, larger arrowheads (PR open for sign-off)
- Author/session: Godwin (Claude Code).
- Godwin: "the visualizer lines are too thick compared to the head of the arrow so i can barely
  see what direction the flows are in."
- Done (`viz/app.js`):
  - Transfer lines are now 1.25–4 px wide (was 1.5–9 px), still proportional to bytes, and
    control packets are 1 px.
  - The path-tool line is 2.5 px (was 4).
  - Every arrowhead is a fixed 11 px. The line now stops where the head begins, so the head's
    tip is never covered by the line.
- Evidence: node 104 pass; headless-Chrome screenshots of RotorNet 3 and Opera D.
- Signed off by Godwin (2026-11-11): "looks good, merge it."

## 2026-12-04 — Phase 5 plan expanded (PR open; changes PLAN scope)
- Author/session: Godwin (Claude Code).
- Done:
  - Replaced the Phase 5 outline with Godwin's scope: four stop policies (5.2–5.5) on a
    `RotorController` (5.1); Datamining, Websearch, shuffle and a contrived elephant workload
    (5.6); a full-scale evaluation on Isabel's desktop (5.7); and optional visualizer and
    proposal-step items (5.8, 5.9).
  - Added D18.
- Working agreement:
  - Code for 5.1–5.5 is written together after Godwin's go-ahead.
  - Godwin's laptop runs small tests only.
  - Full-scale runs need a second go-ahead and run on Isabel's desktop.
- No code changes.

## 2026-12-04 — P5.1–5.6: StopRotor controller, four stop policies, harness (PR open; 5.2 not met)
- Author/session: Godwin (Claude Code). Godwin: "good. merge pr. start coding."
- Done (design: `docs/design/stoprotor.md`; D19; deviation #18):
  - **5.1 holds:** `Schedule::addHold` keeps a switch on its matching for one more dwell; its
    timeline shifts by whole dwells, so one switch reconfigures per slice. The controller runs
    in `RlbMaster` after each slice's RotorLB decision and sends `ROTOR_HOLD` to the switch and
    every rack (10 µs control latency). Racks switch to live BFS routing after their first
    hold.
  - **5.2–5.5 policies** (`stopCore.cc`, SST-free): eligible if leftover > 0, ≥ X and
    ≥ w · waiting; ranked by leftover − w · waiting; at most n held; bumping on/off, with one
    bump in progress at a time (≤ n + 1 held for under a dwell).
  - **Connectivity:** per-slice mean/max hops and unreachable pairs of the live graph
    (`slices.csv`, both `share` and `exclude`); per-packet hop histograms by switches held;
    standalone sweep `experiments/stoprotor/connectivity/`.
  - **5.6:** elephant (host, rack, one-matching pairings) and shuffle workloads;
    `rotortools.stopexp` harness with tiers, `--jobs`, resumable `runs.csv`; scripts and
    params for Datamining, Websearch, shuffle, elephant; `docs/stoprotor-runbook.md` for
    Isabel.
- Evidence:
  - C++ unit tests: 38 checks in `test_stop_core.cc` (schedule with holds, live graph, every
    policy rule).
  - `tests/python/test_stoprotor.py` (11 tests): NoStop bit-identical to Opera and live routing
    equal to the route files; scripted hold (reconfigurations drop by the number of holds,
    ≤ 1 switch reconfiguring per slice, byte conservation, 0 drops/no-route/misrouted, racks
    and switches agree; simulator hop statistics equal the Python replay); per-packet hops
    equal live BFS; top-n cap, bumping, X and w invariants; exclude mode.
  - NoStop also checked bit-identical to `main` in a worktree build (300 Datamining-sized
    flows).
  - Connectivity at 24 racks / u = 6: `share` stays at about 2.0 mean hops for n = 0–5;
    `exclude` gives 2.1, 2.3, 2.9, 4.1 hops for n = 0–3, and 16% of pairs unreachable at n = 3.
- **Finding: StopRotor has not beaten Opera at small scale.** One 20 MB flow on 8 racks: 24.9
  (`sum`) / 24.5 ms (`max`) vs Opera 21.4 ms, so 5.2's FCT criterion fails. Elephants on one
  matching (24 racks): 13.28 vs 11.50 ms. Shuffle (all quick configs): mean between 5% lower and 2% higher, p99 3–28% higher. Cause:
  a hold strands relayed RotorLB data whose second hop is on the held switch's other matchings,
  and two-hop RotorLB already uses most of the capacity a long direct circuit would add. Policy
  4 (w = 1, waiting over all other matchings) avoids the harmful holds and matches Opera.
- Left over:
  - Godwin decides whether to run 5.7 as planned or change the mechanism first.
  - `STOPPED` in traces (proposed: move to 5.8).
  - No full-scale run was made.

## 2026-12-04 — P5.10: RotorLB changes 1 and 2 for holds; memo for Isabel (PR #26, open)
- Author/session: Godwin (Claude Code). Godwin: "implement changes 1 and 2 and rerun the 1 elephant
  per rack case"; asked for a concise memo of the proposed changes and the decisions so far.
- Done:
  - `hold_aware` (prevent and repair stranding) and `held_boost` (fill a held circuit). Both off
    by default (D20, design doc §8).
  - `elephant_flows(per_rack=)` and the load `matching-1perrack-100MB`.
  - `matrix.rlb_changes` in the harness, which tags config names `+ha` / `+hb`.
  - `docs/stoprotor-memo.md` for Isabel.
  - PLAN step 5.10.
- Evidence (24 racks, one 20 MB elephant in each of 22 racks on one matching):
  - Opera 24.45 ms mean.
  - Holding that matching all run: no flow finishes; 26.19 ms with change 1; 22.09 ms with
    changes 1 + 2.
  - Policy 4 with changes 1 + 2: **21.96 ms (10% faster), max 22.54 vs 26.11 ms**.
  - The naive policy gets worse with the changes (28.6–33.6 ms), from repeated re-relaying.
  - 6 elephants per rack: 1–2% faster.
  - Unit tests: boost caps, hold-aware acceptance, 300 random boosted cases, `pairDelayed`.
- Left over:
  - The NIC-aware boost: 195,000 packets expire at the NIC, against a line-rate bound of
    about 17 ms.
  - Changes 3–5.

## 2026-12-04 — P5.7 prep: slim full-scale run list; memo results (PR #26, open)
- Author/session: Godwin (Claude Code). Godwin: "queue up your slimmer plan", and make the memo
  clear about the decisions and about StopRotor with changes 1 + 2 vs Opera.
- Done:
  - Compared the leftover metric (`sum` vs `max`) and bumping on/off: 84 runs at 24 racks / u = 6
    (`sum`/`max` × n ∈ {1, 3} × bumping, plus policy 4 per metric, each with and without
    changes 1 + 2, on four elephant/shuffle workloads). `sum` = `max` exactly with bumping off;
    no consistent winner otherwise; only policy 4 never loses badly.
  - `params.yaml` now lists configs by name per tier (D21); `stopexp.parse_config`.
    Tier 1: 45 runs, Tier 2: 24, Tier 3: 6 (was 121 + 56 + 2).
  - Memo rewritten: Godwin's decisions, the run list, a results table vs Opera; runbook config
    names, counts, and `--jobs 6` / `STOPROTOR_MEM=24g` / `.wslconfig` for a 32 GB desktop.
  - PLAN 5.7 run list revised.
- Evidence: `--list` for every workload and tier; quick Tier 1 elephant and shuffle runs (policy 4
  + changes: 22.19 vs Opera 24.67 ms on one elephant per rack; no holds, equal to Opera, on
  shuffle and random-partner elephants); full test suite.
- Left over: nothing run at full scale; it waits for Godwin's go-ahead.

## 2026-12-05 — PR #26 merged to `main` at Godwin's request; one-command runner
- Author/session: Godwin (Claude Code). Godwin: "put it on main and make it easy for isabel to
  just clone and run".
- Merged PR #26 although 5.2's "beats Opera" criterion fails without 5.10's changes and the PR
  changes PLAN 5.7's scope: Godwin decided both, explicitly.
- `experiments/stoprotor/run_all.py`: every workload of a tier in the runbook's order; picks
  parallel runs from the container's memory cap and the CPU (6 at 24 GB, 5 for Websearch);
  stops after the elephant workload if policy 4 doesn't beat Opera in its best case.
- Runbook: a clone-to-results quick start, one command per tier, and results committed straight
  to `main`. README points to it.
- Evidence: `run_all.py --list` (8 GB cap: 2 jobs, 1 for Websearch); `run_all.py --quick` end to
  end in about 2 minutes (best case: Opera 24.67 ms, policy 4 + changes 22.19 ms, −10%).

## 2026-12-05 — P5.7: opt-in completion-based termination (feature branch, not merged)
- Author/session: Isabel (Codex). Authorized implementation and unattended quick/automated
  checks on `phase5/5.7-stop-on-completion`; no full evaluations, push, PR or merge.
- Done:
  - Destination racks track every input inter-rack flow ID, including future arrivals. The
    receiver's existing FCT hook releases each rack's SST primary-component exit blocker
    after its last delivery. Empty destination racks release during setup. Duplicate
    notifications cannot decrement the outstanding count twice.
  - Optional `--stop-on-completion` in the packet config, workload scripts and tier runner;
    `run_packet(..., stop_on_completion=True)`. Fixed-duration operation remains the default,
    and configured simulation limits, the wall-clock timeout, and whole-dwell holds are unchanged.
  - Actual end/last-completion time, reason and unfinished counts in `PacketResult.termination`,
    `termination.json`, raw sidecars and experiment summaries. Partial utilization bins carry
    `duration_ms`. Delivery completion does not imply final ACK/control queues are empty.
  - Separate `completion/` and `completion-quick/` output/resume paths; fixed/local results
    are not overwritten or reused. The best-case gate rejects incomplete/non-finite results
    and switch drops/no-route failures rather than comparing censored means.
  - Runbook, PLAN support note and D22. No simulation model/policy scope changes.
- Evidence (Windows Docker wrapper, SST 16.0.0, default 8 GB container cap):
  - `.\scripts\dev.ps1 run python3 -m pytest -q tests/python/test_completion.py`: 8 passed
    (final run 4.00 s). Covers mixed bulk/NDP with holds, raw completion counts, future arrivals,
    an active unfinished flow, empty/intra-rack input, one/two-thread completion, metadata,
    partial utilization bins, resume isolation and rejection of censored best-case results.
    Completed-flow FCTs equal the standard one-thread fixed-duration reference.
  - `.\scripts\dev.ps1 test`: `ALL TESTS PASSED`; 183 pytest tests (238.63 s), SST smoke,
    authors' Opera/Clos/expander tiny-flow checks, RotorNet/Octave reference, C++ unit and SST
    regression checks, 104 Node tests, and small experiment smoke checks (including a new
    completion-mode elephant check). Cache-dependent Opera Fig 7/9 experiment smoke runs
    were skipped by the existing script because `.cache/opera-sim-fig7` was absent.
  - Isolated results root `/work/.cache/completion-check-TIRf9r`:
    `python3 experiments/stoprotor/run_all.py --quick --stop-on-completion --jobs 1`.
    All 30 configurations ran, plus connectivity. Fifteen elephant, five shuffle and five
    Websearch configs delivered every flow and exited early; five Datamining configs reached
    60 ms with 108/109 flows complete and correctly reported `time_limit`/one unfinished flow.
    Best-case check passed: Opera 24.67 ms mean vs policy 4 22.19 ms. Their observed end times
    were 25.904 and 22.743 ms instead of the 100 ms maximum.
  - `git diff --check` clean; no tracked result changes. Existing `local-runs/` and `tmp/`
    were left untouched. No full-scale evaluation was launched.
- Limits/follow-up:
  - Full-scale acceptance and partner review remain pending. No workload deadlines were extended.
  - An exploratory fixed-duration two-thread reference returned no FCTs in this environment;
    threaded completion is checked against the established one-thread reference instead.
    Existing full-scale drivers use one SST thread; their separate `--jobs` parallelism is unchanged.

## 2026-12-05 — P5.7: quick Datamining maximum increased to 200 ms
- Author/session: Isabel (Codex). Requested a 200 ms quick limit and a rerun, leaving full
  evaluation settings unchanged; no push, PR or merge.
- Changed only the quick Datamining drain from 0.04 to 0.18 s. The arrival window stays
  0.02 s, giving a 200 ms maximum. Full-scale loads, arrival/drain windows and configs are unchanged.
- Evidence:
  - Separate results root `/work/.cache/datamining-200ms-EVKEm5`:
    `python3 experiments/stoprotor/datamining/run.py --quick --stop-on-completion --jobs 1`.
  - All 11 quick configs (tiers 1 and 2) completed all 109 flows, with zero unfinished flows,
    zero switch drops and zero no-route events. Every run ended with `all_flows_completed`.
  - Observed simulation end times: 102.81–127.11 ms, below the 200 ms safeguard.
    Opera ended at 114.21 ms; headline `sum-n1-w1+ha+hb` at 103.35 ms.
  - The formerly unfinished flow is 100 MB, starting at 16.594 ms; its ideal serialization-only
    lower-bound finish is 96.594 ms. The former 60 ms maximum could not accommodate it.
  - Earlier local results remain intact. No full evaluations were launched. Parameter diff
    confirms the full-scale settings are untouched; `git diff --check` passes.

## 2026-12-05 — P5.7: full-run preparation and local source snapshot (no launch)
- Author/session: Isabel (Codex). Explicitly requested the recommended full-run limits,
  six serially prefetched inputs, a fresh results directory, a 24 GiB/five-job launch
  command, and a local commit. Full runs, pushes, PRs and merges are not authorized here.
- Done (D23):
  - Datamining totals 2/2/3 s; Websearch 1.2/1.2/1.4 s; shuffle 200 ms; dense Tier 3 elephants
    1.2 s. Tier 1 elephants remain 600 ms, quick Datamining 200 ms. Arrival windows, seeds,
    classification and whole-dwell behavior are unchanged. The 30 MB Websearch controls
    inherit the common 5% load's 1.2 s cap, with no new per-config timing mechanism.
  - One serial `operasim.published(*paths)` call prefetched the three Datamining and three
    Websearch flow files. Verified every file against its Git blob in reference commit
    `c09861386c21b5f53cfa80e5dacbbe02483d4918`; recorded SHA-256 hashes too. Selected flow
    counts are 4112/3854/4200 (Datamining), 4353/21270/43199 (Websearch).
  - Created a fresh root `/work/local-runs/stoprotor-evaluation-20261205-v1`, with input and
    parameter hashes in `manifest.json`, a no-simulation `run-list.txt`, and a PowerShell
    command in `LAUNCH.md`. The command passes the results variable INTO the container,
    selects Tier 1 only, five jobs and completion termination, and retains the elephant gate.
    It is prepared text, not executed. The source commit is recorded in the local manifest
    after the commit; existing local results/cache artifacts are preserved.
- Validation:
  - Exact proposed launch invocation with `--list` added: 24 GiB cap, 8 VM CPUs, five jobs
    per workload; 45 runs listed (10 elephant, 5 shuffle, 15 Datamining, 15 Websearch).
    No SST setup/simulation is performed by this listing path.
  - Focused completion regression tests: 8 passed in 4.22 s. The previous automated suite
    and bounded desktop benchmark evidence remain above; no C++/Python model changes were
    introduced during launch preparation. `git diff --check` passes.
- Pending: explicit full-run go-ahead. Nothing pushed, no PR opened, nothing merged.

## 2026-12-06 — P5.7: correct post-commit max accounting, preserve sum (D24)
- Author/session: Isabel (Codex). Authorized a separate accounting-fix branch and quick tests;
  NIC boosting, existing results, and whole-dwell behavior remain unchanged. No Tier 2,
  full reevaluations, push, PR, or merge.
- Branch: `phase5/5.7-fix-leftover-accounting`, from `40a6b65`.
- Done:
  - Carry coalesced FIFO flow runs in the internal RLB report, retaining integer flow IDs.
    Mirror assigned prefixes at the master and recompute the exact largest per-queue flow
    remaining after commitments, alongside the existing post-allocation sum/waiting.
  - Handle interleaved runs, partial consumption, empty queues, and the allocator's existing
    zero clamp when indirect grants exhaust a queue. Allocations and NIC dispatch are not changed.
  - Correct the logged max in sum/Opera runs without changing their stopping decisions.
- Evidence (Windows Docker wrapper; new artifacts only):
  - `tests/rotorsim/run.sh`: all C++ unit and SST scenario checks passed. Final accounting
    unit binary also passed after adding the 64-bit identity check, including 100 randomized
    FIFO suffix cases checked against a packet-level oracle.
  - `python3 -m pytest -q --tb=short tests/python`: **187 passed**, 273.20 s. The SST mismatch
    regression covers both metrics with one/two threads. At 0.5 ms both metrics now correctly
    report 988 packets, rather than max retaining the pre-commit 1,069-packet report.
  - Nine isolated diagnostic replays passed; all flows completed and no max > sum remains.
    In all seven non-max cases, FCT/rack CSVs and packet traces match the pre-fix files byte
    for byte; controller/decision fields match except the corrected max diagnostic column.
  - `run_all.py --tier 1 --quick --stop-on-completion --jobs 1`: all 30 cases completed every
    flow; the elephant comparison gate and quick connectivity analysis passed.
  - All 24 quick sum/Opera FCT files match their retained pre-fix counterparts byte for byte;
    all common summary fields except wall time/process memory match. Across all 30 quick
    decision logs, **10,657 rows, zero max > sum violations**.
  - Tier 1 and prior diagnostic result hashes were verified unchanged. Separate artifacts:
    `local-runs/accounting-fix-validation-20261205-v1/` (logs, comparisons, raw replays, quick
    outputs, and report). Existing `.cache`/`local-runs` evaluation outputs were not reused
    as writable destinations. `git diff --check` passes.
- Limits: full max-policy results still describe the old implementation; their reevaluation
  is not in this authorization. Full-scale FIFO-report processing cost is not benchmarked.
  Tier 2 remains unstarted; full-scale acceptance and partner sign-off remain pending.

## 2026-12-06 — P5.7: Tier 2 reporting and preparation (D25)
- Author/session: Isabel (Codex). Authorized plotting fixes, retained diagnostics, preparation
  using existing Opera baselines, and quick tests. No full Tier 2, push, PR, or merge.
- Branch: `phase5/5.7-tier2-preparation`, based on accounting fix `59e312a`.
- Done:
  - Select every configuration present in plots, including all seven Tier 2/Opera series;
    distinguish repeated palette colors with markers/styles, fit legends/labels, and mark
    unfinished cases so completed-flow statistics are visibly censored.
  - Retain `raw/racks_<tag>.csv` and `raw/stdout_<tag>.txt` before workdir cleanup. Add exact
    nullable-integer NIC-expiration/re-relay totals; missing legacy baseline diagnostics stay
    unknown rather than being zero-filled or causing new large counters to be rounded.
  - Share the nominal matrix builder with `python3 -m rotortools.tier2prep`. The preparation
    tool requires a fresh destination and committed source, validates/copies four completed
    Opera baselines with parameter/file hashes and provenance, and plans 24 new cases.
    The normal full-mode resume filter skips those baseline rows; nominal `--list` shows 28.
  - Simulation sources, NIC boosting, rules, seeds, and full/quick parameter YAMLs are unchanged.
- Evidence:
  - Python suite: **193 passed**, 253.67 s. Final reporting/preparation regressions separately:
    **8 passed**, 2.80 s (includes two later checks for exact counters with reused baselines
    and visible incomplete-case labeling). Test fixtures verify preparation without SST,
    refusal of overwrite/incomplete/mismatched baselines, and baseline skipping on resume.
  - Actual Tier 2 **quick** smoke: 28 cases (Opera + six new rules at one small load per
    workload). All retain diagnostic files; summary expiration/re-relay totals equal the
    saved per-rack totals. All four quick Opera FCT files match the prior files byte-for-byte.
  - Twenty-seven cases complete at default quick caps. `sum-n3-nobump+ha+hb` Shuffle reaches
    its 30 ms quick cap at 18,719/19,872 flows. Preserve that result; a separate 24-rack test
    with a 100 ms cap completes all flows at **35.246502 ms**. Full Shuffle stays at 200 ms;
    no parameter file is extended, and censored means are not treated as complete results.
  - Seven-series Datamining and all-bulk plots visually inspected. Final quick plots are
    regenerated with `--replot` only, with unchanged FCT hashes and no SST rerun.
  - Existing local result trees are hash-verified unchanged. Validation artifacts:
    `local-runs/tier2-preparation-checks-20261206-v1/`. Full prepared destination:
    `local-runs/stoprotor-tier2-20261206-v1/`, created from the recorded local commit with
    only copied Opera baseline results, pending-case manifest, and launch instructions.
- Full Tier 2 remains unstarted. Original Opera per-rack diagnostics were not retained and
  cannot be reconstructed by copying; their provenance/absence is recorded explicitly.

## 2026-12-06 — P5.7: Full evaluations, supplemental comparisons, and complete results publication
- Author/session: Isabel (Codex). Full evaluations and supplemental cases were explicitly
  authorized in separate stages. The latest authorization includes report/CSV/plot
  preparation, all retained raw outputs, and consolidation/push of the parent feature
  branch. No PR or merge into main; original local results remain preserved.
- Full executions: 45 original Tier 1, nine corrected max reruns, 24 new Tier 2, six Tier 3,
  and six supplemental cases. Curated data has 81 unique cases (69 StopRotor comparisons);
  copied baseline rows are not additional simulations. Corrected max replaces old max in
  curated summaries while both versions remain available in the raw archive.
- Main findings: sum-w2 improves over sum-w1 at all six mixed-workload loads; Opera remains
  faster on five and Websearch 10% is near parity. Aligned elephants improve by 10.9% with
  one flow/rack and 3.2% with six. Random-rack sum-w1 equals Opera with zero holds. The
  Websearch 30 MB pair is byte-identical with zero holds. Max-w2 Websearch 5% improves mean
  and p99 but shifts a severe individual-flow delay, preserving the mean/tail tradeoff.
- Tier 2 three-held/no-bumping Datamining stops at 2 s with 14 unfinished 1 GB flows; its
  mean is censored. All twelve Tier 3/supplemental cases complete all 122,914 flow instances.
  Their batch takes 124.1 min, peaks at 8.461 GiB, and has no swap/OOM, switch drops,
  no-route events, or RTOs. NIC boosting and whole-dwell behavior were not changed.
- Added `docs/results/stoprotor.md` and `results/stoprotor/evaluation-20261206/`: all run
  metrics, matched comparisons, per-size/hop/connectivity statistics, resource/provenance
  records, and regenerated plots using corrected data. Existing local result bytes are
  archived losslessly with per-file/part/archive checksums, including all retained raw
  outputs, quick checks, and earlier diagnostic evidence.
- Added safe streaming archive verification/restoration and a saved-data publication
  builder. Archive/reporting tests: 15 passed. Verification reads every archived file and
  confirms the original local files remain identical. No new simulations were launched
  for publication; the separately proposed outlier packet replay remains unrun.
- Parent integration target: `phase5/5.7-stop-on-completion`, retaining completion support,
  the accounting correction, and Tier 2 reporting commits by fast-forward. Main is untouched.
  Partner sign-off and published electrical-baseline overlays remain pending for 5.7.

## 2026-12-06 — P7.1–7.3: SeriesRotor menus, selection, SST runs, and direct-wait RotorLB
- Author/session: Godwin (Claude Code). StopRotor code, experiments and results untouched;
  shared RotorLB code only gained two default-off options.
- Added `tools/rotortools/seriesrotor.py`, which provides:
  - menus: M1 shift menu on an equivariant symmetric factorization; M2 Opera + random
    relabelings;
  - demand-capped selection with stacking, c_min, connectivity and fallback rules, plus an
    optional LP objective;
  - hybrid and ideal baselines, metrics and hardware counts.
- Added `tools/rotortools/seriesexp.py` (harness) and `experiments/seriesrotor/{graph,small}/`.
- SST: added `relay_needs_direct` (D28). Below full coverage, an intermediate no longer accepts
  bytes for racks it has no circuit to; without it, 0 of 36 flows finished.
- SST: added `direct_wait` (D29), at Godwin's request. A host keeps back from two-hop what its
  direct circuits starting within W slices can carry.
- Evidence:
  - `tests/python/test_seriesrotor.py` passes (11 tests).
  - The Opera-combination fallback is bit-identical to Opera.
  - The stacked ideal-r6 run: all bytes delivered, 0 drops, 0 no-route.
  - 550 SST runs at r24 and r8: max 144 s, 0.8 GB, 0 drops.
  - Results in `docs/results/seriesrotor.md`, `results/seriesrotor/`.
- Outcome:
  - The 7.1 gate failed: menus give 1.0× hot circuits at ≥ 90% coverage.
  - Menus are 16–128% slower than Opera on hot workloads at r24.
  - ideal-r6 + direct-wait (W = 24–48) is −7% to −12% on hot matchings. hybrid + direct-wait
    (W = 60) is −4% to −11%. Both are 15–45% slower on mispredicted or deranged traffic.
  - Direct-wait on plain Opera at W = 24 is neutral.
- Left over:
  - 7.3: h = 2 variant, gain-vs-r plot.
  - `host-f75` fallback: neither score falls back.
  - 7.4–7.6 wait for Godwin's review at the gate.

## 2026-12-16 — P6.2 Godwin's 8-page report (IEEE two-column)
- Author/session: Godwin (Claude Code), overnight while Godwin was away; written from
  `REPORTPLAN.md`, `NEWPLAN.md`, `docs/results/*.md` and `docs/design/*.md`.
- Added `docs/report/godwin/`: `main.tex`, `refs.bib`, the built `main.pdf` (8 pages including
  figures, references and the appendix of reproduced RotorNet/Opera figures), a self-contained
  `figures/` folder, and `make_figures.py` (plots regenerated in the container from committed
  CSVs; no new simulation).
- New figures: four cropped visualizer screenshots (RotorNet scenarios 2/3, Opera H/F) showing
  the bulk-flow bottlenecks; a StopRotor hold-schedule illustration; waiting-weight and knob
  sweeps and an all-workload summary from Isabel's `comparisons.csv`; a SeriesRotor
  coverage-vs-hot-circuits trade-off and an FCT heatmap.
- Evidence: `pdflatex`/`bibtex` build with no warnings; `pdfinfo` reports 8 pages.
- Left over: Godwin's read-through; Isabel writes her own report. 6.2 stays unticked until both
  reports are final.
