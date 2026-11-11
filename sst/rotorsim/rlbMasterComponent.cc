#include "rlbMasterComponent.h"

#include <cinttypes>
#include <string>

namespace rotorsim {

RlbMaster::RlbMaster(SST::ComponentId_t id, SST::Params& params) : SST::Component(id)
{
    try {
        schedule_ = Schedule::load(params.find<std::string>("schedule_file", ""));
    }
    catch ( const std::exception& e ) {
        getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: %s\n", e.what());
    }
    hpr_      = params.find<int>("hosts_per_rack", 6);
    n_racks_  = schedule_.numRacks();
    H_        = n_racks_ * hpr_;
    // Opera: switch dwell = u slices (opera.to_schedule), so slice = dwell / u
    slice_ps_ = schedule_.sw(0).dwell_ps / static_cast<uint64_t>(schedule_.numSwitches());
    const int max_pkts = params.find<int>("max_pkts", 0);
    if ( max_pkts <= 0 ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: max_pkts must be > 0\n");
    core_ = std::make_unique<rlb::RlbMasterCore>(H_, hpr_, max_pkts, params.find<uint32_t>("seed", 1));
    queues_.assign(H_, rlb::HostQueues { std::vector<int>(H_, 0), std::vector<int>(H_, 0) });
    links_.resize(n_racks_, nullptr);
    for ( int r = 0; r < n_racks_; r++ ) {
        const std::string name = "rack" + std::to_string(r);
        if ( !isPortConnected(name) ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: %s not connected\n", name.c_str());
        links_[r] = configureLink(name, getTimeConverter("1ps"),
            new SST::Event::Handler<RlbMaster, &RlbMaster::handle, int>(this, r));
    }
}

void
RlbMaster::handle(SST::Event* ev, int rack)
{
    auto* de = static_cast<DataEvent*>(ev);
    if ( de->kind != DataEvent::RLB_REPORT ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: unexpected event\n");
    if ( reports_ == 0 ) { // new round: clear what the last round filled in
        for ( auto [h, d] : touched_ ) {
            queues_[h].nonlocal[d] = 0;
            queues_[h].local[d]    = 0;
        }
        touched_.clear();
    }
    for ( size_t i = 0; i + 3 < de->vec.size(); i += 4 ) {
        const int h = rack * hpr_ + static_cast<int>(de->vec[i]);
        const int d = static_cast<int>(de->vec[i + 1]);
        queues_[h].nonlocal[d] = static_cast<int>(de->vec[i + 2]);
        queues_[h].local[d]    = static_cast<int>(de->vec[i + 3]);
        touched_.emplace_back(h, d);
    }
    delete de;
    if ( ++reports_ == n_racks_ ) {
        reports_ = 0;
        decide();
    }
}

void
RlbMaster::decide()
{
    rounds_++;
    const uint64_t now = getCurrentSimTime("1ps");
    const int      k   = static_cast<int>(now / slice_ps_);
    const int      s   = k % schedule_.numSwitches(); // the switch whose new matching starts this slice
    const Phase    p   = schedule_.phaseAt(s, now);
    const auto&    m   = schedule_.sw(s).matchings[p.matching];
    std::vector<std::pair<int, int>> pairs;
    for ( int a = 0; a < n_racks_; a++ )
        if ( m[a] >= 0 ) pairs.emplace_back(a, m[a]); // both directions appear (a loops over all racks)
    auto out = core_->decide(queues_, pairs);
    for ( int r = 0; r < n_racks_; r++ ) {
        DataEvent* c = nullptr;
        for ( int j = 0; j < hpr_; j++ ) {
            const int h = r * hpr_ + j;
            for ( const auto& cm : out[h] ) {
                if ( !c ) {
                    c         = new DataEvent();
                    c->kind   = DataEvent::RLB_COMMIT;
                    c->vec    = { static_cast<double>(s) };
                }
                c->vec.insert(c->vec.end(), { double(j), double(cm.nonlocal), double(cm.queue), double(cm.pkts), double(cm.dst_label) });
                commitments_++;
            }
        }
        if ( c ) links_[r]->send(c);
    }
}

void
RlbMaster::finish()
{
    getSimulationOutput().output("ROTORSIM rlbmaster: rounds=%" PRIu64 " commitments=%" PRIu64 "\n", rounds_, commitments_);
}

} // namespace rotorsim
