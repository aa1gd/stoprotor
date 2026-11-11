// Pure data layer for the rotorsim step-through visualizer (no DOM).
// Input: a `rotorsim-trace` document (docs/trace-format.md). Every function here is a pure
// function of (trace, step index, ...), so stepping forward/back is deterministic by design.

export const FORMAT = "rotorsim-trace";
export const SUPPORTED_VERSIONS = [1];
export const KINDS = ["direct", "second_hop", "indirect"];
/** Opera packet traces add low-latency data, trimmed NDP headers, and control packets. */
export const PKT_KINDS = ["lowlat", "header", "ctrl", "direct", "second_hop", "indirect"];
export const KIND_LABEL = {
  direct: "Direct (one hop)",
  second_hop: "Second hop (stored two-hop delivered)",
  indirect: "New indirect (first hop of two-hop)",
  lowlat: "Low-latency data (NDP, expander path)",
  header: "Trimmed header (NDP: payload cut at a full queue)",
  ctrl: "Control (ACK / NACK / PULL)",
};
/** RotorLB packet size on the wire (opera-sim RlbModule: 1436 B payload + 64 B header). */
export const RLB_PKT_BYTES = 1500;

/** Throw a readable Error if `t` is not a trace this viewer can show. */
export function checkTrace(t) {
  if (!t || typeof t !== "object") throw new Error("not a JSON object");
  if (t.format !== FORMAT) throw new Error(`format is "${t.format}", expected "${FORMAT}"`);
  if (!SUPPORTED_VERSIONS.includes(t.version))
    throw new Error(`trace version ${t.version} not supported (viewer supports ${SUPPORTED_VERSIONS})`);
  for (const key of ["meta", "schedule", "steps"])
    if (!(key in t)) throw new Error(`missing "${key}"`);
  if (!t.steps.length) throw new Error("trace has no steps");
  return t;
}

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
/** Column sums of a [src][dst] matrix -> per-destination totals. */
export const colSums = (m) => (m && m.length ? m[0].map((_, j) => sum(m.map((row) => row[j]))) : []);

function snapshot(q, n) {
  const zeros = new Array(n).fill(0);
  const L = q ? q.L : zeros;
  const N = q ? colSums(q.N) : zeros;
  const H = q && q.H ? colSums(q.H) : zeros;
  return { rack: q ? q.rack : -1, L, N, H, totals: { L: sum(L), N: sum(N), H: sum(H) } };
}

/** Everything the UI needs for step k. */
export function stepView(trace, k) {
  const steps = trace.steps;
  const idx = Math.max(0, Math.min(steps.length - 1, k));
  const st = steps[idx];
  const n = trace.meta.n_racks;
  const circuits = [];
  for (const sw of st.switches)
    for (const [a, b] of sw.pairs) circuits.push({ switch: sw.id, a, b, state: sw.state });
  const byRack = (list) => {
    const out = new Array(n).fill(null);
    for (const q of list) out[q.rack] = q;
    return out.map((q) => snapshot(q, n));
  };
  const deliveredTotal = sum(st.delivered);
  return {
    index: idx,
    count: steps.length,
    cycle: st.cycle ?? Math.floor(idx / (trace.meta.n_m || 1)),
    slotInCycle: st.slot_in_cycle ?? idx % (trace.meta.n_m || 1),
    tStartNs: st.t_start_ns,
    tActiveEndNs: st.t_active_end_ns,
    tEndNs: st.t_end_ns,
    switches: st.switches,
    circuits,
    transfers: st.transfers,
    rlb: st.rlb || [],
    drops: st.drops || [],
    delivered: st.delivered,
    deliveredTotal,
    throughput: st.throughput_active ?? 0,
    queues: { start: byRack(st.queues.start), end: byRack(st.queues.end) },
    events: st.events || [],
    pktQueues: st.pkt_queues || null,
  };
}

