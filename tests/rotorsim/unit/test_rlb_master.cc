// Unit tests for the Opera packet-mode RotorLB master decision logic (sst/rotorsim/rlbMaster).
#include "rlbMaster.h"
#include "rlbFlowQueue.h"

#include <cstdio>
#include <random>
#include <string>

using namespace rotorsim::rlb;
static int failures = 0;
static void check(bool ok, const std::string& what)
{
    std::printf("  [%s] %s\n", ok ? "ok" : "FAIL", what.c_str());
    failures += !ok;
}
static std::vector<HostQueues> empty(int H)
{
    return std::vector<HostQueues>(H, HostQueues { std::vector<int>(H, 0), std::vector<int>(H, 0) });
}

int main()
{
    {   // Post-commit max must follow FIFO runs, not just be clamped to the remaining sum.
        FlowQueueSnapshot q;
        q.append(1, 6);
        q.append(2, 5);
        q.append(1, 4); // the same flow can be split by a requeue or relay
        check(q.size() == 15 && q.largest() == 10, "snapshot aggregates separated runs of one flow");
        q.consume(6);
        check(q.size() == 9 && q.largest() == 5, "FIFO commit changes the largest flow (clamp would give 9)");
        q.consume(2);
        check(q.size() == 7 && q.largest() == 4, "partial run consumption can change the winning flow");
        q.consume(7);
        check(q.size() == 0 && q.largest() == 0, "committing the whole queue leaves no leftover");
        q.append(INT64_C(9007199254740993), 3); // beyond exact double integer precision
        q.append(INT64_C(9007199254740992), 2);
        check(q.largest() == 3, "snapshot distinguishes flow IDs that would alias as doubles");
        q.consume(3);
        check(q.size() == 2 && q.largest() == 2, "snapshot keeps 64-bit flow identities distinct");
    }
    {   // A commitment to a smaller FIFO head must not be subtracted from the largest flow.
        FlowQueueSnapshot q;
        q.append(1, 2);
        q.append(2, 10);
        q.consume(2);
        check(q.size() == 10 && q.largest() == 10, "largest flow unchanged when another flow was committed");
    }
    {   // Compare every suffix against a packet-level oracle, including interleaved flows.
        std::mt19937 rng(31);
        bool ok = true;
        for ( int trial = 0; trial < 100; ++trial ) {
            FlowQueueSnapshot q;
            std::deque<int64_t> packets;
            for ( int run = 0; run < 30; ++run ) {
                const int64_t flow = rng() % 7;
                const int n = 1 + rng() % 10;
                q.append(flow, n);
                for ( int j = 0; j < n; ++j ) packets.push_back(flow);
            }
            while ( !packets.empty() ) {
                const int n = std::min<int>(packets.size(), 1 + rng() % 11);
                q.consume(n);
                for ( int j = 0; j < n; ++j ) packets.pop_front();
                std::map<int64_t, int> counts;
                int largest = 0;
                for ( auto f : packets ) largest = std::max(largest, ++counts[f]);
                ok &= q.size() == static_cast<int>(packets.size()) && q.largest() == largest;
            }
        }
        check(ok, "100 interleaved FIFO cases: exact largest flow after repeated commitments");
    }
    {   // 2 racks x 2 hosts; host 0 (rack 0) has 30 local packets for host 2 (rack 1)
        RlbMasterCore m(4, 2, 20, 1);
        auto q = empty(4);
        q[0].local[2] = 30;
        auto out = m.decide(q, { { 0, 1 }, { 1, 0 } });
        check(out[0].size() == 1 && out[0][0].nonlocal == 0 && out[0][0].queue == 2 && out[0][0].pkts == 20 &&
                  out[0][0].dst_label == 2,
            "direct: host 0 sends min(30, max_pkts=20) local packets straight to host 2");
        check(out[1].empty() && out[2].empty() && out[3].empty(), "no other host sends");
    }
    {   // stored two-hop packets go before local ones (phase 1), capped at max_pkts / hpr
        RlbMasterCore m(4, 2, 20, 1);
        auto q = empty(4);
        q[0].nonlocal[2] = 3;
        q[0].local[2]    = 30;
        auto out = m.decide(q, { { 0, 1 }, { 1, 0 } });
        check(out[0].size() == 2 && out[0][0].nonlocal == 1 && out[0][0].pkts == 3 && out[0][1].nonlocal == 0 &&
                  out[0][1].pkts == 17,
            "stored two-hop first (3 pkts), then local fills the rest of host 0's 20");
    }
    {   // indirect: 3 racks x 1 host; host 0 has 100 packets for host 2, but the circuit is 0<->1
        RlbMasterCore m(3, 1, 20, 1);
        auto q = empty(3);
        q[0].local[2] = 100;
        auto out = m.decide(q, { { 0, 1 }, { 1, 0 } });
        check(out[0].size() == 1 && out[0][0].nonlocal == 0 && out[0][0].queue == 2 && out[0][0].dst_label == 1 &&
                  out[0][0].pkts == 20,
            "indirect: host 0 proposes 20 for host 2, host 1 accepts all 20 (room 2*20 - 0)");
    }
    {   // the intermediate accepts only what it has room for: 2*max/hpr - already queued for that dst
        RlbMasterCore m(3, 1, 20, 1);
        auto q = empty(3);
        q[0].local[2]    = 100;
        q[1].nonlocal[2] = 35; // host 1 already stores 35 packets for host 2 (room = 40 - 35 = 5)
        auto out = m.decide(q, { { 0, 1 }, { 1, 0 } });
        check(out[0].size() == 1 && out[0][0].pkts == 5, "indirect limited by the intermediate's room (5)");
    }
    {   // invariant (1 host per rack, so accepts cannot double count): per-host total <= max_pkts
        std::mt19937 rng(9);
        bool ok = true;
        for ( int t = 0; t < 300; t++ ) {
            const int n = 6;
            RlbMasterCore m(n, 1, 20, t);
            auto q = empty(n);
            for ( int h = 0; h < n; h++ )
                for ( int d = 0; d < n; d++ )
                    if ( d != h ) {
                        q[h].local[d]    = static_cast<int>(rng() % 15);
                        q[h].nonlocal[d] = static_cast<int>(rng() % 8);
                    }
            std::vector<std::pair<int, int>> pairs = { { 0, 3 }, { 3, 0 }, { 1, 4 }, { 4, 1 }, { 2, 5 }, { 5, 2 } };
            auto out = m.decide(q, pairs);
            for ( int h = 0; h < n; h++ ) {
                int tot = 0;
                for ( auto& c : out[h] ) {
                    tot += c.pkts;
                    ok &= c.pkts > 0;
                    ok &= (c.nonlocal ? q[h].nonlocal[c.queue] : q[h].local[c.queue]) >= 0;
                }
                ok &= tot <= 20;
            }
        }
        check(ok, "300 random 6-rack cases: every host commits at most max_pkts per circuit");
    }
    // ---- StopRotor (docs/design/stoprotor.md §8)
    {   // change 2, held boost: 2 racks x 2 hosts, u = 2 (max_pkts 20 = NIC / 2, circuit = 40)
        RlbMasterCore m(4, 2, 20, 1);
        auto q = empty(4);
        q[0].local[2] = 100;
        DecideOpts o;
        o.boost = true;
        o.circuit_pkts = 40;
        auto out = m.decide(q, { { 0, 1 }, { 1, 0 } }, o);
        check(out[0].size() == 1 && out[0][0].pkts == 40 && out[0][0].dst_label == 2,
            "held boost: one host fills the whole held circuit (40, not max_pkts 20)");
        q[1].local[3] = 100;
        out = m.decide(q, { { 0, 1 }, { 1, 0 } }, o);
        check(out[0].size() == 1 && out[1].size() == 1 && out[0][0].pkts + out[1][0].pkts == 40,
            "held boost: two senders share one circuit (total 40)");
        q = empty(4);
        q[0].nonlocal[2] = 30;
        q[0].local[2]    = 100;
        out = m.decide(q, { { 0, 1 }, { 1, 0 } }, o);
        int tot = 0;
        for ( auto& c : out[0] ) tot += c.pkts;
        check(tot == 40 && out[0][0].nonlocal == 1 && out[0][0].pkts == 20,
            "held boost: stored two-hop first (up to circuit / hpr = 20), then local, total = circuit");
    }
    {   // change 1, hold-aware: 3 racks x 1 host, circuit 0<->1; host 0 has 100 for host 2
        RlbMasterCore m(3, 1, 20, 1);
        auto q = empty(3);
        q[0].local[2] = 100;
        std::vector<char> delayed(9, 0);
        DecideOpts o;
        o.delayed = &delayed;
        auto out = m.decide(q, { { 0, 1 }, { 1, 0 } }, o);
        check(out[0].size() == 1 && out[0][0].pkts == 20, "hold-aware, nothing delayed: relays as before");
        delayed[1 * 3 + 2] = 1; // rack 1's circuit to rack 2 is pushed back by a hold
        out = m.decide(q, { { 0, 1 }, { 1, 0 } }, o);
        check(out[0].empty(), "hold-aware: rack 1 accepts nothing for rack 2 while 1->2 is held back");
    }
    {   // boosted invariant: random 6-rack cases, 1 host per rack, circuit = 6 x 20 = 120
        std::mt19937 rng(11);
        bool ok = true;
        for ( int t = 0; t < 300; t++ ) {
            const int n = 6;
            RlbMasterCore m(n, 1, 20, t);
            auto q = empty(n);
            for ( int h = 0; h < n; h++ )
                for ( int d = 0; d < n; d++ )
                    if ( d != h ) {
                        q[h].local[d]    = static_cast<int>(rng() % 200);
                        q[h].nonlocal[d] = static_cast<int>(rng() % 100);
                    }
            DecideOpts o;
            o.boost = true;
            o.circuit_pkts = 120;
            auto out = m.decide(q, { { 0, 3 }, { 3, 0 }, { 1, 4 }, { 4, 1 }, { 2, 5 }, { 5, 2 } }, o);
            for ( int h = 0; h < n; h++ ) {
                int tot = 0;
                for ( auto& c : out[h] ) tot += c.pkts;
                ok &= tot <= 120;
            }
        }
        check(ok, "300 random boosted cases: a rack pair never commits more than one circuit");
    }
    std::printf(failures ? "RLB-MASTER FAIL (%d)\n" : "RLB-MASTER OK\n", failures);
    return failures ? 1 : 0;
}
