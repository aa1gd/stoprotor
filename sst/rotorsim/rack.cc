#include "rack.h"
#include "liveRoutes.h"

#include <sst/core/unitAlgebra.h>

#include <algorithm>
#include <climits>
#include <fstream>
#include <sstream>
#include <numeric>
#include <string>

namespace rotorsim {

namespace {
constexpr uint64_t kLateProbeLeadPs = 100'000; // late probe leaves 100 ns before the circuit goes down
}

Rack::Rack(SST::ComponentId_t id, SST::Params& params) : SST::Component(id)
{
    id_         = params.find<int>("id", 0);
    verbose_    = params.find<int>("verbose", 0);
    probes_     = params.find<bool>("probes", false);
    late_probe_ = params.find<bool>("late_probe", false);
    outdir_     = params.find<std::string>("outdir", "");
    std::string path = params.find<std::string>("schedule_file", "");
    try {
        schedule_ = Schedule::load(path);
    }
    catch ( const std::exception& e ) {
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: %s\n", id_, e.what());
    }
    if ( id_ < 0 || id_ >= schedule_.numRacks() )
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: id not in schedule (%d racks)\n", id_,
            schedule_.numRacks());

    SST::UnitAlgebra rate = params.find<SST::UnitAlgebra>("link_rate", "10Gb/s");
    if ( rate.hasUnits("b/s") ) rate_Bps_ = rate.getDoubleValue() / 8.0;
    else if ( rate.hasUnits("B/s") ) rate_Bps_ = rate.getDoubleValue();
    else getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: link_rate needs units b/s or B/s\n", id_);
    SST::UnitAlgebra rep = params.find<SST::UnitAlgebra>("report_interval", "0ps");
    report_ps_ = static_cast<uint64_t>(rep.getDoubleValue() * 1e12 + 0.5);

    if ( params.find<bool>("trace", false) ) {
        if ( outdir_.empty() ) getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: trace=1 needs outdir\n", id_);
        trace_.open(outdir_ + "/rack" + std::to_string(id_) + ".jsonl");
    }

    const int n = schedule_.numRacks();
    L_.assign(n, 0.0);
    N_.assign(n, std::vector<double>(n, 0.0));

    uplinks_.resize(schedule_.numSwitches(), nullptr);
    for ( int s = 0; s < schedule_.numSwitches(); s++ ) {
        std::string name = "uplink" + std::to_string(s);
        if ( !isPortConnected(name) ) continue;
        uplinks_[s] = configureLink(name, getTimeConverter("1ps"),
            new SST::Event::Handler<Rack, &Rack::handleUplink, int>(this, s));
        n_connected_uplinks_++;
    }

    RackContext* ctx = this;
    traffic_ = loadUserSubComponent<TrafficSource>("traffic", SST::ComponentInfo::SHARE_NONE, ctx);
    bulk_    = loadUserSubComponent<BulkPolicy>("bulk", SST::ComponentInfo::SHARE_NONE, ctx);
    if ( !bulk_ )
        bulk_ = loadAnonymousSubComponent<BulkPolicy>(
            "rotorsim.DirectOnly", "bulk", 0, SST::ComponentInfo::SHARE_NONE, params, ctx);

    const std::string mode = params.find<std::string>("mode", "fluid");
    if ( mode == "packet" ) setupPacketMode(params);
    else if ( mode != "fluid" ) getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: unknown mode '%s'\n", id_, mode.c_str());

    stat_circuits_up_ = registerStatistic<uint64_t>("circuits_up");
    stat_probes_rx_   = registerStatistic<uint64_t>("probes_rx");
    stat_mismatch_    = registerStatistic<uint64_t>("schedule_mismatch");
}

uint64_t
Rack::nowPs() const
{
    return getCurrentSimTime("1ps");
}

