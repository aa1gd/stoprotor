#include "policies.h"

#include <algorithm>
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
}

void
DemandMatrixTraffic::start()
{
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

} // namespace rotorsim
