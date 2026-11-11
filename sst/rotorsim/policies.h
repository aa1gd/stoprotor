// Pluggable Rack behavior as SST SubComponent slots (decision D7; design §2).
//   slot "traffic": TrafficSource  - what the hosts want to send
//   slot "bulk":    BulkPolicy     - how bulk traffic uses the circuits
#ifndef ROTORSIM_POLICIES_H
#define ROTORSIM_POLICIES_H

#include "rackContext.h"

#include <sst/core/subcomponent.h>

#include <string>
#include <vector>

namespace rotorsim {

// ------------------------------------------------------------------------------------------
class TrafficSource : public SST::SubComponent
{
public:
    SST_ELI_REGISTER_SUBCOMPONENT_API(rotorsim::TrafficSource, rotorsim::RackContext*)

    TrafficSource(SST::ComponentId_t id, SST::Params&, RackContext* rack) : SST::SubComponent(id), rack_(rack) {}
    ~TrafficSource() override = default;

    // Called from Rack::setup(), before the first circuit comes up.
    virtual void start() = 0;

protected:
    RackContext* rack_;
};

// Fluid-mode saturated/static demand: at t=0, row <rack id> of an N x N CSV matrix of bytes
// is added to the local queues (RotorNet Sec 7.1.1 "synthetic stochastic" traffic).
class DemandMatrixTraffic : public TrafficSource
{
public:
    SST_ELI_REGISTER_SUBCOMPONENT(
        DemandMatrixTraffic,
        "rotorsim",
        "DemandMatrixTraffic",
        SST_ELI_ELEMENT_VERSION(0, 1, 0),
        "Static demand: row <rack> of an N x N CSV of bytes, injected at t=0",
        rotorsim::TrafficSource)

    SST_ELI_DOCUMENT_PARAMS({ "demand_file", "CSV with N rows of N byte counts (diagonal ignored)", "" })

    DemandMatrixTraffic(SST::ComponentId_t id, SST::Params& params, RackContext* rack);
    void start() override;

private:
    std::vector<double> row_;
};

// ------------------------------------------------------------------------------------------
class BulkPolicy : public SST::SubComponent
{
public:
    SST_ELI_REGISTER_SUBCOMPONENT_API(rotorsim::BulkPolicy, rotorsim::RackContext*)

    BulkPolicy(SST::ComponentId_t id, SST::Params&, RackContext* rack) : SST::SubComponent(id), rack_(rack) {}
    ~BulkPolicy() override = default;

    // A circuit through switch `uplink` to `peer` just came up (fluid mode: slot start).
    virtual void onCircuitUp(int uplink, int peer, uint64_t until_ps) = 0;
    // The circuit through `uplink` went down (reconfiguration or idle port).
    virtual void onCircuitDown(int uplink) { (void)uplink; }
    // A data/control event arrived that is not final delivery to this rack. Return true if
    // consumed (the policy then owns `ev` and must delete it); false = misdelivered.
    virtual bool onReceive(DataEvent* ev, int uplink)
    {
        (void)ev;
        (void)uplink;
        return false;
    }

protected:
    RackContext* rack_;
};

// One-hop direct forwarding only (RotorNet Sec 3.2): when a circuit to `peer` comes up, send
// as much of L[peer] as the circuit carries in this phase.
class DirectOnly : public BulkPolicy
{
public:
    SST_ELI_REGISTER_SUBCOMPONENT(
        DirectOnly,
        "rotorsim",
        "DirectOnly",
        SST_ELI_ELEMENT_VERSION(0, 1, 0),
        "One-hop direct forwarding (RotorNet Sec 3.2)",
        rotorsim::BulkPolicy)

    DirectOnly(SST::ComponentId_t id, SST::Params& params, RackContext* rack) : BulkPolicy(id, params, rack) {}
    void onCircuitUp(int uplink, int peer, uint64_t until_ps) override;
};

} // namespace rotorsim

#endif
