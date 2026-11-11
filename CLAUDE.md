# CLAUDE.md — working instructions for this repo

StopRotor is an ELEN6488 research project by Godwin Duan and Isabel Song. It replicates
**RotorNet** (SIGCOMM '17) and **Opera** (NSDI '20) in the **SST** simulator, builds
interactive step-through visualizers for both, and then develops **StopRotor**. StopRotor
is a demand-aware variant of Opera that stops a rotor switch while a large direct flow
finishes.

- **Roadmap and progress:** `PLAN.md`. It is the source of truth.
- **Papers and proposal:** `docs/papers/`.
- **History of completed work:** `docs/progress-log.md`.

## How to work through the plan

1. **Find the next step.** Read `PLAN.md` and pick the first unchecked step (`☐`) whose
   predecessors are done. Work **one step at a time**. Don't start the next step until a
   human says to continue.
2. **Read before coding.** Read the step's deliverables and acceptance criteria, the
   "Guiding architecture decisions" section, and the relevant paper sections. The
   "Reference parameters" tables in `PLAN.md` hold the canonical numbers. Use them, and
   cite the paper's section or figure in code comments when a constant comes from a paper.
3. **Branch.** Create a branch from up-to-date `main` named
   `phase<P>/<step>-<short-name>`, for example `phase1/1.4-rotorlb`. Never commit directly
   to `main`.
4. **Implement and test inside the container.** See the next section. A step is done
   only when **every** acceptance criterion is demonstrably met, with test output or
   plots as evidence.
5. **Record.**
   - In `PLAN.md`, tick the step (`☐` → `☑`) and update the "Progress at a glance" table.
   - Append an entry to `docs/progress-log.md`: date, step, author (whose session ran
     it), what was done, evidence, and anything left over.
   - Add any departure from the papers to `docs/deviations.md`, with its reason and
     expected impact.
   - Add any non-obvious design choice to `docs/decisions.md`.
6. **Commit, push, and open a PR.** The partners review each other's work on GitHub, so
   every change must be pushed and labeled.
   - Commit subject format: `[P<phase>.<step>] <imperative summary>`, for example
     `[P1.4] Implement RotorLB offer/accept exchange`. Write small, logical commits.
   - Push the branch and open a PR into `main` titled `[P<phase>.<step>] <step name>`.
     The PR body contains:
     - a summary;
     - the acceptance criteria as a checklist, each with evidence;
     - how to reproduce (exact commands);
     - deviations;
     - anything the partner should review closely.
   - **Merge the PR yourself** with `gh pr merge <n> --merge --delete-branch` once every
     acceptance criterion is met and the tests pass. Then `git switch main && git pull`.
     The PR stays as the labeled record for the partner.
   - **Don't merge, and ask instead,** when:
     - an acceptance criterion needs a human to check something (for example, testing on
       Windows, or signing off on a visualizer);
     - the PR changes `PLAN.md` scope;
     - tests fail.
     Leave the PR open and say what's needed.
7. **Stop and report.** Tell the user what was done, link the PR, and name the next step.

If a step turns out to be wrong or too big, propose a change to `PLAN.md` in the PR
rather than silently doing something different.

## Container workflow (all simulation, Python, and tests run here)

- **Always go through the wrappers.** They call `podman run` / `docker run` directly; no
  compose tool is needed (see `docs/decisions.md` D4).
  - Linux: `scripts/dev.sh build | shell | test | run <cmd> [args...]`
  - Windows: `.\scripts\dev.ps1` with the same subcommands.
  - Example: `scripts/dev.sh run sst --version`.
