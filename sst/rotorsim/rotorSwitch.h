// Bufferless rotor circuit switch (design: docs/design/rotorsim.md §2-3).
#ifndef ROTORSIM_ROTORSWITCH_H
#define ROTORSIM_ROTORSWITCH_H

#include "events.h"
#include "jsonl.h"
#include "schedule.h"

#include <sst/core/component.h>
#include <sst/core/link.h>

#include <vector>

namespace rotorsim {

class RotorSwitch : public SST::Component
{
public:
    SST_ELI_REGISTER_COMPONENT(
        RotorSwitch,
        "rotorsim",
        "RotorSwitch",
        SST_ELI_ELEMENT_VERSION(0, 1, 0),
        "Rotor circuit switch: cycles through a fixed list of matchings (RotorNet/Opera)",
        COMPONENT_CATEGORY_NETWORK)

    SST_ELI_DOCUMENT_PARAMS(
        { "id", "Switch index in the schedule file", "0" },
        { "schedule_file", "Path to a 'rotorsim-schedule 1' file", "" },
        { "verbose", "0 = quiet, 1 = log state changes and drops", "0" },
        { "trace", "Write <outdir>/switch<id>.jsonl trace records (docs/trace-format.md)", "0" },
        { "outdir", "Directory for trace output", "" })

    SST_ELI_DOCUMENT_PORTS(
        { "port%(racks)d", "Circuit port to rack <n> (connect to Rack.uplink<switch id>)",
          { "rotorsim.DataEvent" } },
        { "ctrl", "StopRotor: hold messages from the controller (RlbMaster port switch<id>)", { "rotorsim.DataEvent" } })

    SST_ELI_DOCUMENT_STATISTICS(
        { "forwarded", "Events passed through a circuit", "events", 1 },
        { "dropped", "Events that arrived while the switch was not ACTIVE or the port idle", "events", 1 },
        { "reconfigurations", "Reconfiguration periods started", "count", 1 })

    RotorSwitch(SST::ComponentId_t id, SST::Params& params);
    ~RotorSwitch() override = default;

    void setup() override;
    void finish() override;

private:
    void handleData(SST::Event* ev, int port);
    void handleTimer(SST::Event* ev);
    void handleCtrl(SST::Event* ev);
    void enterPhase(const Phase& p);
    uint64_t nowPs() const;

    int      id_ = 0;
    int      verbose_ = 0;
    Schedule schedule_;
    Phase    phase_;
    SST::Link*              timer_ = nullptr;
    std::vector<SST::Link*> ports_;

    json::Writer trace_;
    uint64_t n_forwarded_ = 0, n_dropped_ = 0, n_reconfig_ = 0, n_holds_ = 0;
    SST::Statistics::Statistic<uint64_t>* stat_forwarded_;
    SST::Statistics::Statistic<uint64_t>* stat_dropped_;
    SST::Statistics::Statistic<uint64_t>* stat_reconfig_;
};

} // namespace rotorsim

#endif