// ---- Opera packet traces (PLAN 4.1 stage B) -------------------------------------------------
/** True for packet-mode traces (per-packet hops aggregated per slice). */
export const isPacket = (trace) => trace.meta.mode === "packet";
/** Transfer kinds this trace can contain, in drawing / legend order. */
export const kindsFor = (trace) => (isPacket(trace) ? PKT_KINDS : KINDS);

/** Per-class queues of one rack at the slice start or end: rows per destination rack with the
 *  NDP bytes not yet sent (`ll`) and RotorLB bytes waiting, local (`rl`) and stored two-hop
 *  (`rn`); plus the ToR port classes (`ports`: [{name, high, low, bulk}] in bytes). */
export function pktRack(view, rack, which) {
  if (!view.pktQueues) return null;
  const n = view.delivered.length, u = view.switches.length, z = () => new Array(n).fill(0);
  // racks with nothing queued are left out of the trace: read them as empty
  const snap = view.pktQueues[which].find((q) => q.rack === rack) ||
               { up: Array.from({ length: u }, () => [0, 0, 0]), nic: [0, 0, 0], down: [0, 0, 0], ll: z(), rl: z(), rn: z() };
  const rows = snap.ll.map((_, dst) => ({ dst, ll: snap.ll[dst], rl: snap.rl[dst] * RLB_PKT_BYTES,
                                          rn: snap.rn[dst] * RLB_PKT_BYTES }));
  const ports = snap.up.map((c, s) => ({ name: `uplink S${s}`, high: c[0], low: c[1], bulk: c[2] }));
  ports.push({ name: "host NICs", high: snap.nic[0], low: snap.nic[1], bulk: snap.nic[2] });
  ports.push({ name: "downlinks", high: snap.down[0], low: snap.down[1], bulk: snap.down[2] });
  return { rows, ports };
}

/** Totals over all racks of a packet snapshot list: { lowlat, bulk } bytes waiting at hosts plus
 *  queued in ToR ports (LOW + HIGH count as low-latency; BULK as bulk). */
export function pktTotals(snaps) {
  let lowlat = 0, bulk = 0;
  for (const q of snaps) {
    lowlat += sum(q.ll) + q.nic[0] + q.nic[1] + q.down[0] + q.down[1] + sum(q.up.map((c) => c[0] + c[1]));
    bulk += (sum(q.rl) + sum(q.rn)) * RLB_PKT_BYTES + q.nic[2] + q.down[2] + sum(q.up.map((c) => c[2]));
  }
  return { lowlat, bulk };
}

/** Flows for the FCT chart: every flow with fct_ns (null if not finished by `tNs`). */
export function fctPoints(trace, tNs) {
  return (trace.flows || []).map((f) => ({
    ...f, fct_ns: f.end_ns !== null && f.end_ns <= tNs ? f.end_ns - f.start_ns : null,
    started: f.start_ns <= tNs,
  }));
}

// ---- Opera (PLAN 4.1): slices, the expander, and the path tool ---------------------------
/** True for traces stepped by Opera topology slice rather than RotorNet slot. */
export const isSliceTrace = (trace) => trace.meta.step === "slice";
/** True when the trace has the schedule only (no traffic, queues, or transfers). */
export const isScheduleOnly = (trace) => trace.meta.mode === "schedule";
/** True for Opera traces (expander low-latency routing); otherwise RotorNet. */
export const isOpera = (trace) => trace.meta.network === "opera";
/** True when the viewer shows the connections panels (connectivity, path tool, routes table):
 *  every Opera trace, and RotorNet schedule-only traces. */
export const showsConnections = (trace) => isOpera(trace) || isScheduleOnly(trace);

/** The switch whose circuits go down at the end of this step (Opera: one per slice), or -1. */
export function reconfiguringSwitch(view) {
  const sw = view.switches.find((w) => w.state === "RECONFIGURING");
  return sw ? sw.id : -1;
}

