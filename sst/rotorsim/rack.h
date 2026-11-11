// ToR + hosts as one component (design: docs/design/rotorsim.md §2, §5).
//
// Behavior is composed from SubComponent slots (decision D7):
//   traffic: TrafficSource (e.g. rotorsim.DemandMatrixTraffic); optional
//   bulk:    BulkPolicy    (default rotorsim.DirectOnly; RotorLB in step 1.4)
// The rack owns the queues and links, delivers data addressed to it, and records received
// bytes per reporting interval (by send time) for throughput analysis.
//
// Skeleton test mode (step 1.1): with probes=1 the rack also sends a PROBE on every
// circuit-up and checks switch notifications against its own schedule copy (always on).
#ifndef ROTORSIM_RACK_H
#define ROTORSIM_RACK_H

#include "events.h"
#include "jsonl.h"
#include "policies.h"
#include "rackContext.h"
#include "schedule.h"

#include <sst/core/component.h>
#include <sst/core/link.h>

#include <map>
#include <string>
#include <utility>
#include <vector>

namespace rotorsim {

class Rack : public SST::Component, public RackContext
{
public:
    SST_ELI_REGISTER_COMPONENT(
        Rack,
        "rotorsim",
        "Rack",
        SST_ELI_ELEMENT_VERSION(0, 2, 0),
        "Top-of-rack switch plus its hosts (traffic, queues, forwarding)",
        COMPONENT_CATEGORY_NETWORK)

    SST_ELI_DOCUMENT_PARAMS(
        { "id", "Rack index in the schedule file", "0" },
        { "schedule_file", "Path to a 'rotorsim-schedule 1' file", "" },
        { "link_rate", "Rate of each uplink circuit", "10Gb/s" },
        { "report_interval", "Bucket width for received-bytes output (by send time); 0 = one bucket", "0ps" },
        { "outdir", "If set, write <outdir>/rack<id>_rx.csv and rack<id>_summary.csv", "" },
        { "trace", "Write <outdir>/rack<id>.jsonl trace records (docs/trace-format.md)", "0" },
        { "probes", "Skeleton test: send a PROBE on every circuit-up", "0" },
        { "late_probe", "Skeleton test: also send a probe timed to reach the switch during reconfiguration", "0" },
        { "verbose", "0 = quiet, 1 = log circuit changes and deliveries", "0" })

    SST_ELI_DOCUMENT_PORTS(
        { "uplink%(switches)d", "Uplink to rotor switch <n> (connect to RotorSwitch<n>.port<rack id>)",
          { "rotorsim.CircuitEvent", "rotorsim.DataEvent" } })

    SST_ELI_DOCUMENT_SUBCOMPONENT_SLOTS(
        { "traffic", "Traffic source (optional)", "rotorsim::TrafficSource" },
        { "bulk", "Bulk forwarding policy (default rotorsim.DirectOnly)", "rotorsim::BulkPolicy" })

    SST_ELI_DOCUMENT_STATISTICS(
        { "circuits_up", "Circuit-up notifications received (all uplinks)", "count", 1 },
        { "probes_rx", "Probes received", "events", 1 },
        { "schedule_mismatch", "Switch notifications disagreeing with the local schedule copy", "count", 1 })

    Rack(SST::ComponentId_t id, SST::Params& params);
    ~Rack() override = default;

    void setup() override;
    void finish() override;

    // RackContext
    int             rackId() const override { return id_; }
    const Schedule& schedule() const override { return schedule_; }
    uint64_t        nowPs() const override;
    SST::Output&    out() override { return getSimulationOutput(); }
    const std::string& outdir() const override { return outdir_; }
    bool            tracing() const override { return trace_.isOpen(); }
    void            trace(const std::string& body) override;
    double          circuitBytes(int uplink) const override;
    std::vector<double>&              localQueue() override { return L_; }
    std::vector<std::vector<double>>& nonLocalQueue() override { return N_; }
    void            enqueueLocal(int dst, double bytes) override;
    void            enqueueStored(int src, int dst, double bytes) override;
    void            send(int uplink, DataEvent* ev) override;

private:
    void handleUplink(SST::Event* ev, int uplink);
    void onCircuit(CircuitEvent* ce, int uplink);
    void onData(DataEvent* de, int uplink);
    void sendProbes(const CircuitEvent* ce, int uplink);
    void writeOutputs();
    void traceQueues(const char* type);

    int      id_ = 0;
    int      verbose_ = 0;
    bool     probes_ = false, late_probe_ = false;
    double   rate_Bps_ = 0;
    uint64_t report_ps_ = 0;
    std::string outdir_;
    Schedule schedule_;
    std::vector<SST::Link*> uplinks_;
    TrafficSource* traffic_ = nullptr;
    BulkPolicy*    bulk_    = nullptr;

    // Lockstep slot detection: count ACTIVE phase starts per instant across connected uplinks.
    int      n_connected_uplinks_ = 0;
    uint64_t slot_start_ps_       = UINT64_MAX;
    int      slot_reports_        = 0;
    std::vector<std::pair<int, int>> slot_circuits_;
    uint64_t slot_end_ps_   = UINT64_MAX; // same, for lockstep RECONFIGURING (slot end)
    int      end_reports_   = 0;
    json::Writer trace_;

    std::vector<double>              L_;
    std::vector<std::vector<double>> N_;

    // accounting
    double injected_ = 0, tx_data_ = 0, rx_data_ = 0;
    std::map<std::pair<uint64_t, int>, double> rx_by_interval_src_; // (interval, src) -> bytes
    uint64_t n_circuits_up_ = 0, n_probes_tx_ = 0, n_probes_rx_ = 0, n_mismatch_ = 0, n_misdelivered_ = 0;
    std::map<int, uint64_t> probes_from_;
    SST::Statistics::Statistic<uint64_t>* stat_circuits_up_;
    SST::Statistics::Statistic<uint64_t>* stat_probes_rx_;
    SST::Statistics::Statistic<uint64_t>* stat_mismatch_;
};

} // namespace rotorsim

#endif
