// Packet-mode data path of one Rack (design: docs/design/rotorsim.md §7; PLAN 3.2-3.3).
//
// Ports (store-and-forward, one packet in service):
//   [0, H)        host NIC -> ToR           (rate host_rate; unbounded host memory)
//   [H, 2H)       ToR -> host downlinks     (rate host_rate)
//   [2H, 2H+U)    ToR uplink s -> rotor switch s (rate uplink_rate; + SST link latency)
// Each ToR port is an NDP "composite queue" (opera-sim compositequeue.cpp): a HIGH queue for
// control packets and trimmed headers, a LOW queue for low-latency data, and a BULK queue
// (lowest priority, Opera Sec 4.2). HIGH and LOW are served weighted round robin, 640 header
// bytes per 1500 data bytes. A full data packet arriving at a full LOW queue trims either the
// most recently queued data packet (probability 1/2, if not smaller) or itself to a 64 B
// header, which joins HIGH.
//
// Routing (Opera Sec 3.4, 4.1, 4.3): the source ToR picks the route for the destination rack
// from the table of the *current slice* and writes it into the packet; every hop follows it.
//
// Transport for low-latency flows: NDP (Opera Sec 4.2.1; Handley et al. SIGCOMM '17), ported
// from opera-sim ndp.cpp: first window of `cwnd` packets, then one packet per pull; the receiver
// ACKs data and NACKs trimmed headers through a per-host pull pacer (one pull per MTU time);
// retransmissions on NACK first, plus a retransmission timeout (default 1 ms).
#ifndef ROTORSIM_PACKETENGINE_H
#define ROTORSIM_PACKETENGINE_H

#include "events.h"
#include "rlbMaster.h"

#include <sst/core/output.h>

#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <random>
#include <set>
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
    int      mtu            = 1500;   // max NDP payload per packet (opera-sim data_packet_size)
    int      header_bytes   = 64;     // NDP header / control packet size (opera-sim ACKSIZE)
    double   queue_bytes[3] = { 12000, 12000, 1e18 }; // HIGH, LOW, BULK limits per ToR port
    uint64_t host_prop_ps   = 0;
    uint64_t slice_ps       = 0;
    int      n_slices       = 1;
    // NDP
    bool     ndp            = true;
    int      cwnd_packets   = 20;     // first window (Opera run scripts: -cwnd 20)
    double   pull_rate      = 1.0;    // fraction of line rate (Opera run scripts: -pullrate 1)
    uint64_t rto_ps         = 1'000'000'000; // 1 ms (opera-sim NdpSrc::setMinRTO(1000 us))
    uint64_t rto_scan_ps    = 100'000'000;   // how often to check for timeouts
    double   wrr_high_bytes = 640;    // composite queue: header bytes per ...
    double   wrr_low_bytes  = 1500;   // ... data bytes
    uint32_t seed           = 1;
    // Opera bulk transport (RotorLB in packet mode; docs/design/opera-bulk.md)
    bool     rlb            = false;  // bulk flows use RotorLB (needs an RlbMaster)
    int      rlb_mss        = 1436;   // opera-sim RlbModule::_mss (payload)
    int      rlb_hdr        = 64;     // opera-sim RlbModule::_hdr
    uint64_t rlb_slot_ps    = 0;      // usable circuit time for commits: (u-1)*slice + epsilon
    uint64_t uplink_latency_ps = 250'000; // ToR -> rotor switch propagation (SST link latency)
    int      rlb_max_pkts   = 0;
    uint64_t util_period_ps = 0;      // > 0: record bytes sent on downlinks per period (opera-sim UtilMonitor)      // opera-sim RlbModule::_max_pkts: packet slots per host per circuit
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
    static constexpr uint64_t kInNic = UINT64_MAX; // unacked packet still queued in its host NIC
    using SendUplink = std::function<void(int uplink, DataEvent* pkt, uint64_t delay_ps)>;
    using Schedule   = std::function<void(TimerEvent* ev, uint64_t delay_ps)>;
    using Now        = std::function<uint64_t()>;
    using CircuitEnd = std::function<uint64_t(int uplink)>;    // end of the ACTIVE phase now, 0 if down
    using ToMaster   = std::function<void(DataEvent* report)>;
    using TraceFn    = std::function<void(const std::string& body)>; // one JSONL record (no braces)
    // StopRotor (D19): route from the live rotor map (nullptr = no route), switches held now.
    using RouteFn    = std::function<const std::vector<int32_t>*(int dst_rack)>;
    using HeldFn     = std::function<int()>;

    PacketEngine(const PacketConfig& cfg, SST::Output& out, SendUplink send, Schedule sched, Now now);
    void enableRlb(CircuitEnd circuit_end, ToMaster to_master);
    void onCommit(DataEvent* commit);                // takes ownership
    // Packet trace for the visualizer (PLAN 4.1 stage B; docs/trace-format.md): small runs only.
    // Records every rack-to-rack hop, trims, NACKs, retransmissions, RotorLB requeues, flow
    // completions, and a queue snapshot at every slice start. Never changes the simulation.
    void enableTrace(TraceFn fn) { trace_ = std::move(fn); }
    // Receiver-side application completion, independent of transport ACK/queue draining.
    using CompletionFn = std::function<void(uint64_t flow_id)>;
    void onFlowComplete(CompletionFn fn) { completion_ = std::move(fn); }
    // Once set, low-latency packets are routed from the live map instead of the route files.
    void setLiveRouting(RouteFn route, HeldFn held) { live_route_ = std::move(route); held_ = std::move(held); }
    // StopRotor hold-aware RotorLB (change 1): `stranded(dst_rack)` is true if this rack's circuit to
    // dst_rack is pushed back by a hold. Relayed (nonlocal) data for such a rack is moved to the
    // local queue, so RotorLB relays it again over a circuit that still rotates.
    using StrandFn = std::function<bool(int dst_rack)>;
    void setStrandCheck(StrandFn f) { stranded_ = std::move(f); }
    void rlbUnstrand(); // re-check every nonlocal queue (call after each hold)
    ~PacketEngine();

    void loadRoutes(const std::string& path);
    void addFlow(const Flow& f);                    // f.src_host must belong to this rack
    void start();                                   // arm the RTO scanner (call once, in setup)
    void onTimer(TimerEvent* ev);                   // takes ownership
    void onUplinkArrival(DataEvent* pkt, int uplink);
    void writeOutputs(const std::string& outdir) const;
    std::string summary() const;

