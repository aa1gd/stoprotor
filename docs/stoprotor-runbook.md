# StopRotor runbook: full-scale runs (PLAN 5.7)

For Isabel's desktop. **Don't start Tier 1 until Godwin gives the go-ahead** (PLAN Phase 5).
Read `docs/stoprotor-memo.md` first (decisions and status). Design: `docs/design/stoprotor.md`.

Every command below is shown for Windows (`.\scripts\dev.ps1`) and Linux (`scripts/dev.sh`).
They are otherwise identical. All runs happen in the container; nothing needs to be installed
on the host.

## 0. Once: build the image and check that everything passes

```powershell
git switch main; git pull
.\scripts\dev.ps1 build
.\scripts\dev.ps1 test
```
```bash
git switch main && git pull
scripts/dev.sh build && scripts/dev.sh test
```

`test` ends with `ALL TESTS PASSED`. It includes a `--quick` run of every StopRotor workload
(24 racks; about 2 minutes in total).

## 1. What a run is

Each workload has a script and a parameter file:

| Workload | Script | Loads |
|---|---|---|
| Datamining (authors' Fig 7 flow files, 15 MB cutoff) | `experiments/stoprotor/datamining/run.py` | 10, 25, 40% |
| Websearch (authors' Fig 9 flow files, 15 MB cutoff; Tier 3 checks the paper's 30 MB) | `experiments/stoprotor/websearch/run.py` | 1, 5, 10% |
| Shuffle (authors' Fig 8 file, all bulk) | `experiments/stoprotor/shuffle/run.py` | 100 KB |
| Contrived elephants (100 MB per host; host, rack and one-matching pairings) | `experiments/stoprotor/elephant/run.py` | `host-f75-100MB`, `rack-f100-100MB`, `matching-f100-100MB`, `matching-1perrack-100MB` (StopRotor's best case) |
| Connectivity (graph analysis only, no SST; ~1 min) | `experiments/stoprotor/connectivity/run.py` | — |

A **configuration** is a policy setting; its name says what it is:

| Name | Meaning | Tier |
|---|---|---|
| `opera` | Opera, no stops (the reference) | 1 |
| `sum-n2` | stop up to n = 2 switches, leftover = sum of queued bytes, bumping on | 1 |
| `max-n1` | n = 1, leftover = largest queued flow, bumping on | 1 |
| `sum-n3-nobump` | n = 3, bumping off | 1 |
| `max-n1-X15MB` | n = 1, stop only if leftover ≥ X = 15 MB | 2 |
| `sum-n1-w0.5` | n = 1, stop only if leftover ≥ 0.5 × traffic waiting for the switch's other matchings | 2 |
| `opera-30MB`, `sum-n1-30MB` | Websearch at the paper's 30 MB cutoff (no flow is bulk, so they must be equal) | 3 |

List the exact runs before starting (fast, runs nothing):

```powershell
.\scripts\dev.ps1 run python3 experiments/stoprotor/datamining/run.py --tier 1 --list
```
```bash
scripts/dev.sh run python3 experiments/stoprotor/datamining/run.py --tier 1 --list
```

Run counts: **Tier 1** 121 runs (Datamining 33, Websearch 33, shuffle 11, elephant 44).
**Tier 2** 56 runs (14 per workload). **Tier 3** 2 runs.

## 2. Running

```powershell
$env:STOPROTOR_MEM = "16g"      # per container; see section 3
.\scripts\dev.ps1 run python3 experiments/stoprotor/elephant/run.py --tier 1 --jobs 2
```
```bash
STOPROTOR_MEM=16g scripts/dev.sh run python3 experiments/stoprotor/elephant/run.py --tier 1 --jobs 2
```

Options:
- `--tier 1 2` runs several tiers. The default is the `tiers` line of `params.yaml` (Tier 1).
- `--configs opera sum-n1` and `--loads 25` restrict the matrix.
- `--jobs N` runs N simulations at once (default 1).
- **Resumable:** each finished run is appended to `results/stoprotor/<workload>/runs.csv`.
  Rerunning the same command skips runs already in it, so a crash or Ctrl-C loses only the
  runs in progress.
- `--replot` rebuilds tables and plots from `runs.csv` and the raw files without simulating.
- **RotorLB changes for holds** (memo, design doc §8): `rlb_changes: {hold_aware: 1, held_boost: 1}`
  under `matrix:` in `params.yaml` turns them on for every StopRotor config and adds `+ha+hb` to
  its name. Godwin decides whether they are on before you start.
- Tier 2 uses `tier2_n` from `params.yaml` (default 1). After Tier 1, set it to the best n
  (ask Godwin) before running Tier 2.

Suggested order: **elephant** first (the case StopRotor is designed for; if it doesn't beat
Opera there, stop and report), then shuffle, Datamining, Websearch. Then connectivity:

```bash
scripts/dev.sh run python3 experiments/stoprotor/connectivity/run.py
```

## 3. Time and memory

From the Opera reproduction runs on Godwin's i7-1260P, one run at a time
(`docs/progress-log.md`, step 3.6). A StopRotor run should cost about the same as the Opera
run of the same workload and load; the elephant figure is an estimate.

| Workload | Per run | Peak memory per run |
|---|---|---|
| Datamining (one load) | ~25 min (Fig 7: 70 min for the 3 loads) | ≤ 1.3 GB |
| Websearch (one load) | ~20 min (Fig 9: 56 min for the 3 loads; 10% is the slowest) | ≤ 3.8 GB (10%) |
| Shuffle | ~5 min | ~1.6 GB |
| Elephant (100 MB, one pairing) | ~20 min (estimate) | ~2 GB (estimate) |

That is about 3.5 h per configuration for Tier 1 (11 runs each), so, one run at a time:
**Tier 1 (121 runs) about 39 h; Tier 2 (56 runs) about 16 h; Tier 3 about 40 min.** With
`--jobs 3`, divide by about 3.

- **`STOPROTOR_MEM`** caps the whole container, so it must cover all `--jobs` runs together:
  allow about 4 GB per job, e.g. `--jobs 3` with `STOPROTOR_MEM=12g`. Leave at least 4 GB of
  the machine's RAM free for Windows.
- Each simulation is single-threaded, so `--jobs` up to (physical cores − 1) is fine if the
  memory fits.
- Run **one** workload script at a time; use `--jobs` for parallelism inside it.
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

```bash
git switch -c phase5/5.7-results-<workload>
git add results/stoprotor/<workload>/runs.csv results/stoprotor/<workload>/*.csv results/stoprotor/<workload>/*.png
git commit -m "[P5.7] <workload> Tier 1 results"
git push -u origin HEAD
gh pr create --title "[P5.7] <workload> Tier 1 results" --body "Machine, STOPROTOR_MEM, --jobs, total wall time; anything that failed."
```

Keep `raw/` local (or zip it somewhere shared) in case a figure needs rebuilding. Note any
run that failed or looked wrong in the PR body.

## 6. If something goes wrong

- **Out of memory** (the container is killed, `runs.csv` stops growing): lower `--jobs` or
  raise `STOPROTOR_MEM`. Rerun the same command; it resumes.
- **`missing flow file`**: the authors' flow files come with the image (`/opt/opera-sim`).
  Rebuild the image (`build`).
- **A run's `flows_done` is less than `flows`**: some flows didn't finish in the run's time
  window. Report it; don't extend windows without asking.
