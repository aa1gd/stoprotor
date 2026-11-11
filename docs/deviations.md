# Deviations from the Papers

Every place our replication differs from RotorNet / Opera methodology, why, and expected impact.

| # | Step | Paper did | We do | Why | Expected impact |
|---|------|-----------|-------|-----|-----------------|
| — | — | RotorNet §7.2 Fig 8b plots commercial-trace points (Microsoft, FB) | Synthetic traffic only | Traffic-matrix heatmaps are not published as data | Fig 8b/c missing the commercial-trace markers |
| 2 | P0.3 | opera-sim built with g++-7 | Built with Ubuntu 24.04's g++ 13, no source changes for compilation | g++-7 is not packaged for Ubuntu 24.04 | None observed: 3:1 Clos reproduces the published Fig 7 (1% load) FCTs exactly, 202/202 flows |
| 3 | P0.3 | opera-sim flow loaders read `vtemp[0..3]` for every line | One-line patch skips lines with fewer than 4 fields (all 9 `main*.cpp`) | Any flow file ending in a newline segfaulted (undefined behavior on the trailing blank line) | None for valid input; the published flow files have no trailing newline |
| 4 | P0.3 | NSDI results used `dynexp_N=108_k=12_5paths.txt` (Dropbox, per opera-sim README) | Repo's `dynexp_N=108_k=12_1path.txt` (the file the authors' run.sh scripts name) | Dropbox link no longer serves the file | opera-sim Opera FCTs match the published ones for only 4/12 early flows (others differ by a few µs, i.e. different paths). Phase 3 cross-validation uses the same 1-path file for both simulators |
