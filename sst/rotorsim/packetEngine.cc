#include "packetEngine.h"

#include <cinttypes>
#include <cmath>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace rotorsim {

PacketEngine::PacketEngine(const PacketConfig& cfg, SST::Output& out, SendUplink send, Schedule sched, Now now) :
    cfg_(cfg),
    out_(out),
    send_(std::move(send)),
    sched_(std::move(sched)),
    now_(std::move(now))
{
    const int H = cfg_.hosts_per_rack;
    ports_.resize(2 * H + cfg_.n_uplinks);
    for ( int p = 0; p < static_cast<int>(ports_.size()); p++ ) {
        Port& port = ports_[p];
        switch ( kindOf(p) ) {
        case HOST_NIC: // end-host memory: unbounded
            port.Bps = cfg_.host_Bps;
            port.cap = { 1e18, 1e18, 1e18 };
            break;
        case DOWNLINK:
            port.Bps = cfg_.host_Bps;
            port.cap = { cfg_.queue_bytes[0], cfg_.queue_bytes[1], cfg_.queue_bytes[2] };
            break;
        case UPLINK:
            port.Bps = cfg_.uplink_Bps;
            port.cap = { cfg_.queue_bytes[0], cfg_.queue_bytes[1], cfg_.queue_bytes[2] };
            break;
        }
    }
}

PacketEngine::~PacketEngine()
{
    for ( auto& port : ports_ )
        for ( auto& q : port.q )
            for ( DataEvent* p : q )
                delete p;
}

PacketEngine::PortKind
PacketEngine::kindOf(int port) const
{
    const int H = cfg_.hosts_per_rack;
    return port < H ? HOST_NIC : (port < 2 * H ? DOWNLINK : UPLINK);
}

int
PacketEngine::cls(const DataEvent* p)
{
    if ( p->kind != DataEvent::DATA ) return 0;      // control (NDP headers/pulls/acks, RotorLB)
    return p->tclass == DataEvent::LOWLAT ? 1 : 2;   // Opera Sec 4.2: low-latency has priority
}

int
PacketEngine::sliceAt(uint64_t t_ps) const
{
    return cfg_.slice_ps ? static_cast<int>((t_ps / cfg_.slice_ps) % cfg_.n_slices) : 0;
}

void
PacketEngine::loadRoutes(const std::string& path)
{
    std::ifstream in(path);
    if ( !in ) throw std::runtime_error("cannot open routes file " + path);
    std::string line;
    std::getline(in, line);
    if ( line.rfind("rotorsim-routes 1", 0) != 0 ) throw std::runtime_error(path + ": not a 'rotorsim-routes 1' file");
    std::getline(in, line);
    std::istringstream hs(line);
    std::string kw_rack, kw_racks, kw_slices;
    int rack, racks, slices;
    if ( !(hs >> kw_rack >> rack >> kw_racks >> racks >> kw_slices >> slices) || rack != cfg_.rack_id ||
         racks != cfg_.n_racks || slices != cfg_.n_slices )
        throw std::runtime_error(path + ": header does not match this rack/topology");
    routes_.assign(slices, std::vector<std::vector<int32_t>>(racks));
    while ( std::getline(in, line) ) {
        if ( line.empty() || line[0] == '#' ) continue;
        std::istringstream ss(line);
        int k, dst, sw;
        ss >> k >> dst;
        if ( k < 0 || k >= slices || dst < 0 || dst >= racks ) throw std::runtime_error(path + ": bad line " + line);
        auto& r = routes_[k][dst];
        while ( ss >> sw ) {
            if ( sw < 0 || sw >= cfg_.n_uplinks ) throw std::runtime_error(path + ": bad uplink in " + line);
            r.push_back(sw);
        }
    }
}

void
PacketEngine::addFlow(const Flow& f)
{
    pending_[f.id] = f;
    sched_(new TimerEvent(TimerEvent::FLOW_START, -1, nullptr, f.id), f.start_ps - std::min(f.start_ps, now_()));
}

void
PacketEngine::enqueue(int port, DataEvent* pkt)
{
    Port&     p = ports_[port];
    const int c = cls(pkt);
    if ( p.qbytes[c] + pkt->bytes > p.cap[c] ) { // drop-tail (NDP trimming arrives in step 3.3)
        p.drops[c]++;
        delete pkt;
        return;
    }
    p.q[c].push_back(pkt);
    p.qbytes[c] += pkt->bytes;
    p.max_bytes = std::max(p.max_bytes, p.qbytes[0] + p.qbytes[1] + p.qbytes[2]);
    if ( !p.busy ) startTx(port);
}

void
PacketEngine::startTx(int port)
{
    Port& p = ports_[port];
    int   c = 0;
    while ( c < 3 && p.q[c].empty() )
        c++;
    if ( c == 3 ) {
        p.busy = false;
        return;
    }
    DataEvent* pkt = p.q[c].front();
    p.q[c].pop_front();
    p.qbytes[c] -= pkt->bytes;
    p.busy = true;
    const uint64_t tx_ps = static_cast<uint64_t>(std::llround(pkt->bytes / p.Bps * 1e12));
    switch ( kindOf(port) ) {
    case HOST_NIC:
        sched_(new TimerEvent(TimerEvent::AT_TOR, port, pkt), tx_ps + cfg_.host_prop_ps);
        break;
    case DOWNLINK:
        sched_(new TimerEvent(TimerEvent::AT_HOST, port, pkt), tx_ps + cfg_.host_prop_ps);
        break;
    case UPLINK:
        send_(port - 2 * cfg_.hosts_per_rack, pkt, tx_ps); // last bit leaves after tx_ps
        pkts_fwd_++;
        break;
    }
    sched_(new TimerEvent(TimerEvent::PORT_FREE, port, nullptr), tx_ps);
}

