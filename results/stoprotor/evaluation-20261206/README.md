# StopRotor evaluation package, December 6, 2026

Start with [the results report](../../../docs/results/stoprotor.md) and
[all comparisons](COMPARISONS.md). Tables use corrected max results; historical versions
remain in the complete raw archive. Missing legacy diagnostics are unknown, not zero.

## Files

- `runs.csv`: 81 unique cases, every saved summary metric, source roots and commits.
- `comparisons.csv`: all 69 StopRotor cases with the corresponding Opera mean and tails.
- `per_size.csv`, `hops.csv`, `connectivity.csv`: detailed statistics and graph analysis.
- `runtime.csv`, `provenance.json`: resources, case counts and source versions.
- PNG files: curated plots generated using authoritative corrected/new summaries.
- `archive/manifest.json`: per-file sizes/SHA-256 hashes, part hashes and whole-archive hash.
- `archive/local-runs.tar.gz.part*`: the entire retained local-runs tree, split at 48 MiB.
- `archive-verification.json`: all archived file contents verified against the manifest.

The split files are ordinary Git files, not Git LFS pointers. Git checkout includes the
actual raw data. Every retained file is included, including prior quick/diagnostic results,
old max outputs, new corrected max outputs, manifests, stdout, raw FCT/hold/slice/rack data,
and preparation/launch records. Files are archived byte-exact; original local results are
not moved or rewritten. The raw results are compressed for storage, not downsampled.

## Verify and restore

After building the project image, from the repository root in PowerShell:

```powershell
.\scripts\dev.ps1 run python3 -m rotortools.results_archive verify results/stoprotor/evaluation-20261206/archive/manifest.json
.\scripts\dev.ps1 run python3 -m rotortools.results_archive restore results/stoprotor/evaluation-20261206/archive/manifest.json --destination /work/recovered-results
```

Linux/Podman:

```bash
scripts/dev.sh run python3 -m rotortools.results_archive verify results/stoprotor/evaluation-20261206/archive/manifest.json
scripts/dev.sh run python3 -m rotortools.results_archive restore results/stoprotor/evaluation-20261206/archive/manifest.json --destination /work/recovered-results
```

Verification checks every compressed part and every uncompressed file. Restoration
produces `recovered-results/local-runs/`. It refuses to overwrite different existing
content and skips byte-identical files. It rejects unsafe paths, links and unexpected
archive members. Neither command runs SST. The original provenance paths `/work/local-runs/`
are recorded as they were at evaluation time; restoration elsewhere does not rewrite them.

To rerun an evaluation, use a fresh results directory, preserve completion mode and
record a new source commit. The standard tier commands are:

```powershell
$env:STOPROTOR_MEM = '24g'
.\scripts\dev.ps1 run env STOPROTOR_RESULTS_DIR=/work/new-evaluation python3 experiments/stoprotor/run_all.py --tier 1 --jobs 5 --stop-on-completion
```

Use `--tier 2` or `--tier 3` as appropriate. The supplemental cases and original workload,
parameter, baseline and input hashes are documented in the archived preparation manifests.
Prepared scripts pin their historical commits and should be inspected before reuse.

`tools/prepare_stoprotor_publication.py` regenerates a fresh publication package from the
original `/work/local-runs/` layout and refuses an existing package destination. It never
launches simulations. Preserve the published package before attempting a regeneration.
