// Opera packet-mode RotorLB master (PLAN 3.4; docs/design/opera-bulk.md). The authors' simulator
// runs one RlbMaster with a global view of every host's RLB queues; here racks report their
// queue sizes over zero-delay-ish control links at each slice start and receive commitments.
#ifndef ROTORSIM_RLBMASTERCOMPONENT_H
#define ROTORSIM_RLBMASTERCOMPONENT_H

#include "events.h"
#include "rlbMaster.h"
#include "schedule.h"

#include <sst/core/component.h>
#include <sst/core/link.h>

#include <memory>
#include <vector>

namespace rotorsim {

class RlbMaster : public SST::Component
{
public:
    SST_ELI_REGISTER_COMPONENT(
        RlbMaster,
        "rotorsim",
        "RlbMaster",
        SST_ELI_ELEMENT_VERSION(0, 1, 0),
        "Opera bulk transport: per-slice host-level RotorLB decisions (opera-sim RlbMaster)",
        COMPONENT_CATEGORY_NETWORK)

    SST_ELI_DOCUMENT_PARAMS(
        { "schedule_file", "Path to the 'rotorsim-schedule 1' file", "" },
        { "hosts_per_rack", "Hosts per rack", "6" },
        { "max_pkts", "Packets per host per circuit: (F/u) x goodput x usable circuit time", "0" },
        { "seed", "Seed for the fair-share tie breaking", "1" },
        { "tick", "Decision period = the Racks' 'slice' (Opera: one slice; RotorNet: one slot). "
                  "Default: switch 0's dwell / number of switches (Opera)", "" })

    SST_ELI_DOCUMENT_PORTS({ "rack%(racks)d", "Control link to Rack <n> (Rack port 'rlb')", { "rotorsim.DataEvent" } })

    RlbMaster(SST::ComponentId_t id, SST::Params& params);
    void finish() override;

private:
    void handle(SST::Event* ev, int rack);
    void decide();
    void decideSwitch(int s, uint64_t now);

    Schedule schedule_;
    int      hpr_ = 6, n_racks_ = 0, H_ = 0;
    uint64_t tick_ps_ = 0;
    std::unique_ptr<rlb::RlbMasterCore> core_;
    std::vector<SST::Link*>             links_;
    std::vector<rlb::HostQueues>        queues_;
    std::vector<std::pair<int, int>>    touched_;
    int      reports_ = 0;
    uint64_t rounds_ = 0, commitments_ = 0;
};

} // namespace rotorsim

#endif
