#include "rlbMaster.h"

#include <algorithm>

namespace rotorsim::rlb {

std::vector<int>
RlbMasterCore::hostsOf(int rack) const
{
    std::vector<int> h;
    for ( int j = 0; j < hpr_; j++ )
        h.push_back(rack * hpr_ + j);
    return h;
}

std::vector<std::vector<Commitment>>
RlbMasterCore::decide(const std::vector<HostQueues>& queues, const std::vector<std::pair<int, int>>& pairs,
                      const DecideOpts& opts)
{
    opts_ = opts;
    wq_.assign(H_, std::vector<std::vector<int>>(2));
    for ( int h = 0; h < H_; h++ ) {
        wq_[h][0] = queues[h].nonlocal;
        wq_[h][1] = queues[h].local;
    }
    const int cap = opts_.boost ? opts_.circuit_pkts : max_pkts_;
    cap_send_.assign(H_, cap);
    cap_recv_.assign(H_, cap);
    proposals_.assign(H_, std::vector<int>());
    accepts_.assign(H_, std::vector<std::vector<int>>(H_));
    out_.assign(H_, {});
    for ( auto [a, b] : pairs ) phase1(hostsOf(a), hostsOf(b));
    for ( auto [a, b] : pairs ) phase2(hostsOf(a), hostsOf(b));
    for ( auto [a, b] : pairs ) { // opera-sim newMatching: accepted indirect traffic -> commitments
        for ( int s : hostsOf(a) )
            for ( int d : hostsOf(b) ) {
                const auto& acc = accepts_[s][d];
                for ( int l = 0; l < static_cast<int>(acc.size()); l++ )
                    if ( acc[l] > 0 ) out_[s].push_back({ 0, l, acc[l], d });
            }
    }
    return out_;
}

void
RlbMasterCore::phase1(const std::vector<int>& src, const std::vector<int>& dst)
{
    const int fixed = (opts_.boost ? opts_.circuit_pkts : max_pkts_) / hpr_; // max "safe" packets to send
    int used = 0; // this rack pair's packets on the circuit (enforced only when boosted)
    for ( int s : src ) // stored two-hop traffic for hosts in the connected rack goes first
        for ( int d : dst ) {
            int p = std::min(wq_[s][0][d], fixed);
            cap_send_[s] -= p;
            cap_recv_[d] -= p;
            wq_[s][0][d] -= p;
            used += p;
            if ( p > 0 ) out_[s].push_back({ 1, d, p, d });
        }
    // local traffic for the connected rack: 2-D fair share over host pairs
    IMat local(src.size(), IVec(dst.size()));
    for ( size_t i = 0; i < src.size(); i++ )
        for ( size_t j = 0; j < dst.size(); j++ )
            local[i][j] = wq_[src[i]][1][dst[j]];
    IVec sc, dc;
    for ( int s : src ) sc.push_back(cap_send_[s]);
    for ( int d : dst ) dc.push_back(cap_recv_[d]);
    local = fairshare2d(local, sc, dc, rng_);
    if ( opts_.boost ) { // one circuit per rack pair: share what the stored traffic left, by host
        IVec rows(src.size());
        int  total = 0;
        for ( size_t i = 0; i < src.size(); i++ ) {
            for ( int v : local[i] ) rows[i] += v;
            total += rows[i];
        }
        const int room = std::max(0, opts_.circuit_pkts - used);
        if ( total > room ) {
            const IVec grant = fairshare1d(rows, room, true, rng_);
            for ( size_t i = 0; i < src.size(); i++ ) local[i] = fairshare1d(local[i], grant[i], true, rng_);
            total = room;
        }
        used += total;
    }
    for ( size_t i = 0; i < src.size(); i++ )
        for ( size_t j = 0; j < dst.size(); j++ ) {
            cap_send_[src[i]] -= local[i][j];
            cap_recv_[dst[j]] -= local[i][j];
        }
    for ( size_t i = 0; i < src.size(); i++ )
        for ( size_t j = 0; j < dst.size(); j++ ) {
            const int p = local[i][j];
            if ( p > 0 ) {
                out_[src[i]].push_back({ 0, dst[j], p, dst[j] });
                wq_[src[i]][1][dst[j]] -= p;
            }
        }
    if ( opts_.boost ) { // two-hop proposals get only what is left of the circuit, split over hosts
        const int left = std::max(0, opts_.circuit_pkts - used) / hpr_;
        for ( int s : src ) cap_send_[s] = std::min(cap_send_[s], left);
    }
    // propose the remaining local traffic (for other racks) with the remaining send capacity
    for ( int s : src ) {
        IVec t = wq_[s][1];
        for ( int d : dst ) t[d] = 0;
        if ( opts_.upcoming ) { // direct-wait: keep back what this host's upcoming direct circuits carry
            const int n = H_ / hpr_, a = s / hpr_;
            for ( int b = 0; b < n; b++ ) {
                const int reserve = (*opts_.upcoming)[static_cast<size_t>(a) * n + b] * max_pkts_;
                if ( b == a || reserve <= 0 ) continue;
                long q = 0;
                for ( int j = b * hpr_; j < (b + 1) * hpr_; j++ ) q += t[j];
                if ( q <= 0 ) continue;
                const long allowed = std::max(0L, q - reserve);
                for ( int j = b * hpr_; j < (b + 1) * hpr_; j++ ) t[j] = static_cast<int>(t[j] * allowed / q);
            }
        }
        proposals_[s] = fairshare1d(t, cap_send_[s], true, rng_);
    }
}

void
RlbMasterCore::phase2(const std::vector<int>& src, const std::vector<int>& dst)
{
    const int fixed = 2 * max_pkts_ / hpr_; // max "safe" packets queued per destination
    for ( int d : dst ) {
        IVec room(H_);
        for ( int j = 0; j < H_; j++ ) room[j] = std::max(0, fixed - (wq_[d][0][j] + wq_[d][1][j]));
        if ( opts_.delayed ) { // hold-aware: don't take on second hops that a hold pushes back
            const int n = H_ / hpr_, a = d / hpr_;
            for ( int j = 0; j < H_; j++ )
                if ( (*opts_.delayed)[static_cast<size_t>(a) * n + j / hpr_] ) room[j] = 0;
        }
        IMat all;
        for ( int s : src ) all.push_back(proposals_[s]);
        all = fairshare2d_2(all, cap_recv_[d], room, rng_);
        for ( size_t i = 0; i < src.size(); i++ ) accepts_[src[i]][d] = all[i];
    }
}

} // namespace rotorsim::rlb
