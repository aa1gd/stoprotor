// What a Rack exposes to its pluggable policies (design: docs/design/rotorsim.md §2, §5).
#ifndef ROTORSIM_RACKCONTEXT_H
#define ROTORSIM_RACKCONTEXT_H

#include "events.h"
#include "schedule.h"

#include <sst/core/output.h>

#include <cstdint>
#include <string>
#include <vector>

namespace rotorsim {

class RackContext
{
public:
    virtual ~RackContext() = default;

    virtual int             rackId() const   = 0;
    virtual const Schedule& schedule() const = 0;
    virtual uint64_t        nowPs() const    = 0;
    virtual SST::Output&    out()            = 0;
    virtual const std::string& outdir() const = 0; // "" = no file output

    // Trace (docs/trace-format.md). `body` = comma-separated JSON "key":value pairs; the
    // rack adds t_ps and its id. No-op unless the rack was configured with trace=1.
    virtual bool tracing() const                 = 0;
    virtual void trace(const std::string& body) = 0;

    // Fluid mode: bytes one circuit through switch `uplink` carries in one ACTIVE phase,
    // i.e. link_rate x (dwell - reconfig). (RotorLB.m's `linkcap`, in bytes.)
    virtual double circuitBytes(int uplink) const = 0;

    // Queues (bytes). L[dst]: locally sourced traffic waiting for dst (RotorNet Fig 5 "L").
    // N[src][dst]: two-hop traffic from src stored here on its way to dst ("N"; RotorLB.m
    // queues{c,2}).
    virtual std::vector<double>&              localQueue()    = 0;
    virtual std::vector<std::vector<double>>& nonLocalQueue() = 0;

    // Traffic sources add demand through this (counts injected bytes).
    virtual void enqueueLocal(int dst, double bytes) = 0;
    // Initial-state hook: two-hop data from `src` already stored here for `dst` (N[src][dst]).
    // Used to replay scenarios such as the RotorNet Fig 5 worked example (counts as injected).
    virtual void enqueueStored(int src, int dst, double bytes) = 0;

    // Send an event out of uplink `uplink` (counts transmitted data bytes).
    virtual void send(int uplink, DataEvent* ev) = 0;
};

} // namespace rotorsim

#endif