void
Rack::setupPacketMode(SST::Params& params)
{
    stop_on_completion_ = params.find<bool>("stop_on_completion", false);
    if ( stop_on_completion_ ) {
        // SST's primary-component exit waits for ALL destination racks, across SST threads.
        // Register/block in the constructor so empty racks cannot end simulation during setup.
        registerAsPrimaryComponent();
        primaryComponentDoNotEndSim();
    }
    packet_mode_ = true;
    auto rateBps = [&](const char* key, const char* dflt) {
        SST::UnitAlgebra r = params.find<SST::UnitAlgebra>(key, dflt);
        if ( r.hasUnits("b/s") ) return r.getDoubleValue() / 8.0;
        if ( r.hasUnits("B/s") ) return r.getDoubleValue();
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: %s needs units b/s or B/s\n", id_, key);
        return 0.0;
    };
    auto ps = [&](const char* key, const char* dflt) {
        return static_cast<uint64_t>(params.find<SST::UnitAlgebra>(key, dflt).getDoubleValue() * 1e12 + 0.5);
    };
    PacketConfig cfg;
    cfg.rack_id        = id_;
    cfg.n_racks        = schedule_.numRacks();
    cfg.n_uplinks      = schedule_.numSwitches();
    cfg.hosts_per_rack = hosts_per_rack_ = params.find<int>("hosts_per_rack", 6);
    cfg.host_Bps       = rateBps("host_rate", "10Gb/s");
    cfg.uplink_Bps     = rate_Bps_;
    cfg.mtu            = params.find<int>("mtu", 1500);
    cfg.queue_bytes[0] = params.find<double>("queue_bytes_ctrl", 12000);
    cfg.queue_bytes[1] = params.find<double>("queue_bytes_lowlat", 12000);
    cfg.queue_bytes[2] = params.find<double>("queue_bytes_bulk", 1e18);
    cfg.host_prop_ps   = ps("host_prop", "0ns");
    cfg.slice_ps       = ps("slice", "0ns");
    cfg.n_slices       = params.find<int>("n_slices", 1);
    lowlat_cutoff_     = params.find<uint64_t>("lowlat_cutoff", 15'000'000);
    cfg.ndp            = params.find<bool>("ndp", true);
    cfg.cwnd_packets   = params.find<int>("ndp_cwnd", 20);
    cfg.pull_rate      = params.find<double>("pull_rate", 1.0);
    cfg.rto_ps         = ps("rto", "1ms");
    cfg.seed           = params.find<uint32_t>("seed", 1);
    cfg.rlb_slot_ps    = ps("rlb_slot", "0ns");
    cfg.util_period_ps = ps("util_period", "0ns");
    cfg.uplink_latency_ps = ps("uplink_latency", "250ns");
    cfg.rlb_max_pkts   = params.find<int>("rlb_max_pkts", 0);
    slice_ps_          = cfg.slice_ps;
    const std::string sl = params.find<std::string>("stopped_lowlat", "share");
    if ( sl != "share" && sl != "exclude" )
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: stopped_lowlat must be share or exclude\n", id_);
    exclude_held_ = sl == "exclude";
    hold_aware_   = params.find<bool>("hold_aware", false);
    flow_file_         = params.find<std::string>("flow_file", "");

    timer_  = configureSelfLink("pkt_timer", getTimeConverter("1ps"),
        new SST::Event::Handler<Rack, &Rack::handleTimer>(this));
    engine_ = std::make_unique<PacketEngine>(
        cfg, getSimulationOutput(),
        [this](int uplink, DataEvent* pkt, uint64_t delay_ps) {
            if ( !uplinks_.at(uplink) ) getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: no uplink %d\n", id_, uplink);
            uplinks_[uplink]->send(delay_ps, pkt);
        },
        [this](TimerEvent* ev, uint64_t delay_ps) { timer_->send(delay_ps, ev); },
        [this]() { return nowPs(); });
    if ( isPortConnected("rlb") ) { // Opera bulk transport via the RotorLB master
        rlb_link_ = configureLink("rlb", getTimeConverter("1ps"), new SST::Event::Handler<Rack, &Rack::handleRlb>(this));
        engine_->enableRlb(
            [this](int s) { return schedule_.upUntil(s, nowPs()); }, // incl. known holds (D19)
            [this](DataEvent* rep) { rlb_link_->send(rep); });
    }
    engine_->onFlowComplete([this](uint64_t fid) { onFlowComplete(fid); });
    if ( tracing() ) engine_->enableTrace([this](const std::string& body) { trace(body); });
    if ( params.find<bool>("live_routing", false) ) {
        if ( slice_ps_ == 0 ) getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: live_routing needs slice\n", id_);
        engine_->setLiveRouting([this](int dst) { return liveRoute(dst); }, [this]() { return schedule_.numHeldAt(nowPs()); });
    }
    const std::string routes = params.find<std::string>("routes_file", "");
    if ( !routes.empty() ) {
        try {
            engine_->loadRoutes(routes);
        }
        catch ( const std::exception& e ) {
            getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: %s\n", id_, e.what());
        }
    }
}

