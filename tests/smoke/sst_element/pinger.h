// Smoke-test SST element (PLAN step 0.2).
//
// Two Pinger components bounce a StringEvent back and forth over one link. This proves the
// container can compile, register, and run a custom element library against SST-core, and
// exercises the API pieces rotorsim will rely on: params, links with latency, event
// handlers, primary-component end-of-sim, and finish().
#ifndef STOPROTOR_SMOKETEST_PINGER_H
#define STOPROTOR_SMOKETEST_PINGER_H

#include <sst/core/component.h>
#include <sst/core/interfaces/stringEvent.h>
#include <sst/core/link.h>

namespace stoprotor::smoketest {

class Pinger : public SST::Component
{
public:
    SST_ELI_REGISTER_COMPONENT(
        Pinger,
        "smoketest",
        "Pinger",
        SST_ELI_ELEMENT_VERSION(1, 0, 0),
        "Bounces a message over a link a fixed number of times",
        COMPONENT_CATEGORY_UNCATEGORIZED)

    SST_ELI_DOCUMENT_PARAMS(
        { "id", "Component id; id 0 sends the first message", "0" },
        { "rounds", "Number of messages each side must receive before ending", "5" })

    SST_ELI_DOCUMENT_PORTS(
        { "port", "Link to the peer Pinger", { "SST::Interfaces::StringEvent" } })

    Pinger(SST::ComponentId_t id, SST::Params& params);
    ~Pinger() override = default;

    void setup() override;
    void finish() override;

private:
    void handleEvent(SST::Event* ev);

    SST::Link* link_ = nullptr;
    int        id_     = 0;
    int        rounds_ = 0;
    int        received_ = 0;
};

} // namespace stoprotor::smoketest

#endif
