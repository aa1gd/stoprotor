// Opera packet-mode RotorLB master (PLAN 3.4; docs/design/opera-bulk.md). The authors' simulator
// runs one RlbMaster with a global view of every host's RLB queues; here racks report their
// queue sizes over zero-delay-ish control links at each slice start and receive commitments.
//
// StopRotor rotor controller (PLAN 5.1-5.5; D18, D19; docs/design/stoprotor.md): with the same
// per-slice global view, the master also decides, one slice ahead, whether the switch due to
// reconfigure at the end of the slice is held for one more dwell (policy: stopCore.h). Holds go
// to the switch (port switch<s>) and to every rack (port rack<r>) after `ctrl_latency`.
#ifndef ROTORSIM_RLBMASTERCOMPONENT_H
#define ROTORSIM_RLBMASTERCOMPONENT_H

#include "events.h"
#include "liveRoutes.h"
#include "rlbMaster.h"
#include "rlbFlowQueue.h"
#include "schedule.h"
#include "stopCore.h"

#include <sst/core/component.h>
#include <sst/core/link.h>

#include <fstream>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <tuple>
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
                  "Default: switch 0's dwell / number of switches (Opera)", "" },
        { "stop_policy", "StopRotor: none | script | leftover (PLAN 5.2-5.5)", "none" },
        { "stop_metric", "leftover traffic of a switch: sum (all queued bytes) | max (largest flow)", "sum" },
        { "max_stopped", "n: at most this many switches held at once (not counting ones being bumped)", "1" },
        { "min_rotating", "Reject max_stopped > switches - min_rotating unless allow_below_min_rotating", "3" },
        { "allow_below_min_rotating", "Allow max_stopped up to switches - 1 (connectivity study)", "0" },
        { "min_leftover", "X: hold only if leftover >= X bytes", "0" },
        { "wait_weight", "w: hold only if leftover >= w * (bytes waiting for the next matching)", "0" },
        { "wait_lookahead", "Next matchings counted as waiting traffic (<= 0: all of the switch's other matchings)", "1" },
        { "preempt", "1 = a due switch may bump the weakest held switch (bumping on)", "1" },
        { "leftover_scope", "Bytes counted as a circuit's leftover traffic: all (direct flows between its two racks "
                            "+ two-hop data relayed over it) | direct (only flows between its two racks). Waiting "
                            "traffic always counts both: relayed data is what a stop strands.", "all" },
        { "rlb_mss", "Payload bytes per RotorLB packet (converts packets to bytes)", "1436" },
        { "ctrl_latency", "Controller -> switch/rack delay of a hold message (must be < slice - reconfig)", "10us" },
        { "script_switch", "stop_policy=script: switch to hold", "-1" },
        { "script_from", "stop_policy=script: hold at boundaries at or after this time", "0ps" },
        { "script_until", "stop_policy=script: ... and before this time", "0ps" },
        { "outdir", "Write stops.csv (every decision) and slices.csv (per-slice hop counts) here", "" },
        { "slice_stats", "1 = write slices.csv (live-graph hop counts per slice)", "1" },
        { "hold_aware", "StopRotor change 1: intermediates accept no relayed data whose second hop a hold "
                        "pushes back (racks also re-relay stranded data; Rack param hold_aware)", "0" },
        { "held_boost", "StopRotor change 2: on a held circuit a host may use the whole circuit, not 1/u of "
                        "its NIC", "0" },
        { "relay_needs_direct", "SeriesRotor (PLAN 7.2): an intermediate accepts no relayed data for a rack it "
                                "never has a direct circuit to in the schedule (needed when B's settings leave "
                                "some rack pairs without a direct circuit). 0 = Opera's RotorLB", "0" },
        { "direct_wait", "SeriesRotor direct-wait: look-ahead window in ticks (slices). A host offers for two-hop "
                         "only the traffic its direct circuits starting within the window cannot carry. "
                         "0 = Opera's RotorLB", "0" })

    SST_ELI_DOCUMENT_PORTS(
        { "rack%(racks)d", "Control link to Rack <n> (Rack port 'rlb')", { "rotorsim.DataEvent" } },
        { "switch%(switches)d", "StopRotor: control link to RotorSwitch <n> (its port 'ctrl')", { "rotorsim.DataEvent" } })

    RlbMaster(SST::ComponentId_t id, SST::Params& params);
    void finish() override;

private:
    void handle(SST::Event* ev, int rack);
    void decide();
    void decideSwitch(int s, uint64_t now);
    // StopRotor controller
    void   controlRound(uint64_t now);
    double pairBytes(int a, int b, bool direct_only) const; // RotorLB bytes queued at rack a for rack b
    double pairMaxFlow(int a, int b) const;    // largest single flow among them
    double matchingBytes(const std::vector<int>& m) const;
    void   sendHold(int s, uint64_t start_ps);
    void   sliceStats(uint64_t T);

    Schedule schedule_;
    int      hpr_ = 6, n_racks_ = 0, H_ = 0;
    uint64_t tick_ps_ = 0;
    std::unique_ptr<rlb::RlbMasterCore> core_;
    std::vector<SST::Link*>             links_;
    std::vector<rlb::HostQueues>        queues_;
    std::vector<std::vector<int>>       maxflow_nl_, maxflow_l_; // [host][dst host] largest single flow (packets)
    // Sparse FIFO copies used only for accounting; never affect allocations or host queues.
    std::map<std::tuple<int, int, int>, rlb::FlowQueueSnapshot> flow_queues_; // host, nonlocal, dst
    std::vector<std::pair<int, int>>    touched_;
    int      reports_ = 0;
    uint64_t rounds_ = 0, commitments_ = 0;

    // StopRotor controller
    std::unique_ptr<stop::Policy> policy_;
    bool                     controller_ = false;
    std::vector<SST::Link*>  sw_links_;
    std::set<int>            releasing_;
    uint64_t ctrl_latency_ps_ = 0;
    double   mss_ = 1436;
    int      wait_lookahead_ = 1;
    bool     direct_only_ = false; // leftover_scope = direct
    bool     slice_stats_ = true;
    bool     hold_aware_ = false, held_boost_ = false;
    bool              relay_needs_direct_ = false; // SeriesRotor (PLAN 7.2)
    int               direct_wait_ = 0;              // SeriesRotor direct-wait window, ticks
    std::vector<int>  upcoming_;                     // circuits per rack pair starting in the window
    uint64_t          upcoming_t_ = UINT64_MAX;
    void              countUpcoming(uint64_t now);
    std::vector<char> never_direct_;               // [a * n + b] = 1 if racks a, b never share a circuit
    int      circuit_pkts_ = 0;
    uint64_t boosted_commits_ = 0, delayed_rounds_ = 0;
    std::ofstream stops_csv_, slices_csv_;
    std::map<std::vector<int>, std::pair<HopStats, HopStats>> hop_cache_; // live-graph key -> (share, exclude)
    uint64_t n_holds_ = 0, n_bumps_ = 0, n_hold_rounds_ = 0;
    int      max_held_ = 0;
    std::map<int, uint64_t> slices_with_held_; // n held at slice end -> slices
};

} // namespace rotorsim

#endif
