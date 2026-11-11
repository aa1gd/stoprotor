// Packet-mode data path of one Rack (design: docs/design/rotorsim.md §7; PLAN 3.2).
//
// Ports (store-and-forward, one packet in service, strict priority control > low-latency > bulk,
// per-class byte limits, drop-tail):
//   [0, H)        host NIC -> ToR           (rate host_rate)
//   [H, 2H)       ToR -> host downlinks     (rate host_rate)
//   [2H, 2H+U)    ToR uplink s -> rotor switch s (rate uplink_rate; + SST link latency)
// Routing (Opera Sec 3.4, 4.1, 4.3): the source ToR picks the route for the packet's
// destination rack from the table of the *current slice* (paths that avoid the switch
// reconfiguring at the end of that slice) and writes it into the packet; every hop follows it
// (source routing, like opera-sim's label-switched paths).
#ifndef ROTORSIM_PACKETENGINE_H
#define ROTORSIM_PACKETENGINE_H

#include "events.h"

#include <sst/core/output.h>

#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <string>
#include <unordered_map>
#include <vector>

namespace rotorsim {

struct PacketConfig
{
    int      rack_id        = 0;
    int      n_racks        = 0;
    int      n_uplinks      = 0;
    int      hosts_per_rack = 6;
    double   host_Bps       = 10e9 / 8;
    double   uplink_Bps     = 10e9 / 8;
    int      mtu            = 1500;
    double   queue_bytes[3] = { 12000, 12000, 1e18 }; // per class: control, low-latency, bulk (uplinks)
    uint64_t host_prop_ps   = 0;                      // host <-> ToR propagation
    uint64_t slice_ps       = 0;                      // Opera slice (epsilon + r)
    int      n_slices       = 1;
};

struct Flow
{
    int64_t  id;
    int      src_host, dst_host; // global host ids
    uint64_t bytes;
    uint64_t start_ps;
    uint8_t  tclass;
};

class PacketEngine
{
public:
    using SendUplink = std::function<void(int uplink, DataEvent* pkt, uint64_t delay_ps)>;
    using Schedule   = std::function<void(TimerEvent* ev, uint64_t delay_ps)>;
    using Now        = std::function<uint64_t()>;

    PacketEngine(const PacketConfig& cfg, SST::Output& out, SendUplink send, Schedule sched, Now now);
    ~PacketEngine();

    void loadRoutes(const std::string& path);
    void addFlow(const Flow& f);                    // f.src_host must belong to this rack
    void onTimer(TimerEvent* ev);                   // takes ownership
    void onUplinkArrival(DataEvent* pkt, int uplink);
    void writeOutputs(const std::string& outdir) const;
    std::string summary() const;

private:
    struct Port
    {
        double                                Bps = 0;
        bool                                  busy = false;
        std::array<std::deque<DataEvent*>, 3> q;
        std::array<double, 3>                 qbytes { 0, 0, 0 };
        std::array<double, 3>                 cap { 0, 0, 0 };
        std::array<uint64_t, 3>               drops { 0, 0, 0 };
        double                                max_bytes = 0;
    };
    enum PortKind { HOST_NIC, DOWNLINK, UPLINK };

    static int cls(const DataEvent* p);
    PortKind   kindOf(int port) const;
    int        localHost(int global_host) const { return global_host - cfg_.rack_id * cfg_.hosts_per_rack; }
    int        sliceAt(uint64_t t_ps) const;
    void       enqueue(int port, DataEvent* pkt);
    void       startTx(int port);
    void       forward(DataEvent* pkt);
    void       deliver(DataEvent* pkt);

    PacketConfig cfg_;
    SST::Output& out_;
    SendUplink   send_;
    Schedule     sched_;
    Now          now_;
    std::vector<Port> ports_;
    std::unordered_map<int64_t, Flow> pending_; // flows waiting for their start time
    // routes_[slice][dst rack] = sequence of uplinks (rotor switches)
    std::vector<std::vector<std::vector<int32_t>>> routes_;

    struct RxFlow { uint64_t got = 0; };
    std::unordered_map<int64_t, RxFlow> rx_;
    std::vector<std::string> fct_lines_;
    uint64_t pkts_tx_ = 0, pkts_rx_ = 0, pkts_fwd_ = 0, misrouted_ = 0, no_route_ = 0;
    uint64_t lat_min_ps_ = UINT64_MAX, lat_max_ps_ = 0;
};

} // namespace rotorsim

#endif
