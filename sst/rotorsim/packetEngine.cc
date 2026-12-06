#include "packetEngine.h"
#include "jsonl.h"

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

void
PacketEngine::enableRlb(CircuitEnd circuit_end, ToMaster to_master)
{
    cfg_.rlb     = true;
    circuit_end_ = std::move(circuit_end);
    to_master_   = std::move(to_master);
    rlb_.resize(cfg_.hosts_per_rack);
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
    if ( cfg_.rlb ) sched_(new TimerEvent(TimerEvent::RLB_SLICE, -1, nullptr), 0); // first slice at t = 0
    if ( trace_ && cfg_.slice_ps ) sched_(new TimerEvent(TimerEvent::TRACE_SLICE, -1, nullptr), 0);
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
            tracePkt("bounce", pkt);
            bounce(pkt);
            return;
        }
        tracePkt("hdrop", pkt);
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
            tracePkt("trim", victim, ",\"port\":" + json::num(port));
            enqueueHigh(p, victim);
            p.q[LOW].push_back(pkt);
            p.qbytes[LOW] += pkt->bytes;
        }
        else {
            trim(pkt);
            p.trims++;
            tracePkt("trim", pkt, ",\"port\":" + json::num(port));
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
    if ( kindOf(port) == HOST_NIC ) rlbPurgeStale(p);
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
    const uint64_t tx  = txPs(pkt->bytes, p.Bps);
    if ( c == BULK && cfg_.rlb && kindOf(port) == UPLINK && !rlbWindowOk(pkt, tx) ) {
        // Opera Sec 4.2.2: bulk delayed past its circuit window (e.g. behind low-latency bursts)
        // is dropped at the ToR and NACKed back to its host's queue.
        rlbNack(pkt);
        startTx(port); // bounded: each call removes one packet; the NIC purge keeps this short
        return;
    }
    p.busy             = true;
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
        if ( cfg_.util_period_ps ) { // opera-sim UtilMonitor counts bytes on ToR->host pipes
            const size_t b = static_cast<size_t>(now_() / cfg_.util_period_ps);
            if ( util_bytes_.size() <= b ) util_bytes_.resize(b + 1, 0);
            util_bytes_[b] += static_cast<uint64_t>(pkt->bytes);
        }
        sched_(new TimerEvent(TimerEvent::AT_HOST, port, pkt), tx + cfg_.host_prop_ps);
        break;
    case UPLINK:
        traceHop(port - 2 * cfg_.hosts_per_rack, pkt);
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
    case TimerEvent::RLB_SLICE:
        rlbSliceTick();
        sched_(new TimerEvent(TimerEvent::RLB_SLICE, -1, nullptr), cfg_.slice_ps);
        break;
    case TimerEvent::RLB_SEND:
        rlbSend(ev->flow);
        break;
    case TimerEvent::TRACE_SLICE:
        traceQueues();
        sched_(new TimerEvent(TimerEvent::TRACE_SLICE, -1, nullptr), cfg_.slice_ps);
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
        if ( cfg_.rlb && f.tclass == DataEvent::BULK ) { // RotorLB: queue the whole flow at the host
            const uint64_t npkts = (f.bytes + cfg_.rlb_mss - 1) / cfg_.rlb_mss;
            rlb_in_ += npkts;
            rlbPushBack(rlb_[localHost(f.src_host)], false, f.dst_host,
                Run { f.id, f.src_host, f.dst_host, f.bytes, f.start_ps, 0, static_cast<uint32_t>(npkts) });
            break;
        }
        // no transport (bulk without RotorLB): MTU packets at line rate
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
        if ( live_route_ ) { // StopRotor: the live map (D19)
            const std::vector<int32_t>* r = live_route_(pkt->dst_rack);
            if ( !r || r->empty() ) {
                no_route_++;
                delete pkt;
                return;
            }
            pkt->route  = *r;
            pkt->n_held = static_cast<uint8_t>(held_());
        }
        else {
            if ( routes_.empty() || routes_[k][pkt->dst_rack].empty() ) {
                no_route_++;
                delete pkt;
                return;
            }
            pkt->route = routes_[k][pkt->dst_rack];
        }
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
    if ( cfg_.rlb && pkt->tclass == DataEvent::BULK ) {
        rlbDeliver(pkt);
        return;
    }
    if ( cfg_.ndp && pkt->tclass == DataEvent::LOWLAT ) {
        const bool to_sink = pkt->kind == DataEvent::DATA || (pkt->kind == DataEvent::HEADER && !pkt->bounced);
        if ( to_sink ) ndpAtSink(pkt);
        else ndpAtSource(pkt); // ACK, NACK, PULL, returned header
        return;
    }
    RxFlow& f = rx_raw_[static_cast<int64_t>(pkt->flow_id)];
    f.got += static_cast<uint64_t>(pkt->bytes);
    if ( f.got == pkt->flow_bytes ) {
        recordFct(pkt->src_host, pkt->dst_host, pkt->flow_bytes, pkt->flow_start_ps, pkt->hops, pkt->flow_id);
        rx_raw_.erase(static_cast<int64_t>(pkt->flow_id));
    }
    delete pkt;
}

