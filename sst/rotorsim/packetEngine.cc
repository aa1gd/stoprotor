#include "packetEngine.h"

#include <algorithm>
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
    now_(std::move(now)),
    rng_(cfg.seed * 7919u + static_cast<uint32_t>(cfg.rack_id))
{
    const int H = cfg_.hosts_per_rack;
    ports_.resize(2 * H + cfg_.n_uplinks);
    for ( int p = 0; p < static_cast<int>(ports_.size()); p++ ) {
        Port& port = ports_[p];
        if ( kindOf(p) == HOST_NIC ) {
            port.nic = true;
            port.Bps = cfg_.host_Bps;
            port.cap = { 1e18, 1e18, 1e18 };
        }
        else {
            port.Bps = kindOf(p) == DOWNLINK ? cfg_.host_Bps : cfg_.uplink_Bps;
            port.cap = { cfg_.queue_bytes[0], cfg_.queue_bytes[1], cfg_.queue_bytes[2] };
        }
    }
    pacers_.resize(H);
    // opera-sim NdpPullPacer: one pull per data_packet_size at the host link rate / pull_rate
    pull_spacing_ps_ = static_cast<uint64_t>(std::llround(cfg_.mtu / cfg_.host_Bps * 1e12 / cfg_.pull_rate));
}

PacketEngine::~PacketEngine()
{
    for ( auto& port : ports_ )
        for ( auto& q : port.q )
            for ( DataEvent* p : q )
                delete p;
    for ( auto& pc : pacers_ )
        for ( DataEvent* p : pc.pulls )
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
    if ( p->kind != DataEvent::DATA ) return HIGH;   // headers, ACK/NACK/PULL, control
    return p->tclass == DataEvent::LOWLAT ? LOW : BULK;
}

int
PacketEngine::sliceAt(uint64_t t_ps) const
{
    return cfg_.slice_ps ? static_cast<int>((t_ps / cfg_.slice_ps) % cfg_.n_slices) : 0;
}

