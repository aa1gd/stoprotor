# StopRotor

ELEN6488 Final Project (Fall 2026) — Godwin Duan & Isabel Song.

StopRotor is a demand-aware extension of the [Opera](docs/papers/Opera.pdf) optical datacenter
network (itself built on [RotorNet](docs/papers/RotorNet.pdf)): when a large flow can't finish in one
rotor slot, the rotor switch carrying it pauses until the flow completes, while other traffic uses
Opera's always-available multi-hop expander paths. See the [proposal](docs/papers/StopRotor_Proposal.pdf).

- **Plan & progress:** [`PLAN.md`](PLAN.md)
- **Progress log:** [`docs/progress-log.md`](docs/progress-log.md)
- **Working conventions (for humans and Claude):** [`CLAUDE.md`](CLAUDE.md)
- **Running the full-scale StopRotor simulations (Isabel):** read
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
