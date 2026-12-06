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
#include "packetEngine.h"
#include "policies.h"
#include "rackContext.h"
#include "schedule.h"

#include <sst/core/component.h>
#include <sst/core/link.h>

#include <map>
#include <memory>
#include <set>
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
        { "mode", "fluid (RotorNet fluid model) or packet (Opera packet model, design §7)", "fluid" },
        { "stop_on_completion", "Packet mode: end when all input inter-rack flows are delivered; stop-at remains a limit", "0" },
        { "hosts_per_rack", "Packet mode: hosts per rack", "6" },
        { "host_rate", "Packet mode: host NIC / downlink rate", "10Gb/s" },
        { "mtu", "Packet mode: max packet bytes", "1500" },
        { "queue_bytes_ctrl", "Packet mode: per-port control queue limit (bytes)", "12000" },
        { "queue_bytes_lowlat", "Packet mode: per-port low-latency queue limit (bytes; Opera Sec 4.2.1)", "12000" },
        { "queue_bytes_bulk", "Packet mode: per-port bulk queue limit (bytes)", "1e18" },
        { "host_prop", "Packet mode: host <-> ToR propagation delay", "0ns" },
        { "slice", "Packet mode: Opera slice length (epsilon + r)", "0ns" },
        { "n_slices", "Packet mode: slices per cycle", "1" },
        { "routes_file", "Packet mode: this rack's 'rotorsim-routes 1' file", "" },
        { "flow_file", "Packet mode: htsim flow file '<src host> <dst host> <bytes> <start ns> [bulk|lowlat]'", "" },
        { "lowlat_cutoff", "Packet mode: flows smaller than this many bytes are low-latency (Opera: 15 MB)", "15000000" },
        { "ndp", "Packet mode: NDP transport for low-latency flows (Opera Sec 4.2.1)", "1" },
        { "ndp_cwnd", "Packet mode: NDP first window, in packets (Opera run scripts: 20)", "20" },
        { "pull_rate", "Packet mode: NDP pull rate as a fraction of line rate (Opera: 1)", "1.0" },
        { "rto", "Packet mode: NDP retransmission timeout (opera-sim: 1 ms)", "1ms" },
        { "seed", "Packet mode: seed for the queue-trimming coin flips", "1" },
        { "rlb_slot", "Packet mode + RlbMaster: usable circuit time per commit, (u-1)*slice + epsilon", "0ns" },
        { "uplink_latency", "Packet mode: ToR -> rotor switch propagation (must equal the SST link latency)", "250ns" },
        { "util_period", "Packet mode: write rack<n>_util.txt, bytes sent to hosts per period (0 = off)", "0ns" },
        { "rlb_max_pkts", "Packet mode + RlbMaster: packet slots per host per circuit (opera-sim _max_pkts)", "0" },
        { "live_routing", "Test: route low-latency packets from the live map from t = 0 (else after the first hold)", "0" },
        { "stopped_lowlat", "StopRotor: share (held switches carry low-latency traffic) | exclude (bulk only)", "share" },
        { "hold_aware", "StopRotor change 1: relayed RotorLB data whose second hop a hold pushes back is "
                        "moved to the local queue and relayed again", "0" },
        { "probes", "Skeleton test: send a PROBE on every circuit-up", "0" },
        { "late_probe", "Skeleton test: also send a probe timed to reach the switch during reconfiguration", "0" },
        { "verbose", "0 = quiet, 1 = log circuit changes and deliveries", "0" })

    SST_ELI_DOCUMENT_PORTS(
        { "uplink%(switches)d", "Uplink to rotor switch <n> (connect to RotorSwitch<n>.port<rack id>)",
          { "rotorsim.CircuitEvent", "rotorsim.DataEvent" } },
        { "rlb", "Packet mode: control link to the RlbMaster (enables RotorLB for bulk flows)", { "rotorsim.DataEvent" } })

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
    void setupPacketMode(SST::Params& params);
    void onFlowComplete(uint64_t flow_id);
    void handleTimer(SST::Event* ev);
    void handleRlb(SST::Event* ev);
    void writeOutputs();
    void onHold(DataEvent* de);
    const std::vector<int32_t>* liveRoute(int dst);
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

    // packet mode
    bool                          packet_mode_ = false;
    bool                          stop_on_completion_ = false;
    std::set<uint64_t>             pending_receives_; // includes flows whose start time is in the future
    uint64_t                      expected_flows_ = 0, last_completion_ps_ = 0;
    std::unique_ptr<PacketEngine> engine_;
    SST::Link*                    timer_ = nullptr;
    SST::Link*                    rlb_link_ = nullptr;
    std::string                   flow_file_;
    uint64_t                      lowlat_cutoff_ = 15'000'000;
    int                           hosts_per_rack_ = 6;
    // StopRotor live routing (D19)
    uint64_t                      slice_ps_ = 0;
    bool                          exclude_held_ = false;
    bool                          hold_aware_ = false;          // StopRotor change 1
    std::vector<int>              held_m_;                      // heldMatchings cache
    uint64_t                      held_t_ = ~0ull;
    size_t                        held_n_ = 0;
    uint64_t                      route_T_ = UINT64_MAX;
    size_t                        route_holds_ = 0, n_holds_rx_ = 0;
    std::vector<std::vector<int32_t>> live_routes_;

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