void
PacketEngine::onTimer(TimerEvent* ev)
{
    switch ( ev->kind ) {
    case TimerEvent::PORT_FREE:
        ports_[ev->port].busy = false;
        startTx(ev->port);
        break;
    case TimerEvent::AT_TOR:
        forward(ev->pkt);
        break;
    case TimerEvent::AT_HOST:
        deliver(ev->pkt);
        break;
    case TimerEvent::FLOW_START: {
        auto it = pending_.find(ev->flow);
        if ( it == pending_.end() ) break;
        const Flow f = it->second;
        pending_.erase(it);
        uint64_t left = f.bytes, seq = 0;
        while ( left > 0 ) {
            const uint64_t sz  = std::min<uint64_t>(left, cfg_.mtu);
            auto*          pkt = new DataEvent();
            pkt->kind          = DataEvent::DATA;
            pkt->tclass        = f.tclass;
            pkt->flow_id       = static_cast<uint64_t>(f.id);
            pkt->src_host      = f.src_host;
            pkt->dst_host      = f.dst_host;
            pkt->src_rack      = cfg_.rack_id;
            pkt->dst_rack      = f.dst_host / cfg_.hosts_per_rack;
            pkt->bytes         = static_cast<double>(sz);
            pkt->seq           = seq++;
            pkt->created_ps    = now_();
            pkt->flow_bytes    = f.bytes;
            pkt->flow_start_ps = f.start_ps;
            enqueue(localHost(f.src_host), pkt);
            pkts_tx_++;
            left -= sz;
        }
        break;
    }
    }
    delete ev;
}

void
PacketEngine::forward(DataEvent* pkt)
{
    if ( pkt->dst_rack == cfg_.rack_id ) {
        enqueue(cfg_.hosts_per_rack + localHost(pkt->dst_host), pkt);
        return;
    }
    if ( pkt->route.empty() ) { // first ToR: pick this slice's path (Opera Sec 4.3)
        const int k = sliceAt(now_());
        if ( routes_.empty() || routes_[k][pkt->dst_rack].empty() ) {
            no_route_++;
            delete pkt;
            return;
        }
        pkt->route     = routes_[k][pkt->dst_rack];
        pkt->slice     = k;
        pkt->route_pos = 0;
    }
    if ( pkt->route_pos >= pkt->route.size() ) { // route exhausted but not at destination
        misrouted_++;
        out_.output("Rack %d: misrouted packet for rack %d (slice %d)\n", cfg_.rack_id, pkt->dst_rack, pkt->slice);
        delete pkt;
        return;
    }
    const int uplink = pkt->route[pkt->route_pos++];
    enqueue(2 * cfg_.hosts_per_rack + uplink, pkt);
}

void
PacketEngine::onUplinkArrival(DataEvent* pkt, int /*uplink*/)
{
    pkt->hops++;
    forward(pkt);
}

void
PacketEngine::deliver(DataEvent* pkt)
{
    pkts_rx_++;
    const uint64_t now = now_();
    const uint64_t lat = now - pkt->created_ps;
    lat_min_ps_        = std::min(lat_min_ps_, lat);
    lat_max_ps_        = std::max(lat_max_ps_, lat);
    RxFlow& f          = rx_[static_cast<int64_t>(pkt->flow_id)];
    f.got += static_cast<uint64_t>(pkt->bytes);
    if ( f.got == pkt->flow_bytes ) { // opera-sim format: FCT src dst bytes fct_ms start_ms
        char buf[160];
        std::snprintf(buf, sizeof buf, "FCT %d %d %" PRIu64 " %.9f %.9f hops %u", pkt->src_host, pkt->dst_host,
            pkt->flow_bytes, (now - pkt->flow_start_ps) * 1e-9, pkt->flow_start_ps * 1e-9, pkt->hops);
        fct_lines_.emplace_back(buf);
        rx_.erase(static_cast<int64_t>(pkt->flow_id));
    }
    delete pkt;
}

std::string
PacketEngine::summary() const
{
    uint64_t drops[3] = { 0, 0, 0 };
    double   maxq     = 0;
    for ( const auto& p : ports_ ) {
        for ( int c = 0; c < 3; c++ )
            drops[c] += p.drops[c];
        maxq = std::max(maxq, p.max_bytes);
    }
    char buf[300];
    std::snprintf(buf, sizeof buf,
        "pkts_tx=%" PRIu64 " pkts_rx=%" PRIu64 " pkts_fwd=%" PRIu64 " flows_done=%zu drops=%" PRIu64 "/%" PRIu64
        "/%" PRIu64 " misrouted=%" PRIu64 " no_route=%" PRIu64 " max_queue_bytes=%.0f",
        pkts_tx_, pkts_rx_, pkts_fwd_, fct_lines_.size(), drops[0], drops[1], drops[2], misrouted_, no_route_, maxq);
    return buf;
}

void
PacketEngine::writeOutputs(const std::string& outdir) const
{
    if ( outdir.empty() ) return;
    std::ofstream f(outdir + "/rack" + std::to_string(cfg_.rack_id) + "_fct.txt");
    for ( const auto& l : fct_lines_ )
        f << l << "\n";
}

} // namespace rotorsim