void
Rack::handleRlb(SST::Event* ev)
{
    auto* de = static_cast<DataEvent*>(ev);
    if ( de->kind == DataEvent::ROTOR_HOLD ) onHold(de);
    else engine_->onCommit(de);
}

void
Rack::onHold(DataEvent* de)
{
    // StopRotor (D19): update our copy of the rotor map. The controller decides one slice ahead,
    // so the hold always arrives before it starts. From now on, low-latency packets are routed
    // from the live map (the static per-slice tables assume the unmodified schedule).
    if ( de->seq <= nowPs() )
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: hold of switch %d arrived late\n", id_, de->via_rack);
    try {
        schedule_.addHold(de->via_rack, de->seq);
    }
    catch ( const std::exception& e ) {
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: %s\n", id_, e.what());
    }
    delete de;
    if ( n_holds_rx_++ == 0 ) {
        if ( slice_ps_ > 0 ) // (no-op if live_routing already set it)
            engine_->setLiveRouting([this](int dst) { return liveRoute(dst); },
                [this]() { return schedule_.numHeldAt(nowPs()); });
        if ( hold_aware_ )
            engine_->setStrandCheck([this](int dst_rack) {
                const uint64_t now = nowPs();
                if ( now != held_t_ || n_holds_rx_ != held_n_ ) { // cache per instant and map version
                    held_m_ = schedule_.heldMatchings(now);
                    held_t_ = now;
                    held_n_ = n_holds_rx_;
                }
                return dst_rack != id_ && schedule_.pairDelayed(id_, dst_rack, held_m_);
            });
    }
    if ( hold_aware_ ) engine_->rlbUnstrand();
}

const std::vector<int32_t>*
Rack::liveRoute(int dst)
{
    const uint64_t now = nowPs();
    const uint64_t T   = now - now % slice_ps_;
    if ( T != route_T_ || n_holds_rx_ != route_holds_ ) { // new slice, or the map changed
        live_routes_ = bfsRoutes(sliceNeighbors(schedule_, T, slice_ps_, exclude_held_), id_);
        route_T_     = T;
        route_holds_ = n_holds_rx_;
    }
    return &live_routes_[dst];
}

void
Rack::handleTimer(SST::Event* ev)
{
    engine_->onTimer(static_cast<TimerEvent*>(ev));
}

