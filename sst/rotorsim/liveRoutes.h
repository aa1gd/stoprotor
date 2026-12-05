// Low-latency routing from the live rotor map (StopRotor, PLAN 5.1/5.3; D19).
//
// Opera precomputes one route table per slice (D12). Once a switch has been held, the matchings
// in later slices no longer follow the static schedule, so racks route from the live map instead:
// the routing graph of the slice starting at T is the union of the current matchings of every
// switch that stays up for the whole slice (Opera Sec 4.1: skip a switch that reconfigures in the
// slice). With stopped_lowlat = exclude, held switches are left out too (reserved for bulk).
// BFS with the same tie-breaking as rotortools.opera.routes_bfs (neighbors by switch id).
#ifndef ROTORSIM_LIVEROUTES_H
#define ROTORSIM_LIVEROUTES_H

#include "schedule.h"

#include <cstdint>
#include <vector>

namespace rotorsim {

// Switches usable by low-latency packets routed in the slice [T, T + slice).
std::vector<int> sliceSwitches(const Schedule& sch, uint64_t T, uint64_t slice_ps, bool exclude_held);

// nbrs[rack] = (switch, peer) for the usable switches, by switch id.
std::vector<std::vector<std::pair<int, int>>> sliceNeighbors(const Schedule& sch, uint64_t T, uint64_t slice_ps,
                                                             bool exclude_held);

// Shortest path (list of switches) from src to every rack; empty = unreachable (or dst == src).
std::vector<std::vector<int32_t>> bfsRoutes(const std::vector<std::vector<std::pair<int, int>>>& nbrs, int src);

struct HopStats
{
    double mean_hops   = 0; // over reachable ordered pairs
    int    max_hops    = 0;
    long   unreachable = 0; // ordered pairs with no path
    std::vector<long> hist; // hist[h] = ordered pairs at h hops
};
HopStats allPairsHops(const std::vector<std::vector<std::pair<int, int>>>& nbrs);

} // namespace rotorsim

#endif
