// Unit tests for the integer fair shares of Opera's packet-mode RotorLB (sst/rotorsim/rlbInt).
#include "rlbInt.h"

#include <cstdio>
#include <numeric>
#include <string>

using namespace rotorsim::rlb;
static int failures = 0;
static void check(bool ok, const std::string& what)
{
    std::printf("  [%s] %s\n", ok ? "ok" : "FAIL", what.c_str());
    failures += !ok;
}
static int sum(const IVec& v) { return std::accumulate(v.begin(), v.end(), 0); }

int main()
{
    std::mt19937 rng(1);
    std::printf("fairshare1d:\n");
    check(fairshare1d({ 10, 10, 10 }, 9, true, rng) == IVec({ 3, 3, 3 }), "equal split 9 over 3");
    check(fairshare1d({ 1, 10, 10 }, 9, true, rng) == IVec({ 1, 4, 4 }), "water-fill: small entry capped");
    check(fairshare1d({ 3, 3, 3 }, 100, true, rng) == IVec({ 3, 3, 3 }), "enough capacity: everyone fully served");
    check(fairshare1d({ 0, 0 }, 5, true, rng) == IVec({ 0, 0 }), "nothing wanted");
    { IVec g = fairshare1d({ 10, 10, 10 }, 10, false, rng); check(g == IVec({ 3, 3, 3 }), "no extra: integer remainder unused"); }
    { IVec g = fairshare1d({ 10, 10, 10 }, 10, true, rng); check(sum(g) == 10, "extra: remainder handed out (sum = cap)"); }
    bool inv = true;
    for ( int t = 0; t < 2000; t++ ) {
        IVec in(1 + rng() % 8);
        for ( int& v : in ) v = static_cast<int>(rng() % 20);
        const int cap = static_cast<int>(rng() % 60);
        IVec      g   = fairshare1d(in, cap, true, rng);
        for ( size_t i = 0; i < in.size(); i++ ) inv &= g[i] >= 0 && g[i] <= in[i];
        inv &= sum(g) == std::min(cap, sum(in)); // work conserving with `extra`
    }
    check(inv, "2000 random cases: 0 <= granted <= wanted, total = min(cap, total wanted)");

    std::printf("fairshare2d (rows <= cap0, columns <= cap1):\n");
    bool ok2 = true;
    for ( int t = 0; t < 500; t++ ) {
        const int R = 1 + rng() % 6, C = 1 + rng() % 6;
        IMat in(R, IVec(C));
        IVec c0(R), c1(C);
        for ( auto& row : in ) for ( int& v : row ) v = static_cast<int>(rng() % 10);
        for ( int& v : c0 ) v = static_cast<int>(rng() % 25);
        for ( int& v : c1 ) v = static_cast<int>(rng() % 25);
        IMat g = fairshare2d(in, c0, c1, rng);
        for ( int i = 0; i < R; i++ ) {
            ok2 &= sum(g[i]) <= c0[i];
            for ( int j = 0; j < C; j++ ) ok2 &= g[i][j] >= 0 && g[i][j] <= in[i][j];
        }
        for ( int j = 0; j < C; j++ ) { int s = 0; for ( int i = 0; i < R; i++ ) s += g[i][j]; ok2 &= s <= c1[j]; }
    }
    check(ok2, "500 random rectangular cases respect all limits (incl. non-square: the fixed loop bound)");
    { IMat g = fairshare2d({ { 5, 5 }, { 5, 5 } }, { 4, 4 }, { 4, 4 }, rng);
      check(g == IMat({ { 2, 2 }, { 2, 2 } }), "symmetric 2x2: 2 each"); }

    std::printf("fairshare2d_2 (total <= cap0, columns <= cap1):\n");
    bool ok3 = true;
    for ( int t = 0; t < 500; t++ ) {
        const int R = 1 + rng() % 6, C = 1 + rng() % 8;
        IMat in(R, IVec(C));
        IVec c1(C);
        for ( auto& row : in ) for ( int& v : row ) v = static_cast<int>(rng() % 10);
        for ( int& v : c1 ) v = static_cast<int>(rng() % 15);
        const int c0 = static_cast<int>(rng() % 40);
        IMat g = fairshare2d_2(in, c0, c1, rng);
        int  tot = 0;
        for ( int i = 0; i < R; i++ ) for ( int j = 0; j < C; j++ ) { ok3 &= g[i][j] >= 0 && g[i][j] <= in[i][j]; tot += g[i][j]; }
        ok3 &= tot <= c0;
        for ( int j = 0; j < C; j++ ) { int s = 0; for ( int i = 0; i < R; i++ ) s += g[i][j]; ok3 &= s <= c1[j]; }
    }
    check(ok3, "500 random cases respect the total and per-column limits");
    std::printf(failures ? "RLB-INT FAIL (%d)\n" : "RLB-INT OK\n", failures);
    return failures ? 1 : 0;
}