void
Rack::setup()
{
    if ( traffic_ ) traffic_->start();
    if ( packet_mode_ && !flow_file_.empty() ) {
        std::ifstream in(flow_file_);
        if ( !in ) getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: cannot open flow_file '%s'\n", id_, flow_file_.c_str());
        const int hpr = hosts_per_rack_;
        std::string line;
        int64_t     id = 0;
        while ( std::getline(in, line) ) {
            std::istringstream ss(line);
            long long src, dst, bytes, start_ns;
            if ( !(ss >> src >> dst >> bytes >> start_ns) ) continue; // blank/trailing lines
            const int64_t fid = id++;
            // Match the existing source loader: intra-rack flows are not simulated. Count
            // every inter-rack arrival, including future starts, at its destination rack.
            if ( dst / hpr == id_ && src / hpr != id_ ) pending_receives_.insert(fid);
            if ( src / hpr != id_ ) continue;
            // Optional 5th column: application tag "bulk" / "lowlat" overrides the size classifier
            // (Opera Sec 4.2.2: applications may mark flows as bulk, e.g. the shuffle workload).
            std::string tag;
            ss >> tag;
            bool bulk = static_cast<uint64_t>(bytes) >= lowlat_cutoff_;
            if ( tag == "bulk" ) bulk = true;
            else if ( tag == "lowlat" ) bulk = false;
            else if ( !tag.empty() )
                getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: bad flow tag '%s' (bulk|lowlat)\n", id_, tag.c_str());
            Flow f { fid, static_cast<int>(src), static_cast<int>(dst), static_cast<uint64_t>(bytes),
                     static_cast<uint64_t>(start_ns) * 1000,
                     static_cast<uint8_t>(bulk ? DataEvent::BULK : DataEvent::LOWLAT) };
            if ( f.dst_host / hpr == id_ ) continue; // intra-rack flows never touch the network
            engine_->addFlow(f);
        }
    }
    if ( packet_mode_ ) {
        expected_flows_ = pending_receives_.size();
        engine_->start();
        if ( stop_on_completion_ && pending_receives_.empty() ) primaryComponentOKToEndSim();
    }
}

void
Rack::onFlowComplete(uint64_t flow_id)
{
    // Erasing the unique input ID makes duplicate completion notifications harmless.
    if ( pending_receives_.erase(flow_id) == 0 ) return;
    last_completion_ps_ = nowPs();
    if ( stop_on_completion_ && pending_receives_.empty() ) primaryComponentOKToEndSim();
}

double
Rack::circuitBytes(int uplink) const
{
    const SwitchSchedule& sw = schedule_.sw(uplink);
    return rate_Bps_ * static_cast<double>(sw.dwell_ps - sw.reconfig_ps) * 1e-12;
}

void
Rack::enqueueLocal(int dst, double bytes)
{
    L_.at(dst) += bytes;
    injected_ += bytes;
}

void
Rack::trace(const std::string& body)
{
    trace_.write(nowPs(), "\"rack\":" + json::num(id_) + "," + body);
}

// Queue snapshot: L[dst], N[src][dst], and H[src][dst] (two-hop data held until next slot).
void
Rack::traceQueues(const char* type)
{
    std::string body = "\"type\":" + json::str(type) + ",\"L\":" + json::arr(L_) + ",\"N\":" + json::mat(N_);
    if ( const auto* h = bulk_->held() ) body += ",\"H\":" + json::mat(*h);
    trace(body);
}

void
Rack::enqueueStored(int src, int dst, double bytes)
{
    N_.at(src).at(dst) += bytes;
    injected_ += bytes;
}

void
Rack::send(int uplink, DataEvent* ev)
{
    if ( !uplinks_.at(uplink) )
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: send on unconnected uplink %d\n", id_, uplink);
    if ( ev->kind == DataEvent::DATA ) tx_data_ += ev->bytes;
    if ( tracing() ) {
        const char* kind = nullptr;
        switch ( ev->kind ) {
        case DataEvent::DATA:
            kind = ev->vec.empty() ? "direct" : "second_hop";
            break;
        case DataEvent::RLB_INDIRECT:
            kind = "indirect";
            break;
        case DataEvent::RLB_OFFER:
            kind = "offer";
            break;
        case DataEvent::RLB_ACCEPT:
            kind = "accept";
            break;
        default:
            break;
        }
        if ( kind ) {
            std::string body = "\"type\":\"send\",\"switch\":" + json::num(uplink) + ",\"to\":" +
                               json::num(ev->dst_rack) + ",\"kind\":" + json::str(kind) + ",\"bytes\":" +
                               json::num(ev->bytes);
            if ( !ev->vec.empty() ) body += ",\"vec\":" + json::arr(ev->vec);
            trace(body);
        }
    }
    uplinks_[uplink]->send(ev);
}

void
Rack::handleUplink(SST::Event* ev, int uplink)
{
    if ( auto* ce = dynamic_cast<CircuitEvent*>(ev) ) {
        onCircuit(ce, uplink);
        delete ce;
    }
    else if ( auto* de = dynamic_cast<DataEvent*>(ev) ) {
        onData(de, uplink);
    }
    else {
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: unknown event type on uplink %d\n", id_, uplink);
    }
}

