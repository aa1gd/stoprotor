// Rotor schedule: the global, time-indexed set of circuits (design: docs/design/rotorsim.md §3).
// Every Rack and RotorSwitch loads the same `rotorsim-schedule 1` file, modeling the papers'
// assumption that all ToRs know the global schedule (Opera Sec 3.5, PTP synchronization).
#ifndef ROTORSIM_SCHEDULE_H
#define ROTORSIM_SCHEDULE_H

#include "circuitState.h"

#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace rotorsim {

struct SwitchSchedule
{
    int      id          = -1;
    uint64_t dwell_ps    = 0; // time per matching, including reconfiguration
    uint64_t reconfig_ps = 0; // reconfiguration time at the end of each dwell
    int64_t  offset_ps   = 0; // start of matching 0 (Opera staggering: s * slice)
    std::vector<std::vector<int>> matchings; // matchings[m][rack] = peer rack, or -1
};

// One contiguous interval of a switch's timeline.
struct Phase
{
    int          matching = -1;
    CircuitState state    = CircuitState::RECONFIGURING;
    uint64_t     start_ps = 0;
    uint64_t     end_ps   = 0; // exclusive
};

// StopRotor (PLAN Phase 5, D19): a hold keeps switch s on its current matching for one more
// dwell D, starting where its reconfiguration would have begun. During [start, start + D) the
// switch is STOPPED (circuits up). Afterwards its timeline is shifted by D, so it reconfigures in
// the same slice positions as before: holds never make two Opera switches reconfigure together.
struct Hold
{
    uint64_t start_ps = 0;
    int      matching = -1;
};

inline bool isUp(CircuitState s) { return s != CircuitState::RECONFIGURING; }

class Schedule
{
public:
    // Parse and validate; throws std::runtime_error with a precise message on bad input.
    static Schedule load(const std::string& path);

    int numRacks() const { return num_racks_; }
    int numSwitches() const { return static_cast<int>(switches_.size()); }
    const SwitchSchedule& sw(int s) const { return switches_.at(s); }

    // Phase of switch s that contains time t (ps).
    Phase phaseAt(int s, uint64_t t_ps) const;

    // Rack connected to `rack` through switch s at time t, or -1 if the switch is
    // reconfiguring or the port is idle in the current matching.
    int peerAt(int s, int rack, uint64_t t_ps) const;

    // ---- StopRotor holds (D19)
    // Hold switch s for one dwell from `start_ps`, which must be the end of an up (ACTIVE or
    // STOPPED) phase of s and later than every earlier hold of s. Throws std::runtime_error.
    void addHold(int s, uint64_t start_ps);
    // End of the contiguous up time (ACTIVE, then any known holds) containing t; 0 if s is
    // reconfiguring at t.
    uint64_t upUntil(int s, uint64_t t_ps) const;
    bool     heldAt(int s, uint64_t t_ps) const;
    int      numHeldAt(uint64_t t_ps) const;
    bool     anyHolds() const { return n_holds_ > 0; }
    const std::vector<Hold>& holds(int s) const { return holds_.at(s); }

    // ---- Hold-aware RotorLB (StopRotor change 1, docs/design/stoprotor.md §8)
    // Per switch at time t: the matching it is held on (in a hold at t, or ACTIVE with a hold
    // already scheduled to start at the end of its up time), else -1.
    std::vector<int> heldMatchings(uint64_t t_ps) const;
    // True if every circuit that connects racks a and b belongs to a held switch whose held
    // matching is a different one: the pair's circuit is pushed back by the hold, so data waiting
    // at a for b (RotorLB's second hop) would wait for the hold to end. `held` = heldMatchings(t).
    bool pairDelayed(int a, int b, const std::vector<int>& held) const;

private:
    int num_racks_ = 0;
    std::vector<SwitchSchedule> switches_;
    std::vector<std::vector<Hold>> holds_; // per switch, sorted, non-overlapping
    std::vector<std::vector<std::pair<int, int>>> pair_slots_; // [a * N + b] -> (switch, matching) connecting a, b
    size_t n_holds_ = 0;
};

} // namespace rotorsim

#endif
