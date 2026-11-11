// ToR + hosts as one component (design: docs/design/rotorsim.md §2, §5).
//
// Step 1.1 SKELETON: on every circuit-up notification the rack sends one PROBE to its new peer,
// counts probes received, and checks that each switch notification agrees with its own copy of
// the global schedule. Traffic, queues, RotorLB, and routing arrive in steps 1.3+ as
// SubComponent slots.
#ifndef ROTORSIM_RACK_H
#define ROTORSIM_RACK_H

#include "events.h"
#include "schedule.h"

#include <sst/core/component.h>
#include <sst/core/link.h>

#include <map>
#include <vector>

namespace rotorsim {

class Rack : public SST::Component
{
public:
    SST_ELI_REGISTER_COMPONENT(
        Rack,
        "rotorsim",
        "Rack",
        SST_ELI_ELEMENT_VERSION(0, 1, 0),
        "Top-of-rack switch plus its hosts (traffic, queues, forwarding)",
        COMPONENT_CATEGORY_NETWORK)

    SST_ELI_DOCUMENT_PARAMS(
        { "id", "Rack index in the schedule file", "0" },
        { "schedule_file", "Path to a 'rotorsim-schedule 1' file", "" },
        { "late_probe", "Skeleton test: also send a probe timed to reach the switch during reconfiguration", "0" },
        { "verbose", "0 = quiet, 1 = log circuit changes and probes", "0" })

    SST_ELI_DOCUMENT_PORTS(
        { "uplink%(switches)d", "Uplink to rotor switch <n> (connect to RotorSwitch<n>.port<rack id>)",
          { "rotorsim.CircuitEvent", "rotorsim.DataEvent" } })

    SST_ELI_DOCUMENT_STATISTICS(
        { "circuits_up", "Circuit-up notifications received (all uplinks)", "count", 1 },
        { "probes_rx", "Probes received", "events", 1 },
        { "schedule_mismatch", "Switch notifications disagreeing with the local schedule copy", "count", 1 })

    Rack(SST::ComponentId_t id, SST::Params& params);
    ~Rack() override = default;

    void finish() override;

private:
    void handleUplink(SST::Event* ev, int uplink);
    void onCircuit(CircuitEvent* ce, int uplink);
    void onData(DataEvent* de, int uplink);
    uint64_t nowPs() const;

    int      id_ = 0;
    int      verbose_ = 0;
    bool     late_probe_ = false;
    Schedule schedule_;
    std::vector<SST::Link*> uplinks_;

    uint64_t n_circuits_up_ = 0, n_probes_tx_ = 0, n_probes_rx_ = 0, n_mismatch_ = 0, n_misdelivered_ = 0;
    std::map<int, uint64_t> probes_from_;
    SST::Statistics::Statistic<uint64_t>* stat_circuits_up_;
    SST::Statistics::Statistic<uint64_t>* stat_probes_rx_;
    SST::Statistics::Statistic<uint64_t>* stat_mismatch_;
};

} // namespace rotorsim

#endif
