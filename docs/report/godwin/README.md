# Godwin's ELEN6488 project report

`main.pdf` is the built report: 8 pages, IEEE two-column (`IEEEtran` conference class), including
figures, references and an appendix of reproduced RotorNet and Opera figures. Isabel writes her own
report separately.

| File | What it is |
|---|---|
| `main.tex` | The paper source |
| `refs.bib` | References (RotorNet, Opera, SST, NDP, workloads, related work, repositories) |
| `IEEEtran.cls`, `IEEEtran.bst` | IEEE class and bibliography style (TeX Live copies, LPPL), so the folder builds anywhere |
| `figures/` | Every figure the paper uses (the folder is self-contained, e.g. for Overleaf) |
| `make_figures.py` | Regenerates the five plot PDFs in `figures/` from committed result tables (no simulation) |

## Where each figure comes from

- `viz_*.png`: headless-Chrome screenshots of the visualizer (`scripts/dev.sh viz`), cropped:
  RotorNet scenarios 2 and 3 (slot 1), Opera H (slice 1, rack 0 → 107) and Opera F (slice 6, rack 0 → 7).
- `hold_schedule.pdf`, `stop_sweep.pdf`, `stop_all.pdf`: from
  `results/stoprotor/evaluation-20261206/comparisons.csv` (Isabel's full-scale runs); the schedule is illustrative.
- `sr_tradeoff.pdf`, `sr_heatmap.pdf`: from `results/seriesrotor/graph/summary.csv` and
  `results/seriesrotor/small/summary.csv`.
- `rotornet_*.png`, `opera_*.png`: copies of `results/rotornet/*` and `results/opera/*` plots.
- `seriesrotor-4x4.png`: copy of `docs/design/figures/seriesrotor-4x4.png`.

## Rebuild

```bash
scripts/dev.sh run python3 docs/report/godwin/make_figures.py   # plots (container)
cd docs/report/godwin
pdflatex main && bibtex main && pdflatex main && pdflatex main   # needs a TeX Live install, or upload the folder to Overleaf
```
