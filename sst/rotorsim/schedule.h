// Rotor schedule: the global, time-indexed set of circuits (design: docs/design/rotorsim.md §3).
// Every Rack and RotorSwitch loads the same `rotorsim-schedule 1` file, modeling the papers'
// assumption that all ToRs know the global schedule (Opera Sec 3.5, PTP synchronization).
#ifndef ROTORSIM_SCHEDULE_H
#define ROTORSIM_SCHEDULE_H

#include "events.h"

#include <cstdint>
#include <string>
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

    // Rack connected to `rack` through switch s at time t, or -1 if the switch is not
    // ACTIVE or the port is idle in the current matching.
    int peerAt(int s, int rack, uint64_t t_ps) const;

private:
    int num_racks_ = 0;
    std::vector<SwitchSchedule> switches_;
};

} // namespace rotorsim

#endif
