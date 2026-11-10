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
