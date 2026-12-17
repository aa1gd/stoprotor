# StopRotor

ELEN6488 Optical Interconnects final project (Fall 2026), by Godwin Duan and Isabel Song.
Public repository: https://github.com/aa1gd/stoprotor

We reproduced [RotorNet](docs/papers/RotorNet.pdf) (SIGCOMM '17) and [Opera](docs/papers/Opera.pdf)
(NSDI '20) in our own SST simulator, built a step-through visualizer for both, and then tested two
demand-aware extensions that try to give hot rack pairs and long flows more direct bandwidth:

- **StopRotor** holds a rotor switch on its current matching while bulk traffic for it remains,
  with hold-aware RotorLB, held-circuit boosting and bumping. It is 10.9% faster than Opera on
  elephants aligned with one matching, the same on random elephants and shuffle, and slower on
  mixed Datamining/Websearch traffic.
- **SeriesRotor** puts a selector rotor in series with each rotor so that one matching in the cycle
  can follow the hot pairs, with a direct-wait RotorLB. A "programmable hot slot" variant gains
  4–12% on hot matchings but loses on mispredicted traffic.

## Reports and results

| What | Where |
|---|---|
| Godwin's report (8 pages, IEEE) | [`docs/report/godwin/main.pdf`](docs/report/godwin/main.pdf) |
| RotorNet and Opera reproductions, paper vs. ours | [`docs/results/rotornet.md`](docs/results/rotornet.md), [`docs/results/opera.md`](docs/results/opera.md) |
| StopRotor full-scale evaluation | [`docs/results/stoprotor.md`](docs/results/stoprotor.md), raw archive in [`results/stoprotor/evaluation-20261206/`](results/stoprotor/evaluation-20261206/) |
| SeriesRotor results | [`docs/results/seriesrotor.md`](docs/results/seriesrotor.md) |
| Design notes | [`docs/design/`](docs/design/) |
| Presentation slides | [`docs/Stoprotor Presentation.pptx`](docs/Stoprotor%20Presentation.pptx) |

## Repository map

| Path | Contents |
|---|---|
| `sst/rotorsim/` | SST element library in C++ (racks, rotor switches, RotorLB, NDP, StopRotor controller, direct-wait) |
| `tools/rotortools/` | Python package: topologies, schedules, workloads, experiment harnesses, analysis |
| `configs/` | SST configuration scripts |
| `experiments/<network>/<figure>/` | One `run.py` and `params.yaml` per reproduced figure or experiment |
| `results/` | CSV summaries and plots written by the experiments |
| `viz/` | The visualizer (static HTML/JS, no build step) and its teaching scenarios |
| `tests/` | pytest, C++ unit and visualizer tests (`scripts/dev.sh test`) |
| `docker/`, `scripts/` | The container image and the `dev.sh` / `dev.ps1` wrappers |

Project process: [`PLAN.md`](PLAN.md) (plan and progress), [`docs/progress-log.md`](docs/progress-log.md),
[`docs/decisions.md`](docs/decisions.md), [`docs/deviations.md`](docs/deviations.md), and
[`CLAUDE.md`](CLAUDE.md) (working conventions). To run the full-scale StopRotor simulations, read
[`docs/stoprotor-memo.md`](docs/stoprotor-memo.md), then follow the "Quick start" in
[`docs/stoprotor-runbook.md`](docs/stoprotor-runbook.md).

## Setup

Everything (SST simulator, reference simulator, analysis, visualizer) runs in a container so it
works identically on Linux and Windows. The only host requirements are **git** and **Podman or
Docker**: no compose plugin, no local compilers, no local Python.

### Linux (Fedora: rootless Podman)
```bash
scripts/dev.sh build          # first build compiles SST-core 16.0.0 (~5-10 min)
scripts/dev.sh test           # smoke test: SST version + build/run a custom element
scripts/dev.sh shell          # interactive shell; the repo is mounted at /work
scripts/dev.sh run sst --version
```
`dev.sh` prefers Podman, falls back to Docker, and handles SELinux labels (`:z`) and UID mapping
(`--userns=keep-id`) so files you create in the container stay owned by you.

### Windows 11 (Docker Desktop)
Start Docker Desktop, then in PowerShell from the repo root:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # once per terminal, if scripts are blocked
.\scripts\dev.ps1 build
.\scripts\dev.ps1 test
.\scripts\dev.ps1 shell
.\scripts\dev.ps1 run sst --version
```
Tip: for faster compiles, clone the repo inside the WSL2 filesystem (e.g. `\\wsl$\Ubuntu\home\...`)
and use `scripts/dev.sh` from a WSL shell; bind mounts from `C:\` are slower.

### Visualizer (step through a simulation slot by slot)
```bash
scripts/dev.sh viz            # Windows: .\scripts\dev.ps1 viz
```
Then open http://localhost:8080.

![rotorsim visualizer: RotorLB on a permutation](docs/img/viz-overview.png)

**New to RotorNet and Opera? Start with [`docs/learn-rotornet-opera.md`](docs/learn-rotornet-opera.md)**,
a guided tour of the scenarios that explains how both networks work. Reference for every panel: [`docs/visualizer.md`](docs/visualizer.md). Pick a teaching scenario from the dropdown, or "Open trace…" for any
`rotorsim-trace` file (`python3 -m rotortools.trace ... -o my.trace.json`, see
[`docs/trace-format.md`](docs/trace-format.md)). Keys: ←/→ step, space play, Home/End.

### Optional: SST-elements
`scripts/dev.sh build --with-elements` (or `.\scripts\dev.ps1 build -WithElements`) also builds
SST-elements 16.0.0 (merlin, etc.). Our own simulator does not need it, and it adds a long compile.