void
PacketEngine::recordFct(int src, int dst, uint64_t bytes, uint64_t start_ps, unsigned hops, uint64_t flow_id)
{
    tr("\"type\":\"done\",\"f\":" + json::num(flow_id) + ",\"src\":" + json::num(src) + ",\"dst\":" +
       json::num(dst) + ",\"bytes\":" + json::num(bytes) + ",\"start_ps\":" + json::num(start_ps) + ",\"hops\":" + json::num(static_cast<int>(hops)));
    char buf[160];
    std::snprintf(buf, sizeof buf, "FCT %d %d %" PRIu64 " %.9f %.9f hops %u", src, dst, bytes,
        (now_() - start_ps) * 1e-9, start_ps * 1e-9, hops);
    fct_lines_.emplace_back(buf);
    if ( completion_ ) completion_(flow_id);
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
    if ( data ) hops_hist_[{ pkt->n_held, pkt->hops }]++;
    if ( data && !k.done ) {
        k.seen.insert(seq);
        const uint64_t npkts = (k.flow_bytes + k.pkt_payload - 1) / k.pkt_payload;
        if ( k.seen.size() == npkts ) {
            k.done = true;
            recordFct(k.src_host, k.dst_host, k.flow_bytes, k.start_ps, pkt->hops, pkt->flow_id);
        }
    }
    if ( data || !k.done ) {
        DataEvent* ctrl = newPacket(data ? DataEvent::ACK : DataEvent::NACK, k.dst_host, k.src_host, pkt->flow_id, seq);
        if ( !data ) tracePkt("nack", ctrl);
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
        tracePkt("rtx", pkt, ",\"why\":\"nack\"");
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
        tracePkt("rtx", pkt, ",\"why\":\"bounce\"");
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
                if ( trace_ )
                    tr("\"type\":\"rtx\",\"why\":\"rto\",\"f\":" + json::num(static_cast<uint64_t>(id)) +
                       ",\"seq\":" + json::num(u->first));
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

// ------------------------------------------------------------------------------- Opera bulk (RotorLB)
// docs/design/opera-bulk.md; opera-sim rlbmodule.cpp (RlbModule) semantics.
void
PacketEngine::rlbPushBack(RlbHost& h, bool nonlocal, int queue, const Run& r)
{
    RlbQueue& q = (nonlocal ? h.nonlocal : h.local)[queue];
    q.per_flow[r.flow] += static_cast<int>(r.count);
    if ( !q.runs.empty() ) { // merge consecutive packets of the same flow (memory)
        Run& b = q.runs.back();
        if ( b.flow == r.flow && b.orig_src == r.orig_src && b.next_seq + uint64_t(b.count) * cfg_.rlb_mss == r.next_seq ) {
            b.count += r.count;
            q.pkts += static_cast<int>(r.count);
            return;
        }
    }
    q.runs.push_back(r);
    q.pkts += static_cast<int>(r.count);
}

void
PacketEngine::rlbPushFront(RlbHost& h, bool nonlocal, int queue, const Run& r)
{
    RlbQueue& q = (nonlocal ? h.nonlocal : h.local)[queue];
    q.runs.push_front(r);
    q.pkts += static_cast<int>(r.count);
    q.per_flow[r.flow] += static_cast<int>(r.count);
}

bool
PacketEngine::rlbPop(RlbHost& h, bool nonlocal, int queue, Run& out)
{
    auto& m  = nonlocal ? h.nonlocal : h.local;
    auto  it = m.find(queue);
    if ( it == m.end() || it->second.pkts == 0 ) return false;
    RlbQueue& q = it->second;
    Run&      r = q.runs.front();
    out         = r;
    out.count   = 1;
    if ( --q.per_flow[r.flow] == 0 ) q.per_flow.erase(r.flow);
    r.next_seq += cfg_.rlb_mss;
    if ( --r.count == 0 ) q.runs.pop_front();
    if ( --q.pkts == 0 ) m.erase(it);
    return true;
}

void
PacketEngine::rlbUnstrand()
{
    if ( !stranded_ ) return;
    for ( auto& h : rlb_ ) {
        std::vector<int> moved;
        for ( auto& [d, q] : h.nonlocal )
            if ( q.pkts > 0 && stranded_(d / cfg_.hosts_per_rack) ) moved.push_back(d);
        for ( int d : moved ) {
            RlbQueue q = std::move(h.nonlocal[d]);
            h.nonlocal.erase(d);
            rlb_rerelayed_ += static_cast<uint64_t>(q.pkts);
            for ( const Run& r : q.runs ) rlbPushBack(h, false, d, r);
        }
    }
}

void
PacketEngine::rlbSliceTick()
{
    // opera-sim RlbMaster reads every host's queue sizes at each slice start; we report them.
    auto* rep     = new DataEvent();
    rep->kind     = DataEvent::RLB_REPORT;
    rep->src_rack = cfg_.rack_id;
    // 6-tuples: local host, dst host, nonlocal pkts, local pkts, largest single flow in the nonlocal
    // and in the local queue (pkts; the StopRotor controller's leftover_max, D18).
    auto largest = [](const RlbQueue& q) {
        int m = 0;
        for ( const auto& [f, n] : q.per_flow ) m = std::max(m, n);
        return m;
    };
    auto report_runs = [&rep](int host, int dst, int nonlocal, const RlbQueue& q) {
        bool first = true;
        int64_t previous = 0;
        for ( const Run& r : q.runs ) {
            if ( !first && previous == r.flow ) rep->rlb_flow_runs.back() += r.count;
            else rep->rlb_flow_runs.insert(rep->rlb_flow_runs.end(),
                { host, dst, nonlocal, r.flow, static_cast<int64_t>(r.count) });
            first = false;
            previous = r.flow;
        }
    };
    for ( int h = 0; h < cfg_.hosts_per_rack; h++ ) {
        std::map<int, std::array<int, 4>> sizes; // dst -> (nonlocal, local, largest nonlocal, largest local)
        for ( auto& [d, q] : rlb_[h].nonlocal ) {
            sizes[d][0] = q.pkts;
            sizes[d][2] = largest(q);
            report_runs(h, d, 1, q);
        }
        for ( auto& [d, q] : rlb_[h].local ) {
            sizes[d][1] = q.pkts;
            sizes[d][3] = largest(q);
            report_runs(h, d, 0, q);
        }
        for ( auto& [d, v] : sizes )
            rep->vec.insert(rep->vec.end(), { double(h), double(d), double(v[0]), double(v[1]), double(v[2]), double(v[3]) });
    }
    to_master_(rep);
}

void
PacketEngine::onCommit(DataEvent* ev)
{
    // vec = [uplink, then 5-tuples (local host, nonlocal, queue, pkts, dst_label)]
    const int uplink = static_cast<int>(ev->vec[0]);
    // StopRotor held_boost: a held circuit's commitments may use the whole NIC (seq = u), so its
    // send slots come u times as often and there are u times as many.
    const uint64_t mult = ev->seq > 0 ? ev->seq : 1;
    std::map<int, std::vector<rlb::Commitment>> per_host;
    for ( size_t i = 1; i + 4 < ev->vec.size(); i += 5 )
        per_host[static_cast<int>(ev->vec[i])].push_back({ static_cast<int>(ev->vec[i + 1]),
            static_cast<int>(ev->vec[i + 2]), static_cast<int>(ev->vec[i + 3]), static_cast<int>(ev->vec[i + 4]) });
    delete ev;
    const uint64_t deadline = circuit_end_(uplink); // the circuit these commits are for
    // opera-sim RlbModule::enqueue_commit: queue j wants pkts_j sends spread evenly over the slot
    // (times c * slot / pkts_j). The host has max_pkts packet slots, slot i ending at
    // (i + 1) * u * packet_time; each slot takes the queue with the earliest pending send time,
    // popping the packet *now*; a slot with nothing eligible stays empty (a dummy).
    const uint64_t pkt_ps  = txPs(cfg_.rlb_mss + cfg_.rlb_hdr, cfg_.host_Bps);
    const uint64_t slot_ps = static_cast<uint64_t>(cfg_.n_uplinks) * pkt_ps / mult;
    const int      n_slots = cfg_.rlb_max_pkts * static_cast<int>(mult);
    for ( auto& [h, list] : per_host ) {
        std::vector<std::deque<uint64_t>> times(list.size());
        for ( size_t j = 0; j < list.size(); j++ ) {
            const uint64_t n = static_cast<uint64_t>(list[j].pkts);
            for ( uint64_t c = 0; c * cfg_.rlb_slot_ps < n * cfg_.rlb_slot_ps && c < n; c++ )
                times[j].push_back(cfg_.rlb_slot_ps * c / n);
            times[j].push_back(2 * cfg_.rlb_slot_ps); // sentinel
        }
        CommitSet cs { uplink, h, {}, deadline };
        std::vector<uint64_t> send_at;
        for ( int i = 0; i < n_slots; i++ ) {
            const uint64_t slot_end = static_cast<uint64_t>(i + 1) * slot_ps;
            while ( true ) {
                int      first = -1;
                uint64_t best  = slot_end;
                for ( size_t j = 0; j < list.size(); j++ )
                    if ( times[j].front() < best ) {
                        best  = times[j].front();
                        first = static_cast<int>(j);
                    }
                if ( first < 0 ) {
                    rlb_dummies_++;
                    break;
                }
                times[first].pop_front();
                Run r;
                if ( rlbPop(rlb_[h], list[first].nonlocal != 0, list[first].queue, r) ) {
                    cs.pkts.emplace_back(r, list[first].dst_label);
                    send_at.push_back(static_cast<uint64_t>(i) * slot_ps);
                    break;
                }
            }
        }
        if ( cs.pkts.empty() ) continue;
        const int64_t id = next_commit_++;
        for ( uint64_t t : send_at )
            sched_(new TimerEvent(TimerEvent::RLB_SEND, -1, nullptr, id), t);
        commits_[id] = std::move(cs);
    }
}

void
PacketEngine::rlbSend(int64_t key)
{
    auto it = commits_.find(key);
    if ( it == commits_.end() ) return;
    CommitSet& cs = it->second;
    auto [r, dst_label] = cs.pkts.front();
    cs.pkts.pop_front();
    auto* p          = new DataEvent();
    p->kind          = DataEvent::DATA;
    p->tclass        = DataEvent::BULK;
    p->flow_id       = static_cast<uint64_t>(r.flow);
    p->src_host      = cfg_.rack_id * cfg_.hosts_per_rack + cs.host; // this hop's sender
    p->dst_host      = dst_label;                                    // this hop's receiver
    p->src_rack      = cfg_.rack_id;
    p->dst_rack      = dst_label / cfg_.hosts_per_rack;
    p->final_host    = r.final_dst;
    p->orig_src_host = r.orig_src;
    p->bytes         = cfg_.rlb_mss + cfg_.rlb_hdr;
    p->payload       = static_cast<uint32_t>(cfg_.rlb_mss);
    p->seq           = r.next_seq;
    p->flow_bytes    = r.flow_bytes;
    p->flow_start_ps = r.start_ps;
    p->created_ps    = now_();
    p->route         = { cs.uplink };   // exactly one circuit hop
    p->deadline_ps   = cs.deadline_ps;
    rlb_sent_++;
    enqueue(cs.host, p);
    if ( cs.pkts.empty() ) commits_.erase(it);
}

bool
PacketEngine::rlbWindowOk(const DataEvent* pkt, uint64_t tx_ps) const
{
    // The packet may only use the circuit it was committed to: its last bit must reach the switch
    // before that circuit ends (a later circuit on the same switch goes to a different rack).
    return pkt->deadline_ps != 0 && now_() + tx_ps + cfg_.uplink_latency_ps <= pkt->deadline_ps;
}

void
PacketEngine::rlbPurgeStale(Port& p)
{
    // RotorLB commitments fill the whole NIC (1/u per circuit, u circuits), so bulk that falls
    // behind low-latency traffic in the NIC never catches up: every later packet would reach its
    // circuit too late and be NACKed (a self-sustaining storm). opera-sim avoids this because its
    // NIC *pulls* from the commit queues when idle. Here: a bulk packet at the head of the NIC
    // queue that can no longer reach its circuit in time goes straight back to its RLB queue.
    if ( !cfg_.rlb ) return;
    while ( !p.q[BULK].empty() ) {
        DataEvent*     pkt = p.q[BULK].front();
        const uint64_t tx  = txPs(pkt->bytes, p.Bps);
        if ( rlbWindowOk(pkt, tx + cfg_.host_prop_ps + txPs(pkt->bytes, cfg_.uplink_Bps)) ) return;
        p.q[BULK].pop_front();
        p.qbytes[BULK] -= pkt->bytes;
        rlb_expired_++;
        tracePkt("rlb_exp", pkt);
        rlbRequeue(pkt);
    }
}

void
PacketEngine::rlbNack(DataEvent* pkt)
{
    rlb_nacks_++;
    tracePkt("rlb_nack", pkt);
    rlbRequeue(pkt);
}

void
PacketEngine::rlbRequeue(DataEvent* pkt)
{
    bool nonlocal = pkt->orig_src_host != pkt->src_host;
    if ( nonlocal && stranded_ && stranded_(pkt->final_host / cfg_.hosts_per_rack) ) {
        nonlocal = false;
        rlb_rerelayed_++;
    }
    rlbPushFront(rlb_[localHost(pkt->src_host)], nonlocal, pkt->final_host,
        Run { static_cast<int64_t>(pkt->flow_id), pkt->orig_src_host, pkt->final_host, pkt->flow_bytes,
              pkt->flow_start_ps, pkt->seq, 1 });
    delete pkt;
}

void
PacketEngine::rlbDeliver(DataEvent* pkt)
{
    if ( pkt->final_host == pkt->dst_host ) { // final destination
        RxFlow& f = rx_raw_[static_cast<int64_t>(pkt->flow_id)];
        f.got += pkt->payload;
        rlb_rx_++;
        if ( f.got >= pkt->flow_bytes ) {
            recordFct(pkt->orig_src_host, pkt->final_host, pkt->flow_bytes, pkt->flow_start_ps, pkt->hops, pkt->flow_id);
            rx_raw_.erase(static_cast<int64_t>(pkt->flow_id));
        }
    }
    else { // intermediate: store for its second hop (opera-sim: nonlocal queue of this host)
        rlb_stored_++;
        tracePkt("rlb_store", pkt);
        const bool stuck = stranded_ && stranded_(pkt->final_host / cfg_.hosts_per_rack);
        if ( stuck ) rlb_rerelayed_++;
        rlbPushBack(rlb_[localHost(pkt->dst_host)], !stuck, pkt->final_host,
            Run { static_cast<int64_t>(pkt->flow_id), pkt->orig_src_host, pkt->final_host, pkt->flow_bytes,
                  pkt->flow_start_ps, pkt->seq, 1 });
    }
    delete pkt;
}

// ------------------------------------------------------------------------------- trace
void
PacketEngine::tracePkt(const char* type, const DataEvent* p, const std::string& extra) const
{
    if ( !trace_ ) return;
    std::string b = "\"type\":\"" + std::string(type) + "\",\"k\":" + json::num(static_cast<int>(p->kind)) +
                    ",\"c\":" + json::num(static_cast<int>(p->tclass)) + ",\"f\":" + json::num(p->flow_id) +
                    ",\"seq\":" + json::num(p->seq) + ",\"src\":" + json::num(p->src_host) +
                    ",\"dst\":" + json::num(p->dst_host);
    if ( p->final_host >= 0 ) b += ",\"fin\":" + json::num(p->final_host) + ",\"org\":" + json::num(p->orig_src_host);
    tr(b + extra);
}

void
PacketEngine::traceHop(int uplink, const DataEvent* p) const
{
    // One rack-to-rack hop leaving this ToR on uplink `uplink` (= rotor switch). The peer rack is
    // the switch's current matching (resolved from the schedule by rotortools.trace).
    if ( !trace_ ) return;
    tracePkt("hop", p, ",\"up\":" + json::num(uplink) + ",\"b\":" + json::num(p->bytes) +
                           ",\"pay\":" + json::num(static_cast<int>(p->payload)) +
                           (p->bounced ? ",\"bn\":1" : ""));
}

void
PacketEngine::traceQueues() const
{
    // Slice-start snapshot. Per ToR uplink and summed over host NICs and downlinks: bytes queued
    // in the HIGH (headers/control), LOW (low-latency data), BULK classes. ll[dst rack]: NDP bytes
    // not yet sent by this rack's hosts (incl. pending retransmissions). rl / rn[dst rack]: RotorLB
    // packets waiting at this rack's hosts, local (own flows) and nonlocal (stored two-hop).
    auto cls3 = [](const Port& p) {
        return std::vector<double> { p.qbytes[0], p.qbytes[1], p.qbytes[2] };
    };
    std::vector<std::vector<double>> up;
    std::vector<double> nic(3, 0), down(3, 0);
    const int H = cfg_.hosts_per_rack;
    for ( int i = 0; i < static_cast<int>(ports_.size()); i++ ) {
        auto v = cls3(ports_[i]);
        if ( i < H ) for ( int c = 0; c < 3; c++ ) nic[c] += v[c];
        else if ( i < 2 * H ) for ( int c = 0; c < 3; c++ ) down[c] += v[c];
        else up.push_back(v);
    }
    std::vector<double> ll(cfg_.n_racks, 0), rl(cfg_.n_racks, 0), rn(cfg_.n_racks, 0);
    for ( const auto& [id, s] : srcs_ ) {
        if ( s.done ) continue;
        const int d = s.flow.dst_host / H;
        ll[d] += static_cast<double>(s.flow.bytes - std::min(s.flow.bytes, s.next_new)) +
                 static_cast<double>(s.rtx.size()) * s.pkt_payload;
    }
    for ( const auto& h : rlb_ ) {
        for ( const auto& [d, q] : h.local ) rl[d / H] += q.pkts;
        for ( const auto& [d, q] : h.nonlocal ) rn[d / H] += q.pkts;
    }
    tr("\"type\":\"q\",\"up\":" + json::mat(up) + ",\"nic\":" + json::arr(nic) + ",\"down\":" + json::arr(down) +
       ",\"ll\":" + json::arr(ll) + ",\"rl\":" + json::arr(rl) + ",\"rn\":" + json::arr(rn));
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
    // RLB packet accounting for the conservation check (tests/python/test_bulk.py): packets
    // still in host queues and in commitments not yet sent.
    uint64_t queued = 0, committed = 0;
    for ( const auto& h : rlb_ ) {
        for ( const auto& [d, q] : h.local ) queued += static_cast<uint64_t>(q.pkts);
        for ( const auto& [d, q] : h.nonlocal ) queued += static_cast<uint64_t>(q.pkts);
    }
    for ( const auto& [id, cs] : commits_ ) committed += cs.pkts.size();
    char buf[900];
    std::snprintf(buf, sizeof buf,
        "pkts_tx=%" PRIu64 " pkts_rx=%" PRIu64 " pkts_fwd=%" PRIu64 " flows_done=%zu trims=%" PRIu64
        " header_drops=%" PRIu64 " bulk_drops=%" PRIu64 " acks=%" PRIu64 " nacks=%" PRIu64 " pulls=%" PRIu64
        " rtx_nack=%" PRIu64 " rtx_rto=%" PRIu64 " rto_events=%" PRIu64 " bounces=%" PRIu64 " bounce_rx=%" PRIu64
        " misrouted=%" PRIu64 " no_route=%" PRIu64 " max_queue_bytes=%.0f rlb_sent=%" PRIu64 " rlb_nacks=%" PRIu64
        " rlb_dummies=%" PRIu64 " rlb_stored=%" PRIu64 " rlb_in=%" PRIu64 " rlb_rx=%" PRIu64 " rlb_queued=%" PRIu64
        " rlb_committed=%" PRIu64 " rlb_expired=%" PRIu64 " rlb_rerelayed=%" PRIu64,
        pkts_tx_, pkts_rx_, pkts_fwd_, fct_lines_.size(), trims, hdrops, bdrops, acks_, nacks_, pulls_, rtx_nack_,
        rtx_rto_, rto_events_, bounces_, bounce_rx_, misrouted_, no_route_, maxq, rlb_sent_, rlb_nacks_, rlb_dummies_,
        rlb_stored_, rlb_in_, rlb_rx_, queued, committed, rlb_expired_, rlb_rerelayed_);
    return buf;
}

void
PacketEngine::writeOutputs(const std::string& outdir) const
{
    if ( outdir.empty() ) return;
    std::ofstream f(outdir + "/rack" + std::to_string(cfg_.rack_id) + "_fct.txt");
    for ( const auto& l : fct_lines_ )
        f << l << "\n";
    if ( !hops_hist_.empty() ) { // "<switches held when routed> <rack hops> <low-latency data packets>"
        std::ofstream hh(outdir + "/rack" + std::to_string(cfg_.rack_id) + "_hops.txt");
        for ( const auto& [k, n] : hops_hist_ )
            hh << k.first << " " << k.second << " " << n << "\n";
    }
    if ( cfg_.util_period_ps ) { // "<period index> <bytes>" for periods with traffic
        std::ofstream u(outdir + "/rack" + std::to_string(cfg_.rack_id) + "_util.txt");
        for ( size_t i = 0; i < util_bytes_.size(); i++ )
            if ( util_bytes_[i] ) u << i << " " << util_bytes_[i] << "\n";
    }
}

} // namespace rotorsim
