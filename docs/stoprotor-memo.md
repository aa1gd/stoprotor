# StopRotor: decisions and status, for Isabel (2026-12-04)

Read this before the full-scale runs. How to run them: `docs/stoprotor-runbook.md`. The
details behind everything here: `docs/design/stoprotor.md`.

## Where things stand

- Everything is on `main` (PR #26, merged 2026-12-05). Clone and run: runbook "Quick start".
- **Godwin has decided what runs at full scale.** It is already set in each
  `experiments/stoprotor/*/params.yaml` (next two sections), so you don't edit anything.
- **Nothing has been run at full scale yet.** Start when Godwin says his preliminary small runs
  are done.

## What Godwin decided for the full-scale runs

| Decision | Why |
|---|---|
| **RotorLB changes 1 + 2 are on** for every StopRotor config, except two reference configs that measure what the changes add. A config name ending in `+ha+hb` has them on. | With plain RotorLB, no policy beat Opera at small scale. With the changes, policy 4 did. |
| **Policy 4 (n = 1, w = 1) is the headline**, run with both leftover metrics: `sum-n1-w1+ha+hb` and `max-n1-w1+ha+hb`. | On the elephant and shuffle workloads it is the only setting that was never more than a few percent behind Opera, and it was up to 10% faster. |
| **One naive reference:** `sum-n1+ha+hb` (the proposal's policy 1, which holds whatever is due). `sum-n1` without the changes is in Tier 2. | It shows why policy 4's "is waiting traffic hurt?" test is needed. |
| **Policy 4 without the changes** (`sum-n1-w1`) is in Tier 1. | Separates the policy's effect from the RotorLB changes' effect. |
| **Dropped the `sum`/`max` × n ∈ {1, 2, 3} × bumping on/off grid** (it was 10 of Tier 1's 11 configs). | At small scale, `sum` and `max` give identical results with bumping off, and only small, inconsistent differences with it on. Bumping on/off has no consistent winner once the changes are on. Every naive setting but one was slower than Opera, many by 20–100% (section below). |
| **n = 2 and n = 3 are only in Tier 2** (`sum-n2-w1+ha+hb`, `sum-n3-nobump+ha+hb`). | n = 3 with bumping off was the one naive setting that beat Opera (7%, one elephant per rack). It is worth checking at full scale, not worth a whole tier. |
| **Elephant loads:** `matching-1perrack-100MB` (best case) and `host-f75-100MB` in Tier 1. The rack and all-hosts-on-one-matching pairings move to Tier 3. | The best case and a neutral case are enough for the headline. |
| **Configs are listed by name** in `params.yaml` (`configs: tier1: [...]`). The name is parsed into the run's options, and it is exactly the name that appears in `runs.csv`. | Nothing to work out, and no matrix switch to forget. |

## The run list (queued)

`opera` runs at every load of every tier as the reference.

| Tier | StopRotor configs | Loads | Runs | Time, 1 at a time | Time, `--jobs 6` |
|---|---|---|---|---|---|
| **1** | `sum-n1-w1+ha+hb`, `max-n1-w1+ha+hb`, `sum-n1+ha+hb`, `sum-n1-w1` | Datamining 10/25/40%, Websearch 1/5/10%, shuffle, elephant `matching-1perrack-100MB` and `host-f75-100MB` | **45** | ~15 h | ~4 h |
| **2** | `sum-n1-w0.5+ha+hb`, `sum-n1-w2+ha+hb`, `sum-n2-w1+ha+hb`, `sum-n3-nobump+ha+hb`, `sum-n1-X15MB+ha+hb`, `sum-n1` | Datamining 25%, Websearch 5%, shuffle, elephant `matching-1perrack-100MB` | 24 | ~7 h | ~2 h |
| **3** | `sum-n1-w1+ha+hb`; Websearch's 30 MB check | elephant `rack-f100-100MB`, `matching-f100-100MB`; Websearch 5% | 6 | ~2 h | ~40 min |

Was 121 + 56 runs (~55 h). One command per tier, `experiments/stoprotor/run_all.py` (runbook
§2); it picks the number of parallel runs and checks the elephant best case for you. Elephant first: if policy 4 doesn't
beat Opera on `matching-1perrack-100MB`, stop and tell Godwin.

## Small-scale results: StopRotor with changes 1 + 2 vs Opera

24 racks, 6 switches, `--quick` flows; every flow completed. Mean flow completion time (FCT),
with the change from Opera. "No holds" means policy 4 found nothing worth holding, so the run is
identical to Opera.

| Workload | Opera | **Policy 4 + changes** (`sum-n1-w1+ha+hb`) | Policy 4 + changes, `max` | Policy 4, no changes | Naive + changes (`sum-n1+ha+hb`) | Naive, no changes |
|---|---|---|---|---|---|---|
| 1 elephant per rack, 20 MB, all on one matching | 24.45 ms | **21.96 ms, −10%** (p99 −14%) | 22.09 ms, −10% | 26.41 ms, +8% | 28.64 ms, +17% | 26.82 ms, +10% |
| 6 elephants per rack, 5 MB, all on one matching | 11.50 ms | **11.33 ms, −1%** | no holds, 0% | 11.69 ms, +2% | 18.98 ms, +65% | 14.37 ms, +25% |
| Elephants from 75% of hosts, 5 MB, random partners | 12.58 ms | no holds, 0% | no holds, 0% | no holds, 0% | 19.94 ms, +59% | 14.09 ms, +12% |
| Shuffle, 100 KB all-to-all | 13.80 ms | no holds, 0% | no holds, 0% | no holds, 0% | 16.80 ms, +22% (p99 +61%) | 13.54 ms, −2% (p99 +11%) |
| 1 elephant per rack + Datamining background, 25% / 40% load (elephants' FCT) | 33.9 / 30.5 ms | **41.6 / 32.0 ms, +23% / +5%** | — | — | — | — |

What this says:
- **Policy 4 + changes never loses on elephant-only or shuffle traffic, and wins when large flows
  line up on one switch's matching:** 10% on one elephant per rack, and 1% with 6 × 20 MB per
  rack (34.97 vs 35.23 ms), where capacity, not routing, is the limit.
- **It loses with mixed traffic.** With Datamining in the background, policy 4 also holds for
  the background's own large flows (333 holds instead of 30), and the elephants slow down. This
  is the main risk for the full-scale Datamining and Websearch runs. Change 3 (below) targets it.
- **Datamining and Websearch alone haven't been tested at small scale:** in the short `--quick`
  window no bulk flow finishes, so those runs only check the mechanics (low-latency p99 within
  1% of Opera's). Tier 1 is their first real test.
- **The changes only help with policy 4.** The naive policy gets *worse* with them, because each
  hold it makes strands relayed data that change 1 then re-relays, over and over.

## Leftover `sum` vs `max`, and bumping on vs off (why the grid was dropped)

84 small runs: `sum`/`max` × n ∈ {1, 3} × bumping on/off, plus policy 4 with each metric, each
with and without the changes, on the four elephant and shuffle workloads above.

- **`sum` (all of a switch's queued bulk bytes) vs `max` (its largest single flow):** identical
  in every run with bumping off. Opera reconfigures one switch per slice, so only one switch is
  ever due, and with no threshold both metrics just ask "is anything queued for it?". The metric
  only matters when comparing against a switch already held (bumping) or against X or w. There,
  the differences are small and go both ways (for example, naive n = 1 on one elephant per rack:
  `sum` +10%, `max` +16%; on 6 per rack: `sum` +25%, `max` +8%). For policy 4, `max` holds less
  often (a single flow passes "leftover ≥ waiting" less easily). With the changes, both give
  −10% on the best case.
- **Bumping on vs off:** with plain RotorLB, bumping on was better in every case (with it off, a
  held switch stays held as long as anything is queued). With the changes there is no consistent
  winner: off was better on the multi-elephant workloads (n = 1: +20% vs +59%) and gave the one
  naive win (n = 3, −7%), and on was better on shuffle. Policy 4 almost never bumps (at most once
  per run), so the setting doesn't matter for the headline.

## Decisions made while coding

| Decision | Why |
|---|---|
| A stop **holds a switch on its matching for one whole dwell** (u slices), renewed at each boundary while the policy keeps choosing it. | Shifting the switch's schedule by whole dwells keeps Opera's rule of one switch reconfiguring per slice, and RotorLB needs no new timing logic. Cost: a switch resumes up to one dwell after its traffic finishes. |
| The **controller lives in `RlbMaster`**, and the policies are its parameters. There is no separate `RotorController` component. | `RlbMaster` already sees every rack's bulk queues once per slice. |
| **All four policies are one rule.** A switch is eligible if leftover > 0, leftover ≥ X and leftover ≥ w · waiting. Eligible switches are ranked by leftover − w · waiting, and at most n are held. | X = 0, w = 0 gives the naive policy exactly (tested). |
| **Leftover** = remaining bytes of bulk (RotorLB) traffic queued for the switch's circuits, direct + relayed. `sum` adds them up; `max` takes the largest single flow. Low-latency traffic isn't counted. | Only bulk uses circuits directly. |
| **Waiting** = bulk bytes queued for the switch's other matchings, direct + relayed, over all of them (`wait_lookahead: 0`). | Relayed data is what a hold strands, so policy 4 must see it. |
| **Bumping on:** only one bump in progress at a time, so up to n + 1 switches can be held, the extra one for less than a dwell. | Without this rule, a chain of bumps held every switch. |
| **n ≤ u − 3** by default (`min_rotating: 3`, from the proposal). | Keeps enough switches rotating. |
| Racks route low-latency traffic on the **live map** after their first hold, and **share** held circuits with it. | NoStop stays bit-identical to Opera (tested). Reserving held circuits for bulk (`exclude`) is used only in the connectivity analysis. |
| The controller is **idealized**: it sees all queues, with 10 µs latency (deviation #18). | Same assumption RotorLB's master already makes. |
| Showing `STOPPED` in visualizer traces is moved to 5.8. | Nothing else needs it. |

## Why plain RotorLB can't use a held switch

1. Holding a switch **strands** data already relayed through a middle rack, when its next hop
   is on the held switch's other matchings. Holding one matching for a whole run finished *no*
   flows.
2. RotorLB lets a host use only **1/u of its NIC on any one circuit**, even a held one. So a held
   circuit adds little.

Connectivity: with held circuits shared (the default), the mean low-latency path stays at about
2.0 hops for n = 0–5. With them excluded it is 2.1 / 2.3 / 2.9 / 4.1 hops for n = 0–3, and 16%
of rack pairs have no path at n = 3.

## The five proposed changes

| # | Change | Status |
|---|---|---|
| 1 | **RotorLB aware of holds:** don't relay through a rack whose next hop a hold delays, and re-relay data already stranded. | **Done, on for the full-scale runs** (`+ha`, option `hold_aware`). |
| 2 | **Full circuit for a held switch:** a host may fill the held circuit instead of using 1/u of its NIC. | **Done, on for the full-scale runs** (`+hb`, option `held_boost`). Not yet at the bound (~22 ms vs ~17 ms at line rate): the host's NIC is oversubscribed, so the next step is a NIC-aware boost. |
| 3 | **Policy 4 counts the right things:** waiting = only stranded relayed data; leftover capped at one dwell of the circuit; a maximum hold length. | Proposed. Aimed at the mixed-traffic loss above. |
| 4 | **The held circuit carries other racks' traffic** too (proposal step 4, PLAN 5.9). | Proposed. Little expected on our workloads. |
| 5 | **Test where two hops are expensive:** one elephant per rack on one matching, plus background load, at full scale. | Elephant load `matching-1perrack-100MB` is in Tier 1. Background load not yet. |