/** Neighbours in this step's low-latency routing graph: the circuits of every switch that is
 *  not reconfiguring (Opera Sec 4.1), listed per rack in increasing switch id. With `all`, the
 *  reconfiguring switch's circuits count too (they are up until it goes down). */
export function sliceNeighbours(view, n, all = false) {
  const nbrs = Array.from({ length: n }, () => []);
  const sws = [...view.switches].sort((a, b) => a.id - b.id);
  for (const sw of sws) {
    if (sw.state === "RECONFIGURING" && !all) continue;
    for (const [a, b] of sw.pairs) { nbrs[a].push([sw.id, b]); nbrs[b].push([sw.id, a]); }
  }
  for (const list of nbrs) list.sort((x, y) => x[0] - y[0]);
  return nbrs;
}

/** Breadth-first search from `src` with the same tie-breaking as rotortools.opera.routes_bfs
 *  (frontier in discovery order, neighbours by increasing switch id). Returns prev[y] = [x, switch]. */
function bfs(nbrs, src) {
  const prev = new Array(nbrs.length).fill(undefined);
  prev[src] = null;
  let frontier = [src];
  while (frontier.length) {
    const next = [];
    for (const x of frontier)
      for (const [s, y] of nbrs[x])
        if (prev[y] === undefined) { prev[y] = [x, s]; next.push(y); }
    frontier = next;
  }
  return prev;
}

/** Shortest low-latency path src -> dst in this step: { racks: [src, ..., dst], hops: [switch per
 *  hop] }, or null if dst is unreachable. */
export function slicePath(view, n, src, dst) {
  const prev = bfs(sliceNeighbours(view, n), src);
  if (prev[dst] === undefined) return null;
  const racks = [dst], hops = [];
  for (let y = dst; prev[y] !== null; y = prev[y][0]) { hops.push(prev[y][1]); racks.push(prev[y][0]); }
  return { racks: racks.reverse(), hops: hops.reverse() };
}

/** Hop counts from every source in this step: { mean, max, hist: {hops: pairs} } over ordered pairs. */
export function pathLengths(view, n) {
  const nbrs = sliceNeighbours(view, n);
  const hist = {};
  let total = 0, count = 0, max = 0;
  for (let s = 0; s < n; s++) {
    const dist = new Array(n).fill(-1);
    dist[s] = 0;
    let frontier = [s];
    while (frontier.length) {
      const next = [];
      for (const x of frontier) for (const [, y] of nbrs[x]) if (dist[y] < 0) { dist[y] = dist[x] + 1; next.push(y); }
      frontier = next;
    }
    for (let d = 0; d < n; d++) {
      if (d === s) continue;
      const h = dist[d];
      hist[h] = (hist[h] || 0) + 1;
      if (h > 0) { total += h; count++; max = Math.max(max, h); }
    }
  }
  return { mean: count ? total / count : 0, max, hist };
}

/** Islands (connected components) of a graph given as neighbour lists: { island: rack -> island
 *  id, islands: [[racks]] ordered by smallest rack, unreachable: unordered pairs with no path }. */
function islandsOf(nbrs) {
  const n = nbrs.length, island = new Array(n).fill(-1), islands = [];
  for (let r = 0; r < n; r++) {
    if (island[r] >= 0) continue;
    const id = islands.length, members = [r];
    island[r] = id;
    for (let i = 0; i < members.length; i++)
      for (const [, y] of nbrs[members[i]]) if (island[y] < 0) { island[y] = id; members.push(y); }
    islands.push(members.sort((a, b) => a - b));
  }
  const unreachable = n * (n - 1) / 2 - islands.reduce((a, m) => a + m.length * (m.length - 1) / 2, 0);
  return { island, islands, unreachable };
}

/** Which rack pairs can reach each other in this step: islands of the low-latency graph
 *  (`lowlat`, without the reconfiguring switch) and of every circuit that is up (`all`). */
