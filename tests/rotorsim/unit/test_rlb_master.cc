// Unit tests for the Opera packet-mode RotorLB master decision logic (sst/rotorsim/rlbMaster).
#include "rlbMaster.h"

#include <cstdio>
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
    std::printf(failures ? "RLB-MASTER FAIL (%d)\n" : "RLB-MASTER OK\n", failures);
    return failures ? 1 : 0;
}
