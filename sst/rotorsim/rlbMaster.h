// Decision logic of Opera's packet-mode RotorLB master (PLAN 3.4; docs/design/opera-bulk.md §2).
// Port of opera-sim src/opera/rlbmodule.cpp RlbMaster::newMatching / phase1 / phase2 (commit
// c098613, BSD-3), independent of SST so it can be unit-tested. Units: packets.
#ifndef ROTORSIM_RLBMASTER_H
#define ROTORSIM_RLBMASTER_H

#include "rlbInt.h"

#include <random>
#include <utility>
#include <vector>

namespace rotorsim::rlb {

// One committed sending queue of one host for the circuit that just came up.
struct Commitment
{
    int nonlocal;   // 1 = from the host's nonlocal (stored two-hop) queue, 0 = local queue
    int queue;      // destination host that indexes that queue (final destination)
    int pkts;       // packets to send over this circuit
    int dst_label;  // host in the connected rack to send them to (= final dst for one hop)
};

struct HostQueues
{
    std::vector<int> nonlocal; // [dst host] packets stored here on their second hop
    std::vector<int> local;    // [dst host] packets sourced here
};

// StopRotor additions (docs/design/stoprotor.md §8). Defaults = plain Opera RotorLB.
struct DecideOpts
{
    // Change 1 (hold-aware): delayed[a * n_racks + b] != 0 if rack a's circuit to rack b is pushed
    // back by a hold (Schedule::pairDelayed). An intermediate host in rack a then accepts no
    // relayed traffic for hosts in rack b. nullptr = no holds.
    const std::vector<char>* delayed = nullptr;
    // Change 2 (held boost): the circuit is a held (STOPPED) one. Each host may then use up to the
    // whole circuit (circuit_pkts, = u x max_pkts, the NIC's capacity over the circuit's life)
    // instead of 1/u of its NIC, with the rack pair's total still limited to one circuit.
    bool boost        = false;
    int  circuit_pkts = 0;
    // SeriesRotor direct-wait (PLAN 7.3; docs/design/seriesrotor.md §3.7): upcoming[a * n_racks + b] =
    // circuits from rack a to rack b that come up within the look-ahead window. A host in rack a
    // then proposes for two-hop only what exceeds upcoming x max_pkts (what those direct circuits
    // can carry for it): the rest waits for the direct circuit. nullptr = Opera (no waiting).
    const std::vector<int>* upcoming = nullptr;
};

class RlbMasterCore
{
public:
    RlbMasterCore(int n_hosts, int hosts_per_rack, int max_pkts, uint32_t seed) :
        H_(n_hosts), hpr_(hosts_per_rack), max_pkts_(max_pkts), rng_(seed)
    {}

    // `queues[h]`: snapshot of every host's queues. `pairs`: (rack A, rack B) connected by the
    // circuit that just came up, one entry per ordered direction (A->B and B->A both listed, as
    // opera-sim loops over every crtToR). Returns per-host commitments, in opera-sim's order.
    std::vector<std::vector<Commitment>> decide(const std::vector<HostQueues>& queues,
                                                const std::vector<std::pair<int, int>>& pairs,
                                                const DecideOpts& opts = {});

private:
    void phase1(const std::vector<int>& src, const std::vector<int>& dst);
    void phase2(const std::vector<int>& src, const std::vector<int>& dst);
    std::vector<int> hostsOf(int rack) const;

    int H_, hpr_, max_pkts_;
    std::mt19937 rng_;
    std::vector<std::vector<std::vector<int>>> wq_; // working queue sizes [host][0 nonlocal|1 local][dst]
    std::vector<int> cap_send_, cap_recv_;
    std::vector<std::vector<int>> proposals_;          // [src host][dst host]
    std::vector<std::vector<std::vector<int>>> accepts_; // [src host][dst host in B][final dst]
    std::vector<std::vector<Commitment>> out_;
    DecideOpts opts_;
};

} // namespace rotorsim::rlb

#endif