export function connectivity(view, n) {
  return { lowlat: islandsOf(sliceNeighbours(view, n)), all: islandsOf(sliceNeighbours(view, n, true)) };
}

/** Unordered rack pairs that no switch ever connects directly: they never get a direct circuit,
 *  so bulk traffic between them must relay. Read from the trace's full schedule (every matching
 *  of every switch), so a trace shorter than a cycle still answers for the whole cycle; traces
 *  without a schedule fall back to their first cycle of steps. */
export function neverDirect(trace) {
  const n = trace.meta.n_racks, seen = new Set();
  const add = (a, b) => { if (a >= 0 && b >= 0 && a !== b) seen.add(a < b ? a * n + b : b * n + a); };
  const sws = trace.schedule && trace.schedule.switches;
  if (sws && sws.length && sws.every((sw) => Array.isArray(sw.matchings)))
    for (const sw of sws) for (const m of sw.matchings) m.forEach((b, a) => add(a, b));
  else {
    const period = Math.min(trace.meta.n_m || trace.steps.length, trace.steps.length);
    for (const st of trace.steps.slice(0, period)) for (const sw of st.switches) for (const [a, b] of sw.pairs) add(a, b);
  }
  return n * (n - 1) / 2 - seen.size;
}

/** The next step (this one included) in which some switch directly connects a and b. Bulk can
 *  use a reconfiguring switch's circuit until it goes down, so every state counts. Beyond the
 *  last step the schedule repeats with period meta.n_m. Returns { step, switch, ahead } or null. */
export function nextDirect(trace, k, a, b) {
  const period = trace.meta.n_m || trace.steps.length;
  for (let j = k; j < k + period; j++) {
    for (const sw of switchesAt(trace, j))
      if (sw.pairs.some(([x, y]) => (x === a && y === b) || (x === b && y === a)))
        return { step: j, switch: sw.id, ahead: j - k };
  }
  return null;
}

/** Switches (id, pairs) in step j: from the trace when it has step j, otherwise from the schedule
 *  (switch s holds matching floor((t - offset) / dwell) mod M at the step's midpoint t), so traces
 *  shorter than a cycle still know every later circuit. */
export function switchesAt(trace, j) {
  if (j < trace.steps.length) return trace.steps[j].switches;
  const sws = trace.schedule && trace.schedule.switches;
  if (!sws || !sws.length || !sws.every((sw) => Array.isArray(sw.matchings) && sw.dwell_ns)) {
    const period = trace.meta.n_m || trace.steps.length;
    const st = trace.steps[j % period];
    return st ? st.switches : [];
  }
  const t = (j + 0.5) * trace.meta.slot_ns;
  return sws.map((sw, id) => {
    const M = sw.matchings.length;
    const m = ((Math.floor((t - (sw.offset_ns || 0)) / sw.dwell_ns) % M) + M) % M;
    return { id, pairs: sw.matchings[m].map((y, x) => [x, y]).filter(([x, y]) => y > x) };
  });
}

/** RotorNet two-hop delivery (RotorLB / Valiant load balancing, RotorNet Sec 5): send to a rack
 *  `via` on a circuit up in step k, which forwards on its own direct circuit to b in a *later*
 *  step (RotorLB never forwards in the step data arrived). Returns the earliest such delivery,
 *  { via, first: switch now, step, switch, ahead }, ties broken by the smallest `via`; or null. */
export function twoHop(trace, k, a, b) {
  const st = trace.steps[k];
  const firsts = new Map();                     // via -> first-hop switch (lowest id)
  for (const sw of [...st.switches].sort((x, y) => x.id - y.id))
    for (const [x, y] of sw.pairs) {
      const via = x === a ? y : y === a ? x : -1;
      if (via >= 0 && via !== b && !firsts.has(via)) firsts.set(via, sw.id);
    }
  let best = null;
  for (const via of [...firsts.keys()].sort((x, y) => x - y)) {
    const nd = nextDirect(trace, k + 1, via, b);
    if (nd && (!best || nd.ahead + 1 < best.ahead))
      best = { via, first: firsts.get(via), step: nd.step, switch: nd.switch, ahead: nd.ahead + 1 };
  }
  return best;
}

