#include "policies.h"

#include "rotorlbCore.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <fstream>
#include <sstream>

namespace rotorsim {

// ------------------------------------------------------------------------------------------
DemandMatrixTraffic::DemandMatrixTraffic(SST::ComponentId_t id, SST::Params& params, RackContext* rack) :
    TrafficSource(id, params, rack)
{
    const std::string path = params.find<std::string>("demand_file", "");
    std::ifstream     in(path);
    if ( !in ) rack_->out().fatal(CALL_INFO, 1, "DemandMatrixTraffic: cannot open demand_file '%s'\n", path.c_str());
    const int n = rack_->schedule().numRacks();
    std::string line;
    int         row = 0;
    while ( std::getline(in, line) ) {
        if ( line.find_first_not_of(" \t\r") == std::string::npos ) continue;
        if ( row == rack_->rackId() ) {
            std::replace(line.begin(), line.end(), ',', ' ');
            std::istringstream ss(line);
            double             v;
            while ( ss >> v )
                row_.push_back(v);
        }
        row++;
    }
    if ( row != n || static_cast<int>(row_.size()) != n )
        rack_->out().fatal(CALL_INFO, 1, "DemandMatrixTraffic: '%s' must be %d x %d (got %d rows, row %d has %zu)\n",
            path.c_str(), n, n, row, rack_->rackId(), row_.size());

    const std::string stored = params.find<std::string>("stored_file", "");
    if ( !stored.empty() ) {
        std::ifstream sin(stored);
        if ( !sin ) rack_->out().fatal(CALL_INFO, 1, "DemandMatrixTraffic: cannot open stored_file '%s'\n", stored.c_str());
        while ( std::getline(sin, line) ) {
            if ( line.empty() || !std::isdigit(static_cast<unsigned char>(line[0])) ) continue; // header/comments
            std::replace(line.begin(), line.end(), ',', ' ');
            std::istringstream ss(line);
            int    r, s, d;
            double b;
            if ( !(ss >> r >> s >> d >> b) || s < 0 || s >= n || d < 0 || d >= n )
                rack_->out().fatal(CALL_INFO, 1, "DemandMatrixTraffic: bad stored_file line '%s'\n", line.c_str());
            if ( r == rack_->rackId() ) stored_.emplace_back(s, d, b);
        }
    }
}

void
DemandMatrixTraffic::start()
{
    for ( auto [s, d, b] : stored_ )
        rack_->enqueueStored(s, d, b);
    for ( int dst = 0; dst < static_cast<int>(row_.size()); dst++ )
        if ( dst != rack_->rackId() && row_[dst] > 0 ) rack_->enqueueLocal(dst, row_[dst]);
}

// ------------------------------------------------------------------------------------------
void
DirectOnly::onCircuitUp(int uplink, int peer, uint64_t /*until_ps*/)
{
    auto&        L     = rack_->localQueue();
    const double bytes = std::min(L[peer], rack_->circuitBytes(uplink));
    if ( bytes <= 0 ) return;
    L[peer] -= bytes;
    auto* ev       = new DataEvent();
    ev->kind       = DataEvent::DATA;
    ev->tclass     = DataEvent::BULK;
    ev->src_rack   = rack_->rackId();
    ev->dst_rack   = peer;
    ev->bytes      = bytes;
    ev->created_ps = rack_->nowPs();
    rack_->send(uplink, ev);
}

// ------------------------------------------------------------------------------------------
// RotorLB (fluid). Comments "RotorLB.m:" point at the line being mirrored.
// ------------------------------------------------------------------------------------------
RotorLB::RotorLB(SST::ComponentId_t id, SST::Params& params, RackContext* rack) : BulkPolicy(id, params, rack)
{
    tol_units_ = params.find<double>("tol", 1e-8);
    const int n = rack_->schedule().numRacks();
    hold_.assign(n, std::vector<double>(n, 0.0));
}

int64_t
RotorLB::slotIndex() const
{
    return static_cast<int64_t>(rack_->nowPs() / rack_->schedule().sw(0).dwell_ps);
}

DataEvent*
RotorLB::newEvent(uint8_t kind, int dst) const
{
    auto* ev       = new DataEvent();
    ev->kind       = kind;
    ev->tclass     = DataEvent::BULK;
    ev->src_rack   = rack_->rackId();
    ev->dst_rack   = dst;
    ev->created_ps = rack_->nowPs();
    return ev;
}

// Delay bookkeeping only (does not affect amounts): N[src][dst] is drained FIFO by first-hop slot.
// `cursor_bytes` = bytes already sent on this circuit in this slot (serialization position).
// Fine-grained delivery time per piece, as RotorLB_latency.m defines it for RotorNet Fig 9:
//   (delivery slot - first-hop slot) - 1 + first-hop offset + end position in delivery slot.
void
RotorLB::consumeChunks(int src, int dst, double bytes, double& cursor_bytes, double circuit_bytes)
{
    auto it = chunks_.find({ src, dst });
    if ( it == chunks_.end() ) {
        cursor_bytes += bytes;
        return;
    }
    auto& q = it->second;
    while ( bytes > 0 && !q.empty() ) {
        const double take = std::min(bytes, q.front().bytes);
        delay_hist_[slot_ - q.front().slot] += take;
        cursor_bytes += take;
        if ( take > 1e-6 * circuit_bytes ) { // ignore rounding dust (< 1e-6 of a circuit-slot)
            const double t = static_cast<double>(slot_ - q.front().slot) - 1.0 + q.front().offset +
                             cursor_bytes / circuit_bytes;
            auto& bin = delivery_hist_[static_cast<int64_t>(std::floor(t * kDeliveryBinsPerSlot))];
            bin.first++;
            bin.second += take;
            delivery_max_slots_ = std::max(delivery_max_slots_, t);
        }
        q.front().bytes -= take;
        bytes -= take;
        if ( q.front().bytes <= 0 ) q.pop_front();
    }
    cursor_bytes += bytes; // untracked remainder (should be ~0)
    if ( q.empty() ) chunks_.erase(it);
}

void
RotorLB::onSlotEnd()
{
    // RotorNet Fig 11 / RotorLBbuffers.m: per-rack two-hop buffer = sum(queues{c,2}(:)) after
    // this slot's arrivals are merged, i.e. N + H at slot end.
    const auto& N   = rack_->nonLocalQueue();
    double      tot = 0;
    for ( size_t s = 0; s < N.size(); s++ )
        for ( size_t d = 0; d < N.size(); d++ )
            tot += N[s][d] + hold_[s][d];
    buffer_by_slot_.emplace_back(slot_, tot);
    mergeHeld();
}

// RotorLB.m: queues{c,2}=queues{c,2}+queues{c,3} at the end of each slot: two-hop data received
// this slot becomes forwardable next slot. Called at slot end (and defensively at slot start,
// for schedules without a reconfiguration gap, where no slot-end notification exists).
void
RotorLB::mergeHeld()
{
    const int n = rack_->schedule().numRacks();
    auto&     N = rack_->nonLocalQueue();
    for ( int s = 0; s < n; s++ )
        for ( int d = 0; d < n; d++ )
            if ( hold_[s][d] != 0 ) {
                N[s][d] += hold_[s][d];
                hold_[s][d] = 0;
            }
}

void
RotorLB::onSlotStart(const std::vector<std::pair<int, int>>& circuits)
{
    const int n = rack_->schedule().numRacks();
    auto&     L = rack_->localQueue();
    auto&     N = rack_->nonLocalQueue();
    slot_       = slotIndex();
    mergeHeld();

    circuits_ = circuits;
    uplink_of_peer_.clear();
    R_.clear();
    offers_.clear();
    accepts_.clear();
    for ( auto [u, p] : circuits_ ) {
        uplink_of_peer_[p] = u;
        R_[u]              = rack_->circuitBytes(u); // RotorLB.m: R=linkcap*ones(N,Ncon)
    }

    // ---- phase 1a: serve stored non-local (two-hop) traffic, fair share over original sources
    for ( auto [u, p] : circuits_ ) {
        std::vector<double> col(n);
        for ( int s = 0; s < n; s++ )
            col[s] = N[s][p];
        std::vector<double> served = rlb::fairshare1(col, R_[u]);
        double              total  = 0;
        double              cursor = 0; // serialization position on this circuit (bytes)
        const double        cap    = rack_->circuitBytes(u);
        for ( int s = 0; s < n; s++ ) {
            if ( served[s] == 0 ) continue;
            N[s][p] -= served[s];
            total += served[s];
            consumeChunks(s, p, served[s], cursor, cap);
        }
        R_[u] -= total;
        if ( total > 0 ) {
            DataEvent* ev = newEvent(DataEvent::DATA, p);
            ev->via_rack  = rack_->rackId();
            ev->vec       = served; // per original source
            ev->bytes     = total;
            rack_->send(u, ev);
        }
    }

    // ---- phase 1b: send local data directly if possible
    for ( auto [u, p] : circuits_ ) {
        if ( !(R_[u] > 0) ) continue;
        double sent;
        if ( R_[u] > L[p] ) { // there is more than enough capacity
            sent = L[p];
            R_[u] -= L[p];
            L[p] = 0;
        }
        else {
            sent = R_[u];
            L[p] -= R_[u];
            R_[u] = 0;
        }
        if ( sent > 0 ) {
            DataEvent* ev = newEvent(DataEvent::DATA, p);
            ev->bytes     = sent;
            rack_->send(u, ev);
        }
    }

    // ---- offer: local queues after phase 1 + remaining capacity on this circuit
    for ( auto [u, p] : circuits_ ) {
        DataEvent* ev = newEvent(DataEvent::RLB_OFFER, p);
        ev->vec       = L;
        ev->vec.push_back(R_[u]);
        rack_->send(u, ev);
    }
}

void
RotorLB::allocateAndAccept()
{
    const int n = rack_->schedule().numRacks();
    auto&     L = rack_->localQueue();
    auto&     N = rack_->nonLocalQueue();

    rlb::Mat offers;
    rlb::Vec cap;
    for ( auto [u, p] : circuits_ ) { // sorted by peer, like RotorLB.m
        std::vector<double> v = offers_.at(p);
        cap.push_back(v.back());
        v.pop_back();
        offers.push_back(std::move(v));
    }
    rlb::Vec nsum(n, 0.0);
    for ( int s = 0; s < n; s++ )
        for ( int d = 0; d < n; d++ )
            nsum[d] += N[s][d];

    // All circuits of a RotorNet slot have equal capacity (linkcap); tol scales with a rack's
    // whole-slot capacity (= #switches x linkcap), which is RotorLB.m's unit.
    const int    u0      = circuits_.front().first;
    const double linkcap = rack_->circuitBytes(u0);
    const double tol     = tol_units_ * linkcap * rack_->schedule().numSwitches();
    rlb::Mat     alloc;
    try {
        alloc = rlb::allocate(offers, cap, L, nsum, linkcap, tol);
    }
    catch ( const std::exception& e ) {
        rack_->out().fatal(CALL_INFO, 1, "RotorLB rack %d slot %" PRId64 ": %s\n", rack_->rackId(), slot_, e.what());
    }

    for ( size_t d = 0; d < circuits_.size(); d++ ) {
        auto [u, p]   = circuits_[d];
        DataEvent* ev = newEvent(DataEvent::RLB_ACCEPT, p);
        ev->vec       = alloc[d];
        rack_->send(u, ev);
    }
}

void
RotorLB::forwardIndirect()
{
    const int n = rack_->schedule().numRacks();
    auto&     L = rack_->localQueue();
    for ( auto [u, p] : circuits_ ) { // increasing peer order: clipping is sequential
        std::vector<double> alloctemp = accepts_.at(p);
        double              total     = 0;
        // Measurement only: in-slot position of each subflow (RotorLB_latency.m queues{c,4}):
        // capacity remaining on the circuit before it is sent, as a fraction of the circuit.
        const double        cap       = rack_->circuitBytes(u);
        double              remaining = R_[u];
        std::vector<double> offsets(n, 0.0);
        for ( int j = 0; j < n; j++ ) {
            // RotorLB.m: alloctemp(alloctemp>queues{c,1})=queues{c,1}(alloctemp>queues{c,1});
            if ( alloctemp[j] > L[j] ) alloctemp[j] = L[j];
            L[j] -= alloctemp[j];
            total += alloctemp[j];
            if ( alloctemp[j] > 0 ) {
                offsets[j] = remaining / cap;
                remaining -= alloctemp[j];
            }
        }
        if ( total > 0 ) {
            DataEvent* ev = newEvent(DataEvent::RLB_INDIRECT, p);
            ev->via_rack  = p;
            ev->vec       = alloctemp; // [0, n): bytes per final destination
            ev->vec.insert(ev->vec.end(), offsets.begin(), offsets.end()); // [n, 2n): offsets
            ev->bytes     = total;
            rack_->send(u, ev);
        }
    }
}

bool
RotorLB::onReceive(DataEvent* ev, int /*uplink*/)
{
    const int from = ev->src_rack;
    switch ( ev->kind ) {
    case DataEvent::RLB_OFFER:
        offers_[from] = std::move(ev->vec);
        if ( offers_.size() == circuits_.size() ) allocateAndAccept();
        break;
    case DataEvent::RLB_ACCEPT:
        accepts_[from] = std::move(ev->vec);
        if ( accepts_.size() == circuits_.size() ) forwardIndirect();
        break;
    case DataEvent::RLB_INDIRECT: {
        // RotorLB.m: queues{con(d),3}(c,:) += alloctemp  (held until the next slot)
        const size_t n = ev->vec.size() / 2; // [bytes per final dst | first-hop offsets]
        for ( size_t j = 0; j < n; j++ )
            if ( ev->vec[j] > 0 ) {
                hold_[from][j] += ev->vec[j];
                chunks_[{ from, static_cast<int>(j) }].push_back({ slotIndex(), ev->vec[j], ev->vec[n + j] });
            }
        break;
    }
    default:
        return false;
    }
    delete ev;
    return true;
}

void
RotorLB::finish()
{
    // Report two-hop data received in the final slot as stored (keeps byte accounting exact).
    mergeHeld();
    if ( rack_->outdir().empty() ) return;
    const std::string base = rack_->outdir() + "/rotorlb" + std::to_string(rack_->rackId());
    {
        std::ofstream f(base + "_delay.csv");
        f.precision(17);
        f << "delay_slots,bytes\n";
        for ( auto& [d, b] : delay_hist_ )
            f << d << "," << b << "\n";
    }
    {
        std::ofstream f(base + "_delivery.csv");
        f.precision(17);
        f << "bin_lo_slots,subflows,bytes\n";
        for ( auto& [bin, cb] : delivery_hist_ )
            f << static_cast<double>(bin) / kDeliveryBinsPerSlot << "," << cb.first << "," << cb.second << "\n";
        f << "# max_delivery_slots," << delivery_max_slots_ << "\n";
    }
    {
        std::ofstream f(base + "_buffer.csv");
        f.precision(17);
        f << "slot,bytes\n";
        for ( auto& [slot, b] : buffer_by_slot_ )
            f << slot << "," << b << "\n";
    }
}

} // namespace rotorsim