void
Rack::onCircuit(CircuitEvent* ce, int uplink)
{
    // The notification left the switch at the start of the phase; check it against our own
    // schedule copy for that phase.
    Phase p           = schedule_.phaseAt(uplink, ce->until_ps - 1);
    int   expect_peer = isUp(p.state) ? schedule_.sw(uplink).matchings[p.matching][id_] : -1;
    if ( ce->switch_id != uplink || p.matching != ce->matching_index || p.state != ce->circuitState() ||
         expect_peer != ce->peer ) {
        n_mismatch_++;
        stat_mismatch_->addData(1);
        getSimulationOutput().output("Rack %d: schedule mismatch on uplink %d (switch says %s m=%d peer=%d)\n", id_,
            uplink, toString(ce->circuitState()), ce->matching_index, ce->peer);
    }
    if ( verbose_ )
        getSimulationOutput().output("t=%" PRIu64 " ps  rack %d uplink %d: %s peer %d\n", nowPs(), id_, uplink,
            toString(ce->circuitState()), ce->peer);

    const bool up = isUp(ce->circuitState()) && ce->peer >= 0;
    if ( up ) {
        n_circuits_up_++;
        stat_circuits_up_->addData(1);
        if ( probes_ ) sendProbes(ce, uplink);
        bulk_->onCircuitUp(uplink, ce->peer, ce->until_ps);
    }
    else {
        bulk_->onCircuitDown(uplink);
    }

    // Lockstep slot start: every connected switch announced an ACTIVE phase (with or without a
    // peer for this rack) beginning at the same instant -> one onSlotStart() for the policy.
    if ( ce->circuitState() == CircuitState::ACTIVE ) {
        if ( p.start_ps != slot_start_ps_ ) {
            slot_start_ps_ = p.start_ps;
            slot_reports_  = 0;
            slot_circuits_.clear();
        }
        slot_reports_++;
        if ( up ) slot_circuits_.emplace_back(uplink, ce->peer);
        if ( slot_reports_ == n_connected_uplinks_ ) {
            std::sort(slot_circuits_.begin(), slot_circuits_.end(),
                [](const auto& a, const auto& b) { return a.second < b.second; });
            if ( tracing() ) traceQueues("slot_start");
            bulk_->onSlotStart(slot_circuits_);
        }
    }
    else if ( ce->circuitState() == CircuitState::RECONFIGURING ) {
        if ( p.start_ps != slot_end_ps_ ) {
            slot_end_ps_ = p.start_ps;
            end_reports_ = 0;
        }
        if ( ++end_reports_ == n_connected_uplinks_ ) {
            if ( tracing() ) traceQueues("slot_end"); // H still shows this slot's two-hop arrivals
            bulk_->onSlotEnd();
        }
    }
}

void
Rack::sendProbes(const CircuitEvent* ce, int uplink)
{
    auto probe = [&](uint64_t delay_ps) {
        auto* d       = new DataEvent();
        d->kind       = DataEvent::PROBE;
        d->src_rack   = id_;
        d->dst_rack   = ce->peer;
        d->bytes      = 64;
        d->created_ps = nowPs() + delay_ps;
        uplinks_[uplink]->send(delay_ps, d);
        n_probes_tx_++;
    };
    probe(0);
    // Drop-path test: leave just before the circuit goes down so the probe reaches the switch
    // (one link latency later) during reconfiguration and must be dropped.
    if ( late_probe_ && ce->until_ps > nowPs() + kLateProbeLeadPs ) probe(ce->until_ps - nowPs() - kLateProbeLeadPs);
}

