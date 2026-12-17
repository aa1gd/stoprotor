# Review queue: merged work a human has not reviewed yet

Godwin asked on 2026-11-11 for these PRs to be merged so work could continue, with a note to
come back to them. Each item lists what deserves a close look. When you have reviewed one, tick
it and add your name and the date.

## ☐ PR #18 — [P3.4] Bulk transport and flow classification
- **D14 (`docs/decisions.md`, `docs/design/opera-bulk.md` §5):** we ported opera-sim's
  centralized, per-host `RlbMaster` faithfully, instead of reusing our per-rack RotorLB from
  step 1.4.
- **Interpretation of the acceptance criterion.** PLAN says "a lone 100 MB flow achieves ≥ 90% of
  line rate over its direct slots". We test the steady-state rate against the rate a host can
  use: 95% on 24 racks, 97% on 108. End to end, the 100 MB FCT gives 8.21 Gb/s, because two-hop
  needs about 2 cycles of pipeline fill (`tests/python/test_bulk.py`).
- **Deviation #13:** stale bulk expires in the host NIC (`PacketEngine::rlbPurgeStale`). Without
  it, a short low-latency burst triggered a self-sustaining NACK storm.
- **`RlbMaster::decide`:** the rule "every switch whose new matching started within this tick"
  generalizes it to the RotorNet mode.

## ☐ PR #19 — [P3.5] Cross-validation against opera-sim
- **Decided (Godwin 2026-11-11):** the < 10 KB difference is small; noted as deviation #16.
- **The < 10 KB gap:** ours is 17–20% faster. opera-sim adds a constant 2–4.5 µs to every small
  flow, and the root cause inside opera-sim is not pinned down (`docs/results/opera.md`).
- **Flow matching** (`experiments/opera/xval/run.py`, `match()`): start times round-trip through
  opera-sim's 6-decimal millisecond output.

## ☐ PR #20 (P3.6) — Opera replication experiments (Figs 7, 8, 9), run overnight 2026-11-11
- **Decided (Godwin 2026-11-11):** no full 10 s Fig 7 runs for now (noted in #14); the
  published-file difference is noted, not pursued (#15); Fig 9 is good enough for now (#14).
  Recorded in `docs/results/opera.md`, "Decisions on the remaining differences".
- **Arrival windows (deviation #14):** Fig 7 simulates 0.1–2 s of the authors' 10 s flow files.
  Low-latency comparisons are unaffected (in-window per-flow ratio 0.98–1.00). Bulk at 25–40%
  is window-biased, and 1 GB flows are censored at loads ≥ 10%. Is a longer high-load run
  worth about 3 h per load?
- **Published bulk ≠ pinned opera-sim:** for Datamining bulk flows, ours = opera-sim built from
  commit `c098613` (ratio 1.0000), but the authors' published files are 14–54 ms slower per flow.
  We report against both; check that you agree the published run must have used a different
  build (`docs/results/opera.md`, "Published-output check").
- **Fig 9 gap = 5-path vs 1-path topology:** confirmed with opera-sim itself (1.2–1.3×). Fine
  to present as "trend reproduced"?
- **D15:** baselines come from published outputs, not re-runs.

## ☐ P6.2 — Godwin's report draft (`docs/report/godwin/main.pdf`), written overnight 2026-12-16
- Read the whole PDF; it is written in your voice ("my partner", "my small-scale runs").
- **Credit split:** full-scale StopRotor numbers (Figs 3, 4) are Isabel's runs and are credited to
  her; tail analysis and the w2 validation are mentioned briefly, as REPORTPLAN asks.
- **Title** ("Holding and Stacking Rotors: …") and the conclusion's recommendation
  (programmable hot slot + direct-wait + NIC-aware boost) are my choices; change freely.
- Revised 2026-12-17 at Godwin's request: only the RotorNet and Opera papers are cited, the
  related-work section was dropped (Section II now covers it), the repository section points to the
  public GitHub repo, and the conclusion mentions future AI workloads (all-reduce, MoE all-to-all).
