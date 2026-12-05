// StopRotor stop policies (PLAN Phase 5, steps 5.2-5.5; D18, D19). Independent of SST so the
// decisions can be unit-tested (tests/rotorsim/unit/test_stop_core.cc).
//
// A decision round happens at the start of every slice (after the racks' RotorLB queue reports).
// The switches "due" in this round are those whose up time ends inside the slice, i.e. that would
// start reconfiguring at its end. For each due switch the policy answers: hold it for one more
// dwell (STOPPED), or let it rotate.
//
// All four policies are one rule with parameters (Godwin, 2026-12-04):
//   5.2 naive:      max_stopped = 1, min_leftover = 0, wait_weight = 0
//   5.3 top n:      max_stopped = n
//   5.4 threshold:  min_leftover = X
//   5.5 waiting:    wait_weight = w
// A due switch is eligible if leftover > 0, leftover >= X and leftover >= w * waiting. Eligible
// switches are ranked by score = leftover - w * waiting (leftover = sum or max, see `metric`).
// At most max_stopped switches are held, not counting switches already marked to release.
// preempt (bumping) = on: a due switch that outranks the weakest held switch takes a slot and the
// weakest is marked to release; it rotates at its own next boundary (holds are whole dwells), so
// for up to one dwell both are held. Only one bump may be in progress at a time, so at most
// max_stopped + 1 switches are ever held. preempt = off: a held switch keeps its slot until its own
// boundary, where it is re-evaluated like any due switch.
#ifndef ROTORSIM_STOPCORE_H
#define ROTORSIM_STOPCORE_H

#include <cstdint>
#include <string>
#include <vector>

namespace rotorsim::stop {

enum class Kind { NONE, SCRIPT, LEFTOVER };
enum class Metric { SUM, MAX };

struct Params
{
    Kind     kind           = Kind::NONE;
    Metric   metric         = Metric::SUM;
    int      max_stopped    = 1;
    double   min_leftover   = 0;   // X, bytes
    double   wait_weight    = 0;   // w
    bool     preempt        = true;
    // SCRIPT (tests): hold `script_switch` at every boundary in [script_from_ps, script_until_ps)
    int      script_switch   = -1;
    uint64_t script_from_ps  = 0;
    uint64_t script_until_ps = 0;
};

// What the controller knows about one switch in this round.
struct SwitchView
{
    int      id            = -1;
    bool     due           = false; // its up time ends in this slice
    bool     held          = false; // in a hold that continues past this slice (not due)
    bool     releasing     = false; // marked to release at its next boundary (preempted)
    uint64_t boundary_ps   = 0;     // due: when its reconfiguration would begin
    double   leftover_sum  = 0;     // bytes queued for the circuits of its current matching
    double   leftover_max  = 0;     // largest single flow queued for those circuits
    double   waiting       = 0;     // bytes queued for the circuits of its next matching(s)
};

struct Decision
{
    int    id      = -1;
    bool   hold    = false;
    bool   eligible = false;
    double score   = 0;
    std::string why; // for the stops log
};

struct Outcome
{
    std::vector<Decision> due;          // one per due switch, in decision order
    std::vector<int>      release;      // held switches newly marked to release (preempted)
};

class Policy
{
public:
    explicit Policy(const Params& p) : p_(p) {}
    const Params& params() const { return p_; }

    double leftover(const SwitchView& v) const { return p_.metric == Metric::SUM ? v.leftover_sum : v.leftover_max; }
    double score(const SwitchView& v) const { return leftover(v) - p_.wait_weight * v.waiting; }
    bool   eligible(const SwitchView& v) const;

    Outcome decide(const std::vector<SwitchView>& switches) const;

private:
    Params p_;
};

Params parseKind(const std::string& kind, Params p); // "none" | "script" | "leftover"; throws

} // namespace rotorsim::stop

#endif
