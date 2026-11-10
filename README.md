# StopRotor

ELEN6488 Final Project (Fall 2026) — Godwin Duan & Isabel Song.

StopRotor is a demand-aware extension of the [Opera](docs/papers/Opera.pdf) optical datacenter
network (itself built on [RotorNet](docs/papers/RotorNet.pdf)): when a large flow can't finish in one
rotor slot, the rotor switch carrying it pauses until the flow completes, while other traffic uses
Opera's always-available multi-hop expander paths. See the [proposal](docs/papers/StopRotor_Proposal.pdf).

- **Plan & progress:** [`PLAN.md`](PLAN.md)
- **Progress log:** [`docs/progress-log.md`](docs/progress-log.md)
- **Working conventions (for humans and Claude):** [`CLAUDE.md`](CLAUDE.md)

Everything (SST simulator, reference simulator, analysis, visualizer) runs in a container so it
works identically on Linux (Podman/Docker) and Windows 11 (Docker Desktop). Setup instructions
will land here with Phase 0.2.
