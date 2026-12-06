# StopRotor runbook: full-scale runs (PLAN 5.7)

For Isabel's desktop. **Don't start Tier 1 until Godwin gives the go-ahead** (PLAN Phase 5).
Read `docs/stoprotor-memo.md` first (what was decided, and the small-scale results). The run
list is already set in each `params.yaml`; you don't need to edit anything. Design: `docs/design/stoprotor.md`.

Every command below is shown for Windows (PowerShell, `.\scripts\dev.ps1`) and Linux
(`scripts/dev.sh`). All runs happen in the container; you need only Docker Desktop and git.
Everything is on `main`; you never need to switch branches.

## Quick start (Windows, 32 GB desktop)

Once (section 0 explains each step):

```powershell
git clone https://github.com/aa1gd/stoprotor.git
cd stoprotor
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # once per terminal, if scripts are blocked
.\scripts\dev.ps1 build
.\scripts\dev.ps1 test
```

Then, when Godwin says go, one command per tier (each takes a few hours; resumable):

```powershell
git pull
$env:STOPROTOR_MEM = "24g"
.\scripts\dev.ps1 run python3 experiments/stoprotor/run_all.py
.\scripts\dev.ps1 run python3 experiments/stoprotor/run_all.py --tier 2
.\scripts\dev.ps1 run python3 experiments/stoprotor/run_all.py --tier 3
```

After each tier, commit the results (section 5). For `24g` to work, Docker Desktop needs the
`.wslconfig` change in section 3, once.

## 0. Once: get the code, build the image, check that everything passes

The repository is private, so Godwin must have added you as a collaborator on GitHub. `git
clone` then asks you to sign in to GitHub in the browser the first time.

```powershell
git clone https://github.com/aa1gd/stoprotor.git
cd stoprotor
.\scripts\dev.ps1 build
.\scripts\dev.ps1 test
```
```bash
git clone https://github.com/aa1gd/stoprotor.git && cd stoprotor
scripts/dev.sh build && scripts/dev.sh test
```

`build` takes a while the first time (it compiles SST). `test` ends with `ALL TESTS PASSED`.
It includes a `--quick` run of every StopRotor workload (24 racks; a few minutes in total). If
you cloned earlier, run `git pull` instead of `git clone` and rebuild.

## 1. What a run is

Each workload has a script and a parameter file:

