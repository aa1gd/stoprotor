# StopRotor full-scale evaluation

Results from Isabel's Windows desktop, December 5-6, 2026. All evaluation runs used the
authors' 108-rack, 648-host Opera topology, single-threaded SST processes, and optional
completion-based termination with a simulation-time safeguard. Whole-dwell holds and
NIC boosting were unchanged during the evaluations. These are fixed-input/seed results,
not confidence intervals or evidence of performance on all traffic distributions.

**The strongest supported rule is sum-n1-w2+ha+hb.** It improves mean bulk flow completion
time over the original sum-w1 headline at all six mixed-workload load points. Opera is
still faster on five of those six points; Websearch 10% is near parity. Max-w2 is a
promising alternative tested only on Websearch 5%, with a mean-versus-tail tradeoff.

## Data and provenance

- [All 69 StopRotor/Opera comparisons](../../results/stoprotor/evaluation-20261206/COMPARISONS.md)
  and [comparison CSV](../../results/stoprotor/evaluation-20261206/comparisons.csv).
- [All 81 unique run summaries](../../results/stoprotor/evaluation-20261206/runs.csv),
  including flow counts, completion reasons, bulk mean/p99/max, low-latency mean/p99,
  holds/bumps, sampled hold occupancy, drops, routing/RTO counters, available NIC counters,
  runtime, source commit and source result root.
- [Per-size statistics](../../results/stoprotor/evaluation-20261206/per_size.csv),
  [hop statistics](../../results/stoprotor/evaluation-20261206/hops.csv),
  [standalone connectivity](../../results/stoprotor/evaluation-20261206/connectivity.csv),
  [batch resources](../../results/stoprotor/evaluation-20261206/runtime.csv), and
  [provenance](../../results/stoprotor/evaluation-20261206/provenance.json).
- [Complete raw-results archive and restoration instructions](../../results/stoprotor/evaluation-20261206/README.md).
  This includes the full retained `local-runs/` tree, old and corrected results, packet
  diagnostic traces already recorded, quick-test evidence, manifests, logs, and launch scripts.
  Original local files were read and hash-verified, not moved or rewritten.

There were **90 full simulations**: 45 original Tier 1, nine corrected max reruns, 24 new
Tier 2, six Tier 3, and six supplemental. The curated tables contain **81 unique cases**:
the nine corrected max runs replace their originals. Reused baseline copies do not add
simulations or unique cases. All original versions remain in the raw archive.

Tier 1 sum/Opera and uncorrected max outputs were produced at `40a6b65`. The corrected
max cases use `59e312a`; Tier 2, Tier 3, and supplemental runs use `524e31c`. The correction
changes largest-flow accounting; validated sum/Opera behavior, allocation, whole-dwell
timing, and NIC scheduling were preserved. Historical logged max fields in old results
remain historical and must not be treated as corrected accounting.

## Workloads and rules

Synthetic elephants are simultaneous 100 MB transfers with unique receivers. Cases are:
one flow per rack aligned to one switch matching; random host destinations with 75% of
hosts sending; random rack-pair destinations with six flows per rack; and one matching
with six flows per rack. Shuffle is 416,016 simultaneous inter-rack 100 KB transfers,
explicitly bulk-tagged. Datamining mixes tiny flows with large transfers reaching 1 GB;
in its 25% sample, 107/3,854 bulk flows carry about 96% of bytes. Websearch has continuing
arrivals over one second; at 5%, 590/21,270 flows are bulk and carry about 33% of bytes.

The primary cutoff is 15 MB. Tier 3's 30 MB Websearch control has no bulk flows. Load
labels describe the authors' generated inputs, not the fraction of active hosts.
Datamining arrival windows differ (400/150/100 ms at 10/25/40%); Websearch uses one second
at each load. Completion mode includes all future arrivals in its expected-flow count.

Rule names: `sum` is aggregate leftover, `max` is the largest remaining per-queue flow;
`n` is the allowed held-switch count; `w` penalizes traffic waiting on other matchings;
`X` is a minimum leftover threshold. `+ha` enables hold-aware RotorLB and `+hb` enables
NIC boosting. Bumping is enabled unless `nobump` is specified; a bumped switch finishes
its current dwell, so an extra held switch can appear briefly. `frac_slices_held` is a
sampled fraction with any hold, not an exact time integral or fraction of all rotors held.

## Mean completion times

Mean bulk FCT in milliseconds; lower is better. The max-w1 values below are corrected.

| Workload | Opera | Sum-w1 | Max-w1 | Sum-w2 |
|---|---:|---:|---:|---:|
| Datamining 10% | 300.09 | 377.94 | 377.40 | 343.66 |
| Datamining 25% | 289.45 | 377.16 | 377.16 | 347.31 |
| Datamining 40% | 346.94 | 417.74 | 410.41 | 394.74 |
| Websearch 1% | 37.523 | 43.454 | 43.454 | 42.952 |
| Websearch 5% | 47.890 | 54.848 | 54.182 | 51.561 |
| Websearch 10% | 62.648 | 64.181 | 63.431 | 62.495 |

![Mixed-workload mean FCT normalized to Opera](../../results/stoprotor/evaluation-20261206/mixed_workloads.png)

Sum-w2 improves over sum-w1 by 9.1%, 7.9%, and 5.5% on Datamining, and 1.2%, 6.0%, and
2.6% on Websearch. It remains 14-20% slower than Opera on Datamining. Its 0.24% mean
advantage on Websearch 10% is near parity and should not be generalized from one input.
At that load, bulk p99 is 95.626 versus Opera's 95.980 ms, and both rounded worst-flow
times are 113.26 ms. Low-latency results are retained separately in the run summaries.