private:
    enum Cls { HIGH = 0, LOW = 1, BULK = 2 };
    struct Port
    {
        double                                Bps  = 0;
        bool                                  busy = false;
        bool                                  nic  = false;   // host NIC: unbounded, no trimming
        std::array<std::deque<DataEvent*>, 3> q;
        std::array<double, 3>                 qbytes { 0, 0, 0 };
        std::array<double, 3>                 cap { 0, 0, 0 };
        double                                wrr = 0;        // composite-queue service counter
        uint64_t                              trims = 0, header_drops = 0, bulk_drops = 0;
        double                                max_bytes = 0;
    };
    enum PortKind { HOST_NIC, DOWNLINK, UPLINK };

    struct NdpSrc
    {
        Flow                               flow;
        uint32_t                           pkt_payload = 0;  // min(flow bytes, mtu)
        uint64_t                           next_new    = 0;  // byte offset of the next new packet
        std::deque<uint64_t>               rtx;              // seqs to retransmit (NACK / RTO)
        std::map<uint64_t, uint64_t>       unacked;          // seq -> time it left the NIC (ps), or kInNic
        uint64_t                           acked = 0;
        bool                               done  = false;
    };
    struct NdpSink
    {
        uint64_t            flow_bytes = 0, start_ps = 0, got = 0;
        uint32_t            pkt_payload = 0;
        int                 src_host = -1, dst_host = -1;
        std::set<uint64_t>  seen;
        bool                done = false;
    };
    struct Pacer
    {
        uint64_t                last_pull_ps = 0;
        bool                    armed = false;
        std::deque<DataEvent*>  pulls;  // PULL packets waiting for their slot
    };

    static int cls(const DataEvent* p);
    PortKind   kindOf(int port) const;
    int        localHost(int global_host) const { return global_host - cfg_.rack_id * cfg_.hosts_per_rack; }
    int        sliceAt(uint64_t t_ps) const;
    uint64_t   txPs(double bytes, double Bps) const;
    void       enqueue(int port, DataEvent* pkt);
    void       enqueueHigh(Port& p, DataEvent* pkt);
    void       trim(DataEvent* pkt) const;
    void       startTx(int port);
    void       forward(DataEvent* pkt);
    void       deliver(DataEvent* pkt);
    // NDP
    DataEvent* newPacket(uint8_t kind, int src_host, int dst_host, uint64_t flow_id, uint64_t seq) const;
    void       ndpSend(NdpSrc& s);                         // one packet: retransmission first
    void       bounce(DataEvent* hdr);                     // return a trimmed header to its source
    void       ndpSendData(NdpSrc& s, uint64_t seq);
    void       ndpAtSource(DataEvent* pkt);
    void       ndpAtSink(DataEvent* pkt);
    void       pacerSend(DataEvent* ackOrNack);
    void       pacerTick(int local_host);
    void       rtoScan();
    void       recordFct(int src, int dst, uint64_t bytes, uint64_t start_ps, unsigned hops, uint64_t flow_id);
    void       tr(const std::string& body) const { if ( trace_ ) trace_(body); }
    void       traceHop(int uplink, const DataEvent* pkt) const;
    void       tracePkt(const char* type, const DataEvent* pkt, const std::string& extra = "") const;
    void       traceQueues() const;

    PacketConfig cfg_;
    SST::Output& out_;
    SendUplink   send_;
    Schedule     sched_;
    Now          now_;
    CompletionFn completion_;
    std::mt19937 rng_;
    std::vector<Port> ports_;
    std::unordered_map<int64_t, Flow> pending_;
    std::vector<std::vector<std::vector<int32_t>>> routes_;  // [slice][dst rack] -> uplinks
    std::unordered_map<int64_t, NdpSrc>  srcs_;
    std::unordered_map<int64_t, NdpSink> sinks_;
    std::vector<Pacer> pacers_;
    uint64_t pull_spacing_ps_ = 0;

    // ---- Opera bulk (RotorLB) state, per local host; sparse by destination host
    struct Run
    {
        int64_t  flow;
        int      orig_src, final_dst;
        uint64_t flow_bytes, start_ps, next_seq;
        uint32_t count;              // packets left in this run
    };
    struct RlbQueue
    {
        std::deque<Run> runs;
        int pkts = 0;
        std::unordered_map<int64_t, int> per_flow; // flow -> packets queued (StopRotor leftover_max)
    };
    struct RlbHost
    {
        std::unordered_map<int, RlbQueue> local, nonlocal; // [final dst host]
    };
    struct CommitSet
    {
        int uplink;
        int host;                                     // local host index
        std::deque<std::pair<Run, int>> pkts;          // committed packets (run of 1, hop dst host), send order
        uint64_t                        deadline_ps = 0; // end of the committed circuit's ACTIVE phase
    };
    void rlbSliceTick();
    void rlbSend(int64_t key);                     // one scheduled bulk packet
    bool rlbPop(RlbHost& h, bool nonlocal, int queue, Run& out);
    void rlbPushFront(RlbHost& h, bool nonlocal, int queue, const Run& r);
    void rlbPushBack(RlbHost& h, bool nonlocal, int queue, const Run& r);
    bool rlbWindowOk(const DataEvent* pkt, uint64_t tx_ps) const;
    void rlbNack(DataEvent* pkt);     // dropped at the ToR (missed its circuit): back to the queue
    void rlbRequeue(DataEvent* pkt);
    void rlbPurgeStale(Port& p);     // host NIC: bulk that can no longer make its circuit
    void rlbDeliver(DataEvent* pkt);
    TraceFn    trace_;
    RouteFn    live_route_;
    HeldFn     held_;
    StrandFn   stranded_;
    std::map<std::pair<int, int>, uint64_t> hops_hist_; // (n_held, hops) -> low-latency data packets received
    CircuitEnd circuit_end_;
    ToMaster   to_master_;
    std::vector<RlbHost> rlb_;
    std::unordered_map<int64_t, CommitSet> commits_;
    int64_t next_commit_ = 0;
    uint64_t rlb_sent_ = 0, rlb_nacks_ = 0, rlb_dummies_ = 0, rlb_stored_ = 0;
    uint64_t rlb_in_ = 0, rlb_rx_ = 0, rlb_expired_ = 0, rlb_rerelayed_ = 0;
    std::vector<uint64_t> util_bytes_; // [period index] bytes put on this rack's host downlinks // packets queued at flow start / delivered to the final host

    struct RxFlow { uint64_t got = 0; };
    std::unordered_map<int64_t, RxFlow> rx_raw_;   // non-NDP (bulk, until RotorLB packet mode)
    std::vector<std::string> fct_lines_;
    uint64_t pkts_tx_ = 0, pkts_rx_ = 0, pkts_fwd_ = 0, misrouted_ = 0, no_route_ = 0;
    uint64_t rtx_nack_ = 0, rtx_rto_ = 0, rto_events_ = 0, acks_ = 0, nacks_ = 0, pulls_ = 0;
    uint64_t bounces_ = 0, bounce_rx_ = 0;
};

} // namespace rotorsim

#endif
