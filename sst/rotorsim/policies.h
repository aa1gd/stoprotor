// Pluggable Rack behavior as SST SubComponent slots (decision D7; design §2).
//   slot "traffic": TrafficSource  - what the hosts want to send
//   slot "bulk":    BulkPolicy     - how bulk traffic uses the circuits
#ifndef ROTORSIM_POLICIES_H
#define ROTORSIM_POLICIES_H

#include "rackContext.h"

#include <sst/core/subcomponent.h>

#include <deque>
#include <tuple>
#include <map>
#include <string>
#include <utility>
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

    SST_ELI_DOCUMENT_PARAMS(
        { "demand_file", "CSV with N rows of N byte counts (diagonal ignored)", "" },
        { "stored_file", "Optional initial two-hop state: CSV lines 'rack,src,dst,bytes' (N[src][dst] at rack)", "" })

    DemandMatrixTraffic(SST::ComponentId_t id, SST::Params& params, RackContext* rack);
    void start() override;

private:
    std::vector<double> row_;
    std::vector<std::tuple<int, int, double>> stored_; // (src, dst, bytes) for this rack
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
    // Lockstep schedules (RotorNet): every switch has just started a new ACTIVE phase at the
    // same instant. `circuits` = (uplink, peer) for each up circuit, sorted by peer index
    // (RotorLB.m's `con = find(m{b}(c,:))` order). Called after the per-uplink onCircuitUp()s.
    virtual void onSlotStart(const std::vector<std::pair<int, int>>& circuits) { (void)circuits; }
    // Lockstep schedules: every switch has just started reconfiguring (end of the slot).
    virtual void onSlotEnd() {}
    // Two-hop data received this slot, not yet forwardable ([src][dst]); nullptr if none.
    virtual const std::vector<std::vector<double>>* held() const { return nullptr; }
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

// RotorLB (RotorNet Sec 5, Algorithm 1), fluid mode, slot-synchronous (design §6, D8).
// Per slot: merge last slot's received two-hop data into N; phase 1a send stored two-hop
// data (fair share over original sources); phase 1b send local direct data; send an offer
// (L after phase 1, remaining circuit capacity) to every peer; once all offers are in,
// allocate (rlb::allocate) and send accepts; once all accepts are in, forward local traffic
// indirectly in increasing peer order. Mirrors RotorLB.m so results match it per cycle.
class RotorLB : public BulkPolicy
{
public:
    SST_ELI_REGISTER_SUBCOMPONENT(
        RotorLB,
        "rotorsim",
        "RotorLB",
        SST_ELI_ELEMENT_VERSION(0, 1, 0),
        "RotorLB two-hop load balancing (RotorNet Algorithm 1), fluid mode",
        rotorsim::BulkPolicy)

    SST_ELI_DOCUMENT_PARAMS(
        { "tol", "Rounding quantum in units of one rack's slot capacity (RotorLB.m: 1e-8)", "1e-8" })

    RotorLB(SST::ComponentId_t id, SST::Params& params, RackContext* rack);
    void onCircuitUp(int, int, uint64_t) override {}
    void onSlotStart(const std::vector<std::pair<int, int>>& circuits) override;
    bool onReceive(DataEvent* ev, int uplink) override;
    void finish() override;
    void onSlotEnd() override;
    const std::vector<std::vector<double>>* held() const override { return &hold_; }

private:
    struct Chunk
    {
        int64_t slot;   // slot in which the first hop arrived here
        double  bytes;
        double  offset; // position of the first hop within its slot, as "remaining capacity
                        // before it was sent" / C (RotorLB_latency.m's queues{c,4} / linkcap)
    };
    void     mergeHeld();
    void     allocateAndAccept();
    void     forwardIndirect();
    void     consumeChunks(int src, int dst, double bytes, double& cursor_bytes, double circuit_bytes);
    int64_t  slotIndex() const;
    DataEvent* newEvent(uint8_t kind, int dst) const;

    double tol_units_ = 1e-8;
    std::vector<std::pair<int, int>> circuits_;        // this slot's (uplink, peer), by peer
    std::map<int, int>               uplink_of_peer_;
    std::map<int, double>            R_;               // remaining capacity per uplink (bytes)
    std::map<int, std::vector<double>> offers_, accepts_; // keyed by peer
    std::vector<std::vector<double>> hold_;            // two-hop data received this slot [src][dst]
    // Per (src,dst) FIFO for delay stats, sparse: a dense N x N grid of std::deque costs
    // ~600 B per empty deque in libstdc++ (~10 GB at 256 racks x 256 racks).
    std::map<std::pair<int, int>, std::deque<Chunk>> chunks_;
    std::map<int64_t, double>        delay_hist_;      // slots from first hop to delivery -> bytes
    // Fine-grained subflow delivery time (RotorNet Fig 9; RotorLB_latency.m's definition), in
    // slots, binned at 1/kDeliveryBinsPerSlot: bin -> (number of subflow pieces, bytes).
    static constexpr int kDeliveryBinsPerSlot = 64;
    std::map<int64_t, std::pair<uint64_t, double>> delivery_hist_;
    double                           delivery_max_slots_ = 0;
    std::vector<std::pair<int64_t, double>> buffer_by_slot_; // (slot, stored two-hop bytes at slot end)
    int64_t                          slot_ = 0;
};

} // namespace rotorsim

#endif
