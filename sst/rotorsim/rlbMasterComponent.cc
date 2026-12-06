#include "rlbMasterComponent.h"

#include <sst/core/unitAlgebra.h>

#include <algorithm>
#include <cinttypes>
#include <cmath>
#include <string>

namespace rotorsim {

namespace {
uint64_t
toPs(const std::string& v)
{
    return static_cast<uint64_t>(std::llround(SST::UnitAlgebra(v).getDoubleValue() * 1e12));
}
} // namespace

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
    // Opera: switch dwell = u slices (opera.to_schedule), so by default tick = slice = dwell / u.
    // RotorNet (simultaneous reconfiguration): tick = slot = dwell.
    const std::string tick = params.find<std::string>("tick", "");
    tick_ps_ = tick.empty() ? schedule_.sw(0).dwell_ps / static_cast<uint64_t>(schedule_.numSwitches()) : toPs(tick);
    if ( tick_ps_ == 0 ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: tick must be > 0\n");
    const int max_pkts = params.find<int>("max_pkts", 0);
    if ( max_pkts <= 0 ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: max_pkts must be > 0\n");
    core_ = std::make_unique<rlb::RlbMasterCore>(H_, hpr_, max_pkts, params.find<uint32_t>("seed", 1));
    queues_.assign(H_, rlb::HostQueues { std::vector<int>(H_, 0), std::vector<int>(H_, 0) });
    maxflow_nl_.assign(H_, std::vector<int>(H_, 0));
    maxflow_l_.assign(H_, std::vector<int>(H_, 0));
    links_.resize(n_racks_, nullptr);
    for ( int r = 0; r < n_racks_; r++ ) {
        const std::string name = "rack" + std::to_string(r);
        if ( !isPortConnected(name) ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: %s not connected\n", name.c_str());
        links_[r] = configureLink(name, getTimeConverter("1ps"),
            new SST::Event::Handler<RlbMaster, &RlbMaster::handle, int>(this, r));
    }

    // ---- StopRotor controller (D18, D19)
    stop::Params sp;
    try {
        sp = stop::parseKind(params.find<std::string>("stop_policy", "none"), sp);
    }
    catch ( const std::exception& e ) {
        getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: %s\n", e.what());
    }
    const std::string metric = params.find<std::string>("stop_metric", "sum");
    if ( metric != "sum" && metric != "max" )
        getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: stop_metric must be sum or max\n");
    sp.metric       = metric == "sum" ? stop::Metric::SUM : stop::Metric::MAX;
    sp.max_stopped  = params.find<int>("max_stopped", 1);
    sp.min_leftover = params.find<double>("min_leftover", 0);
    sp.wait_weight  = params.find<double>("wait_weight", 0);
    sp.preempt      = params.find<bool>("preempt", true);
    sp.script_switch   = params.find<int>("script_switch", -1);
    sp.script_from_ps  = toPs(params.find<std::string>("script_from", "0ps"));
    sp.script_until_ps = toPs(params.find<std::string>("script_until", "0ps"));
    const int u            = schedule_.numSwitches();
    const int min_rotating = params.find<int>("min_rotating", 3);
    const int cap          = params.find<bool>("allow_below_min_rotating", false) ? u - 1 : u - min_rotating;
    if ( sp.kind == stop::Kind::LEFTOVER && (sp.max_stopped < 1 || sp.max_stopped > cap) )
        getSimulationOutput().fatal(CALL_INFO, 1,
            "RlbMaster: max_stopped=%d out of range [1, %d] (%d switches, min_rotating=%d; "
            "allow_below_min_rotating=1 allows up to %d)\n", sp.max_stopped, cap, u, min_rotating, u - 1);
    policy_          = std::make_unique<stop::Policy>(sp);
    mss_             = params.find<double>("rlb_mss", 1436);
    wait_lookahead_  = params.find<int>("wait_lookahead", 1);
    const std::string scope = params.find<std::string>("leftover_scope", "all");
    if ( scope != "all" && scope != "direct" )
        getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: leftover_scope must be all or direct\n");
    direct_only_ = scope == "direct";
    ctrl_latency_ps_ = toPs(params.find<std::string>("ctrl_latency", "10us"));
    slice_stats_     = params.find<bool>("slice_stats", true);
    hold_aware_      = params.find<bool>("hold_aware", false);
    held_boost_      = params.find<bool>("held_boost", false);
    relay_needs_direct_ = params.find<bool>("relay_needs_direct", false);
    direct_wait_        = params.find<int>("direct_wait", 0);
    if ( relay_needs_direct_ ) { // SeriesRotor: pairs with no direct circuit anywhere in the cycle
        never_direct_.assign(static_cast<size_t>(n_racks_) * n_racks_, 1);
        for ( int s = 0; s < u; s++ )
            for ( const auto& m : schedule_.sw(s).matchings )
                for ( int a = 0; a < n_racks_; a++ )
                    if ( m[a] >= 0 ) never_direct_[static_cast<size_t>(a) * n_racks_ + m[a]] = 0;
        for ( int a = 0; a < n_racks_; a++ ) never_direct_[static_cast<size_t>(a) * n_racks_ + a] = 0; // as hold_aware
    }
    circuit_pkts_    = u * max_pkts; // max_pkts = NIC / u over the circuit's life; a circuit = one NIC's rate
    const uint64_t r_ps = schedule_.sw(0).reconfig_ps;
    if ( sp.kind != stop::Kind::NONE && ctrl_latency_ps_ + 2000 >= tick_ps_ - r_ps ) // + 2 x 1 ns control links
        getSimulationOutput().fatal(CALL_INFO, 1,
            "RlbMaster: ctrl_latency must be < tick - reconfiguration (holds are decided one slice ahead)\n");
    sw_links_.assign(u, nullptr);
    for ( int s = 0; s < u; s++ ) {
        const std::string name = "switch" + std::to_string(s);
        if ( isPortConnected(name) ) sw_links_[s] = configureLink(name, getTimeConverter("1ps"));
        else if ( sp.kind != stop::Kind::NONE )
            getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: stop_policy needs %s connected\n", name.c_str());
    }
    const std::string outdir = params.find<std::string>("outdir", "");
    controller_ = sp.kind != stop::Kind::NONE || !outdir.empty();
    if ( !outdir.empty() ) {
        stops_csv_.open(outdir + "/stops.csv");
        stops_csv_.precision(12);
        stops_csv_ << "t_ps,switch,matching,hold,eligible,leftover_sum,leftover_max,waiting,score,n_held_after,why\n";
        if ( slice_stats_ ) {
            slices_csv_.open(outdir + "/slices.csv");
            slices_csv_.precision(12);
            slices_csv_ << "t_ps,n_held,n_reconfiguring,mean_hops_share,max_hops_share,unreachable_share,"
                           "mean_hops_exclude,max_hops_exclude,unreachable_exclude\n";
        }
    }
}

void
RlbMaster::handle(SST::Event* ev, int rack)
{
    auto* de = static_cast<DataEvent*>(ev);
    if ( de->kind != DataEvent::RLB_REPORT ) getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: unexpected event\n");
    if ( reports_ == 0 ) { // new round: clear what the last round filled in
        flow_queues_.clear();
        for ( auto [h, d] : touched_ ) {
            queues_[h].nonlocal[d] = 0;
            queues_[h].local[d]    = 0;
            maxflow_nl_[h][d]      = 0;
            maxflow_l_[h][d]       = 0;
        }
        touched_.clear();
    }
    // vec: 6-tuples (local host, dst host, nonlocal pkts, local pkts, largest single flow in the
    // nonlocal queue, largest in the local queue)
    for ( size_t i = 0; i + 5 < de->vec.size(); i += 6 ) {
        const int h = rack * hpr_ + static_cast<int>(de->vec[i]);
        const int d = static_cast<int>(de->vec[i + 1]);
        queues_[h].nonlocal[d] = static_cast<int>(de->vec[i + 2]);
        queues_[h].local[d]    = static_cast<int>(de->vec[i + 3]);
        maxflow_nl_[h][d]      = static_cast<int>(de->vec[i + 4]);
        maxflow_l_[h][d]       = static_cast<int>(de->vec[i + 5]);
        touched_.emplace_back(h, d);
    }
    for ( size_t i = 0; i + 4 < de->rlb_flow_runs.size(); i += 5 ) {
        const auto& v = de->rlb_flow_runs;
        const int h = rack * hpr_ + static_cast<int>(v[i]);
        flow_queues_[{ h, static_cast<int>(v[i + 2]), static_cast<int>(v[i + 1]) }]
            .append(v[i + 3], static_cast<int>(v[i + 4]));
    }
    delete de;
    if ( ++reports_ == n_racks_ ) {
        reports_ = 0;
        decide();
        if ( controller_ ) controlRound(getCurrentSimTime("1ps"));
    }
}

void
RlbMaster::decide()
{
    rounds_++;
    const uint64_t now = getCurrentSimTime("1ps");
    // Every switch whose new matching started within this tick: Opera has exactly one (switch
    // k mod u in slice k); RotorNet has all of them. A switch whose dwell began before t = 0
    // (Opera offsets) is not new at t = 0, as in opera-sim. Holds shift a switch's timeline by
    // whole dwells (D19), so a held switch "starts" its held matching again at the same slice
    // position and gets fresh commitments for the extra dwell.
    for ( int s = 0; s < schedule_.numSwitches(); s++ ) {
        const SwitchSchedule& sw  = schedule_.sw(s);
        const int64_t         D   = static_cast<int64_t>(sw.dwell_ps);
        const int64_t         rel = static_cast<int64_t>(now) - sw.offset_ps;
        const int64_t         pos = ((rel % D) + D) % D;
        if ( rel < 0 || static_cast<uint64_t>(pos) >= tick_ps_ ) continue;
        decideSwitch(s, now);
    }
}

// SeriesRotor direct-wait: circuits per ordered rack pair whose dwell starts in (now, now + window].
// Dwells start at offset + k * dwell; the matching is read inside the dwell's active part, so holds
// (which shift timelines by whole dwells) are respected.
void
RlbMaster::countUpcoming(uint64_t now)
{
    upcoming_.assign(static_cast<size_t>(n_racks_) * n_racks_, 0);
    const uint64_t end = now + static_cast<uint64_t>(direct_wait_) * tick_ps_;
    for ( int s = 0; s < schedule_.numSwitches(); s++ ) {
        const SwitchSchedule& sw = schedule_.sw(s);
        const int64_t         D  = static_cast<int64_t>(sw.dwell_ps);
        const int64_t         rel = static_cast<int64_t>(now) - sw.offset_ps;
        int64_t k = rel < 0 ? 0 : rel / D + 1;
        for ( int64_t t = sw.offset_ps + k * D; t <= static_cast<int64_t>(end); t += D ) {
            if ( t <= static_cast<int64_t>(now) ) continue;
            const Phase p = schedule_.phaseAt(s, static_cast<uint64_t>(t) + sw.reconfig_ps);
            if ( !isUp(p.state) ) continue;
            const auto& m = sw.matchings[p.matching];
            for ( int a = 0; a < n_racks_; a++ )
                if ( m[a] >= 0 ) upcoming_[static_cast<size_t>(a) * n_racks_ + m[a]]++;
        }
    }
    upcoming_t_ = now;
}

void
RlbMaster::decideSwitch(int s, uint64_t now)
{
    const Phase p = schedule_.phaseAt(s, now);
    const auto& m = schedule_.sw(s).matchings[p.matching];
    std::vector<std::pair<int, int>> pairs;
    for ( int a = 0; a < n_racks_; a++ )
        if ( m[a] >= 0 ) pairs.emplace_back(a, m[a]); // both directions appear (a loops over all racks)
    rlb::DecideOpts   opts;
    std::vector<char> delayed;
    if ( hold_aware_ && schedule_.anyHolds() ) {
        const std::vector<int> held = schedule_.heldMatchings(now);
        if ( std::any_of(held.begin(), held.end(), [](int m) { return m >= 0; }) ) {
            delayed.assign(static_cast<size_t>(n_racks_) * n_racks_, 0);
            for ( int a = 0; a < n_racks_; a++ )
                for ( int b = 0; b < n_racks_; b++ )
                    if ( a != b ) delayed[static_cast<size_t>(a) * n_racks_ + b] = schedule_.pairDelayed(a, b, held);
            opts.delayed = &delayed;
            delayed_rounds_++;
        }
    }
    if ( relay_needs_direct_ ) { // SeriesRotor (PLAN 7.2): never relay towards a rack with no circuit
        if ( opts.delayed == nullptr )
            delayed = never_direct_;
        else
            for ( size_t i = 0; i < delayed.size(); i++ ) delayed[i] |= never_direct_[i];
        opts.delayed = &delayed;
    }
    if ( direct_wait_ > 0 ) {
        if ( upcoming_t_ != now ) countUpcoming(now);
        opts.upcoming = &upcoming_;
    }
    if ( held_boost_ && p.state == CircuitState::STOPPED ) {
        opts.boost        = true;
        opts.circuit_pkts = circuit_pkts_;
        boosted_commits_++;
    }
    auto out = core_->decide(queues_, pairs, opts);
    // Several switches in one tick (RotorNet): later switches see what earlier ones committed.
    for ( int h = 0; h < H_; h++ )
        for ( const auto& cm : out[h] ) {
            int& q = (cm.nonlocal ? queues_[h].nonlocal : queues_[h].local)[cm.queue];
            q = std::max(0, q - cm.pkts);
            // Keep max on the same post-allocation snapshot as the existing sum/waiting.
            // Updating only min(old_max, q) is incorrect when a FIFO contains several flows.
            auto& flows = flow_queues_.at({ h, cm.nonlocal, cm.queue });
            // Multiple indirect grants can exhaust a queue: preserve the existing sum's
            // zero clamp (and the host's empty-FIFO behavior), without changing grants.
            flows.consume(std::min(cm.pkts, flows.size()));
            (cm.nonlocal ? maxflow_nl_[h][cm.queue] : maxflow_l_[h][cm.queue]) = flows.largest();
        }
    for ( int r = 0; r < n_racks_; r++ ) {
        DataEvent* c = nullptr;
        for ( int j = 0; j < hpr_; j++ ) {
            const int h = r * hpr_ + j;
            for ( const auto& cm : out[h] ) {
                if ( !c ) {
                    c         = new DataEvent();
                    c->kind   = DataEvent::RLB_COMMIT;
                    c->vec    = { static_cast<double>(s) };
                    c->seq    = opts.boost ? static_cast<uint64_t>(schedule_.numSwitches()) : 0; // send-rate multiplier
                }
                c->vec.insert(c->vec.end(), { double(j), double(cm.nonlocal), double(cm.queue), double(cm.pkts), double(cm.dst_label) });
                commitments_++;
            }
        }
        if ( c ) links_[r]->send(c);
    }
}

// ------------------------------------------------------------------------- StopRotor controller
double
RlbMaster::pairBytes(int a, int b, bool direct_only) const
{
    double pk = 0;
    for ( int i = 0; i < hpr_; i++ )
        for ( int j = 0; j < hpr_; j++ ) {
            const int h = a * hpr_ + i, d = b * hpr_ + j;
            pk += (direct_only ? 0 : queues_[h].nonlocal[d]) + queues_[h].local[d];
        }
    return pk * mss_;
}

double
RlbMaster::pairMaxFlow(int a, int b) const
{
    int pk = 0;
    for ( int i = 0; i < hpr_; i++ )
        for ( int j = 0; j < hpr_; j++ )
        {
            const int h = a * hpr_ + i, d = b * hpr_ + j;
            pk = std::max({ pk, maxflow_l_[h][d], direct_only_ ? 0 : maxflow_nl_[h][d] });
        }
    return pk * mss_;
}

double
RlbMaster::matchingBytes(const std::vector<int>& m) const
{
    double sum = 0;
    for ( int a = 0; a < n_racks_; a++ )
        if ( m[a] >= 0 ) sum += pairBytes(a, m[a], false); // waiting: direct + relayed
    return sum;
}

void
RlbMaster::controlRound(uint64_t now)
{
    // Decisions are for the slice starting at T; the racks' reports arrive 1 ns after T.
    const uint64_t T   = now - now % tick_ps_;
    const int      u   = schedule_.numSwitches();
    std::vector<stop::SwitchView> views(u);
    for ( int s = 0; s < u; s++ ) {
        stop::SwitchView& v = views[s];
        v.id                = s;
        const uint64_t up   = schedule_.upUntil(s, T);
        v.due               = up > T && up <= T + tick_ps_;
        v.held              = !v.due && schedule_.heldAt(s, T);
        v.releasing         = releasing_.count(s) > 0;
        v.boundary_ps       = v.due ? up : 0;
        if ( !v.due && !v.held ) continue;
        const SwitchSchedule& sw = schedule_.sw(s);
        const int k = static_cast<int>(sw.matchings.size());
        const int m = schedule_.phaseAt(s, T).matching;
        const auto& cur = sw.matchings[m];
        for ( int a = 0; a < n_racks_; a++ )
            if ( cur[a] >= 0 ) {
                v.leftover_sum += pairBytes(a, cur[a], direct_only_);
                v.leftover_max = std::max(v.leftover_max, pairMaxFlow(a, cur[a]));
            }
        const int look = wait_lookahead_ > 0 ? std::min(wait_lookahead_, k - 1) : k - 1; // <= 0: all others
        for ( int l = 1; l <= look; l++ )
            v.waiting += matchingBytes(sw.matchings[(m + l) % k]);
    }

    const stop::Outcome out = policy_->decide(views);
    for ( int s : out.release ) {
        releasing_.insert(s);
        n_bumps_++;
    }
    bool any = false;
    for ( const auto& d : out.due ) {
        if ( d.hold ) {
            const uint64_t start = views[d.id].boundary_ps;
            try {
                schedule_.addHold(d.id, start);
            }
            catch ( const std::exception& e ) {
                getSimulationOutput().fatal(CALL_INFO, 1, "RlbMaster: %s\n", e.what());
            }
            sendHold(d.id, start);
            n_holds_++;
            any = true;
        }
        else releasing_.erase(d.id); // it rotates now
    }
    if ( any ) n_hold_rounds_++;
    const int held_after = schedule_.numHeldAt(T + tick_ps_ - 1);
    max_held_ = std::max(max_held_, held_after);
    slices_with_held_[held_after]++;
    if ( stops_csv_.is_open() )
        for ( const auto& d : out.due ) {
            const auto& v = views[d.id];
            stops_csv_ << T << "," << d.id << "," << schedule_.phaseAt(d.id, T).matching << "," << int(d.hold) << ","
                       << int(d.eligible) << "," << v.leftover_sum << "," << v.leftover_max << "," << v.waiting << ","
                       << d.score << "," << held_after << "," << d.why << "\n";
        }
    if ( slices_csv_.is_open() ) sliceStats(T);
}

void
RlbMaster::sendHold(int s, uint64_t start_ps)
{
    auto make = [&]() {
        auto* e     = new DataEvent();
        e->kind     = DataEvent::ROTOR_HOLD;
        e->via_rack = s;
        e->seq      = start_ps;
        return e;
    };
    sw_links_[s]->send(ctrl_latency_ps_, make());
    for ( int r = 0; r < n_racks_; r++ )
        links_[r]->send(ctrl_latency_ps_, make());
}

void
RlbMaster::sliceStats(uint64_t T)
{
    // Live low-latency graph of the slice [T, T + tick) after this round's decision, with held
    // switches shared with low-latency traffic and excluded (stopped_lowlat = share | exclude).
    const int u = schedule_.numSwitches();
    std::vector<int> key(2 * u, -1); // per switch: matching if usable (share), and if usable (exclude)
    int n_reconf = 0;
    for ( int s = 0; s < u; s++ ) {
        const bool up = schedule_.upUntil(s, T) >= T + tick_ps_;
        if ( !up ) n_reconf++;
        const int m = schedule_.phaseAt(s, T).matching;
        key[s]      = up ? m : -1;
        key[u + s]  = (up && !schedule_.heldAt(s, T + tick_ps_ - 1)) ? m : -1;
    }
    auto it = hop_cache_.find(key);
    if ( it == hop_cache_.end() ) {
        auto share = allPairsHops(sliceNeighbors(schedule_, T, tick_ps_, false));
        auto excl  = allPairsHops(sliceNeighbors(schedule_, T, tick_ps_, true));
        it         = hop_cache_.emplace(key, std::make_pair(share, excl)).first;
    }
    const auto& [sh, ex] = it->second;
    slices_csv_ << T << "," << schedule_.numHeldAt(T + tick_ps_ - 1) << "," << n_reconf << "," << sh.mean_hops << ","
                << sh.max_hops << "," << sh.unreachable << "," << ex.mean_hops << "," << ex.max_hops << ","
                << ex.unreachable << "\n";
}

void
RlbMaster::finish()
{
    getSimulationOutput().output("ROTORSIM rlbmaster: rounds=%" PRIu64 " commitments=%" PRIu64 "\n", rounds_, commitments_);
    if ( hold_aware_ || held_boost_ )
        getSimulationOutput().output("ROTORSIM rlbmaster: hold_aware_rounds=%" PRIu64 " boosted_rounds=%" PRIu64 "\n",
                                     delayed_rounds_, boosted_commits_);
    if ( controller_ ) {
        std::string hist;
        for ( auto [n, c] : slices_with_held_ )
            hist += (hist.empty() ? "" : ",") + std::to_string(n) + ":" + std::to_string(c);
        getSimulationOutput().output("ROTORSIM controller: holds=%" PRIu64 " bumps=%" PRIu64 " max_held=%d "
                                     "slices_by_held={%s}\n", n_holds_, n_bumps_, max_held_, hist.c_str());
    }
}

} // namespace rotorsim