/** Number of circuits up in a step (all switches). */
export const circuitCount = (st) => st.switches.reduce((a, sw) => a + sw.pairs.length, 0);

/** Per-step series for the timeline charts. */
export function series(trace) {
  const slices = showsConnections(trace);
  return trace.steps.map((st, i) => {
    const end = st.queues.end;
    const out = {
      index: i,
      throughput: st.throughput_active ?? 0,
      delivered: sum(st.delivered),
      local: sum(end.map((q) => sum(q.L))),
      twoHop: sum(end.map((q) => sum(q.N.map(sum)) + (q.H ? sum(q.H.map(sum)) : 0))),
    };
    if (st.pkt_queues) {
      const t = pktTotals(st.pkt_queues.end);
      out.queuedLowlat = t.lowlat;
      out.queuedBulk = t.bulk;
    }
    if (slices) {
      const pl = pathLengths({ switches: st.switches }, trace.meta.n_racks);
      out.pathMean = pl.mean;
      out.pathMax = pl.max;
      const c = connectivity({ switches: st.switches }, trace.meta.n_racks);
      out.unreachable = c.lowlat.unreachable;
      out.unreachableAll = c.all.unreachable;
      out.islands = c.lowlat.islands.length;
      out.circuits = circuitCount(st);
    }
    return out;
  });
}

/** Rows (one per destination) for the selected rack's queue panel. */
export function rackRows(view, rack, which) {
  const q = view.queues[which][rack];
  return q.L.map((_, dst) => ({ dst, L: q.L[dst], N: q.N[dst], H: q.H[dst] }));
}

/** RotorLB control messages involving `rack`, grouped. */
export function rlbFor(view, rack) {
  const pick = (kind, dir) =>
    view.rlb.filter((m) => m.kind === kind && (dir === "out" ? m.from === rack : m.to === rack));
  return {
    offersOut: pick("offer", "out"),
    offersIn: pick("offer", "in"),
    acceptsOut: pick("accept", "out"),
    acceptsIn: pick("accept", "in"),
  };
}

/** Transfers that start or end at `rack`. */
export const transfersFor = (view, rack) => view.transfers.filter((t) => t.from === rack || t.to === rack);

/** Axis ticks at 1/2/2.5/5 x 10^k steps covering [0, max]; labels exact to the step. */
export function niceTicks(max, target = 4) {
  if (!(max > 0)) return { step: 1, top: 1, ticks: [0, 1], decimals: 0 };
  const raw = max / target;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw * (1 - 1e-9));
  const top = Math.ceil(max / step - 1e-9) * step;
  const ticks = [];
  for (let v = 0; v <= top + step * 1e-9; v += step) ticks.push(Number(v.toPrecision(12)));
  const decimals = Math.max(0, -Math.floor(Math.log10(step) + 1e-9) + (step / mag === 2.5 ? 1 : 0));
  return { step, top, ticks, decimals };
}

// ---- formatting --------------------------------------------------------------------------
export function fmtBytes(b) {
  const a = Math.abs(b);
  if (a === 0) return "0 B";
  if (a < 1e3) return `${b.toFixed(0)} B`;
  if (a < 1e6) return `${(b / 1e3).toFixed(1)} kB`;
  if (a < 1e9) return `${(b / 1e6).toFixed(2)} MB`;
  return `${(b / 1e9).toFixed(2)} GB`;
}
/** Bytes in circuit-slots (what one circuit carries in one slot). */
export const cs = (b, circuitBytes) => b / circuitBytes;
export const fmtCS = (b, circuitBytes) => `${cs(b, circuitBytes).toFixed(2)} cs`;
export const fmtUs = (ns) => `${(ns / 1000).toFixed(1)} µs`;