| Workload | Script | Loads |
|---|---|---|
| Datamining (authors' Fig 7 flow files, 15 MB cutoff) | `experiments/stoprotor/datamining/run.py` | 10, 25, 40% |
| Websearch (authors' Fig 9 flow files, 15 MB cutoff; Tier 3 checks the paper's 30 MB) | `experiments/stoprotor/websearch/run.py` | 1, 5, 10% |
| Shuffle (authors' Fig 8 file, all bulk) | `experiments/stoprotor/shuffle/run.py` | 100 KB |
| Contrived elephants (100 MB flows; one per rack on one matching, or host / rack / all-hosts-on-one-matching pairings) | `experiments/stoprotor/elephant/run.py` | `matching-1perrack-100MB` (StopRotor's best case), `host-f75-100MB`; Tier 3: `rack-f100-100MB`, `matching-f100-100MB` |
| Connectivity (graph analysis only, no SST; ~1 min) | `experiments/stoprotor/connectivity/run.py` | — |

A **configuration** is a policy setting. Its name says exactly what it is, and is what appears
in `runs.csv`:

    <metric>-n<k>[-nobump][-X<size>][-w<weight>][+ha][+hb]

| Part | Meaning |
|---|---|
| `sum` / `max` | leftover = all bulk bytes queued for the switch / its largest single flow |
| `n<k>` | hold at most k switches |
| `-nobump` | bumping off (default on: a better switch can replace a held one) |
| `-X<size>` | hold only if leftover ≥ X (policy 3), e.g. `-X15MB` |
| `-w<weight>` | hold only if leftover ≥ weight × traffic waiting for the switch's other matchings (policy 4) |
| `+ha`, `+hb` | RotorLB changes 1 (`hold_aware`) and 2 (`held_boost`), memo and design doc §8 |
| `opera` | Opera, no holds (the reference; runs in every tier) |

The configs per tier (set by Godwin; memo, "The run list"):

| Tier | Configs |
|---|---|
| 1 | `opera`, `sum-n1-w1+ha+hb`, `max-n1-w1+ha+hb`, `sum-n1+ha+hb`, `sum-n1-w1` |
| 2 | `sum-n1-w0.5+ha+hb`, `sum-n1-w2+ha+hb`, `sum-n2-w1+ha+hb`, `sum-n3-nobump+ha+hb`, `sum-n1-X15MB+ha+hb`, `sum-n1` |
| 3 | elephant: `sum-n1-w1+ha+hb` on the rack and all-hosts pairings; Websearch: `opera-30MB`, `sum-n1-30MB` (the paper's cutoff: no flow is bulk, so they must be equal) |

List the exact runs before starting (fast, runs nothing):

```powershell
.\scripts\dev.ps1 run python3 experiments/stoprotor/datamining/run.py --tier 1 --list
```
```bash
scripts/dev.sh run python3 experiments/stoprotor/datamining/run.py --tier 1 --list
```

Run counts: **Tier 1** 45 runs (Datamining 15, Websearch 15, shuffle 5, elephant 10).
**Tier 2** 24 runs (6 per workload, at one load each; its Opera runs are already done in Tier 1).
**Tier 3** 6 runs.

### Preparing Tier 2 separately (D25)

The default Tier 2 matrix lists **28 nominal entries**: six new rules plus Opera for each of
four workloads. To run only the 24 new cases in a separate directory, first copy the required
Opera baselines with the preparation tool. It validates completion, counts, termination
metadata and parameter hashes, copies raw files with hash verification, and records their
original source commit. It never runs SST and refuses an existing destination. Use a clean,
committed checkout and a baseline version whose Opera behavior is known to be compatible.

```powershell
.\scripts\dev.ps1 run python3 -m rotortools.tier2prep --baseline-root /work/local-runs/stoprotor-evaluation-20261205-v1 --out-root /work/local-runs/stoprotor-tier2-20261206-v1
```
```bash
scripts/dev.sh run python3 -m rotortools.tier2prep --baseline-root /work/local-runs/stoprotor-evaluation-20261205-v1 --out-root /work/local-runs/stoprotor-tier2-20261206-v1
```

The destination contains four baseline rows in `stoprotor/<workload>/completion/runs.csv`,
`manifest.json` (24 pending cases and source/file provenance), and `pending-cases.csv`.
Baseline rows are marked `result_origin=reused_tier1`; newly simulated rows use `simulated`.
The existing baseline source is preserved. In particular, absent old NIC-expiration/re-relay
counters are unknown, not zero. Original baseline hold logs keep their original metric version.

After the full-run go-ahead, use this destination with `run_all.py --tier 2 --jobs 5
--stop-on-completion`, forwarding `STOPROTOR_RESULTS_DIR` through `run env` as described below.
The normal resume filter skips the four copied baselines. `--list` still displays 28 nominal
entries; the preparation manifest identifies the 24 new ones. Keep quick-test destinations
separate: `--quick` intentionally reruns its small cases and must not use the full prepared root.

Plots now include every configuration present, including all seven Tier 2/Opera series.
An asterisk marks a configuration with unfinished flows; its displayed statistics cover only
the completed flows and must not be treated as an uncensored performance comparison.
New runs retain `raw/racks_<config>@<load>.csv` and `raw/stdout_<config>@<load>.txt` before
temporary SST files are deleted. `runs.csv` adds `rlb_expired` and `rlb_rerelayed`; per-rack
files retain all transport/queue counters. These are completion-time snapshots, not necessarily
fully drained control queues. Per-packet tracing is not enabled by this retention.

## 2. Running

One command runs every workload of a tier, in this order: elephant, shuffle, Datamining,
Websearch, then (Tier 1 only) the connectivity analysis.

```powershell
$env:STOPROTOR_MEM = "24g"      # the container's memory cap; see section 3
.\scripts\dev.ps1 run python3 experiments/stoprotor/run_all.py              # Tier 1
.\scripts\dev.ps1 run python3 experiments/stoprotor/run_all.py --tier 2     # then Tier 2
.\scripts\dev.ps1 run python3 experiments/stoprotor/run_all.py --tier 3     # then Tier 3
```
```bash
STOPROTOR_MEM=24g scripts/dev.sh run python3 experiments/stoprotor/run_all.py [--tier 2 | --tier 3]
```

- **Parallel runs are chosen for you** from the memory cap and the CPU: with `24g`, 6 at a time
  (5 for Websearch). It prints how many it uses. `--jobs N` overrides this.
- **Resumable:** each finished run is appended to `results/stoprotor/<workload>/runs.csv`.
  Rerunning the same command skips runs already in it, so a crash, Ctrl-C or reboot loses only
  the runs in progress.
- **The best-case check:** after the elephant workload in Tier 1, it compares policy 4
  (`sum-n1-w1+ha+hb`) with Opera on one elephant per rack. If policy 4 isn't faster, it stops:
  commit the elephant results and tell Godwin. (`--keep-going` runs the rest anyway, if he
  says so.)
- `--list` prints every run without simulating. `--quick` runs everything on the 24-rack
  network in a few minutes (a dry run).
- One workload alone: `experiments/stoprotor/<workload>/run.py --tier 1`, with the same
  options plus `--configs opera sum-n1-w1+ha+hb`, `--loads 25`, and `--replot` (rebuild
  tables and plots from `runs.csv` without simulating).

## 3. Time and memory

### Optional: finish after every flow is delivered

Add `--stop-on-completion` to a workload script or `run_all.py` to end each simulation after
all input inter-rack flows finish. It is off by default; the existing `stop_ms` or
`window_s + drain_s` remains a maximum, not an automatically extended deadline. It also counts
flows scheduled to start later, so an idle interval does not end a run prematurely.

For a small verification run (does not launch a full-scale tier):

```powershell
.\scripts\dev.ps1 run python3 experiments/stoprotor/elephant/run.py --quick --configs opera sum-n1-w1+ha+hb --stop-on-completion
```
```bash
scripts/dev.sh run python3 experiments/stoprotor/elephant/run.py --quick --configs opera sum-n1-w1+ha+hb --stop-on-completion
```

Completion-mode outputs are under `<workload>/completion/`, or
`<workload>/completion-quick/` with `--quick`, below the normal results root
(`STOPROTOR_RESULTS_DIR` is still supported). This prevents resume from reusing results from
the other mode/network size. Run the same flags again to resume full-mode experiments;
`--quick` intentionally reruns its small cases. `--replot` needs the same mode/size flags.

`runs.csv` adds `termination_reason`, `end_ms`, `last_completion_ms`, `flows_unfinished`, and
`stop_on_completion`. Each raw run also has `termination_<config>@<load>.json`. The low-level
`run_packet(..., stop_on_completion=True)` returns the same information in `PacketResult.termination`
and writes `out/termination.json`.

- `all_flows_completed`: every modeled flow's payload has reached its final destination.
- `time_limit`: the simulation reached its configured maximum (the normal reason in fixed
  mode). Inspect `flows_unfinished`; do not compare only completed-flow means if flows are missing.
- Final ACK/control traffic need not drain before completion termination. Queue/transport
  counters therefore need not equal a later, fully quiescent fixed-duration snapshot.
- Use fixed duration for reproduction plots, visualizer end snapshots, or a common observation
  window. Early termination shortens throughput/queue timelines. Utilization CSVs in completion
  mode include each bin's `duration_ms`, including the final partial bin; use that duration for
  normalization. `frac_slices_held` and hop tables remain sampled slice statistics over the run.
- The elephant best-case gate now requires both configs to finish all flows, positive finite
  means, and zero switch drops/routing failures before declaring a win. It is not a complete
  correctness check and does not authorize full-scale evaluation.

### Resource budget

**Prepared limits (2026-12-05, D23):** Datamining now ends at 2.0 / 2.0 / 3.0 s for
10 / 25 / 40% load; Websearch at 1.2 / 1.2 / 1.4 s for 1 / 5 / 10%; shuffle at 200 ms;
Tier 1 elephants at 600 ms; dense Tier 3 elephants at 1.2 s. Arrival windows are unchanged.
The 30 MB Websearch controls share the 5% entry's 1.2 s cap. Use completion termination to
avoid simulating unused tail time. These are safeguards, not guaranteed completion times.

Before parallel first use, prefetch all six Datamining/Websearch flow files serially with
`rotortools.operasim.published`: its Git sparse checkout is not synchronized between worker
threads. The 2026-12-05 preparation verified those files against the pinned reference blobs.
Use a fresh `STOPROTOR_RESULTS_DIR` for different time limits; resume does not fingerprint
parameters. Pass this variable into the container with `run env STOPROTOR_RESULTS_DIR=/work/...`;
setting it only in host PowerShell does not forward it through the wrapper.

The desktop benchmark (8 VM CPUs, about 26 GB VM memory, 24 GiB container) completed equal
twenty-job short batches in 180.74 s with four workers vs 150.92 s with five; peak memory was
5.14 vs 6.38 GiB, no swap or OOM kills. Five is the measured recommendation for Tier 1.
These short windows do not validate full-length Websearch memory: retain about 4.5 GiB/job.
The older estimates below predate the larger safeguards and are reference measurements,
not a current-desktop forecast. Budget roughly 5–8 h for Tier 1 at five workers, with wide
uncertainty from full-scale stopping behavior; this is extrapolated, not a completed run.

From the Opera reproduction runs on Godwin's i7-1260P, one run at a time
(`docs/progress-log.md`, step 3.6). A StopRotor run should cost about the same as the Opera
run of the same workload and load; the elephant figure is an estimate.

| Workload | Per run | Peak memory per run |
|---|---|---|
| Datamining (one load) | ~25 min (Fig 7: 70 min for the 3 loads) | ≤ 1.3 GB |
| Websearch (one load) | ~20 min (Fig 9: 56 min for the 3 loads; 10% is the slowest) | ≤ 3.8 GB (10%) |
| Shuffle | ~5 min | ~1.6 GB |
| Elephant (100 MB, one pairing) | ~20 min (estimate) | ~2 GB (estimate) |

That is about 3 h per configuration for Tier 1 (9 runs each), so, one run at a time:
**Tier 1 (45 runs) about 15 h; Tier 2 (24 runs) about 7 h; Tier 3 (6 runs) about 2 h.**
Parallel runs share memory bandwidth and the CPU's slower cores, so `--jobs 6` is expected to
be about 4× faster, not 6×: **Tier 1 about 4 h, Tier 2 about 2 h.**

- **On a 32 GB machine: `STOPROTOR_MEM=24g`.** `run_all.py` then runs 6 at a time (5 for
  Websearch, whose 10% load needs ~3.8 GB per run).
- **`STOPROTOR_MEM`** caps the whole container, so it must cover all `--jobs` runs together:
  allow about 4 GB per job. Leave at least 4 GB of the machine's RAM free for Windows.
- **Docker Desktop on Windows** gives its WSL 2 VM only half the RAM by default (16 GB of 32), so
  6 jobs would run out of memory. Once, create `%UserProfile%\.wslconfig` with these two lines, run
  `wsl --shutdown`, and restart Docker Desktop:
  ```
  [wsl2]
  memory=28GB
  ```
- Each simulation is single-threaded, so `--jobs` up to (physical cores − 1) is fine if the
  memory fits.
- Run **one** `run_all.py` (or workload script) at a time; it runs workloads one after another
  and parallelizes inside each.
- `runs.csv` records `wall_min` and `peak_mb_so_far` (the largest child process so far) per
  run. If a run is much slower or larger than the table above, stop and tell Godwin.

## 4. What comes out

`results/stoprotor/<workload>/`:
- `runs.csv`: one row per (config, load): flows done, mean and p99 FCT of bulk and low-latency
  flows, holds, `max_held`, fraction of slices with a switch held, mean low-latency hops by
  number held, max queue, wall time, peak memory.
- `per_size.csv`, `hops.csv`, `<workload>.png`: FCT against flow size; hop counts.
- `raw/`: per-run FCTs, utilization, `stops_*.csv` (every decision), `slices_*.csv`.
  Gitignored (large).

## 5. Committing results

After each tier (or if a run stops early), straight to `main`:

```powershell
git pull
git add results/stoprotor
git commit -m "[P5.7] Tier 1 results"
git push
```

This adds the summaries and plots only; `raw/` is gitignored (large). Keep `raw/` on your
machine (or zip it somewhere shared) in case a figure needs rebuilding. Tell Godwin the
machine, `STOPROTOR_MEM`, the total time, and anything that failed or looked wrong.

## 6. If something goes wrong

- **Out of memory** (the container is killed, `runs.csv` stops growing): pass a lower
  `--jobs`, or raise `STOPROTOR_MEM`. Rerun the same command; it resumes.
- **`missing flow file`**: the authors' flow files come with the image (`/opt/opera-sim`).
  Rebuild the image (`build`).
- **A run's `flows_done` is less than `flows`**: some flows didn't finish in the run's time
  window. Report it; don't extend windows without asking.
