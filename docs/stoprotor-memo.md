# StopRotor: decisions and status, for Isabel (2026-12-04)

Read this before the full-scale runs. How to run them: `docs/stoprotor-runbook.md`. The
details behind everything here: `docs/design/stoprotor.md`.

## Where things stand

- The code for PLAN 5.1–5.6 is in PR #26, still open for Godwin's review.
- **Nothing has been run at full scale.** Godwin is running preliminary small simulations first.
  Start Tier 1 only after he says which configurations to run (see the last section).

## Decisions made while coding

| Decision | Why |
|---|---|
| A stop **holds a switch on its matching for one whole dwell** (u slices), renewed at each boundary while the policy keeps choosing it. | Shifting the switch's schedule by whole dwells keeps Opera's rule of one switch reconfiguring per slice, and RotorLB needs no new timing logic. Cost: a switch resumes up to one dwell after its traffic finishes. |
| The **controller lives in `RlbMaster`**, and the policies are its parameters. There is no separate `RotorController` component. | `RlbMaster` already sees every rack's bulk queues once per slice. |
| **All four policies are one rule.** A switch is eligible if leftover > 0, leftover ≥ X and leftover ≥ w · waiting. Eligible switches are ranked by leftover − w · waiting, and at most n are held. | X = 0, w = 0 gives the naive policy exactly (tested). |
| **Leftover** = remaining bytes of bulk (RotorLB) traffic queued for the switch's circuits, direct + relayed. `sum` adds them up; `max` takes the largest single flow. Low-latency traffic isn't counted. | Only bulk uses circuits directly. |
| **Waiting** = bulk bytes queued for the switch's other matchings, direct + relayed. The experiments count all of the other matchings (`wait_lookahead: 0`). | Relayed data is what a hold strands, so policy 4 must see it. |
| **Bumping on:** only one bump in progress at a time, so up to n + 1 switches can be held, the extra one for less than a dwell. | Without this rule, a chain of bumps held every switch. |
| **n ≤ u − 3** by default (`min_rotating: 3`, from the proposal). | Keeps enough switches rotating. |
| Racks route low-latency traffic on the **live map** after their first hold, and **share** held circuits with it. | NoStop stays bit-identical to Opera (tested). Reserving held circuits for bulk (`exclude`) is used only in the connectivity analysis. |
| The controller is **idealized**: it sees all queues, with 10 µs latency (deviation #18). | Same assumption RotorLB's master already makes. |
| Showing `STOPPED` in visualizer traces is moved to 5.8. | Nothing else needs it. |

## What we found at small scale (24 racks, 6 switches)

1. **With plain RotorLB, no policy beat Opera.**
   - Holding a switch **strands** data already relayed through a middle rack, when its next hop
     is on the held switch's other matchings. Holding one matching for a whole run finished
     *no* flows.
   - RotorLB lets a host use only **1/u of its NIC on any one circuit**, even a held one. So a
     held circuit adds little.
2. **With changes 1 + 2 (below) and policy 4, StopRotor beats Opera:**
   - one 20 MB elephant per rack, all on one matching: 21.96 ms mean vs Opera's 24.45 (**10%
     faster**, max 14% faster);
   - 6 elephants per rack: 1–2% faster.
   - The naive policy gets *worse* with the changes: it holds whichever switch is due, which
     strands data, and change 1 then re-relays it over and over.
3. **Connectivity:**
   - with held circuits shared (the default), the mean low-latency path stays at about 2.0 hops
     for n = 0–5;
   - with them excluded, it is 2.1 / 2.3 / 2.9 / 4.1 hops for n = 0–3, and 16% of rack pairs
     have no path at n = 3.

## The five proposed changes

| # | Change | Status |
|---|---|---|
| 1 | **RotorLB aware of holds:** don't relay through a rack whose next hop a hold delays, and re-relay data already stranded. | **Done**, option `hold_aware` (off by default). |
| 2 | **Full circuit for a held switch:** a host may fill the held circuit instead of using 1/u of its NIC. | **Done**, option `held_boost` (off by default). It doesn't yet reach the bound (~17 ms vs 22 ms): the host's NIC is oversubscribed, so the next step is a NIC-aware boost. |
| 3 | **Policy 4 counts the right things:** waiting = only stranded relayed data; leftover capped at one dwell of the circuit; a maximum hold length. | Proposed. |
| 4 | **The held circuit carries other racks' traffic** too (proposal step 4, PLAN 5.9). | Proposed. |
| 5 | **Test where two hops are expensive:** one elephant per rack on one matching, plus background load, at full scale. | New elephant load added (below); background load not yet. |

## What this means for your runs (once Godwin decides)

- **Turning the changes on:** set `rlb_changes: {hold_aware: 1, held_boost: 1}` under `matrix:`
  in each `experiments/stoprotor/*/params.yaml`. StopRotor config names then get `+ha+hb`
  (e.g. `sum-n1-w1+ha+hb`). The `opera` reference is unchanged. Results with and without the
  changes go in the same `runs.csv` and never mix.
- **New elephant load:** `matching-1perrack-100MB` (one 100 MB elephant per rack, all on one
  matching). This is StopRotor's best case; run it first.
- **Policy 4 is the likely headline.** Its configs (`-w0.5`, `-w1`, `-w2`) are in Tier 2 today.
  Godwin may move them into Tier 1.
- **Run cost** (one run at a time, measured Opera runs): Tier 1 is now 121 runs, about 39 h;
  Tier 2 is 56 runs, about 16 h. Use `--jobs` with enough `STOPROTOR_MEM` (runbook §3).
