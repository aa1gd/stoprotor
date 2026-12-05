// StopRotor unit tests (PLAN 5.1-5.5): schedule holds (D19) and the stop policies (stopCore).
#include "liveRoutes.h"
#include "schedule.h"
#include "stopCore.h"

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>

using namespace rotorsim;
using namespace rotorsim::stop;

static int fails = 0;
#define CHECK(cond, ...)                                                                           \
    do {                                                                                           \
        if ( cond ) std::printf("[ok] ");                                                          \
        else {                                                                                     \
            std::printf("[FAIL] ");                                                                \
            fails++;                                                                               \
        }                                                                                          \
        std::printf(__VA_ARGS__);                                                                  \
        std::printf("\n");                                                                         \
    } while ( 0 )

// 4 racks, 2 switches, Opera-style offsets: dwell 200 us (2 slices of 100 us), r = 10 us,
// switch 1 offset by one slice. Each switch alternates two matchings.
static Schedule
opera4()
{
    const char* path = "/tmp/stopcore_opera4.sched";
    std::ofstream f(path);
    f << "rotorsim-schedule 1\nracks 4\nswitches 2\n"
         "switch 0 dwell_ns 200000 reconfig_ns 10000 offset_ns 0 matchings 2\n1 0 3 2\n2 3 0 1\n"
         "switch 1 dwell_ns 200000 reconfig_ns 10000 offset_ns 100000 matchings 2\n3 2 1 0\n1 0 3 2\n";
    f.close();
    return Schedule::load(path);
}

static void
testHolds()
{
    std::printf("schedule holds (D19):\n");
    Schedule s = opera4();
    const uint64_t US = 1'000'000; // ps
    // switch 0: matching 0 ACTIVE [0, 190us), reconfig [190, 200), matching 1 ACTIVE [200, 390) ...
    CHECK(s.phaseAt(0, 100 * US).state == CircuitState::ACTIVE && s.phaseAt(0, 100 * US).end_ps == 190 * US,
        "no holds: switch 0 ACTIVE until 190 us");
    CHECK(s.upUntil(0, 100 * US) == 190 * US, "upUntil = 190 us");
    bool threw = false;
    try { s.addHold(0, 150 * US); } catch ( const std::exception& ) { threw = true; }
    CHECK(threw, "a hold that is not at the end of an up phase is rejected");

    s.addHold(0, 190 * US);
    Phase p = s.phaseAt(0, 190 * US);
    CHECK(p.state == CircuitState::STOPPED && p.matching == 0 && p.start_ps == 190 * US && p.end_ps == 390 * US,
        "hold: STOPPED on matching 0 for one dwell [190, 390) us");
    CHECK(s.phaseAt(0, 189 * US).state == CircuitState::ACTIVE, "ACTIVE just before the hold");
    CHECK(s.upUntil(0, 100 * US) == 390 * US, "upUntil merges the ACTIVE phase and the hold: 390 us");
    CHECK(s.peerAt(0, 0, 200 * US) == 1, "peer during the hold is the held matching's (rack 0 -> 1)");
    p = s.phaseAt(0, 395 * US);
    CHECK(p.state == CircuitState::RECONFIGURING && p.matching == 0 && p.end_ps == 400 * US,
        "after the hold: reconfigures [390, 400) us, in the same slice position as before");
    p = s.phaseAt(0, 400 * US);
    CHECK(p.state == CircuitState::ACTIVE && p.matching == 1 && p.end_ps == 590 * US,
        "then matching 1 at 400 us: the timeline shifted by exactly one dwell");
    CHECK(s.numHeldAt(250 * US) == 1 && s.numHeldAt(450 * US) == 0, "numHeldAt");
    CHECK(s.phaseAt(1, 250 * US).state == CircuitState::ACTIVE, "switch 1 unaffected");

    s.addHold(0, 390 * US); // consecutive hold
    CHECK(s.phaseAt(0, 395 * US).state == CircuitState::STOPPED && s.upUntil(0, 100 * US) == 590 * US,
        "a consecutive hold extends the up time to 590 us");
    CHECK(s.phaseAt(0, 600 * US).matching == 1 && s.phaseAt(0, 600 * US).state == CircuitState::ACTIVE,
        "after two holds: matching 1 from 600 us");
    threw = false;
    try { s.addHold(0, 290 * US); } catch ( const std::exception& ) { threw = true; }
    CHECK(threw, "an overlapping hold is rejected");

    // Live routing graph: in slice [100, 200) us switch 0 normally reconfigures at its end.
    Schedule t = opera4();
    auto sw = sliceSwitches(t, 100 * US, 100 * US, false);
    CHECK(sw.size() == 1 && sw[0] == 1, "slice [100,200): only switch 1 usable (switch 0 reconfigures)");
    t.addHold(0, 190 * US);
    sw = sliceSwitches(t, 100 * US, 100 * US, false);
    CHECK(sw.size() == 2, "after holding switch 0: both usable (share)");
    sw = sliceSwitches(t, 100 * US, 100 * US, true);
    CHECK(sw.size() == 1 && sw[0] == 1, "exclude: the held switch is reserved for bulk");
    // Hold-aware RotorLB (change 1). Pairs: 0-1 on (sw0, m0) and (sw1, m1); 0-2 only on (sw0, m1);
    // 0-3 only on (sw1, m0). Switch 0 is held on m0 from 190 us.
    Schedule u = opera4();
    auto hm = u.heldMatchings(100 * US);
    CHECK(hm[0] == -1 && hm[1] == -1 && !u.pairDelayed(0, 2, hm), "no holds: nothing delayed");
    u.addHold(0, 190 * US);
    hm = u.heldMatchings(100 * US);
    CHECK(hm[0] == 0 && hm[1] == -1, "heldMatchings: switch 0 counts as held on m0 once its hold is scheduled");
    CHECK(u.pairDelayed(0, 2, hm) && u.pairDelayed(2, 0, hm), "0-2 (only on switch 0's other matching) is delayed");
    CHECK(!u.pairDelayed(0, 1, hm) && !u.pairDelayed(0, 3, hm), "0-1 (up on the held matching), 0-3 (switch 1) are not");
    hm = u.heldMatchings(300 * US);
    CHECK(hm[0] == 0 && u.pairDelayed(0, 2, hm), "inside the hold: still delayed");
    hm = u.heldMatchings(395 * US);
    CHECK(hm[0] == -1 && !u.pairDelayed(0, 2, hm), "after the hold (reconfiguring): no longer delayed");
    auto r = bfsRoutes(sliceNeighbors(t, 200 * US, 100 * US, false), 0);
    // slice [200, 300): switch 0 held on matching 0 (0-1, 2-3); switch 1 reconfigures at 290 -> unusable.
    CHECK(r[1] == std::vector<int32_t> { 0 } && r[2].empty() && r[3].empty(),
        "BFS on the live graph: 0->1 via switch 0; 2, 3 unreachable when only one matching is up");
}

