// Unit tests for sst/rotorsim/rotorlbCore (no SST needed). Built and run by tests/rotorsim/run.sh.
#include "rotorlbCore.h"

#include <cmath>
#include <cstdio>
#include <string>

using namespace rotorsim::rlb;

static int failures = 0;

static void
expectVec(const std::string& name, const Vec& got, const Vec& want, double tol = 1e-12)
{
    bool ok = got.size() == want.size();
    for ( size_t i = 0; ok && i < got.size(); i++ )
        ok = std::fabs(got[i] - want[i]) <= tol;
    std::string g, w;
    for ( double x : got ) g += std::to_string(x) + " ";
    for ( double x : want ) w += std::to_string(x) + " ";
    std::printf("  [%s] %s: got [ %s] want [ %s]\n", ok ? "ok" : "FAIL", name.c_str(), g.c_str(), w.c_str());
    failures += !ok;
}

int
main()
{
    std::printf("fairshare1 (fairshare1.m):\n");
    expectVec("equal split", fairshare1({ 1, 1 }, 1), { 0.5, 0.5 });
    expectVec("water-fill: small entry capped, rest to the other", fairshare1({ 0.2, 1 }, 1), { 0.2, 0.8 });
    expectVec("enough for everyone", fairshare1({ 0.2, 0.3, 0 }, 5), { 0.2, 0.3, 0 });
    expectVec("nothing positive", fairshare1({ 0, 0 }, 1), { 0, 0 });
    expectVec("zero capacity", fairshare1({ 1, 2 }, 0), { 0, 0 });
    expectVec("three-way with one small", fairshare1({ 0.1, 1, 1 }, 0.9), { 0.1, 0.4, 0.4 });

    // RotorNet paper Fig 5 / Sec 5.2 worked example. Racks R1..R4 -> indices 0..3; one circuit
    // R1<->R2 of capacity 1 slot-unit. After phase 1, R1 has sent its 0.25 stored + 0.75 local
    // traffic for R2 (link now full) and still holds 0.25 local + 0.5 stored traffic for R3.
    // R2 offers 1 unit each for R3 and R4 with its full link capacity (it had nothing for R1).
    std::printf("Fig 5 worked example (allocate = RotorLB.m bidirectional step):\n");
    {
        Mat alloc = allocate(/*offers from R2*/ { { 0, 0, 1, 1 } }, /*R2 capacity*/ { 1.0 },
            /*R1 L*/ { 0, 0, 0.25, 0 }, /*R1 sum N*/ { 0, 0, 0.5, 0 }, /*linkcap*/ 1.0, /*tol*/ 1e-8);
        expectVec("R1 accepts 0.25 for R3 and 0.75 for R4 from R2", alloc[0], { 0, 0, 0.25, 0.75 });
    }
    {
        // Reverse direction: R1's link to R2 is already full after phase 1, so R2 accepts nothing.
        Mat alloc = allocate({ { 0, 0, 0.25, 0 } }, { 0.0 }, /*R2 L*/ { 0, 0, 1, 1 }, { 0, 0, 0, 0 }, 1.0, 1e-8);
        expectVec("R2 accepts nothing from R1 (R1's link is full)", alloc[0], { 0, 0, 0, 0 });
    }
    {
        // Two senders competing for one destination's buffer: fair split of 0.5 room.
        Mat alloc = allocate({ { 0, 0, 1, 0 }, { 0, 0, 1, 0 } }, { 1.0, 1.0 }, { 0, 0, 0.5, 0 }, { 0, 0, 0, 0 },
            1.0, 1e-8);
        expectVec("two senders share R3's 0.5 room (sender A)", alloc[0], { 0, 0, 0.25, 0 });
        expectVec("two senders share R3's 0.5 room (sender B)", alloc[1], { 0, 0, 0.25, 0 });
    }
    std::printf(failures ? "ROTORLB-CORE FAIL (%d)\n" : "ROTORLB-CORE OK\n", failures);
    return failures ? 1 : 0;
}