uint64_t
PacketEngine::txPs(double bytes, double Bps) const
{
    return static_cast<uint64_t>(std::llround(bytes / Bps * 1e12));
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
    std::string        kw_rack, kw_racks, kw_slices;
    int                rack, racks, slices;
    if ( !(hs >> kw_rack >> rack >> kw_racks >> racks >> kw_slices >> slices) || rack != cfg_.rack_id ||
         racks != cfg_.n_racks || slices != cfg_.n_slices )
        throw std::runtime_error(path + ": header does not match this rack/topology");
    routes_.assign(slices, std::vector<std::vector<int32_t>>(racks));
    while ( std::getline(in, line) ) {
        if ( line.empty() || line[0] == '#' ) continue;
        std::istringstream ss(line);
        int                k, dst, sw;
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
PacketEngine::start()
{
    if ( cfg_.ndp ) sched_(new TimerEvent(TimerEvent::RTO_SCAN, -1, nullptr), cfg_.rto_scan_ps);
}

// ------------------------------------------------------------------------------- queues
void
PacketEngine::trim(DataEvent* pkt) const
{
    pkt->kind  = DataEvent::HEADER;  // payload stripped; `payload` still says what was lost
    pkt->bytes = cfg_.header_bytes;
}

void
PacketEngine::enqueueHigh(Port& p, DataEvent* pkt)
{
    if ( !p.nic && p.qbytes[HIGH] + pkt->bytes > p.cap[HIGH] ) {
        // opera-sim CompositeQueue: a trimmed header that finds the header queue full is returned
        // to its sender (once); anything else is dropped (counted).
        if ( pkt->kind == DataEvent::HEADER && !pkt->bounced ) {
            bounce(pkt);
            return;
        }
        p.header_drops++;
        delete pkt;
        return;
    }
    p.q[HIGH].push_back(pkt);
    p.qbytes[HIGH] += pkt->bytes;
}

void
PacketEngine::bounce(DataEvent* hdr)
{
    bounces_++;
    hdr->bounced   = 1;
    std::swap(hdr->src_host, hdr->dst_host);
    hdr->src_rack  = cfg_.rack_id;
    hdr->dst_rack  = hdr->dst_host / cfg_.hosts_per_rack;
    hdr->route.clear(); // re-route from here toward the source with this slice's paths
    hdr->route_pos = 0;
    forward(hdr);
}

void
PacketEngine::enqueue(int port, DataEvent* pkt)
{
    Port&     p = ports_[port];
    const int c = cls(pkt);
    if ( c == HIGH ) {
        enqueueHigh(p, pkt);
    }
    else if ( c == LOW ) {
        if ( p.nic || p.qbytes[LOW] + pkt->bytes <= p.cap[LOW] ) {
            p.q[LOW].push_back(pkt);
            p.qbytes[LOW] += pkt->bytes;
        }
        else if ( !p.q[LOW].empty() && std::uniform_real_distribution<double>(0, 1)(rng_) < 0.5 &&
                  p.q[LOW].back()->bytes >= pkt->bytes ) {
            // opera-sim CompositeQueue: trim the most recently queued data packet, admit the new one
            DataEvent* victim = p.q[LOW].back();
            p.q[LOW].pop_back();
            p.qbytes[LOW] -= victim->bytes;
            trim(victim);
            p.trims++;
            enqueueHigh(p, victim);
            p.q[LOW].push_back(pkt);
            p.qbytes[LOW] += pkt->bytes;
        }
        else {
            trim(pkt);
            p.trims++;
            enqueueHigh(p, pkt);
        }
    }
    else {
        if ( !p.nic && p.qbytes[BULK] + pkt->bytes > p.cap[BULK] ) {
            p.bulk_drops++;
            delete pkt;
            return;
        }
        p.q[BULK].push_back(pkt);
        p.qbytes[BULK] += pkt->bytes;
    }
    p.max_bytes = std::max(p.max_bytes, p.qbytes[0] + p.qbytes[1] + p.qbytes[2]);
    if ( !p.busy ) startTx(port);
}

void
PacketEngine::startTx(int port)
{
    Port& p = ports_[port];
    int   c = -1;
    if ( !p.q[HIGH].empty() && !p.q[LOW].empty() ) { // composite queue weighted round robin
        if ( p.wrr >= cfg_.wrr_high_bytes + cfg_.wrr_low_bytes ) p.wrr = 0;
        if ( p.wrr < cfg_.wrr_high_bytes ) {
            c = HIGH;
            p.wrr += cfg_.header_bytes;
        }
        else {
            c = LOW;
            p.wrr += p.q[LOW].front()->bytes;
        }
    }
    else if ( !p.q[HIGH].empty() ) c = HIGH;
    else if ( !p.q[LOW].empty() ) c = LOW;
    else if ( !p.q[BULK].empty() ) c = BULK;
    if ( c < 0 ) {
        p.busy = false;
        return;
    }
    DataEvent* pkt = p.q[c].front();
    p.q[c].pop_front();
    p.qbytes[c] -= pkt->bytes;
    p.busy             = true;
    const uint64_t tx  = txPs(pkt->bytes, p.Bps);
    switch ( kindOf(port) ) {
    case HOST_NIC:
        if ( pkt->kind == DataEvent::DATA ) { // start the RTO clock now, not while the packet waited in
            auto s = srcs_.find(static_cast<int64_t>(pkt->flow_id)); // the NIC queue behind other flows
            if ( s != srcs_.end() ) {
                auto u = s->second.unacked.find(pkt->seq);
                if ( u != s->second.unacked.end() ) u->second = now_();
            }
        }
        sched_(new TimerEvent(TimerEvent::AT_TOR, port, pkt), tx + cfg_.host_prop_ps);
        break;
    case DOWNLINK:
        sched_(new TimerEvent(TimerEvent::AT_HOST, port, pkt), tx + cfg_.host_prop_ps);
        break;
    case UPLINK:
        send_(port - 2 * cfg_.hosts_per_rack, pkt, tx);
        pkts_fwd_++;
        break;
    }
    sched_(new TimerEvent(TimerEvent::PORT_FREE, port, nullptr), tx);
}

// ------------------------------------------------------------------------------- events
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
    case TimerEvent::PACER:
        pacerTick(ev->port);
        break;
    case TimerEvent::RTO_SCAN:
        rtoScan();
        sched_(new TimerEvent(TimerEvent::RTO_SCAN, -1, nullptr), cfg_.rto_scan_ps);
        break;
    case TimerEvent::FLOW_START: {
        auto it = pending_.find(ev->flow);
        if ( it == pending_.end() ) break;
        const Flow f = it->second;
        pending_.erase(it);
        if ( cfg_.ndp && f.tclass == DataEvent::LOWLAT ) {
            NdpSrc& s     = srcs_[f.id];
            s.flow        = f;
            s.pkt_payload = static_cast<uint32_t>(std::min<uint64_t>(f.bytes, cfg_.mtu));
            // opera-sim NdpSrc::startflow: send while flight < cwnd and flight < flow size
            const uint64_t cwnd_bytes = static_cast<uint64_t>(cfg_.cwnd_packets) * cfg_.mtu;
            uint64_t       flight     = 0;
            while ( flight < cwnd_bytes && flight < f.bytes ) {
                ndpSend(s);
                flight += s.pkt_payload;
            }
            break;
        }
        // no transport (bulk until RotorLB packet mode): MTU packets at line rate
        uint64_t left = f.bytes, seq = 0;
        while ( left > 0 ) {
            const uint64_t sz  = std::min<uint64_t>(left, cfg_.mtu);
            DataEvent*     pkt = newPacket(DataEvent::DATA, f.src_host, f.dst_host, f.id, seq);
            pkt->tclass        = f.tclass;
            pkt->bytes         = static_cast<double>(sz);
            pkt->payload       = static_cast<uint32_t>(sz);
            pkt->flow_bytes    = f.bytes;
            pkt->flow_start_ps = f.start_ps;
            enqueue(localHost(f.src_host), pkt);
            pkts_tx_++;
            seq += sz;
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
    if ( pkt->route.empty() ) { // first ToR: this slice's path (Opera Sec 4.3)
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
    if ( pkt->route_pos >= pkt->route.size() ) {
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
    if ( cfg_.ndp && pkt->tclass == DataEvent::LOWLAT ) {
        const bool to_sink = pkt->kind == DataEvent::DATA || (pkt->kind == DataEvent::HEADER && !pkt->bounced);
        if ( to_sink ) ndpAtSink(pkt);
        else ndpAtSource(pkt); // ACK, NACK, PULL, returned header
        return;
    }
    RxFlow& f = rx_raw_[static_cast<int64_t>(pkt->flow_id)];
    f.got += static_cast<uint64_t>(pkt->bytes);
    if ( f.got == pkt->flow_bytes ) {
        recordFct(pkt->src_host, pkt->dst_host, pkt->flow_bytes, pkt->flow_start_ps, pkt->hops);
        rx_raw_.erase(static_cast<int64_t>(pkt->flow_id));
    }
    delete pkt;
}

void
PacketEngine::recordFct(int src, int dst, uint64_t bytes, uint64_t start_ps, unsigned hops)
{
    char buf[160];
    std::snprintf(buf, sizeof buf, "FCT %d %d %" PRIu64 " %.9f %.9f hops %u", src, dst, bytes,
        (now_() - start_ps) * 1e-9, start_ps * 1e-9, hops);
    fct_lines_.emplace_back(buf);
}

// ------------------------------------------------------------------------------- NDP
DataEvent*
PacketEngine::newPacket(uint8_t kind, int src_host, int dst_host, uint64_t flow_id, uint64_t seq) const
{
    auto* p       = new DataEvent();
    p->kind       = kind;
    p->tclass     = DataEvent::LOWLAT;
    p->flow_id    = flow_id;
    p->src_host   = src_host;
    p->dst_host   = dst_host;
    p->src_rack   = src_host / cfg_.hosts_per_rack;
    p->dst_rack   = dst_host / cfg_.hosts_per_rack;
    p->bytes      = cfg_.header_bytes;
    p->seq        = seq;
    p->created_ps = now_();
    return p;
}

void
PacketEngine::ndpSendData(NdpSrc& s, uint64_t seq)
{
    // opera-sim NDP: every packet of a flow carries pkt_payload = min(flow, mtu) bytes of data plus
    // a 64 B header on the wire (NdpPacket::newpkt: size + ACKSIZE), including the last one.
    DataEvent* pkt     = newPacket(DataEvent::DATA, s.flow.src_host, s.flow.dst_host, s.flow.id, seq);
    pkt->payload       = s.pkt_payload;
    pkt->bytes         = s.pkt_payload + cfg_.header_bytes;
    pkt->flow_bytes    = s.flow.bytes;
    pkt->flow_start_ps = s.flow.start_ps;
    s.unacked[seq]     = kInNic; // the RTO clock starts when it leaves the NIC (startTx)
    pkts_tx_++;
    enqueue(localHost(s.flow.src_host), pkt);
}

void
PacketEngine::ndpSend(NdpSrc& s)
{
    if ( !s.rtx.empty() ) {
        const uint64_t seq = s.rtx.front();
        s.rtx.pop_front();
        ndpSendData(s, seq);
    }
    else if ( s.next_new < s.flow.bytes ) {
        const uint64_t seq = s.next_new;
        s.next_new += s.pkt_payload;
        ndpSendData(s, seq);
    }
}

void
PacketEngine::ndpAtSink(DataEvent* pkt)
{
    NdpSink& k = sinks_[static_cast<int64_t>(pkt->flow_id)];
    if ( k.flow_bytes == 0 ) {
        k.flow_bytes  = pkt->flow_bytes;
        k.start_ps    = pkt->flow_start_ps;
        k.pkt_payload = pkt->payload;
        k.src_host    = pkt->src_host;
        k.dst_host    = pkt->dst_host;
    }
    const uint64_t seq  = pkt->seq;
    const bool     data = pkt->kind == DataEvent::DATA;
    if ( data && !k.done ) {
        k.seen.insert(seq);
        const uint64_t npkts = (k.flow_bytes + k.pkt_payload - 1) / k.pkt_payload;
        if ( k.seen.size() == npkts ) {
            k.done = true;
            recordFct(k.src_host, k.dst_host, k.flow_bytes, k.start_ps, pkt->hops);
        }
    }
    if ( data || !k.done ) {
        DataEvent* ctrl = newPacket(data ? DataEvent::ACK : DataEvent::NACK, k.dst_host, k.src_host, pkt->flow_id, seq);
        (data ? acks_ : nacks_)++;
        pacerSend(ctrl);
    }
    if ( k.done ) { // NdpPullPacer::release_pulls: no more pulls for a finished flow
        Pacer& pc = pacers_[localHost(k.dst_host)];
        for ( auto it = pc.pulls.begin(); it != pc.pulls.end(); ) {
            if ( (*it)->flow_id == pkt->flow_id ) {
                delete *it;
                it = pc.pulls.erase(it);
            }
            else
                ++it;
        }
    }
    delete pkt;
}

void
PacketEngine::pacerSend(DataEvent* ctrl)
{
    const int host = localHost(ctrl->src_host);
    Pacer&    pc   = pacers_[host];
    const uint64_t now = now_();
    if ( pc.pulls.empty() && (pc.last_pull_ps == 0 || now - pc.last_pull_ps >= pull_spacing_ps_) ) {
        ctrl->pull      = 1; // the ACK/NACK itself is the pull
        pc.last_pull_ps = now;
    }
    else { // send the ACK/NACK now without a pull; queue a separate paced PULL
        ctrl->pull = 0;
        DataEvent* pull = newPacket(DataEvent::PULL, ctrl->src_host, ctrl->dst_host, ctrl->flow_id, ctrl->seq);
        pull->pull      = 1;
        pc.pulls.push_back(pull);
        if ( !pc.armed ) {
            const uint64_t since = now - std::min(now, pc.last_pull_ps);
            sched_(new TimerEvent(TimerEvent::PACER, host, nullptr), since >= pull_spacing_ps_ ? 0 : pull_spacing_ps_ - since);
            pc.armed = true;
        }
    }
    enqueue(host, ctrl);
}

void
PacketEngine::pacerTick(int host)
{
    Pacer& pc = pacers_[host];
    pc.armed  = false;
    if ( pc.pulls.empty() ) return;
    DataEvent* pull = pc.pulls.front();
    pc.pulls.pop_front();
    pc.last_pull_ps = now_();
    pulls_++;
    enqueue(host, pull);
    if ( !pc.pulls.empty() ) {
        sched_(new TimerEvent(TimerEvent::PACER, host, nullptr), pull_spacing_ps_);
        pc.armed = true;
    }
}

void
PacketEngine::ndpAtSource(DataEvent* pkt)
{
    auto it = srcs_.find(static_cast<int64_t>(pkt->flow_id));
    if ( it == srcs_.end() ) {
        delete pkt;
        return;
    }
    NdpSrc& s = it->second;
    switch ( pkt->kind ) {
    case DataEvent::ACK:
        s.unacked.erase(pkt->seq);
        s.acked++;
        if ( pkt->pull ) ndpSend(s);
        break;
    case DataEvent::NACK:
        s.unacked.erase(pkt->seq);
        s.rtx.push_back(pkt->seq);
        rtx_nack_++;
        if ( s.next_new >= s.flow.bytes ) ndpSend(s); // opera-sim: all new data sent -> resend now
        else if ( pkt->pull ) ndpSend(s);
        break;
    case DataEvent::PULL:
        ndpSend(s);
        break;
    case DataEvent::HEADER:
        // Returned to sender (opera-sim NdpSrc::processRTS). Pulls are clocked by packets that
        // reach the receiver, so a returned packet costs the flow one pull "credit". opera-sim
        // swallows the RTS (waits for a pull) and relies on its RTO if the flow then stalls;
        // we resend immediately (the non-SWALLOW variant in processRTS), which keeps the number
        // of packets in flight at the first window and never stalls. See docs/deviations.md.
        bounce_rx_++;
        s.unacked.erase(pkt->seq);
        s.rtx.push_front(pkt->seq);
        ndpSend(s);
        break;
    default:
        break;
    }
    delete pkt;
}

void
PacketEngine::rtoScan()
{
    const uint64_t now = now_();
    for ( auto& [id, s] : srcs_ ) {
        bool fired = false;
        for ( auto u = s.unacked.begin(); u != s.unacked.end(); ) {
            if ( u->second != kInNic && now - u->second > cfg_.rto_ps ) {
                s.rtx.push_back(u->first);
                u = s.unacked.erase(u);
                rtx_rto_++;
                fired = true;
            }
            else
                ++u;
        }
        if ( fired ) {
            rto_events_++;
            ndpSend(s); // restart the flow (no pulls are coming)
        }
    }
}

// ------------------------------------------------------------------------------- output
std::string
PacketEngine::summary() const
{
    uint64_t trims = 0, hdrops = 0, bdrops = 0;
    double   maxq  = 0;
    for ( const auto& p : ports_ ) {
        trims += p.trims;
        hdrops += p.header_drops;
        bdrops += p.bulk_drops;
        if ( !p.nic ) maxq = std::max(maxq, p.max_bytes);
    }
    char buf[512];
    std::snprintf(buf, sizeof buf,
        "pkts_tx=%" PRIu64 " pkts_rx=%" PRIu64 " pkts_fwd=%" PRIu64 " flows_done=%zu trims=%" PRIu64
        " header_drops=%" PRIu64 " bulk_drops=%" PRIu64 " acks=%" PRIu64 " nacks=%" PRIu64 " pulls=%" PRIu64
        " rtx_nack=%" PRIu64 " rtx_rto=%" PRIu64 " rto_events=%" PRIu64 " bounces=%" PRIu64 " bounce_rx=%" PRIu64
        " misrouted=%" PRIu64 " no_route=%" PRIu64 " max_queue_bytes=%.0f",
        pkts_tx_, pkts_rx_, pkts_fwd_, fct_lines_.size(), trims, hdrops, bdrops, acks_, nacks_, pulls_, rtx_nack_,
        rtx_rto_, rto_events_, bounces_, bounce_rx_, misrouted_, no_route_, maxq);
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
