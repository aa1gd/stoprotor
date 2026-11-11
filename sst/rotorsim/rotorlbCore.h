// RotorLB math, independent of SST so it can be unit-tested (PLAN 1.4).
//
// Line-by-line port of the authors' fluid model (TritonNetworking/rotornet, commit 1ac89e5,
// Figure8a_throughput16racks/RotorNet_model/{RotorLB.m, fairshare1.m}; BSD-3, Copyright 2017
// Regents of the University of California), which implements RotorNet Algorithm 1.
// Loop orders, the zero tests, and the `tol` rounding are kept identical on purpose: the SST
// RotorLB must reproduce RotorLB.m per cycle (PLAN 1.4).
#ifndef ROTORSIM_ROTORLBCORE_H
#define ROTORSIM_ROTORLBCORE_H

#include <vector>

namespace rotorsim::rlb {

using Vec = std::vector<double>;
using Mat = std::vector<Vec>; // Mat[row][col]

// fairshare1.m: max-min fair share of `alloc` over the positive entries of v0 (water filling).
// Returns how much each entry is served (never more than v0[i] for positive entries).
Vec fairshare1(const Vec& v0, double alloc);

// RotorLB.m "bidirectional step" at one receiver (RotorNet Algorithm 1, Phase 2; Fig 5).
//   offers[d][j]  sender d's local queue for final destination j (after its phase 1)
//   cap[d]        sender d's remaining capacity on its circuit to this receiver
//   ownL[j]       this receiver's local queue for j (after its own phase 1)
//   ownNsum[j]    sum over sources of this receiver's stored two-hop queue for j
//   linkcap       capacity of one circuit for one slot
//   tol           rounding quantum (RotorLB.m: 1e-8 in units where a rack's slot capacity is 1)
// Senders d must be ordered by increasing rack index (RotorLB.m's `con = find(...)`).
// Returns alloc[d][j]: how much destination-j traffic sender d may forward through us.
// Deviation from RotorLB.m (docs/deviations.md #5): residual sender capacity < tol counts as 0,
// which fixes a floating-point infinite loop in the reference. Throws std::runtime_error if the
// loop exceeds kMaxAllocateIterations (never observed; a guard against silent hangs).
constexpr long kMaxAllocateIterations = 1'000'000;
Mat allocate(const Mat& offers, const Vec& cap, const Vec& ownL, const Vec& ownNsum, double linkcap, double tol);

} // namespace rotorsim::rlb

#endif