void
Rack::onData(DataEvent* de, int uplink)
{
    if ( packet_mode_ && !de->route.empty() ) { // any routed packet: data, trimmed header, ACK/NACK/PULL
        engine_->onUplinkArrival(de, uplink);
        return;
    }
    if ( de->dst_rack == id_ && de->kind == DataEvent::PROBE ) {
        n_probes_rx_++;
        stat_probes_rx_->addData(1);
        probes_from_[de->src_rack]++;
        delete de;
        return;
    }
    if ( de->dst_rack == id_ && de->kind == DataEvent::DATA ) {
        rx_data_ += de->bytes;
        const uint64_t interval = report_ps_ ? de->created_ps / report_ps_ : 0;
        if ( de->vec.empty() ) rx_by_interval_src_[{ interval, de->src_rack }] += de->bytes;
        else // second hop of two-hop traffic: vec[original source] = bytes
            for ( size_t s = 0; s < de->vec.size(); s++ )
                if ( de->vec[s] != 0 ) rx_by_interval_src_[{ interval, static_cast<int>(s) }] += de->vec[s];
        if ( verbose_ )
            getSimulationOutput().output("t=%" PRIu64 " ps  rack %d: %.0f B from rack %d via switch %d\n", nowPs(),
                id_, de->bytes, de->src_rack, uplink);
        delete de;
        return;
    }
    if ( bulk_->onReceive(de, uplink) ) return; // policy took ownership (two-hop data, control)
    n_misdelivered_++;
    getSimulationOutput().output("Rack %d: misdelivered event (kind %d) for rack %d on uplink %d\n", id_, de->kind,
        de->dst_rack, uplink);
    delete de;
}

void
Rack::writeOutputs()
{
    if ( outdir_.empty() ) return;
    {
        std::ofstream f(outdir_ + "/rack" + std::to_string(id_) + "_rx.csv");
        f << "interval,src,bytes\n";
        f.precision(17);
        for ( auto& [key, bytes] : rx_by_interval_src_ )
            f << key.first << "," << key.second << "," << bytes << "\n";
    }
    double queued_L = std::accumulate(L_.begin(), L_.end(), 0.0);
    double queued_N = 0;
    for ( auto& row : N_ )
        queued_N = std::accumulate(row.begin(), row.end(), queued_N);
    std::ofstream f(outdir_ + "/rack" + std::to_string(id_) + "_summary.csv");
    f.precision(17);
    f << "rack,injected,tx_data,rx_data,queued_local,queued_nonlocal,circuits_up,mismatches,misdelivered\n"
      << id_ << "," << injected_ << "," << tx_data_ << "," << rx_data_ << "," << queued_L << "," << queued_N << ","
      << n_circuits_up_ << "," << n_mismatch_ << "," << n_misdelivered_ << "\n";
}

void
Rack::finish()
{
    // SST only calls finish() on top-level components; forward it to our slots first so
    // they can flush state into the rack's queues before we write outputs.
    if ( traffic_ ) traffic_->finish();
    bulk_->finish();
    writeOutputs();
    if ( engine_ ) {
        engine_->writeOutputs(outdir_);
        getSimulationOutput().output("ROTORSIM-PKT rack %d: %s\n", id_, engine_->summary().c_str());
        getSimulationOutput().output(
            "ROTORSIM-END rack %d: expected=%" PRIu64 " completed=%" PRIu64 " end_ps=%" PRIu64
            " last_completion_ps=%" PRIu64 " stop_on_completion=%d\n", id_, expected_flows_,
            expected_flows_ - static_cast<uint64_t>(pending_receives_.size()), nowPs(), last_completion_ps_,
            int(stop_on_completion_));
    }
    std::string from;
    for ( auto& [src, n] : probes_from_ )
        from += (from.empty() ? "" : ",") + std::to_string(src) + ":" + std::to_string(n);
    getSimulationOutput().output("ROTORSIM rack %d: circuits_up=%" PRIu64 " probes_tx=%" PRIu64 " probes_rx=%" PRIu64
                                 " from={%s} mismatches=%" PRIu64 " misdelivered=%" PRIu64 " rx_bytes=%.0f\n",
        id_, n_circuits_up_, n_probes_tx_, n_probes_rx_, from.c_str(), n_mismatch_, n_misdelivered_, rx_data_);
}

} // namespace rotorsim
