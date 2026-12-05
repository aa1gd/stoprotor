#include "liveRoutes.h"

#include <algorithm>

namespace rotorsim {

std::vector<int>
sliceSwitches(const Schedule& sch, uint64_t T, uint64_t slice_ps, bool exclude_held)
{
    std::vector<int> out;
    for ( int s = 0; s < sch.numSwitches(); s++ ) {
        if ( sch.upUntil(s, T) < T + slice_ps ) continue;                      // reconfigures in the slice
        if ( exclude_held && sch.heldAt(s, T + slice_ps - 1) ) continue;       // reserved for bulk
        out.push_back(s);
    }
    return out;
}

std::vector<std::vector<std::pair<int, int>>>
sliceNeighbors(const Schedule& sch, uint64_t T, uint64_t slice_ps, bool exclude_held)
{
    const int n = sch.numRacks();
    std::vector<std::vector<std::pair<int, int>>> nbrs(n);
    for ( int s : sliceSwitches(sch, T, slice_ps, exclude_held) ) {
        const auto& m = sch.sw(s).matchings[sch.phaseAt(s, T).matching];
        for ( int r = 0; r < n; r++ )
            if ( m[r] >= 0 ) nbrs[r].emplace_back(s, m[r]);
    }
    return nbrs;
}

std::vector<std::vector<int32_t>>
bfsRoutes(const std::vector<std::vector<std::pair<int, int>>>& nbrs, int src)
{
    const int n = static_cast<int>(nbrs.size());
    std::vector<int> prev_rack(n, -2), prev_sw(n, -1);
    prev_rack[src] = -1;
    std::vector<int> frontier { src }, next;
    while ( !frontier.empty() ) {
        next.clear();
        for ( int x : frontier )
            for ( auto [s, y] : nbrs[x] )
                if ( prev_rack[y] == -2 ) {
                    prev_rack[y] = x;
                    prev_sw[y]   = s;
                    next.push_back(y);
                }
        frontier.swap(next);
    }
    std::vector<std::vector<int32_t>> routes(n);
    for ( int d = 0; d < n; d++ ) {
        if ( d == src || prev_rack[d] == -2 ) continue;
        for ( int y = d; prev_rack[y] != -1; y = prev_rack[y] )
            routes[d].push_back(prev_sw[y]);
        std::reverse(routes[d].begin(), routes[d].end());
    }
    return routes;
}

HopStats
allPairsHops(const std::vector<std::vector<std::pair<int, int>>>& nbrs)
{
    const int n = static_cast<int>(nbrs.size());
    HopStats st;
    double   sum = 0;
    long     reach = 0;
    std::vector<int> dist(n);
    std::vector<int> frontier, next;
    for ( int src = 0; src < n; src++ ) {
        std::fill(dist.begin(), dist.end(), -1);
        dist[src] = 0;
        frontier.assign(1, src);
        while ( !frontier.empty() ) {
            next.clear();
            for ( int x : frontier )
                for ( auto [s, y] : nbrs[x] )
                    if ( dist[y] < 0 ) {
                        dist[y] = dist[x] + 1;
                        next.push_back(y);
                    }
            frontier.swap(next);
        }
        for ( int d = 0; d < n; d++ ) {
            if ( d == src ) continue;
            if ( dist[d] < 0 ) {
                st.unreachable++;
                continue;
            }
            sum += dist[d];
            reach++;
            st.max_hops = std::max(st.max_hops, dist[d]);
            if ( static_cast<int>(st.hist.size()) <= dist[d] ) st.hist.resize(dist[d] + 1, 0);
            st.hist[dist[d]]++;
        }
    }
    st.mean_hops = reach ? sum / reach : 0;
    return st;
}

} // namespace rotorsim