static SwitchView
view(int id, bool due, bool held, double sum, double mx, double wait = 0, bool releasing = false)
{
    SwitchView v;
    v.id = id; v.due = due; v.held = held; v.leftover_sum = sum; v.leftover_max = mx; v.waiting = wait;
    v.releasing = releasing; v.boundary_ps = due ? 1000 : 0;
    return v;
}

static int
holds(const Outcome& o)
{
    int n = 0;
    for ( const auto& d : o.due ) n += d.hold;
    return n;
}

static bool
held(const Outcome& o, int id)
{
    for ( const auto& d : o.due )
        if ( d.id == id ) return d.hold;
    return false;
}

static void
testPolicies()
{
    std::printf("stop policies (PLAN 5.2-5.5):\n");
    Params naive;
    naive.kind = Kind::LEFTOVER;
    naive.max_stopped = 1;

    // 5.2: the two metrics disagree. Switch A: many medium flows (sum 50, max 5). B: one big (sum 30, max 30).
    std::vector<SwitchView> v { view(0, true, false, 50, 5), view(1, true, false, 30, 30) };
    Params sum = naive; sum.metric = Metric::SUM;
    Params mx  = naive; mx.metric  = Metric::MAX;
    auto o = Policy(sum).decide(v);
    CHECK(holds(o) == 1 && held(o, 0), "naive, metric=sum: holds A (sum 50 > 30)");
    o = Policy(mx).decide(v);
    CHECK(holds(o) == 1 && held(o, 1), "naive, metric=max: holds B (largest flow 30 > 5)");
    o = Policy(sum).decide({ view(0, true, false, 0, 0) });
    CHECK(holds(o) == 0, "no leftover traffic -> rotate");

    // n = 1, a switch already held: preempt off keeps it; preempt on bumps it if outranked.
    Params off = naive; off.preempt = false;
    std::vector<SwitchView> w { view(0, false, true, 10, 10), view(1, true, false, 40, 40) };
    o = Policy(off).decide(w);
    CHECK(holds(o) == 0 && o.release.empty(), "preempt=off: slot taken -> due switch rotates");
    o = Policy(naive).decide(w);
    CHECK(held(o, 1) && o.release == std::vector<int> { 0 }, "preempt=on: due switch (40) bumps held switch (10)");
    o = Policy(naive).decide({ view(0, false, true, 50, 50), view(1, true, false, 40, 40) });
    CHECK(holds(o) == 0 && o.release.empty(), "preempt=on: a weaker due switch does not bump");
    o = Policy(naive).decide({ view(0, true, false, 50, 50, 0, true) });
    CHECK(holds(o) == 0, "a bumped switch rotates at its boundary");
    o = Policy(naive).decide({ view(0, false, true, 10, 10, 0, true), view(1, true, false, 5, 5) });
    CHECK(held(o, 1), "a switch being released does not occupy a slot");
    o = Policy(naive).decide({ view(0, false, true, 10, 10, 0, true), view(1, false, true, 20, 20),
                               view(2, true, false, 90, 90) });
    CHECK(holds(o) == 0 && o.release.empty(), "only one bump in progress at a time (held <= n + 1)");

    // 5.3: top n by leftover among several due switches (RotorNet-style simultaneous boundary).
    Params top2 = naive; top2.max_stopped = 2;
    o = Policy(top2).decide({ view(0, true, false, 10, 1), view(1, true, false, 30, 1), view(2, true, false, 20, 1),
                              view(3, true, false, 5, 1) });
    CHECK(holds(o) == 2 && held(o, 1) && held(o, 2), "n=2: the two largest (30, 20) hold");
    o = Policy(top2).decide({ view(0, false, true, 10, 1), view(1, true, false, 30, 1), view(2, true, false, 20, 1) });
    CHECK(holds(o) == 2 && held(o, 1) && held(o, 2) && o.release == std::vector<int> { 0 },
        "n=2 with one held (10): 30 takes the free slot, 20 bumps the held 10");

    // 5.4: threshold X.
    Params x = naive; x.min_leftover = 100;
    CHECK(holds(Policy(x).decide({ view(0, true, false, 99, 99) })) == 0, "X=100: leftover 99 -> rotate");
    CHECK(holds(Policy(x).decide({ view(0, true, false, 100, 100) })) == 1, "X=100: leftover 100 -> hold");

    // 5.5: waiting weight w.
    Params ww = naive; ww.wait_weight = 1;
    CHECK(holds(Policy(ww).decide({ view(0, true, false, 50, 50, 80) })) == 0, "w=1: 50 leftover vs 80 waiting -> rotate");
    CHECK(holds(Policy(ww).decide({ view(0, true, false, 50, 50, 20) })) == 1, "w=1: 50 leftover vs 20 waiting -> hold");
    Params ww0 = naive; ww0.wait_weight = 0;
    CHECK(holds(Policy(ww0).decide({ view(0, true, false, 50, 50, 1e9) })) == 1, "w=0: waiting ignored (= policy 3)");
    o = Policy(ww).decide({ view(0, true, false, 60, 60, 50), view(1, true, false, 40, 40, 0) });
    CHECK(held(o, 1) && !held(o, 0), "w=1 ranks by leftover - w*waiting: 40-0 beats 60-50");

    // Script (tests): hold one switch in a time window.
    Params sc; sc.kind = Kind::SCRIPT; sc.script_switch = 2; sc.script_from_ps = 500; sc.script_until_ps = 2000;
    o = Policy(sc).decide({ view(2, true, false, 0, 0), view(1, true, false, 99, 99) });
    CHECK(held(o, 2) && !held(o, 1), "script: holds the scripted switch only");
    Params none;
    CHECK(holds(Policy(none).decide({ view(0, true, false, 99, 99) })) == 0, "none: never holds");
}

int
main()
{
    testHolds();
    testPolicies();
    if ( fails ) {
        std::printf("%d FAILED\n", fails);
        return 1;
    }
    std::printf("all passed\n");
    return 0;
}
