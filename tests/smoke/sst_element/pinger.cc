#include "pinger.h"

#include <string>

using SST::Interfaces::StringEvent;

namespace stoprotor::smoketest {

Pinger::Pinger(SST::ComponentId_t id, SST::Params& params) : SST::Component(id)
{
    id_     = params.find<int>("id", 0);
    rounds_ = params.find<int>("rounds", 5);

    registerAsPrimaryComponent();
    primaryComponentDoNotEndSim();

    link_ = configureLink("port", new SST::Event::Handler<Pinger, &Pinger::handleEvent>(this));
    sst_assert(link_ != nullptr, CALL_INFO, 1, "Pinger %d: port is not connected\n", id_);
}

void
Pinger::setup()
{
    if ( id_ == 0 ) link_->send(new StringEvent("ping 1"));
}

void
Pinger::handleEvent(SST::Event* ev)
{
    auto* msg = static_cast<StringEvent*>(ev);
    received_++;
    getSimulationOutput().output(
        "t=%" PRIu64 " ns  pinger %d received '%s'\n", getCurrentSimTimeNano(), id_, msg->getString().c_str());
    delete ev;

    // Messages alternate 0->1, 1->0, ... starting with id 0 in setup(). For each side to receive
    // exactly `rounds` messages, id 1 always replies and id 0 stops after its last receipt.
    if ( id_ != 0 || received_ < rounds_ )
        link_->send(new StringEvent(std::string(id_ == 0 ? "ping " : "pong ") + std::to_string(received_ + (id_ == 0))));
    if ( received_ == rounds_ ) primaryComponentOKToEndSim();
}

void
Pinger::finish()
{
    getSimulationOutput().output(
        "SMOKETEST %s: pinger %d received %d/%d messages\n", received_ == rounds_ ? "PASS" : "FAIL", id_, received_,
        rounds_);
}

} // namespace stoprotor::smoketest
