#include "rotorSwitch.h"

#include <stdexcept>
#include <string>

namespace rotorsim {

RotorSwitch::RotorSwitch(SST::ComponentId_t id, SST::Params& params) : SST::Component(id)
{
    id_      = params.find<int>("id", 0);
    verbose_ = params.find<int>("verbose", 0);
    std::string path = params.find<std::string>("schedule_file", "");
    try {
        schedule_ = Schedule::load(path);
    }
    catch ( const std::exception& e ) {
        getSimulationOutput().fatal(CALL_INFO, 1, "RotorSwitch %d: %s\n", id_, e.what());
    }
    if ( id_ < 0 || id_ >= schedule_.numSwitches() )
        getSimulationOutput().fatal(CALL_INFO, 1, "RotorSwitch %d: id not in schedule (%d switches)\n", id_,
            schedule_.numSwitches());

    if ( params.find<bool>("trace", false) ) {
        std::string outdir = params.find<std::string>("outdir", "");
        if ( outdir.empty() ) getSimulationOutput().fatal(CALL_INFO, 1, "RotorSwitch %d: trace=1 needs outdir\n", id_);
        trace_.open(outdir + "/switch" + std::to_string(id_) + ".jsonl");
    }

    ports_.resize(schedule_.numRacks(), nullptr);
    for ( int r = 0; r < schedule_.numRacks(); r++ ) {
        std::string name = "port" + std::to_string(r);
        if ( !isPortConnected(name) ) continue; // a rack may be absent (e.g. failure studies)
        ports_[r] = configureLink(name, new SST::Event::Handler<RotorSwitch, &RotorSwitch::handleData, int>(this, r));
    }
    if ( isPortConnected("ctrl") )
        configureLink("ctrl", getTimeConverter("1ps"), new SST::Event::Handler<RotorSwitch, &RotorSwitch::handleCtrl>(this));
    timer_ = configureSelfLink("timer", getTimeConverter("1ps"),
        new SST::Event::Handler<RotorSwitch, &RotorSwitch::handleTimer>(this));

    stat_forwarded_ = registerStatistic<uint64_t>("forwarded");
    stat_dropped_   = registerStatistic<uint64_t>("dropped");
    stat_reconfig_  = registerStatistic<uint64_t>("reconfigurations");
}

uint64_t
RotorSwitch::nowPs() const
{
    return getCurrentSimTime("1ps");
}

void
RotorSwitch::setup()
{
    enterPhase(schedule_.phaseAt(id_, nowPs()));
}

// Announce the phase to every rack, then arm the timer for its end.
void
RotorSwitch::enterPhase(const Phase& p)
{
    if ( phase_.matching >= 0 && p.state == CircuitState::RECONFIGURING ) {
        n_reconfig_++;
        stat_reconfig_->addData(1);
    }
    phase_ = p;
    const auto& match = schedule_.sw(id_).matchings[p.matching];
    if ( verbose_ )
        getSimulationOutput().output("t=%" PRIu64 " ps  switch %d: %s matching %d until %" PRIu64 " ps\n", nowPs(),
            id_, toString(p.state), p.matching, p.end_ps);
    trace_.write(nowPs(), "\"switch\":" + json::num(id_) + ",\"type\":\"phase\",\"state\":" +
                              json::str(toString(p.state)) + ",\"matching\":" + json::num(p.matching) +
                              ",\"until_ps\":" + json::num(p.end_ps));
    for ( int r = 0; r < static_cast<int>(ports_.size()); r++ ) {
        if ( !ports_[r] ) continue;
        int peer = (p.state == CircuitState::RECONFIGURING) ? -1 : match[r];
        ports_[r]->send(new CircuitEvent(id_, p.matching, peer, p.state, p.end_ps));
    }
    timer_->send(p.end_ps - nowPs(), nullptr);
}

void
RotorSwitch::handleTimer(SST::Event* ev)
{
    delete ev;
    enterPhase(schedule_.phaseAt(id_, nowPs()));
}

void
RotorSwitch::handleCtrl(SST::Event* ev)
{
    auto* de = static_cast<DataEvent*>(ev);
    if ( de->kind != DataEvent::ROTOR_HOLD || de->via_rack != id_ )
        getSimulationOutput().fatal(CALL_INFO, 1, "RotorSwitch %d: unexpected control event\n", id_);
    // The controller decides one slice ahead (D19): the hold always arrives before it starts.
    if ( de->seq <= nowPs() )
        getSimulationOutput().fatal(CALL_INFO, 1, "RotorSwitch %d: hold at %" PRIu64 " ps arrived late (now %" PRIu64 ")\n",
            id_, de->seq, nowPs());
    try {
        schedule_.addHold(id_, de->seq);
    }
    catch ( const std::exception& e ) {
        getSimulationOutput().fatal(CALL_INFO, 1, "RotorSwitch %d: %s\n", id_, e.what());
    }
    n_holds_++;
    delete de;
}

void
RotorSwitch::handleData(SST::Event* ev, int port)
{
    int peer = (phase_.state == CircuitState::RECONFIGURING) ? -1 : schedule_.sw(id_).matchings[phase_.matching][port];
    if ( peer < 0 || !ports_[peer] ) {
        n_dropped_++;
        stat_dropped_->addData(1);
        {
            // packet mode: identify the dropped packet (visualizer); fluid probes have no flow
            const auto* de = dynamic_cast<const DataEvent*>(ev);
            trace_.write(nowPs(), "\"switch\":" + json::num(id_) + ",\"type\":\"drop\",\"from\":" + json::num(port) +
                                      (de ? ",\"k\":" + json::num(static_cast<int>(de->kind)) + ",\"c\":" +
                                                json::num(static_cast<int>(de->tclass)) + ",\"f\":" + json::num(de->flow_id)
                                          : std::string()));
        }
        if ( verbose_ )
            getSimulationOutput().output("t=%" PRIu64 " ps  switch %d: DROP from rack %d (%s, matching %d)\n",
                nowPs(), id_, port, toString(phase_.state), phase_.matching);
        delete ev;
        return;
    }
    n_forwarded_++;
    stat_forwarded_->addData(1);
    ports_[peer]->send(ev); // bufferless: zero added delay; link latency models propagation
}

void
RotorSwitch::finish()
{
    getSimulationOutput().output("ROTORSIM switch %d: forwarded=%" PRIu64 " dropped=%" PRIu64
                                 " reconfigurations=%" PRIu64 " holds=%" PRIu64 "\n",
        id_, n_forwarded_, n_dropped_, n_reconfig_, n_holds_);
}

} // namespace rotorsim
