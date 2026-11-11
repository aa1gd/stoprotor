// Integer fair-share helpers of Opera's packet-mode RotorLB (PLAN 3.4; docs/design/opera-bulk.md).
// Ports of opera-sim src/opera/rlbmodule.cpp RlbMaster::fairshare1d / fairshare2d / fairshare2d_2
// (commit c098613, BSD-3). Differences: a seeded RNG replaces rand() (reproducible runs), and
// fairshare2d clears exhausted rows over all *columns* (opera-sim loops over the row count,
// which is only equivalent for the square host x host matrices it uses).
#ifndef ROTORSIM_RLBINT_H
#define ROTORSIM_RLBINT_H

#include <random>
#include <vector>

namespace rotorsim::rlb {

using IVec = std::vector<int>;
using IMat = std::vector<IVec>;

// Water-fill integer capacity `cap` over the positive entries of `input`; with `extra`, leftover
// units (from integer division) go one at a time to random entries that still want more.
// Returns what each entry is granted.
IVec fairshare1d(IVec input, int cap, bool extra, std::mt19937& rng);

// 2-D: rows limited by cap0[row], columns by cap1[col]; alternating row/column passes (<= 5).
IMat fairshare2d(IMat input, const IVec& cap0, const IVec& cap1, std::mt19937& rng);

// 2-D with one total limit cap0 over all entries and per-column limits cap1 (<= 5 passes).
IMat fairshare2d_2(IMat input, int cap0, const IVec& cap1, std::mt19937& rng);

} // namespace rotorsim::rlb

#endif
