# StopRotor — Project Plan

> **This file is the source of truth for project progress.** Work through the steps
> in order. Each step lists its deliverables and the acceptance criteria that must
> hold before its checkbox is ticked. See `CLAUDE.md` for *how* to work a step
> (branching, commits, PRs, container usage).

**Team:** Godwin Duan (Fedora 45, Podman) · Isabel Song (Windows 11, Docker Desktop)
**Course:** ELEN6488, Fall 2026
**Proposal:** [`docs/papers/StopRotor_Proposal.pdf`](docs/papers/StopRotor_Proposal.pdf)
**Papers:** [`docs/papers/RotorNet.pdf`](docs/papers/RotorNet.pdf) (SIGCOMM '17) ·
[`docs/papers/Opera.pdf`](docs/papers/Opera.pdf) (NSDI '20)

---

## Progress at a glance

| Phase | What | Target date | Status |
|------:|------|-------------|--------|
| 0 | Infrastructure: container, SST, reference sims, tooling | 11/12 | ☑ (0.6 CI is optional) |
| 1 | RotorNet in SST and replication of the paper's results | 11/16 | ☑ (Figs 10, 12 are optional) |
| 2 | RotorNet interactive step-through visualizer | 11/17 | ☑ |
| 3 | Opera in SST and replication of the paper's results | 11/22 | ☑ (Figs 10, 11 are optional) |
| 4 | Opera interactive step-through visualizer | 11/23 | ☑ |
| 5 | StopRotor: four stop policies, evaluated on four workloads | code and small tests ~12/7; full runs before 12/18 | ☐ (5.7 Tiers 1–3, corrected max reruns, and supplemental cases completed; results and complete raw archive recorded; published electrical-baseline overlays and partner sign-off remain pending) |
| 6 | Presentation and paper | 12/7, 12/18 | ☐ |
| 7 | SeriesRotor: two rotors in series, demand-aware Opera (`NEWPLAN.md`) | small-scale results before 12/18 | ☐ (7.1–7.2 done; 7.3 run, gates fired, stopped for review: menus lose to Opera; programmable hot slot + direct-wait RotorLB wins 4–12% on hot matchings; see `docs/results/seriesrotor.md`) |

The proposal's deadlines are: Opera replicated and visualized by **11/23**, StopRotor
steps 1–2 by **11/30**, step 3 and the presentation by **12/7**, and step 4 (optional)
plus the paper by **12/18**. The schedule is tight, so every replication phase has a
**core** figure set (required) and a **stretch** set (do these only if ahead of schedule).

---

## Guiding architecture decisions

These choices hold across phases. Changing one needs a note in `docs/decisions.md`.

1. **One SST element library (`rotorsim`) serves all three networks.** RotorNet, Opera,
   and StopRotor are *configurations* of the same components, selected by parameters
   such as `schedule=rotornet|opera`, `bulk=direct|rotorlb`, `lowlat=none|expander`, and
   `stop=NoStop|LeftoverStop` (the four Phase 5 policies are `LeftoverStop` settings).
   StopRotor then only adds behavior; it doesn't
   need a rewrite. This follows the proposal's simulation framework section.
2. **Components** (per the proposal):
   - `rotorsim.Rack`: one combined component per rack containing host traffic
     generation, ToR buffering (local `L` and non-local `N` queues, priority queues),
     forwarding, RotorLB, and low-latency routing.
   - `rotorsim.RotorSwitch`: a bufferless circuit switch. It has `N_R` ports and a
     matching schedule, and its state is one of `ACTIVE | RECONFIGURING | STOPPED`. A
     packet that arrives on port *i* goes out on port `matching[i]`. If the switch is not
     `ACTIVE`, the packet is dropped and counted (a drop is a bug signal).
   - `rotorsim.RotorController` (added in Phase 5): keeps the global rotor-state map
     and handles stop/resume requests. Design `RotorSwitch` now so that its schedule can
     be paused externally later, even though nothing pauses it yet.
3. **Two fidelity modes in the same code.**
   - *Fluid/chunk mode*: each circuit moves `rate × usable_slot_time` bytes per slot as a
     single event. This matches RotorNet's fluid-flow and flow-level simulators and keeps
     256-rack runs cheap.
   - *Packet mode*: MTU packets with link rate, propagation delay, and finite queues.
     Opera needs this for low-latency traffic and NDP.
4. **Topologies and schedules are generated in Python** (`tools/`) and passed to the
   SST config as files. For Opera, we also **import the authors' exact topology file**
   (`opera-sim/topologies/dynexp_N=108_k=12_1path.txt`) so that our topology and theirs
   are identical.
5. **Ground truth for cross-checking:** the authors' htsim simulator,
   [`TritonNetworking/opera-sim`](https://github.com/TritonNetworking/opera-sim) (BSD-3, commit
   `c09861386c21b5f53cfa80e5dacbbe02483d4918`), is built inside the same container. It has
   one directory per paper figure (Fig 1, 7, 8, 9, 10) and simulators for the 3:1 Clos and
   the u=7 expander. **Electrical baselines (folded Clos, expander) come from opera-sim
   runs.** We don't reimplement them in SST unless time allows.
   For RotorNet, the authors' Matlab fluid model,
   [`TritonNetworking/rotornet`](https://github.com/TritonNetworking/rotornet) (BSD-3, commit
   `1ac89e5050181a080ce89e3a78adb3566cb42c58`), runs unmodified under GNU Octave in the
   container. **Its `RotorLB.m` is the reference that our SST RotorLB must match** on
   identical matchings and demands (steps 0.5, 1.4, 1.6).
6. **Everything runs in a container.** That includes SST, opera-sim, Python analysis,
   tests, and the visualizer server, so the Fedora+Podman and Windows+Docker Desktop
   setups behave the same. No host-side Python is required. If any host-side Python is
   ever added, it must use `.venv/` in the project root.
7. **Every simulation can emit a trace** (`trace=1`) in the format given in
   `docs/trace-format.md`. The visualizers consume only this trace, so they work for any
   network mode, including StopRotor.
8. **Results are reproducible from one command per figure:**
   `experiments/<network>/<figure>/run.py` writes summary CSVs and PNGs to
   `results/<network>/<figure>/`. Summaries and plots are committed. Raw outputs larger
   than about 5 MB are not committed (they are gitignored).

### Proposed repository layout

```
docker/Dockerfile            # Ubuntu 24.04 + SST-core 16.0.0 (+elements opt.) + opera-sim + Python
scripts/dev.sh, dev.ps1      # wrappers around podman/docker run: build | shell | test | run <cmd>
sst/rotorsim/                # C++ SST element library (components, events, Makefile)
configs/                     # SST Python configs: rotornet/, opera/, stoprotor/
tools/rotortools/            # Python package: topology/schedule gen, workloads, trace merge, analysis
experiments/                 # one directory per reproduced figure, each with run.py + params.yaml
results/                     # committed summaries + plots (raw outputs gitignored)
viz/                         # static HTML/JS step-through visualizer (no build step)
tests/                       # pytest (Python) + SST regression configs with expected outputs
docs/                        # design notes, decisions, deviations, trace format, results reports, progress log
docs/papers/                 # the PDFs
```

---

## Reference parameters (taken from the papers; use these values exactly)

### RotorNet (SIGCOMM '17)
| Quantity | Value | Source |
|---|---|---|
| Matchings needed | `N_R − 1` (a 1-factorization of K_{N_R}) | §3.1, Fig 4 |
| Matchings per switch | `N_m = ⌈(N_R − 1)/N_sw⌉` | §4.1.2 |
| Matching fill factor | `(N_R − 1)/(N_m · N_sw)` (upper bound on throughput) | §7.2 |
| Fig 8a | `N_R = 16`, `N_m = 4` (so `N_sw = 4`, fill = 0.9375) | Fig 8a |
| Fig 8b/c, 9, 11, 12 | `N_R = 256`, `N_m = 8` (so `N_sw = 32`) | Figs 8b, 9, 11, 12 |
| Fig 11 link/timing | 100 Gb/s, 20 µs reconfiguration, 90% duty cycle (so slot = 200 µs) | Fig 11 |
| Fig 10 | k=4 fat-tree-equivalent: 16 hosts, 10 Gb/s, all-to-all cross-rack, 10 flows × 200 KB per host pair (2,240 flows total), with "fair" and "greedy" allocation | §7.4 |
| Traffic density | Fraction of rack pairs that have a heavy (line-rate) flow. Binary demand matrix, 100 random matrices per density | §7.1.1 |
| Delivery bound | Two-hop subflows are delivered within `N_m + 1` slots | §7.3 |
| RotorLB worked example | Fig 5: R1 accepts 0.25 units for R3 and 0.75 units for R4 from R2 | §5.2 |
| Baseline | Ideal packet switch (an LP for maximum throughput); ideal 3:1 fat tree = 1/3 of that | §7.1 |

### Opera (NSDI '20)
| Quantity | Value | Source |
|---|---|---|
| Size | 648 hosts, 108 racks, k = 12-port ToRs, 6 hosts/rack, u = 6 uplinks/circuit switches | §4, §5 |
| Matchings | The N×N all-ones matrix is factored into N = 108 disjoint symmetric matchings. N/u = 18 matchings per switch, in random order | §3.3 |
| Slice | ε = 90 µs (worst-case end-to-end delay) + r = 10 µs (reconfiguration) = **100 µs** | §4.1 |
| Reconfigurations | Offset: one switch reconfigures per slice. Each switch holds a matching for 6 slices = 600 µs (98% duty cycle) | §3.1.1, §4.1 |
| Cycle time | 108 slices = **10.8 ms** | §4.1 |
| Links | 10 Gb/s, 1500 B MTU, 500 ns propagation per ToR-to-ToR hop | §5 |
| Queues | 12 KB data queue + an equal-size header queue per port (NDP). Low-latency traffic has priority over bulk | §4.1, §4.2.1 |
| Bulk/low-latency threshold | Flows **≥ 15 MB** are bulk (direct paths, RotorLB). Flows < 15 MB are low-latency (expander paths, NDP) | §5.1 |
| Low-latency routing | Packets sent in a slice never use the circuit that reconfigures in that slice | §4.1 |
| Bulk transport | RotorLB extended for offset reconfiguration, plus NACKs for bulk packets dropped behind priority bursts | §4.2.2 |
| Baselines | 3:1 folded Clos (648 hosts) and u = 7 static expander (650 hosts), both with NDP; plus hybrid and non-hybrid RotorNet | §5 |
| Workloads | Datamining, Websearch, FB Hadoop flow-size CDFs (in opera-sim `Figure1_traffic/`). Poisson arrivals. Load is relative to aggregate host-link bandwidth | §5.1 |

---

## Phase 0 — Infrastructure

### ☑ 0.1 Repo scaffolding and collaboration conventions
- **Deliverables:** `PLAN.md`, `CLAUDE.md`, `README.md`, `.gitignore`,
  `.gitattributes` (LF line endings so Windows checkouts don't break shell scripts),
  `docs/progress-log.md`, `docs/decisions.md`, `docs/deviations.md`,
  and the papers in `docs/papers/`.
- **Accept when:** the files are merged into `main` and the partner can read the plan on GitHub.

### ☑ 0.2 Container image with SST
- **Deliverables:** `docker/Dockerfile` with these contents: Ubuntu 24.04, a build of
  **sst-core v16.0.0** from source (pinned tag), and optionally `sst-elements` v16.0.0
  behind a build arg, defaulting to off to keep builds short. Also `scripts/dev.sh` /
  `scripts/dev.ps1`, which wrap `podman run` / `docker run` (no compose; see D4).
  - Bind-mount the repo at `/work`, using the `:z` volume option so that SELinux on
    Fedora allows access. `dev.sh` adds it only when SELinux is on.
  - Run as a non-root user that matches the host UID on Linux, so Podman/Docker don't
    leave root-owned files behind.
  - The commands must work with **both** rootless Podman (Fedora) and Docker Desktop
    (Windows).
- **Accept when:** `sst --version` prints 16.0.0 inside the container on Fedora/Podman
  **and** a trivial "hello" custom element builds, loads, and runs (`scripts/dev.sh test`).
  Elements are loaded with `sst --add-lib-path`, not `sst-register`.
- ☐ **Follow-up (Isabel):** on Windows 11 with Docker Desktop, run `.\scripts\dev.ps1 build`
  and `.\scripts\dev.ps1 test`, then record the result in the progress log. This doesn't
  block P0.3.

### ☑ 0.3 Reference simulator (opera-sim / htsim) in the container
- **Deliverables:** the Dockerfile clones opera-sim at the pinned commit and builds
  `src/opera`, `src/clos`, and `src/expander`. The repo targets g++-7, so add any compiler
  flags or patches needed for a modern g++ and record them in `docs/deviations.md`.
  *(Moved to 3.6: reimplementing the Matlab plotting in Python. It needs P0.4's matplotlib
  and is only used when reproducing figures.)*
- **Accept when:** one short opera-sim Opera run and one Clos run (small load, short
  duration) complete in the container and produce FCT output.
- **Done:** `tests/opera_sim/run.sh` passes (3 tiny flows complete on Opera, the 3:1 Clos,
  and the u=7 expander). `tests/opera_sim/check_published.sh` shows the 3:1 Clos
  reproducing the published Fig 7 FCTs exactly (202/202 flows). Opera matches only 4/12,
  because of the topology file; see deviation #4.

### ☑ 0.4 Python tooling, workloads, and tests
- **Deliverables:** the `tools/rotortools` package (installed in the image), with numpy,
  scipy, pandas, matplotlib, networkx, and pytest. Also add a workload module that
  loads the Datamining, Websearch, and FB Hadoop CDFs from opera-sim and samples flow
  sizes and Poisson arrivals at a target load.
- **Accept when:** `scripts/dev.sh test` runs pytest in the container and passes, and a
  test confirms that the sampled flow-size CDFs match the source CDFs (KS distance < 0.01).

### ☑ 0.5 RotorNet reference model (authors' Matlab RotorLB under Octave)
- **Deliverables:**
  - The image adds GNU Octave and the authors' `rotornet` repo at its pinned commit.
  - `tools/rotornet_ref/`, our Octave drivers. They call the authors' `RotorLB.m`
    unmodified, using the authors' 16-rack "crossover" matchings. The authors' own
    drivers need Matlab's Parallel Toolbox, which Octave doesn't have.
  - `tests/rotornet_ref/run.sh`, which is part of `tests/run_all.sh`.
- **Accept when:** their RotorLB runs on tiny 16-rack demands in the container, and:
  - the matchings cover each pair once;
  - uniform demand gives exactly the 0.9375 fill factor;
  - permutation demand averages about 0.5 (the paper's worst case).
- **Done:** all three hold. Runtime is under 1 s.

### ☐ 0.6 (Stretch) CI and a prebuilt image
- A GitHub Actions workflow that builds the image, runs the tests, and pushes the image
  to GHCR, so that the partner can `pull` instead of building SST.

---

## Phase 1 — RotorNet in SST

### ☑ 1.1 Design note and element-library skeleton
- **Deliverables:** `docs/design/rotorsim.md`, covering components, ports, event types,
  parameters, the fluid and packet modes, time base, statistics, and trace output. Also
  `sst/rotorsim/` with `Rack` and `RotorSwitch` stubs that build and register.
- **Accept when:** the design note is reviewed by a human (the PR is approved), and a
  2-rack, 1-switch SST config runs to completion.
- **Status:** done. Godwin approved the design on 2026-11-10 (D9). The 2-rack, 1-switch run passes
  (`tests/rotorsim/run.sh`), along with 4-rack, staggered-switch, and invalid-schedule
  cases.

### ☑ 1.2 RotorNet matching and schedule generator
- **Deliverables:** `rotortools.topology.rotornet(N_R, N_sw)`, which produces `N_R − 1`
  disjoint symmetric matchings (1-factorization, circle method) distributed over `N_sw`
  switches, and computes the fill factor. Also add `rotornet_crossover16()`, which
  reproduces the authors' 16-rack matchings exactly
  (`tools/rotornet_ref/rotornet_matchings16.m`), so that SST and the reference can run on
  identical schedules.
- **Accept when:** pytest verifies that the matchings are perfect, symmetric, and
  pairwise disjoint, and that their union covers every rack pair exactly once. The fill
  factor must be 0.9375 for (16, 4) and 255/256 for (256, 32).

### ☑ 1.3 Rotor switching and one-hop direct forwarding (fluid mode)
- **Deliverables:** a `RotorSwitch` that cycles its matchings with a reconfiguration
  gap, and a `Rack` that does one-hop direct forwarding from per-destination queues.
- **Accept when:** with uniform all-to-all demand, the measured throughput equals
  `fill factor × duty cycle` within 1%. With a single permutation demand, throughput
  is about `1/(N_R−1)` of the uniform case, which is the one-hop weakness the paper
  describes.

### ☑ 1.4 RotorLB (two-hop indirection with offer and accept)
- **Deliverables:** Algorithm 1 phases 1–3 in `Rack`: priority order (stored non-local,
  then local direct, then new indirect), offer and accept exchange through the circuit,
  fair-share allocation, and the accept limit that bounds delivery to `N_m + 1` slots.
- **Accept when:**
  - a unit test reproduces the **paper's Fig 5 worked example exactly**;
  - delivery time never exceeds `N_m + 1` slots in randomized runs (assert plus test);
  - byte conservation holds (injected = delivered + queued);
  - **SST RotorLB matches the authors' `RotorLB.m` (step 0.5) per cycle within 1%**.
    Use the crossover-16 matchings and identical demand matrices: uniform, permutation,
    and random binary matrices at several densities. Add this as a regression test.

### ☑ 1.5 Trace output for the visualizer
- **Deliverables:** `docs/trace-format.md` (versioned JSON schema) and `trace=1` support
  in the components (per-component JSONL output, merged into a slot-indexed
  `trace.json` by `rotortools.trace`).
- **Per-slot contents:**
  - each rotor's state and current matching;
  - each rack's `L`/`N` queue occupancy per destination;
  - bytes sent on each circuit, split into direct, second-hop, and new-indirect;
  - RotorLB offer and accept values;
  - flow arrivals and completions.
- **Design for later phases:** leave room for Opera slices, packet hops, and the
  `STOPPED` rotor state.
- **Accept when:** an 8-rack trace validates against the schema.

### ☑ 1.6 RotorNet replication experiments
- **Core:**
  - **Fig 8a:** throughput relative to an ideal packet switch versus traffic density for
    N_R = 16, N_m = 4. Plot one-hop, RotorLB, and the 3:1 fat tree. Compute the LP upper
    bound with `scipy.optimize.linprog`.
  - **Fig 9:** two-hop subflow delivery time is at most `N_m + 1` (N_R = 256, N_m = 8), as
    a scatter versus density plus a CDF at density 0.2.
  - **Fig 11:** per-rack buffer versus density (100 Gb/s, 20 µs, 90% duty). The peak
    should be about 400 MB near density 0.02.
- **Stretch:**
  - **Fig 8b/c:** 256 racks with synthetic traffic. The commercial-trace points are
    skipped because the traffic heatmaps aren't published as data.
  - **Fig 12:** responsiveness, measured as convergence within 2 cycles after a
    pattern change.
  - **Fig 10:** FCT CDF for fair versus greedy allocation. The fat-tree curve comes from
    opera-sim's Clos if feasible.
- **Deliverables:** `experiments/rotornet/fig*/`, `results/rotornet/`, and
  `docs/results/rotornet.md`, which shows the paper figure next to ours, lists the
  quantitative differences, and explains them.
- **Accept when:** every core figure reproduces the paper's trend and key numbers within a
  stated tolerance, *or* the discrepancy is explained in `docs/deviations.md`.

---

## Phase 2 — RotorNet interactive visualizer

### ☑ 2.1 Step-through visualizer app
- **Tech:** a static HTML, JS, and SVG app in `viz/`. It has no build step and no CDN;
  any library is vendored into the repo. It is served by a `dev.sh viz` / `dev.ps1 viz` command at
  `http://localhost:8080`, and it can also open a trace through a file picker, which
  works from `file://` without a server.
- **Features:**
  - **Racks and rotors:** racks are placed on a circle and rotor switches drawn as
    columns (as in RotorNet Fig 4b). Each rotor's current matching is drawn as colored
    edges.
  - **Time controls:** slot counter, simulation time, ⏮ ◀ ▶ ⏭, play/pause with speed
    control, and jump-to-slot.
  - **Rack detail:** select a rack to see its `L` and `N` queues as per-destination bars
    (as in RotorNet Fig 5).
  - **Traffic overlays:** animated arrows for direct, second-hop, and new-indirect bytes,
    in three distinct colors.
  - **RotorLB panel:** offers, accepts, and capacity for the selected connected pair.
  - **Charts:** a timeline of aggregate throughput and total buffered bytes, plus
    per-flow progress.
- **Accept when:** stepping forward and back through an 8-rack trace is deterministic, and
  the displayed numbers match `trace.json`.

### ☑ 2.2 Teaching scenarios
- **Deliverables:** `viz/scenarios/rotornet/`, with ready-made traces and a one-paragraph
  "what to watch for" note for each:
  1. 8 racks, uniform traffic (one-hop is optimal);
  2. 8 racks, a single permutation (shows why RotorLB indirects);
  3. the Fig 5 worked example, replayed slot by slot;
  4. a single elephant flow plus background traffic (shows the delivery bound).
- **Accept when:** a human has stepped through each scenario and signed off in the PR.
- **Status:** implemented; signed off by Godwin on 2026-11-11. There are six scenarios, generated by
  `python3 -m rotortools.scenarios`, with guide panels and tour buttons. The facts quoted in
  each guide are asserted at generation, and the committed files are checked against the
  current code (`tests/python/test_scenarios.py`). The simulator gained an initial
  stored-traffic option (`stored_file`) to replay the paper's Fig 5.

### ☑ 2.3 Usage docs
- `docs/visualizer.md` gives instructions for Fedora and Windows, explains how to
  generate a new trace from any config, and includes screenshots.

---

## Phase 3 — Opera in SST

### ☑ 3.1 Opera topology and slice schedule
- **Deliverables:** `rotortools.topology.opera(N, u, seed)`. It does a random symmetric
  factorization of the N×N all-ones matrix into N matchings, assigns N/u matchings to
  each switch, randomizes their order, and builds the offset slice schedule. It also
  needs an **importer for opera-sim's topology file** and per-slice expander checks.
- **Accept when:**
  - every slice (u − 1 active switches) is connected;
  - every rack pair is directly connected at least once per cycle;
  - cycle time is 10.8 ms for the 108/6 config;
  - **Fig 4** (path-length CDF of Opera versus u = 7 expander versus 3:1 Clos) is
    reproduced from both our topology and the imported one.

### ☑ 3.2 Packet mode
- **Deliverables:** links with 10 Gb/s rate and 500 ns delay, MTU packets, per-port
  12 KB queues plus header queues, strict priority for low-latency over bulk, and
  slice-aware routing tables. The tables hold, per slice, shortest paths that never use
  the switch reconfiguring in that slice (1 path, to match `1path.txt`).
- **Accept when:**
  - a single low-latency packet's measured latency equals the hop count × (serialization
    + propagation) analytic value;
  - no packet is ever forwarded into a non-`ACTIVE` rotor.

### ☑ 3.3 Low-latency transport (NDP) — highest-risk step
*Status: done. Deviation #12 accepted by Godwin on 2026-11-11 (keep 12 KB header queues; the RTO recovers lost control packets in a synchronized all-to-all).*

- **Deliverables:** an NDP implementation in `Rack`/host logic:
  - receiver-driven PULL pacing;
  - packet trimming to headers when a queue is full;
  - NACK and retransmit;
  - a first window of 1 BDP.
  Port the logic from opera-sim's `src/opera` NDP code to stay faithful.
- **Fallback:** if NDP isn't stable by about 11/19, switch to a simplified
  receiver-paced transport and record that in `docs/deviations.md`. That decision is for
  the humans to make; flag it in the PR.
- **Accept when:**
  - in a static all-to-all incast test, all bytes are delivered with zero RTO-style
    stalls;
  - FCT for single small flows matches the analytic minimum.

### ☑ 3.4 Bulk transport and flow classification
*Status: done (merged 2026-11-11 at Godwin's request). Godwin has not reviewed it yet; see [`docs/review-queue.md`](docs/review-queue.md).*

- **Deliverables:**
  - RotorLB extended for offset reconfiguration (per-switch slots);
  - host-side holding of bulk data until the ToR polls during a direct slot;
  - bulk NACK/retransmit;
  - the 15 MB classifier as a parameter;
  - application tagging, so the shuffle workload can force bulk.
- **Accept when:**
  - byte conservation holds;
  - a lone 100 MB flow achieves at least 90% of line rate over its direct slots;
  - the non-hybrid RotorNet mode (all traffic as bulk, simultaneous reconfiguration)
    runs.

### ☑ 3.5 Cross-validation against opera-sim
*Merged 2026-11-11 before Godwin's review; see [`docs/review-queue.md`](docs/review-queue.md).*

- Run identical small configurations (the same topology file, workload seed, and
  load) in SST and in opera-sim, and compare FCT distributions.
- **Accept when:** median and p99 FCT agree within ~20% per flow-size bucket, or the
  gaps are explained.

### ☑ 3.6 Opera replication experiments
- **Core:**
  - **Fig 4:** done in 3.1.
  - **Fig 7:** Datamining FCT versus flow size at loads of 1, 10, 25, 30, and 40% for
    Opera. Baseline Clos and expander curves come from opera-sim.
  - **Fig 8:** 100 KB all-to-all shuffle, throughput over time. The p99 FCT should be
    about 60 ms for Opera versus about 223–227 ms for the baselines.
  - **Fig 9:** Websearch FCT at loads of 1–25%. Opera should saturate at about 10%.
- **Stretch:**
  - **Fig 10:** mixed Websearch and shuffle traffic, throughput versus Websearch load.
  - **Fig 11:** fault tolerance (graph analysis only, for link, ToR, and switch failures).
  - Non-hybrid and hybrid RotorNet curves for Figs 7c and 9c.
- **Deliverables:** `experiments/opera/fig*/`, `results/opera/`, and
  `docs/results/opera.md`.
  Also port opera-sim's Matlab post-processing and plotting (`process_FCT_and_UTIL.m`,
  `plotter.m`) to Python, so that opera-sim baseline runs can be plotted (moved here from 0.3).
- **Accept when:** the core figures match the paper's trends and headline numbers, or
  the differences are explained.
- **Note on runtime:** 648-host packet-level runs can take hours. Start with short
  durations, use SST multithreading (`-n`), and record wall-clock times in the results
  doc.
- **Done (2026-11-11):** Figs 7, 8, 9 at full scale (648 hosts) from the authors' own flow
  files, topology file and timing; baselines and the authors' Opera curve from their published
  outputs (D15); `plotter.m` statistics ported (`rotortools.fctstats`). Fig 8: p99 64.3 ms vs
  the published 64.4 ms (baselines 223–227 ms). Fig 7: low-latency flows match the published runs
  per flow within 2% up to 40% load, with bulk equal to opera-sim built from the pinned
  commit (whose published files differ). Fig 9: trend reproduced; 1.2–1.7× gap at 5–10% traced to
  the unpublished 5-path topology. Arrival windows instead of 10 s (deviation #14). Wall
  times are in `docs/results/opera.md` (single-threaded SST was enough: ≤ 1 h, ≤ 3.8 GB per
  figure). Stretch items not done.

---

## Phase 4 — Opera interactive visualizer

### ☑ 4.1 Extend the visualizer for Opera
- **Time:** time advances by **slice** (fine-grained enough to show packets in flight),
  and the slice/cycle position is shown.
- **Rotors:** the reconfiguring switch in each slice is highlighted, with the expander
  formed by the u − 1 active switches.
- **Path tool:** pick a source and destination to show the current shortest expander
  path, and the slice in which they will next be directly connected.
- **Low-latency packets:** animated multi-hop paths, with NDP trims and NACKs marked.
- **Bulk traffic:** waiting and then direct sends via RotorLB.
- **Rack detail:** priority queues (low-latency, bulk, header).
- **Charts:** per-flow FCT shown as flows complete, with the 15 MB classifier decision
  displayed.
- **Accept when:** the Phase 2 checks pass on Opera traces, and RotorNet traces still
  render.
- **Progress (2026-11-11), stage A of 2 (D16):** slice stepping, the reconfiguring switch,
  the expander, the path tool (current path plus the next direct circuit), and a path-length
  timeline, from schedule-only traces (`rotortools.trace --opera` / `--opera-sim`).
- **Progress (2026-11-11), stage B (D17):** packet tracing in SST (`configs/opera/packet.py
  --trace 1`) and `rotortools.trace.make_opera_packet_trace`. The viewer shows low-latency
  hops, trimmed headers and control packets (NACKs marked), trim badges, bulk via RotorLB
  (direct / indirect / second hop), per-class rack queues and ToR port classes, queued bytes,
  and an FCT chart with the 15 MB cutoff and the classifier decision (size or tag). Scenario
  Opera D. Added at Godwin's request: a network key, per-slice connectivity (Opera C), a
  RotorNet connections-only view (scenarios 7 and 8), and a "show traffic" toggle.
  **Signed off by Godwin 2026-11-11.**

### ☑ 4.2 Opera teaching scenarios
1. **Opera paper Fig 5:** 8 ToRs, 4 switches, 2 matchings each, with the red indirect
   path and the blue direct path from rack 1 to rack 8;
2. a mix of a small flow and a large flow from the same source (indirect versus wait);
3. a slice in which a packet's path avoids the reconfiguring switch;
4. a short 108-rack trace.
- **Accept when:** a human signs off.
- **Progress (2026-11-11):** scenarios Opera E (Fig 5, schedule; deviation #17), F (100 KB and
  20 MB from one host: expander now vs circuits only), G (packets go 4 hops around the
  reconfiguring switch that holds their direct circuit), and H (16 slices of packets on the
  authors' 108 racks). Every claim in their guides is computed and asserted. Also the learning
  guide `docs/learn-rotornet-opera.md`.
  **Signed off by Godwin 2026-11-11.**

---

## Phase 5 — StopRotor

> **Scope set by Godwin on 2026-12-04.** It replaces the earlier outline built from the
> proposal's steps. StopRotor is studied as four stop policies, all settings of one policy
> class.
>
> **Who does what:**
> - **Godwin's laptop (Claude Code):** writes the code for 5.1–5.6 and runs only small-scale
>   verification tests.
> - **Isabel's desktop:** runs the full-scale evaluation (5.7).
>
> **Order of work:**
> - **5.1–5.5 are coded together, in one branch and PR, once Godwin gives the go-ahead.** This
>   departs from the usual one-step-at-a-time rule, at Godwin's request. Each step still gets
>   its own commits and its own acceptance evidence.
> - **No full-scale run starts before Godwin gives a second go-ahead.**

### Phase 5 design (D18)

> **As implemented (D19, `docs/design/stoprotor.md`, 2026-12-04).** Three departures from the
> wording below:
> - A stop is a **hold of one whole dwell**, renewed at each boundary while the policy says so.
>   A switch therefore resumes at the first boundary after it stops being chosen (at most one
>   dwell after its traffic finishes), and its timeline shifts by whole dwells. This keeps
>   one reconfiguration per slice.
> - The controller lives in **`RlbMaster`** and the policies are its parameters
>   (`stop_policy = none | script | leftover`), not a `RotorController` component with a
>   `stop` SubComponent.
> - With bumping on, the bumped switch rotates at its own next boundary, so for less than one
>   dwell **n + 1** switches can be held. Only one bump is in progress at a time.

- **Stop granularity:** a whole switch. All circuits of its current matching stay up (about
  54 rack pairs at 108 racks), and the switch keeps that matching.
- **Resume (D9):** the switch carries on from where it stopped. It finishes its dwell and then
  takes its next matching, so its offset shifts by the stop duration.
- **Decisions are made one slice ahead.** The controller decides at the start of slice k
  whether each switch due to reconfigure at the end of slice k stops or rotates. The decision
  reaches every rack after `ctrl_latency_ns`. The default is 10 µs, which is less than
  ε = 90 µs (Opera §4.1), so no rack ever routes a packet on a stale map.
- **Idealized controller (deviation):** the controller reads the global bulk queue state
  directly, as `RlbMaster` already does (D14). The cost of collecting that state isn't
  modeled.
- **Routing during a stop:** each rack recomputes its routes from the live map, using BFS
  with the same tie-breaking as the route files (D12), whenever the map changes. While no
  switch has ever stopped, the static route files are used. So `stop` = `NoStop` stays
  bit-identical to Opera.
- **What counts as traffic:** bulk traffic only. That means RotorLB bytes queued for a
  circuit: direct (local) bytes from rack i for rack j, plus relayed (nonlocal) bytes held at
  i for j, in both directions. Low-latency traffic already avoids reconfiguring switches and
  isn't counted. *(Flagged for review.)*
- **Bumping is an option, `preempt` = `on | off`** (Godwin, 2026-12-04). Both settings are
  evaluated.
  - **`on`:** at each decision point, the candidates are the switches already stopped plus
    the switches due to rotate. The top n by score stay stopped or stop, and the rest rotate.
    A stopped switch that drops out of the top n resumes at that boundary.
  - **`off`:** a stopped switch is held until its leftover traffic reaches 0. Only free stop
    slots are contested, among the switches due to rotate.
  - In both settings, a stopped switch resumes when its leftover traffic reaches 0.
- **Low-latency use of stopped circuits, `stopped_lowlat` = `share | exclude`:**
  - **`share`** (default, as in Opera): a stopped circuit stays in the low-latency routing
    graph, and low-latency packets keep priority over bulk on it.
  - **`exclude`:** a stopped switch's circuits are reserved for bulk and removed from the
    routing graph, so low-latency paths get longer as n grows. *(Flagged for review.)*

### Definitions (per switch s, at a decision point)

- **leftover_sum(s):** the remaining bytes of every unfinished bulk flow queued on any circuit
  of s's current matching. *Remaining* bytes, not original flow sizes. *(Flagged for review.)*
- **leftover_max(s):** the remaining bytes of the largest single unfinished bulk flow on any
  circuit of s.
- **waiting(s):** the bulk bytes queued for the rack pairs that s's **next** matching would
  connect. This is the traffic a stop delays. Parameter `wait_lookahead` = number of next
  matchings counted (default 1).
- **A switch needs to stop** when it is due to rotate and its leftover traffic is > 0.

All four policies are one `stop` SubComponent, `rotorsim.LeftoverStop`, on `RotorController`
(as implemented: parameters of `RlbMaster`, D19), with these parameters:
- `metric` = `sum | max`;
- `max_stopped` = n;
- `min_leftover` = X;
- `wait_weight` = w;
- `wait_lookahead`;
- `preempt` (`on | off`).

A switch passes when leftover ≥ X and leftover ≥ w · waiting. Passing switches are ranked by
leftover − w · waiting, and the top n stop. RotorNet and Opera use `NoStop`.

### ☑ 5.1 RotorController and stop machinery
- **Deliverables:**
  - `rotorsim.RotorController` component:
    - keeps the live rotor map: matching index, state (`ACTIVE`, `RECONFIGURING` or
      `STOPPED`), and epoch offset per switch;
    - runs the one-slice-ahead decision loop;
    - sends stop/resume to the `RotorSwitch`es and map updates to the racks with
      `ctrl_latency_ns`;
    - has a `stop` slot (`NoStop`, plus a scripted `ScriptedStop` for tests).
  - `RotorSwitch` honors `STOPPED` and shifts its epoch on resume.
  - `RlbMaster`:
    - extends circuit deadlines while a switch is stopped;
    - exposes per-circuit leftover traffic (sum and largest flow) and per-pair queued bytes
      to the controller.
  - `Rack` routes from the live map, and never sends over any switch that is reconfiguring.
  - Trace: the `STOPPED` state and stop/resume events, a trace schema version bump, and
    `docs/trace-format.md`.
  - Per-run stop statistics:
    - number of stops and their durations;
    - the fraction of time with k switches stopped;
    - per slice, the number of switches reconfiguring at once.
- **Accept when:**
  - with `NoStop`, every existing test passes and Opera FCTs are identical to before;
  - a scripted stop of switch s from t1 to t2 (24 racks, u = 6) shows:
    - s's circuits stay up and its matching is unchanged;
    - after resume, s's offset has shifted by t2 − t1;
    - byte conservation holds;
    - 0 packets use a reconfiguring switch;
    - 0 drops caused by a stale map.
- **Done (2026-12-04, D19):** all five criteria met (`test_scripted_stop_holds_and_shifts_by_whole_dwells`,
  `test_nostop_identical_and_live_routing_matches_route_files`). The shift is a whole number of
  dwells. Not done: emitting `STOPPED` in traces. **Proposed:** move it to 5.8, the only
  consumer.

### ☐ 5.2 Policy 1: naive single stop (`max_stopped = 1`, X = 0, w = 0), both metrics
- Any switch that still has bulk traffic when it is due to rotate is a candidate. If several
  are candidates, including one already stopped, only the one with the greatest leftover
  traffic stops. Run each scenario with `metric = sum` and with `metric = max`.
- **Accept when:**
  - **8 racks, 4 switches, one 20 MB flow:** the switch carrying it stops at its boundary,
    resumes when the flow finishes, and the flow's FCT is lower than under Opera;
  - **hand-built demand where the two metrics disagree** (switch A has many medium flows,
    switch B has one large one): `sum` stops A and `max` stops B;
  - never more than 1 switch is stopped at once.
- **Status (2026-12-04): not met.** The holds, both metrics and the 1-switch cap work
  (`test_naive_single_stop_8_racks`, unit tests). But the 20 MB flow's FCT is **higher** than
  under Opera: 24.9 ms (`sum`) and 24.5 ms (`max`) against 21.4 ms. With bumping on, up to 2
  switches are held for less than a dwell. See `docs/design/stoprotor.md` §6 for why, and the
  PR for options.

### ☑ 5.3 Policy 2: up to n stopped, top n by leftover traffic; connectivity accounting
- `max_stopped` = n. By default n ≤ u − 3, so at least 3 switches keep rotating (proposal).
  A flag allows larger n, so connectivity can be studied up to n = u − 1.
- **Connectivity: multi-hop path length as a function of n** (Godwin, 2026-12-04: "I want
  to be able to see the average number of hops it takes to go from one point to another as a
  function of how many rotors n stop").
  - **Headline metric:** the mean shortest-path hop count over all rack pairs in the live
    low-latency routing graph.
    - Also reported: the hop-count distribution, the maximum, the rack pairs with no path,
      and isolated racks.
    - Plotted against the number of stopped switches n.
  - **In the simulator:**
    - Every slice, the mean hop count of that slice's live graph is logged, keyed by how many
      switches are stopped and how many are reconfiguring.
    - The hops actually taken by low-latency packets are logged with the same keys, giving
      the mean and distribution of hops taken by real traffic as a function of n.
  - **Standalone graph analysis** (no SST, like Opera Fig 11, `experiments/stoprotor/
    connectivity/`): the 108-rack topology with n = 0 to 5 stopped switches, at every slice
    position. Covers random and worst-case sets of stopped switches, both `stopped_lowlat`
    settings, and 1 or 2 switches reconfiguring at once. It produces a plot of the mean
    hop count against n.
  - **Expectation to check:**
    - With `share`, a stopped switch's circuits stay up, so each slice still has u − 1
      matchings' worth of links. The mean hop count should then stay close to Opera's. It
      rises only when phase shifts make two switches reconfigure in the same slice (D9).
    - With `exclude`, every stopped switch removes a matching from the graph, so the mean
      hop count should grow with n. At n = u − 1 = 5 with one switch reconfiguring, the graph
      has no links left at all.
  - **Also logged (secondary):** the rack pairs with no direct circuit while switches are
    stopped. That is about 17 × 54 ≈ 900 of 5,778 pairs (about 16%) per stopped switch at 108
    racks.
- **Accept when** (24 racks, u = 6):
  - never more than n switches are stopped;
  - with hand-built demands, the n switches that stop are the top n by leftover traffic;
  - for the same stopped set and slice, the simulator's per-slice mean hop count equals the
    standalone analysis exactly;
  - the hop counts of traced low-latency packets match the BFS shortest paths of the live
    graph;
  - `preempt = on` and `off` behave as defined on a hand-built case where a new switch
    outranks the one already stopped: `on` swaps them, and `off` keeps the stopped one.
- **Done (2026-12-04):** unit tests (top n, both bumping settings) and
  `test_top_n_cap_bumping_threshold_and_weight`, `test_scripted_stop_holds_and_shifts_by_whole_dwells`
  (simulator hop statistics equal the standalone replay), `test_lowlat_packet_hops_equal_live_bfs`.
  With bumping on the cap is n + 1 for less than a dwell (D19). Connectivity at 24 racks:
  `experiments/stoprotor/connectivity --quick`.

### ☑ 5.4 Policy 3: leftover threshold X
- A switch stops only if leftover(s) ≥ X. Values to sweep:
  - 0.7 MB, about one direct visit (550 µs at 10 Gb/s);
  - 15 MB, Opera's bulk cutoff;
  - 100 MB;
  - 1 GB.
- **Accept when:**
  - leftover just below X leaves the switch rotating, and leftover just above X stops it;
  - X = 0 reproduces policies 1 and 2 exactly.
- **Done (2026-12-04):** unit tests at X − 1 and X; X = 0 gives identical FCTs and decisions in
  SST.

### ☑ 5.5 Policy 4: weight on the traffic waiting for the rotor to turn
- A switch stops only if leftover(s) ≥ w · waiting(s), so a stop that would delay a lot of
  traffic queued for the next matching is skipped. Passing switches are ranked by
  leftover − w · waiting. Values to sweep: w ∈ {0.5, 1, 2}.
- **Accept when:**
  - with heavy demand queued for s's next matching, s rotates; with light demand, s stops;
  - w = 0 reproduces policy 3 exactly.
- **Done (2026-12-04):** unit tests. Waiting counts relayed bytes too, and the experiments
  count it over all of a switch's other matchings (D19).

### ☑ 5.6 Workloads and experiment harness (Godwin's laptop; small scale only)
- **Workloads:**
  1. **Datamining:** the authors' Fig 7 flow files with Opera's settings (15 MB cutoff).
  2. **Websearch:** the authors' Fig 9 flow files.
     - With the paper's 30 MB cutoff no flow is bulk, so StopRotor never stops. That run is a
       check that StopRotor equals Opera.
     - The main runs use a 15 MB cutoff: 2.8% of flows are then bulk, carrying 34% of bytes.
       They get an Opera reference at 15 MB too.
  3. **Shuffle:** the authors' Fig 8 100 KB all-to-all, tagged bulk.
     - Each rack pair has 36 × 100 KB = 3.6 MB, about 5 direct visits' worth, so stops do
       trigger.
     - Every pair waits on rotation, which makes this the hardest test for policy 4.
  4. **Contrived elephant workload** (where StopRotor should shine):
     - A fraction f of hosts (default 0.75) each send one tagged-bulk flow of S bytes to a
       fixed partner host in another rack, all starting at t = 0.
     - `pairing = host` (default): a seeded random derangement of hosts.
     - `pairing = rack`: every sending host in rack A sends to rack B, for a seeded random
       rack permutation. This concentrates demand on rack pairs.
     - Optional light Websearch background (1%) to measure the cost to low-latency flows.
     - Default S = 100 MB at full scale: about 49 GB in total, about 20 min per run on an
       i7-1260P. S = 1 GB costs about 10×.
- **Harness:**
  - `experiments/stoprotor/<workload>/run.py` plus `params.yaml`: a run matrix of policy
    configs × loads.
  - A resumable `runs.csv` recording wall time, peak memory and seed per run.
  - Options: `--quick` (small scale), `--configs` (filter the matrix), `--jobs N` (parallel
    runs on a desktop).
  - Metrics:
    - FCT vs flow size (mean and p99 per bucket, `rotortools.fctstats`);
    - throughput over time;
    - low-latency FCT (as the RTT measure);
    - buffer occupancy and per-hop wait;
    - the stop statistics and connectivity from 5.1 and 5.3.
- **Runbook** `docs/stoprotor-runbook.md`, for Isabel:
  - exact commands for `scripts\dev.ps1` and `scripts/dev.sh`;
  - the run matrix, with expected time and memory per run;
  - `STOPROTOR_MEM` and `--jobs` guidance for a desktop;
  - how to commit results.
- **Accept when:**
  - every workload × every policy config runs `--quick` in the smoke tests on Godwin's laptop
    (8 racks / 4 switches for n = 1; 24 racks / u = 6 for n ≤ 3), each in about a minute or
    less;
  - the contrived workload at small scale is reported for Opera vs StopRotor. If StopRotor
    doesn't beat Opera there, that is investigated before any full-scale run.
- **Done (2026-12-04):** all four workloads and the connectivity analysis run `--quick` (24
  racks) in `tests/experiments/run.sh`. Runbook: `docs/stoprotor-runbook.md`. **StopRotor did
  not beat Opera at small scale on any workload**; the investigation is in
  `docs/design/stoprotor.md` §6. Measured costs put Tier 1 at about 35 h and Tier 2 at about 16 h
  one run at a time (the estimate below predates the three elephant pairings).

### ☐ 5.7 Full-scale evaluation (Isabel's desktop; starts only after Godwin's go-ahead)
- **Run list revised 2026-12-04 (Godwin; D21).** The small-scale results (memo
  `docs/stoprotor-memo.md`) replaced the policies 1–2 grid with policy 4 and RotorLB changes
  1 + 2 (5.10). The configs are listed by name in each `params.yaml`; `opera` runs in every
  tier.
- **Tier 1, the main results:**
  - **Configs:** `sum-n1-w1+ha+hb`, `max-n1-w1+ha+hb` (policy 4 with changes 1 + 2, the
    headline); `sum-n1+ha+hb` (naive reference); `sum-n1-w1` (policy 4 without the changes).
  - **Workloads and loads:** Datamining 10, 25, 40%; Websearch 1, 5, 10%; shuffle; contrived
    `matching-1perrack-100MB` (one 100 MB elephant per rack, all on one matching) and
    `host-f75-100MB`. 45 runs.
- **Tier 2, the sweeps:**
  - **Configs:** w ∈ {0.5, 2}, n = 2 (policy 4), n = 3 with bumping off, X = 15 MB, all with
    changes 1 + 2; and `sum-n1` without them (the proposal's policy 1 as originally coded).
  - **Workloads and loads:** Datamining 25%, Websearch 5%, shuffle,
    `matching-1perrack-100MB`. 24 runs.
- **Tier 3:** policy 4 + changes on the rack and all-hosts-on-one-matching elephant pairings;
  Websearch at the paper's 30 MB cutoff. 6 runs.
- **Cost estimate,** from the Opera runs on an i7-1260P: one run at a time, Tier 1 about 15 h,
  Tier 2 about 7 h, Tier 3 about 2 h. With `--jobs 6` on a 32 GB desktop, about a quarter of
  that (runbook §3). Websearch at 10% needs about 3.8 GB per job.
- **Deliverables:**
  - `results/stoprotor/` and `docs/results/stoprotor.md`, comparing the StopRotor policies
    with Opera, plus the authors' published 3:1 Clos and u = 7 expander curves (Datamining,
    Websearch, shuffle).
  - The baselines don't classify flows, so their Websearch curves apply at either cutoff.
  - The contrived workload has no published baseline.
  - The plot of mean hop count against n, for n = 0 to 5. It combines the standalone
    analysis with the hop counts measured in Tier 1, for `share`. `exclude` appears in the
    standalone analysis, and in simulation only if Godwin asks for it.
- **Accept when:**
  - every Tier 1 run completes, or each failure is explained;
  - the results doc reports every metric;
  - Godwin signs off.

#### Completion-based termination support (Isabel, 2026-12-05; D22)
- **Status:** implemented and verified on `phase5/5.7-stop-on-completion`; not merged.
- **Launch preparation (D23):** dataset-informed full-run limits applied; six reference inputs
  prefetched and verified serially; a fresh results root, manifest and 24 GiB/five-job launch
  command prepared. Full runs have not started and still await the explicit go-ahead.
- Optional `--stop-on-completion`: end once every input inter-rack flow has been delivered,
  while retaining the configured simulation-time limit for incomplete/stalled runs.
- Record actual end time, termination reason and unfinished-flow count; separate completion
  outputs and resume records from fixed-duration and quick/full runs. Whole-dwell holds,
  existing workload limits, and the full-scale run list are unchanged.
- Acceptance: identical completed-flow FCTs to fixed runs; future arrivals prevent early exit;
  mixed bulk/low-latency and threaded runs complete; empty inputs exit; incomplete flows hit the
  time limit; quick runs and the automated suite pass. Evidence: `tests/python/test_completion.py`
  and the progress log. Full-scale evaluation remains unchecked and awaits its existing go-ahead.

#### Post-commit largest-flow accounting correction (Isabel; D24)
- Isolated on `phase5/5.7-fix-leftover-accounting`, from completion-support commit `40a6b65`.
- Preserve post-allocation sum/waiting and all RotorLB allocations. Recompute max from a FIFO
  flow snapshot after reserving those same commitments, including split/interleaved flow runs.
- Keep NIC boosting and whole-dwell switching unchanged. Preserve existing results and use
  separate quick-validation artifacts. No Tier 2/full evaluation, push, PR, or merge in scope.
- Validation: FIFO accounting unit tests, SST mismatch regression, and comparison with retained
  pre-fix packet results and hold decisions. Full-scale acceptance remains unchecked.

#### Tier 2 reporting and preparation (Isabel; D25)
- Plot all selected configurations, including the six Tier 2 rules plus Opera, without
  palette truncation or failure when Opera is absent. Retain full rack counters and stdout.
- Prepare a separate results root containing four validated/reused Opera baselines and a
  manifest of exactly 24 new cases. Preserve baseline source/version and hash provenance.
- Quick validation is in scope; full Tier 2 runs, push, PR, and merge are not. Simulation,
  NIC boosting, whole-dwell behavior, and evaluation limits remain unchanged.

#### Full evaluation results and publication (Isabel, 2026-12-06; D26)
- Supersedes the historical preparation-only status above: 45 original Tier 1 runs,
  nine corrected max reruns, 24 new Tier 2 cases, six Tier 3 cases, and six supplemental
  cases are complete. The curated tables retain 81 unique cases and 69 StopRotor/Opera
  comparisons, using corrected max results rather than the superseded nine originals.
- Report: [`docs/results/stoprotor.md`](docs/results/stoprotor.md). Summary metrics,
  per-size/hop/connectivity CSVs, resource/provenance records, and plots are under
  `results/stoprotor/evaluation-20261206/`.
- At the user's explicit request, the complete retained `local-runs/` tree, including
  large raw outputs and original validation evidence, is included in split lossless
  archives with SHA-256 manifests. Original local results are preserved byte-for-byte.
- Tier 2 three-held/no-bumping Datamining reaches its 2 s safeguard with fourteen 1 GB
  flows unfinished. Its reported mean is censored. Every Tier 3/supplemental flow completes;
  the 30 MB Websearch pair is byte-identical and makes zero holds.
- Sum-w2 improves over sum-w1 at all six mixed-workload load points, but Opera remains
  faster on five; Websearch 10% is near parity. Max-w2 improves Websearch 5% averages while
  shifting the worst-flow delay to another flow. NIC scheduling and whole-dwell behavior
  remain unchanged. The separately planned outlier tracing replay was not run.
- Publication validation: 15 archive/reporting tests passed; every archived file is
  stream-verified against its original hash. This publication performs no new simulations.
- Consolidation target: fast-forward `phase5/5.7-stop-on-completion` and push that feature
  branch only, as explicitly authorized. No PR or merge into main. The 5.7 checkbox stays
  unchecked pending electrical-baseline overlays and Godwin's sign-off.

### ☐ 5.8 *(Optional)* Visualizer: a stop/resume scenario
- A small scenario: 8 racks, 4 switches, one elephant flow.
- It shows a switch entering `STOPPED`, the live-map paths around it, and its resume with a
  phase shift.
- **Accept when:** a human signs off.

### ☐ 5.9 *(Optional)* Proposal steps 3–4
- **Proposal step 3:** a stopped switch advertises how long it will stop. Racks raise the
  bulk/low-latency threshold in proportion and re-evaluate queued traffic.
- **Proposal step 4:** an anticipatory RotorLB fills the idle circuits of a stopped switch
  with other large flows.

### ☐ 5.10 RotorLB changes for holds (added 2026-12-04, Godwin; D20)
The five changes proposed after 5.6's small-scale finding (`docs/stoprotor-memo.md`):
1. ☑ `hold_aware`: no relaying through a rack whose second hop a hold delays, and re-relaying of
   stranded data.
2. ☑ `held_boost`: a host may fill a held circuit. ☐ Follow-up: make it NIC-aware.
3. ☐ Policy 4: waiting counts only stranded relayed data; leftover capped at one dwell of the
   circuit; a maximum hold length.
4. ☐ The held circuit carries other racks' traffic (= 5.9 step 4).
5. ☐ Test where two hops are expensive: one elephant per rack plus background load. The load
   `matching-1perrack-100MB` is added.
- **Accept when:** one elephant per rack on one matching (24 racks), with policy 4, beats Opera's
  mean FCT. **Met with 1 + 2:** 21.96 vs 24.45 ms
  (`test_hold_aware_and_held_boost_one_elephant_per_rack`).

---

## Phase 6 — Presentation and paper
- ☐ 6.1 Presentation (due 12/7): replication summary, StopRotor design, and results to
  date. Include a live or recorded visualizer demo. Illustrate why many small rotors
  beat few large ones (Isabel's point in the proposal).
- ☐ 6.2 Paper (due 12/18), built from `docs/results/*.md` and `docs/decisions.md`.

---

## Phase 7 — SeriesRotor: two rotors in series (added 2026-12-06, Godwin's `NEWPLAN.md`)

> **Idea and feedback:** [`NEWPLAN.md`](NEWPLAN.md) (Godwin) and
> [`docs/design/seriesrotor.md`](docs/design/seriesrotor.md) (design and feedback; read sections
> 1–3 before starting).
>
> **In one line:** each of the u units is a fast rotor A behind a selector rotor B. B has a
> fixed menu of settings (relabelings of A's ports), enough that the unit covers every rack
> pair over the menu. When the run starts, a selection algorithm reads the traffic and sets
> every B so that A's cycle carries the hot pairs, possibly in several units. The settings are
> then frozen. The menu includes an "Opera combination", so the algorithm can always fall back
> to exactly Opera.
>
> **Ground rules:**
> - Graph and LP analysis first. SST only at 8 racks/4 units and 24 racks/6 units with `--quick`
>   flows. **Every simulation must finish in under 15 minutes** (Godwin).
> - 108 racks: analysis only, plus at most one SST run if it is under 15 minutes.
> - A frozen B is just a different schedule file; RotorLB gets two default-off options (D28 `relay_needs_direct`, D29 `direct_wait`).
> - **Hot patterns are drawn independently of the layout.**
> - "No worse than Opera" means: within the spread of Opera over 3 layout seeds.

### ☑ 7.1 Menus, selection algorithm and "randomness" metrics (Python only)
- **Deliverables:** `tools/rotortools/seriesrotor.py`, with:
  - **Menus** (design note §3.1):
    - M1: identical units, cyclic factorization, translation settings, K from u to N/2;
    - M2: Opera's random hardware plus K − 1 random relabelings, with K ∈ {u, 4u, 16u, 64u};
    - each menu exposes its Opera combination.
  - `build(menu, settings)`, which turns one setting per unit into an `OperaLayout`.
  - **`select(menu, D, c_min, λ, placement, h)`** (design note §3.2):
    - score = Σ min(D_ij, r_ij · c) − λ · coverage loss. The demand cap makes the search stack
      units on very hot pairs, up to u copies (design note §3.2);
    - start from the Opera combination; exhaustive over setting multisets where it fits,
      otherwise greedy plus local search;
    - constraints: per-slice connectivity, union diameter ≤ 2, not all units the same;
    - fallback to the Opera combination.
  - **Baselines:** `opera`, the static switch + (u − 1) rotors, and the hot-only reference
    (upper bound).
  - **`metrics(layout, D)`:** coverage, multiplicity Gini and entropy, two-hop reachability,
    per-slice mean and maximum hops, disconnected slices, hot circuits r, and LP throughput
    bounds (uniform, hot, 20 random permutations).
  - **`hardware(design)`:** ports, fibers and menu size (design note §5).
- Analysis script `experiments/seriesrotor/graph/run.py` → `results/seriesrotor/graph/`:
  - hot-circuit gain against coverage (the trade-off curve) for each menu and K, at 8/4, 24/6
    and 108/6;
  - hot patterns: random matching, a few hot racks, and a derangement; 20 seeds each.
- **Accept when** (pytest):
  - every built layout passes `Schedule.validate`;
  - each menu covers every pair per unit ("covers all possibilities");
  - the Opera combination has coverage 1.0 and multiplicity Gini 0;
  - `select` returns the Opera combination when D is uniform;
  - `select` respects c_min and never sets all units the same;
  - **stacking:** for one very hot pair (D_ij ≥ u·c) with c_min = 0, `select` puts that pair in
    all u units; with D_ij = 2c it puts it in exactly 2;
  - M1 reproduces the gains of design note §2.2(a) at 24/6;
  - the per-slice hop counts of M1's Opera combination are reported against Opera's (§2.2(d));
  - the 108-rack analysis runs in under 5 minutes.
- **Report:** which menu and which K give the best trade-off, and how far that is from the
  hot-only bound.
- **If no menu gives more than 1.2× hot circuits at ≥ 90% coverage at 24 racks, stop and report
  before 7.2.**
- **Outcome (2026-12-06):** gate failed (all menus 1.0× at ≥ 90% coverage at 24 and 108 racks;
  1.21× at 8). Godwin asked to go on to SST anyway. Results: `docs/results/seriesrotor.md` §1.

### ☑ 7.2 SST wiring and smoke tests
- **Deliverables:**
  - `experiments/seriesrotor/<workload>/run.py` and `params.yaml`, reusing `stopexp`'s
    harness;
  - a layout block selects the network: `series: {menu, K, c_min, lambda, placement, h,
    predict_from}`;
  - at t = 0 the run computes D from its own flows, or from a different-seed "history" for the
    misprediction tests, and calls `select`; the settings are frozen and logged in `runs.csv`;
  - new elephant pairings: `hotmatch` (a random hot matching with its own seed), `hotracks` (a
    few hot rack pairs, all hosts) and `hotderange` (the `rack` pairing with its seed decoupled
    from the layout); each can take a background load (Datamining or shuffle);
  - StopRotor's hold policies run on a SeriesRotor layout (`series` + `stop` config), for
    stack-then-hold (design note §3.5);
  - `opera_layout` generalized to unequal matching counts per switch, by padding (for the
    static-switch baseline).
- **Accept when:**
  - a 24-rack run with one pair connected by several units in the same slice completes, with
    byte conservation, 0 drops and 0 packets on a reconfiguring switch;
  - a stack-then-hold smoke run holds the stacked units, and only them;
  - the Opera combination of M2 gives FCTs bit-identical to `stopexp`'s Opera run;
  - every config × workload smoke run takes about a minute or less.

### ☐ 7.3 Small-scale evaluation (8/4 and 24/6)
- **Configs:**
  - `opera` (3 layout seeds);
  - the best menu and K from 7.1 × c_min ∈ {1.0, 0.9, 0.75} × {`spread`, `aligned`};
  - the same with h = 2;
  - stacking: c_min ∈ {0.9, 0.75, 0.5}, so the search may stack 2 to u copies on very hot pairs,
    `aligned` and `spread`;
  - **stack-then-hold:** the stacked layout with StopRotor `sum-n2-w2+ha+hb` and
    `sum-n3-nobump+ha+hb`;
  - the static-switch baseline;
  - StopRotor `sum-n1-w2+ha+hb` on Opera, on the same workloads.
- **Workloads** (design note §6):
  - hot matching: 1 per rack and all hosts per rack, at 5 MB and 20 MB;
  - a few hot racks;
  - very hot pairs (2 to 4 rack pairs, all hosts) + Datamining 25% or shuffle background;
  - hot derangement;
  - mispredicted;
  - shuffle;
  - `host-f75`;
  - Datamining and Websearch `--quick`;
  - hot matching + Datamining 25% background.
- **Outputs:** `results/seriesrotor/small/`:
  - runs.csv (wall time, peak memory, seeds, chosen settings);
  - mean and p99 bulk FCT;
  - low-latency p99;
  - measured hop counts.
- **Accept when:**
  - every run finishes in under 15 minutes;
  - the results table and a Pareto plot are produced: hot-workload gain against uniform-workload
    loss, with hardware cost marked;
  - each result is classified against Opera's seed band (better, within the band, worse);
  - the fallback keeps every non-hot workload within the band;
  - the gain on very hot pairs is plotted against the copies r, for stacking alone and for
    stack-then-hold, next to the bound r/N_m.
  - **If no config beats Opera on any hot workload at 24/6, stop and report before 7.4.**
- **Status (2026-12-06): run, stopped at the gate for review.** No menu config beats Opera on any
  hot workload; the ideal-stacking and hybrid baselines with direct-wait RotorLB (D29, added at
  Godwin's request) beat Opera by 4–12% on hot matchings. Not yet done: the h = 2 variant, and
  the plot of gain against r next to r/N_m. Results: `docs/results/seriesrotor.md` §2, §4.

### ☐ 7.4 The cycle-length knob ("small N and more switches")
- **At 24 racks, sweep u ∈ {3, 4, 6, 8, 12}** (N_m = 8, 6, 4, 3, 2). Run Opera and SeriesRotor at
  each u, on the hot matching, a few hot racks, and shuffle, as quick SST runs. Compare at equal
  u, and at equal ports (SeriesRotor at u against Opera at 2u).
- **At 108 racks, analysis only:** menus whose rotors cycle fewer pairings (N_m′ ∈ {18, 9, 6, 3}).
  Report coverage, two-hop reachability and the LP bounds.
- **Accept when:**
  - the gain against N_m is plotted next to the bound 1/N_m (design note §2.2(b));
  - the claim "small N and more switches help" is confirmed or refuted with numbers.

### ☐ 7.5 Hardware accounting
- **Deliverables:** a table of switches, ports, fibers and menu size K for every evaluated
  config, at 8, 24 and 108 racks, from `seriesrotor.hardware`, with performance per unit of
  hardware.
- **Accept when:** every config in 7.3 and 7.4 has a row, and the configs within 1.5× of Opera's
  ports are marked.

### ☐ 7.6 Write-up
- `docs/results/seriesrotor.md` and a short memo (as for StopRotor):
  - the best config;
  - where it beats Opera;
  - where and why it doesn't;
  - "randomness" metrics against performance;
  - the hardware table;
  - the 108-rack outlook from the analysis.
- Also: the progress log, decisions and deviations.
- Full-scale runs on Isabel's desktop are **not** planned. Propose any that the small results
  justify.
- **Accept when:** Godwin signs off.