## Aligned elephants and uniform traffic

| Case | Opera mean ms | Sum-w1 mean ms | Change |
|---|---:|---:|---:|
| Matching, one flow/rack | 112.09 | 99.898 | -10.88% |
| Random hosts, 75% active | 181.21 | 181.21 | 0% |
| Random rack pairing, six flows/rack | 185.38 | 185.38 | 0% |
| Matching, six flows/rack | 182.17 | 176.29 | -3.23% |
| Shuffle, 100 KB | 58.157 | 58.157 | 0% |

![Elephant and shuffle mean comparisons](../../results/stoprotor/evaluation-20261206/elephant_shuffle.png)

Matching alignment produces a repeatable benefit in these inputs, which shrinks with
six flows sharing each rack pair. Dense-matching max-w1 has byte-identical FCT output to
sum-w1. The random-rack sum-w1 case makes zero holds and is byte-identical to Opera.
Waiting-aware shuffle cases make zero holds. Preserving rotation is useful for uniform
demand, while the naive and three-held configurations substantially degrade it.

## Tier 2 sweeps and the incomplete case

![Tier 2 rule sweep](../../results/stoprotor/evaluation-20261206/tier2_sweep.png)

Increasing the waiting weight from 1 to 2 helps mixed workloads. Weight 0.5, two held
rotors, the 15 MB leftover threshold, and plain naive stopping do not improve over w2.
The three-held/no-bumping configuration is poor across workloads. Its Datamining case
reaches the 2 s safeguard at **3,840/3,854 complete**. All 14 missing flows are 1 GB,
representing 13.1% of bulk flows. Its reported 454.33 ms bulk mean excludes them and is
censored; it must not be ranked against complete runs. Their elapsed times alone imply
an eventual bulk-mean lower bound of about 644.69 ms.

In that case, all three rotors are held in 99.6% of sampled slices. Near the cutoff,
a switch with about 447 MB leftover is denied a hold because slots are full while other
switches renew much smaller backlogs. This supports an allocation/fairness hypothesis,
not a demonstrated per-flow cause. The rule also removes the waiting guard and disables
bumping, so rotor count alone is not isolated. The graph remains connected.

## Websearch average-versus-tail tradeoff

| Websearch 5% rule | Bulk mean ms | Bulk p99 ms | Worst bulk flow ms |
|---|---:|---:|---:|
| Opera | 47.890 | 68.424 | 75.476 |
| Sum-w1 | 54.848 | 80.059 | 133.87 |
| Corrected max-w1 | 54.182 | 81.494 | 104.50 |
| Sum-w2 | 51.561 | 78.791 | 156.56 |
| Max-w2 | 50.812 | 77.244 | 149.08 |

![Websearch mean and tail tradeoffs](../../results/stoprotor/evaluation-20261206/websearch_5_tails.png)

Max-w2 is 6.1% slower than Opera in mean, compared with sum-w2's 7.7% penalty. It resolves
one outlier but creates another: host 294 to 470 improves from 156.56 to 46.18 ms, while
host 443 to 598 worsens from 57.78 to 149.08 ms (Opera: 45.44 ms). Better averages therefore
do not establish fair service for every flow. Corrected max-w1 retains the smaller worst
flow in this comparison. A separately planned packet-tracing replay was **not run**.

## Control, connectivity, resources, and limits

The Tier 3 Websearch 30 MB pair completes every flow with zero holds and byte-identical
FCT files. Its all-flow mean is 2.4057 ms, which is not comparable to the bulk means above
because the cutoff changes transport classification. All 12 Tier 3/supplemental cases
complete all 122,914 flow instances; the earlier three-held Datamining case remains capped.

![Standalone hop-count analysis](../../results/stoprotor/evaluation-20261206/connectivity.png)

The retained full-result checks found no disconnected shared-graph slices, overlapping
rotor reconfigurations, or max-greater-than-sum violations in corrected/new controller
logs. The new Tier 3/supplemental cases have zero switch drops, no-route events, and RTOs.
These checks do not prove absence of queueing or fairness problems. NIC expiry, re-relay,
and NACK counters can be nonzero. `max_queue_bytes` is an output-port high-water statistic,
not aggregate queued bytes or process memory. Legacy unavailable counters remain blank.

All full batches used a 24 GiB container cap and at most five independent single-threaded
SST jobs. Tier 3/supplemental took 124.1 minutes, peaking at 8.461 GiB with no swap/OOM.
See runtime.csv for the other batches. Per-row `peak_mb_so_far` is a cumulative child-process
high-water statistic and must not be interpreted as an isolated job's RSS. Different job
mixes prevent controlled wall-time comparisons across the batches.

## Reproduction and remaining work

Use the container wrappers. Restoration/verification commands and the complete retained
launch/provenance records are described in the package README. To rerun, choose a **fresh**
STOPROTOR_RESULTS_DIR and explicitly pass `--stop-on-completion`; do not overwrite the
restored historical roots. Old prepared launch scripts pin historical commits and are
provenance records, not commands to run blindly from a newer checkout.

The raw package includes quick/C++/Python validation evidence and the original small
diagnostic replays. Publication adds archive verification/restoration tests and regenerates
tables/plots from saved data without starting SST. No new simulation policy is introduced.

Next priorities are explaining outlier delays, testing whether max-w2 generalizes, and
isolating NIC-boost and three-held/bumping effects. Published Clos/expander baseline
overlays and partner sign-off remain outstanding for full PLAN 5.7 acceptance. The step
remains unchecked. No PR or merge into main is part of this publication.
