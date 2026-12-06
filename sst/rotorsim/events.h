// rotorsim events (design: docs/design/rotorsim.md §4).
#ifndef ROTORSIM_EVENTS_H
#define ROTORSIM_EVENTS_H

#include "circuitState.h"

#include <sst/core/event.h>

#include <cstdint>
#include <vector>

namespace rotorsim {


// Switch -> rack notification sent on every state change of the switch.
class CircuitEvent : public SST::Event
{
public:
    CircuitEvent() = default; // serialization only
    CircuitEvent(int switch_id, int matching_index, int peer, CircuitState state, uint64_t until_ps) :
        SST::Event(),
        switch_id(switch_id),
        matching_index(matching_index),
        peer(peer),
        state(static_cast<uint8_t>(state)),
        until_ps(until_ps)
    {}

    int32_t  switch_id      = -1;
    int32_t  matching_index = -1;
    int32_t  peer           = -1; // rack on the other end of this rack's circuit; -1 = none
    uint8_t  state          = 0;  // CircuitState
    uint64_t until_ps       = 0;  // scheduled end of this state (absolute sim time)

    CircuitState circuitState() const { return static_cast<CircuitState>(state); }

    SST::Event* clone() override { return new CircuitEvent(*this); }

    void serialize_order(SST::Core::Serialization::serializer& ser) override
    {
        Event::serialize_order(ser);
        SST_SER(switch_id);
        SST_SER(matching_index);
        SST_SER(peer);
        SST_SER(state);
        SST_SER(until_ps);
    }
    ImplementSerializable(rotorsim::CircuitEvent);
};

// Everything that rides a circuit: probes, data (fluid chunk or packet), NDP control,
// RotorLB offer/accept.
class DataEvent : public SST::Event
{
public:
    // RLB_INDIRECT: first hop of two-hop traffic; vec[final dst] = bytes.
    // DATA with non-empty vec: second-hop delivery; vec[original src] = bytes.
    // RLB_REPORT / RLB_COMMIT: rack <-> RlbMaster control messages (Opera packet-mode RotorLB).
    // ROTOR_HOLD: controller -> switches and racks (StopRotor, D19): hold switch `via_rack` for one
    // dwell starting at `seq` (ps). RLB_COMMIT: `seq` = send-rate multiplier for a held circuit
    // (StopRotor held_boost; 0 = normal, 1/u of the NIC).
    enum Kind : uint8_t { PROBE = 0, DATA, HEADER, PULL, ACK, NACK, RLB_OFFER, RLB_ACCEPT, RLB_INDIRECT,
                          RLB_REPORT, RLB_COMMIT, ROTOR_HOLD };
    enum TClass : uint8_t { LOWLAT = 0, BULK = 1 };

    DataEvent() = default;

    uint8_t  kind       = PROBE;
    uint8_t  tclass     = BULK;
    uint64_t flow_id    = 0;
    int32_t  src_rack   = -1;
    int32_t  dst_rack   = -1;
    int32_t  via_rack   = -1; // intermediate rack for two-hop traffic; -1 = direct
    int32_t  src_host   = -1;
    int32_t  dst_host   = -1;
    double   bytes      = 0;  // fluid mode: fractional bytes for a whole slot; packet mode: size
    uint64_t seq        = 0;
    uint64_t created_ps = 0;
    uint16_t hops       = 0;
    std::vector<double> vec; // RLB_OFFER / RLB_ACCEPT per-destination-rack vectors
    // RLB_REPORT only: FIFO runs (local host, final host, nonlocal, flow id, packets).
    // Integer ids avoid loss of precision; adjacent same-flow runs may be coalesced.
    std::vector<int64_t> rlb_flow_runs;
    // Packet mode (Opera; design §7): source route chosen by the first ToR from the per-slice
    // route table (a list of rotor switches, i.e. uplinks), the slice it was chosen in, and the
    // next position in it. flow_bytes/flow_start_ps let the receiver detect flow completion.
    std::vector<int32_t> route;
    int32_t  slice          = -1;
    uint16_t route_pos      = 0;
    uint64_t flow_bytes     = 0;
    uint64_t flow_start_ps  = 0;
    // NDP (Opera Sec 4.2.1; opera-sim ndp.cpp): `seq` = byte offset of the packet's payload;
    // `payload` = payload bytes it carries (also kept by a trimmed HEADER); ACK/NACK carry a pull
    // when `pull` is set; PULLs are separate paced pull packets.
    uint32_t payload        = 0;
    uint8_t  pull           = 0;
    uint8_t  bounced        = 0; // NDP return-to-sender: trimmed header on its way back to the source
    int32_t  final_host     = -1; // Opera bulk (RotorLB): final destination; dst_host = this hop's host
    int32_t  orig_src_host  = -1; // Opera bulk: original source host (for FCT records)
    uint64_t deadline_ps    = 0;  // Opera bulk: end of the circuit this packet was committed to
    uint8_t  n_held         = 0;  // StopRotor: switches held when the first ToR routed this packet

    SST::Event* clone() override { return new DataEvent(*this); }

    void serialize_order(SST::Core::Serialization::serializer& ser) override
    {
        Event::serialize_order(ser);
        SST_SER(kind);
        SST_SER(tclass);
        SST_SER(flow_id);
        SST_SER(src_rack);
        SST_SER(dst_rack);
        SST_SER(via_rack);
        SST_SER(src_host);
        SST_SER(dst_host);
        SST_SER(bytes);
        SST_SER(seq);
        SST_SER(created_ps);
        SST_SER(hops);
        SST_SER(vec);
        SST_SER(rlb_flow_runs);
        SST_SER(route);
        SST_SER(slice);
        SST_SER(route_pos);
        SST_SER(flow_bytes);
        SST_SER(flow_start_ps);
        SST_SER(payload);
        SST_SER(pull);
        SST_SER(bounced);
        SST_SER(final_host);
        SST_SER(orig_src_host);
        SST_SER(deadline_ps);
        SST_SER(n_held);
    }
    ImplementSerializable(rotorsim::DataEvent);
};

// Rack-internal timer (self-link only; never crosses ranks, so the packet pointer is not serialized).
class TimerEvent : public SST::Event
{
public:
    enum Kind : uint8_t { PORT_FREE = 0, AT_TOR = 1, AT_HOST = 2, FLOW_START = 3, PACER = 4, RTO_SCAN = 5,
                          RLB_SLICE = 6, RLB_SEND = 7, TRACE_SLICE = 8 };
    TimerEvent() = default;
    TimerEvent(Kind kind, int port, DataEvent* pkt, int64_t flow = -1) :
        SST::Event(),
        kind(kind),
        port(port),
        pkt(pkt),
        flow(flow)
    {}
    uint8_t    kind = 0;
    int32_t    port = -1;
    DataEvent* pkt  = nullptr;
    int64_t    flow = -1;

    SST::Event* clone() override { return new TimerEvent(*this); }
    void        serialize_order(SST::Core::Serialization::serializer& ser) override
    {
        Event::serialize_order(ser);
        SST_SER(kind);
        SST_SER(port);
        SST_SER(flow);
    }
    ImplementSerializable(rotorsim::TimerEvent);
};

} // namespace rotorsim

#endif