- Godwin runs Fedora 45 with rootless **Podman** (Docker isn't installed), with SELinux
  enforcing. `dev.sh` adds `--userns=keep-id` and the `:z` mount label.
- Isabel runs Windows 11 with **Docker Desktop** and uses `scripts\dev.ps1`.
- Inside the container the repo is at `/work`, and you run as user `dev`. SST is in
  `/opt/sst` (on `PATH`). Load our element libraries with
  `sst --add-lib-path=<build dir> <config.py>`. Don't use `sst-register`: it edits a
  config file that disappears with the container.
- Keep the two wrappers in sync. Any command documented for Linux must also work on
  Windows. `dev.ps1` must stay ASCII-only and must not use a `param()` block, so that
  arguments like `-n 4` pass through to the container.
- The Dockerfile pins versions and SHA-256 checksums. To upgrade SST, update both.
- Never require host-side tools beyond Podman/Docker, git, and a browser. If host-side
  Python is ever needed, use a virtualenv at `.venv/`. Ask before creating it with
  `python3 -m venv .venv`, and `pip install` only inside it.
- Line endings: `.gitattributes` forces LF. Don't commit CRLF shell scripts.

## Resource limits and test sizing (both partners use laptops)

On 2026-11-10, a `make -j16` compile of SST-elements ran Godwin's 16 GB laptop out of
memory and crashed GNOME.

- **Start every feature with the smallest case** that exercises it, so it runs in seconds
  and can be stepped through in the visualizer:
  - RotorNet: 4–8 racks.
  - Opera: 8 racks and 4 switches, the paper's Fig 5 example.

  Scale up gradually, for example 8 → 16 → 108 racks. Check runtime and peak memory
  (`/usr/bin/time -v`) at each size before moving to the next.
- **Ask before** starting any run that is expected to take more than about 10 minutes or
  use more than about 4 GB. This includes full-scale 648-host Opera, 256-rack RotorNet,
  and SST-elements builds. Run those in the background, and never more than one heavy job
  at a time.
- The wrappers cap each container at `STOPROTOR_MEM` (default `8g`), and image builds
  limit `make` parallelism to about one job per 2 GB of free RAM (`BUILD_JOBS`). Don't
  bypass either, and never use bare `make -j$(nproc)`.
- Keep SST thread counts (`sst -n`) low, at 4 or fewer, unless the memory per thread is
  known.

## Code conventions

- **SST element library:** `sst/rotorsim/` (C++17), registered as `rotorsim`.
  - Components `Rack`, `RotorSwitch`, and later `RotorController` are each configured
    by parameters.
  - RotorNet, Opera, and StopRotor are **modes of the same code**. Don't fork the code
    per network.
- **SST configs:** `configs/<network>/`.
- **Python tooling:** the `tools/rotortools` package covers topology and schedule
  generation, workloads, trace merging, and analysis, with pytest tests in `tests/`.
- **Experiments:** each reproduced figure gets `experiments/<network>/<figN>/run.py`
  plus `params.yaml`. Each writes CSV and PNG to `results/<network>/<figN>/`. Commit the
  summaries and plots, and gitignore raw outputs larger than about 5 MB.
- **Results reports:** `docs/results/<network>.md` shows the paper's value next to ours
  for every reproduced figure.
- **Seeds:** all randomness (topology, workload) takes an explicit seed, and the seed is
  logged.
- **Visualizer:** `viz/` is static HTML, JS, and SVG with no build step and no CDN, and
  any library is vendored. It reads only the trace format in `docs/trace-format.md`.
  Bump the schema version on breaking changes.

## Reference simulator

The authors' htsim-based simulator,
[TritonNetworking/opera-sim](https://github.com/TritonNetworking/opera-sim) (BSD-3), is
pinned to commit `c09861386c21b5f53cfa80e5dacbbe02483d4918` and built in the container.
- **Uses:** (a) the electrical baselines (3:1 Clos, u = 7 expander), (b) cross-validating
  our SST Opera, and (c) the workload CDFs and the 108-rack topology file.
- **Don't vendor its source into this repo.** The Dockerfile clones it.

The authors' RotorNet Matlab model,
[TritonNetworking/rotornet](https://github.com/TritonNetworking/rotornet) (BSD-3, commit
`1ac89e5`), is in the container at `/opt/rotornet`, with one directory per paper figure
(7–12). It runs under GNU Octave (`octave-cli`).
- **Its `RotorLB.m` is the reference for our SST RotorLB.** Compare the two on identical
  matchings and demands with `tools/rotornet_ref/run_rotorlb16.m`.
- **Don't run the authors' `Main_*.m` drivers directly.** They need Matlab's Parallel
  Toolbox. Write small Octave drivers in `tools/rotornet_ref/` that call their model
  functions instead.
