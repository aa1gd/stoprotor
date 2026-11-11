#include "rack.h"

#include <string>

namespace rotorsim {

namespace {
constexpr uint64_t kLateProbeLeadPs = 100'000; // late probe leaves 100 ns before the circuit goes down
}

Rack::Rack(SST::ComponentId_t id, SST::Params& params) : SST::Component(id)
{
    id_         = params.find<int>("id", 0);
    verbose_    = params.find<int>("verbose", 0);
    late_probe_ = params.find<bool>("late_probe", false);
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

    uplinks_.resize(schedule_.numSwitches(), nullptr);
    for ( int s = 0; s < schedule_.numSwitches(); s++ ) {
        std::string name = "uplink" + std::to_string(s);
        if ( !isPortConnected(name) ) continue;
        uplinks_[s] = configureLink(name, getTimeConverter("1ps"),
            new SST::Event::Handler<Rack, &Rack::handleUplink, int>(this, s));
    }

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
Rack::handleUplink(SST::Event* ev, int uplink)
{
    if ( auto* ce = dynamic_cast<CircuitEvent*>(ev) ) {
        onCircuit(ce, uplink);
        delete ce;
    }
    else if ( auto* de = dynamic_cast<DataEvent*>(ev) ) {
        onData(de, uplink);
        delete de;
    }
    else {
        getSimulationOutput().fatal(CALL_INFO, 1, "Rack %d: unknown event type on uplink %d\n", id_, uplink);
    }
}

void
Rack::onCircuit(CircuitEvent* ce, int uplink)
{
    // The notification left the switch at the start of the phase and spent one link latency in
    // flight; check it against what our own schedule copy says for that phase.
    Phase p          = schedule_.phaseAt(uplink, ce->until_ps - 1);
    int   expect_peer = (p.state == CircuitState::ACTIVE)
                            ? schedule_.sw(uplink).matchings[p.matching][id_]
                            : -1;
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

    if ( ce->circuitState() != CircuitState::ACTIVE || ce->peer < 0 ) return;
    n_circuits_up_++;
    stat_circuits_up_->addData(1);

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
    // Skeleton drop-path test: leave just before the circuit goes down so the probe reaches the
    // switch (one link latency later) during reconfiguration and must be dropped.
    if ( late_probe_ && ce->until_ps > nowPs() + kLateProbeLeadPs ) probe(ce->until_ps - nowPs() - kLateProbeLeadPs);
}

void
Rack::onData(DataEvent* de, int uplink)
{
    if ( de->dst_rack != id_ ) {
        n_misdelivered_++;
        getSimulationOutput().output("Rack %d: misdelivered event for rack %d on uplink %d\n", id_, de->dst_rack,
            uplink);
        return;
    }
    if ( de->kind == DataEvent::PROBE ) {
        n_probes_rx_++;
        stat_probes_rx_->addData(1);
        probes_from_[de->src_rack]++;
        if ( verbose_ )
            getSimulationOutput().output("t=%" PRIu64 " ps  rack %d: probe from rack %d via switch %d\n", nowPs(), id_,
                de->src_rack, uplink);
    }
}

void
Rack::finish()
{
    std::string from;
    for ( auto& [src, n] : probes_from_ )
        from += (from.empty() ? "" : ",") + std::to_string(src) + ":" + std::to_string(n);
    getSimulationOutput().output("ROTORSIM rack %d: circuits_up=%" PRIu64 " probes_tx=%" PRIu64 " probes_rx=%" PRIu64
                                 " from={%s} mismatches=%" PRIu64 " misdelivered=%" PRIu64 "\n",
        id_, n_circuits_up_, n_probes_tx_, n_probes_rx_, from.c_str(), n_mismatch_, n_misdelivered_);
}

} // namespace rotorsim
