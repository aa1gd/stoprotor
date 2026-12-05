// Rotor switch state, shared by SST components and SST-free code (schedule, unit tests).
#ifndef ROTORSIM_CIRCUITSTATE_H
#define ROTORSIM_CIRCUITSTATE_H

#include <cstdint>

namespace rotorsim {

// State of one rotor switch (and therefore of all of its circuits).
enum class CircuitState : uint8_t {
    ACTIVE        = 0, // circuits up; traffic passes
    RECONFIGURING = 1, // moving to the next matching; traffic is dropped
    STOPPED       = 2, // StopRotor (Phase 5): held on the current matching; traffic passes
};

const char* toString(CircuitState s);

} // namespace rotorsim

#endif
