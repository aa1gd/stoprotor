// FIFO accounting snapshot for StopRotor's post-commit largest-flow metric (D24).
#ifndef ROTORSIM_RLBFLOWQUEUE_H
#define ROTORSIM_RLBFLOWQUEUE_H

#include <algorithm>
#include <cstdint>
#include <deque>
#include <map>
#include <stdexcept>
#include <utility>

namespace rotorsim::rlb {

class FlowQueueSnapshot
{
public:
    void append(int64_t flow, int packets)
    {
        if ( packets <= 0 ) throw std::runtime_error("invalid flow snapshot run");
        if ( !runs_.empty() && runs_.back().first == flow ) runs_.back().second += packets;
        else runs_.emplace_back(flow, packets);
        counts_[flow] += packets;
        packets_ += packets;
    }

    // Commitments reserve a prefix of the host's FIFO, just as PacketEngine::rlbPop does.
    // A flow can occur in several separated runs after requeues; count all of its suffix.
    void consume(int packets)
    {
        if ( packets < 0 || packets > packets_ ) throw std::runtime_error("flow snapshot overcommit");
        packets_ -= packets;
        while ( packets > 0 ) {
            auto& front = runs_.front();
            const int n = std::min(packets, front.second);
            auto it = counts_.find(front.first);
            it->second -= n;
            if ( it->second == 0 ) counts_.erase(it);
            front.second -= n;
            packets -= n;
            if ( front.second == 0 ) runs_.pop_front();
        }
    }

    int largest() const
    {
        int result = 0;
        for ( const auto& [flow, packets] : counts_ ) result = std::max(result, packets);
        return result;
    }
    int size() const { return packets_; }

private:
    std::deque<std::pair<int64_t, int>> runs_;
    std::map<int64_t, int> counts_;
    int packets_ = 0;
};

} // namespace rotorsim::rlb
#endif
