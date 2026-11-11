// Pure data layer for the rotorsim step-through visualizer (no DOM).
// Input: a `rotorsim-trace` document (docs/trace-format.md). Every function here is a pure
// function of (trace, step index, ...), so stepping forward/back is deterministic by design.

export const FORMAT = "rotorsim-trace";
export const SUPPORTED_VERSIONS = [1];
export const KINDS = ["direct", "second_hop", "indirect"];
export const KIND_LABEL = {
  direct: "Direct (one hop)",
  second_hop: "Second hop (stored two-hop delivered)",
  indirect: "New indirect (first hop of two-hop)",
};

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
  };
}

/** Per-step series for the timeline charts. */
export function series(trace) {
  return trace.steps.map((st, i) => {
    const end = st.queues.end;
    return {
      index: i,
      throughput: st.throughput_active ?? 0,
      delivered: sum(st.delivered),
      local: sum(end.map((q) => sum(q.L))),
      twoHop: sum(end.map((q) => sum(q.N.map(sum)) + (q.H ? sum(q.H.map(sum)) : 0))),
    };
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
