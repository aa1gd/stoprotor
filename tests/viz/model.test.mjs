// PLAN 2.1 acceptance: stepping is deterministic and every number the viewer shows comes
// straight from trace.json. Run in the container: node --test tests/viz/
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import * as M from "../../viz/model.js";

const root = new URL("../../viz/scenarios/", import.meta.url).pathname;
const traces = [];
(function walk(d) {
  for (const f of readdirSync(d)) {
    const p = join(d, f);
    if (statSync(p).isDirectory()) walk(p);
    else if (f.endsWith(".trace.json")) traces.push(p);
  }
})(root);

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const close = (a, b, msg) => assert.ok(Math.abs(a - b) <= 1e-6 * Math.max(1, Math.abs(b)), `${msg}: ${a} vs ${b}`);

test("there is at least one scenario trace", () => assert.ok(traces.length > 0));

for (const path of traces) {
  const trace = JSON.parse(readFileSync(path, "utf8"));
  const name = path.slice(root.length);

  test(`${name}: accepted by checkTrace; wrong format/version rejected`, () => {
    M.checkTrace(trace);
    assert.throws(() => M.checkTrace({ ...trace, format: "x" }), /format/);
    assert.throws(() => M.checkTrace({ ...trace, version: 99 }), /version/);
  });

  test(`${name}: stepping forward then back gives identical views (deterministic)`, () => {
    const n = trace.steps.length;
    const forward = [], backward = [];
    for (let k = 0; k < n; k++) forward[k] = JSON.stringify(M.stepView(trace, k));
    for (let k = n - 1; k >= 0; k--) backward[k] = JSON.stringify(M.stepView(trace, k));
    // random jumps too (slider / timeline clicks)
    for (let i = 0; i < 50; i++) {
      const k = (i * 7919) % n;
      assert.equal(JSON.stringify(M.stepView(trace, k)), forward[k]);
    }
    assert.deepEqual(backward, forward);
    assert.equal(M.stepView(trace, -5).index, 0);       // clamped
    assert.equal(M.stepView(trace, n + 9).index, n - 1);
  });

  test(`${name}: displayed numbers equal trace.json`, () => {
    const s = M.series(trace);
    trace.steps.forEach((st, k) => {
      const v = M.stepView(trace, k);
      close(v.deliveredTotal, sum(st.delivered), `slot ${k} delivered`);
      close(v.throughput, st.throughput_active, `slot ${k} throughput`);
      assert.equal(v.circuits.length, sum(st.switches.map((w) => w.pairs.length)));
      assert.equal(v.transfers.length, st.transfers.length);
      for (const which of ["start", "end"]) {
        for (const q of st.queues[which]) {
          const shown = v.queues[which][q.rack];
          close(shown.totals.L, sum(q.L), `slot ${k} rack ${q.rack} ${which} L`);
          close(shown.totals.N, sum(q.N.map(sum)), `slot ${k} rack ${q.rack} ${which} N`);
          close(shown.totals.H, q.H ? sum(q.H.map(sum)) : 0, `slot ${k} rack ${q.rack} ${which} H`);
          const rows = M.rackRows(v, q.rack, which);
          rows.forEach((row) => {
            close(row.L, q.L[row.dst], "row L");
            close(row.N, sum(q.N.map((r) => r[row.dst])), "row N");
          });
        }
      }
      for (let r = 0; r < trace.meta.n_racks; r++) {
        const g = M.rlbFor(v, r);
        assert.equal(g.offersOut.length, st.rlb.filter((m) => m.kind === "offer" && m.from === r).length);
        assert.equal(g.acceptsIn.length, st.rlb.filter((m) => m.kind === "accept" && m.to === r).length);
      }
      close(s[k].throughput, st.throughput_active, "series throughput");
      close(s[k].local, sum(st.queues.end.map((q) => sum(q.L))), "series local");
    });
  });
}

test("niceTicks: exact, readable axis labels", () => {
  const t = M.niceTicks(1.0);
  assert.deepEqual(t.ticks, [0, 0.25, 0.5, 0.75, 1]);
  assert.equal(t.decimals, 2);                       // 0.25 must not print as "0.3"
  assert.deepEqual(M.niceTicks(4.5).ticks, [0, 2, 4, 6].filter((v) => v <= M.niceTicks(4.5).top));
  assert.ok(M.niceTicks(4.5).top >= 4.5);
  for (const m of [0.07, 0.9, 1, 1.2, 3.3, 17, 980, 1.95e6]) {
    const n = M.niceTicks(m);
    assert.ok(n.top >= m && n.ticks.length <= 7 && n.ticks.length >= 2, `max ${m}`);
    for (const v of n.ticks) assert.equal(Number(v.toFixed(n.decimals)), v, `label exact for ${v}`);
  }
});

test("formatting helpers", () => {
  assert.equal(M.fmtBytes(0), "0 B");
  assert.equal(M.fmtBytes(112500), "112.5 kB");
  assert.equal(M.fmtBytes(2.25e6), "2.25 MB");
  assert.equal(M.fmtCS(56250, 112500), "0.50 cs");
  assert.equal(M.fmtUs(100000), "100.0 µs");
});

// PLAN 4.1: Opera slice traces. The path tool must agree with the routes the simulator uses
// (rotortools.opera.routes_bfs, embedded in small traces), and avoid the reconfiguring switch.
for (const path of traces) {
  const trace = JSON.parse(readFileSync(path, "utf8"));
  if (!M.isSliceTrace(trace)) continue;
  const name = path.slice(root.length);
  const n = trace.meta.n_racks, u = trace.meta.n_switches;

  test(`${name}: exactly one switch reconfigures per slice, in offset order`, () => {
    trace.steps.forEach((st, k) => {
      const v = M.stepView(trace, k);
      assert.equal(st.switches.filter((w) => w.state === "RECONFIGURING").length, 1, `slice ${k}`);
      assert.equal(M.reconfiguringSwitch(v), (st.slot_in_cycle + 1) % u, `slice ${k}`);
    });
  });

  test(`${name}: path tool = simulator routes; every hop is an up circuit of a non-reconfiguring switch`, () => {
    let checked = 0;
    trace.steps.forEach((st, k) => {
      const v = M.stepView(trace, k);
      const skip = M.reconfiguringSwitch(v);
      const want = new Map((st.routes || []).map((r) => [`${r.src},${r.dst}`, r.hops]));
      const pairs = n <= 16 ? [...Array(n * n).keys()].map((i) => [Math.floor(i / n), i % n])
                            : [[0, n - 1], [1, Math.floor(n / 2)], [n - 1, 3]];
      for (const [a, b] of pairs) {
        if (a === b) continue;
        const p = M.slicePath(v, n, a, b);
        const conn = M.connectivity(v, n).lowlat;
        if (conn.island[a] !== conn.island[b]) {           // split slice: no path, and no route
          assert.equal(p, null, `slice ${k}: ${a}->${b} has no path`);
          if (n <= 16) assert.equal(want.has(`${a},${b}`), false, `slice ${k}: no route ${a}->${b}`);
          continue;
        }
        assert.ok(p, `slice ${k}: ${a}->${b} reachable`);
        assert.equal(p.racks[0], a); assert.equal(p.racks.at(-1), b);
        assert.equal(p.hops.length, p.racks.length - 1);
        p.hops.forEach((s, i) => {
          assert.notEqual(s, skip, `slice ${k}: ${a}->${b} uses the reconfiguring switch`);
          const sw = st.switches.find((w) => w.id === s);
          const [x, y] = [p.racks[i], p.racks[i + 1]];
          assert.ok(sw.pairs.some(([c, d]) => (c === x && d === y) || (c === y && d === x)), `slice ${k}: hop ${x}-${y} on S${s}`);
        });
        if (want.size) { assert.deepEqual(p.hops, want.get(`${a},${b}`), `slice ${k}: ${a}->${b}`); checked++; }
      }
    });
    if (n <= 16) assert.equal(checked, sum(trace.steps.map((st) => st.routes.length)), "all routes compared");
    if (n <= 16) assert.equal(checked + 2 * sum(M.series(trace).map((p) => p.unreachable)),
                              trace.steps.length * n * (n - 1), "every ordered pair: a route or no path");
  });

  test(`${name}: nextDirect finds the first slice with a direct circuit, within one cycle`, () => {
    const period = trace.meta.n_m;
    const linked = (st, a, b) => st.switches.find((w) => w.pairs.some(([x, y]) => (x === a && y === b) || (x === b && y === a)));
    for (const [a, b] of [[0, 1], [0, n - 1], [2, 5 % n], [n - 1, 1]]) {
      if (a === b) continue;
      for (const k of [0, Math.floor(trace.steps.length / 2), trace.steps.length - 1]) {
        const r = M.nextDirect(trace, k, a, b);
        assert.ok(r && r.ahead < period, `${a}-${b} from slice ${k}`);
        const at = (j) => ({ switches: M.switchesAt(trace, j) });   // trace step, or schedule beyond it
        assert.equal(linked(at(r.step), a, b).id, r.switch);
        for (let j = k; j < r.step; j++) assert.equal(linked(at(j), a, b), undefined);
      }
    }
  });

  test(`${name}: connectivity: islands partition the racks; the reconfiguring switch only adds links`, () => {
    trace.steps.forEach((st, k) => {
      const c = M.connectivity(M.stepView(trace, k), n);
      for (const g of [c.lowlat, c.all]) {
        assert.deepEqual(g.islands.flat().sort((x, y) => x - y), [...Array(n).keys()], `slice ${k}`);
        g.islands.forEach((m, i) => m.forEach((r) => assert.equal(g.island[r], i)));
        assert.equal(g.unreachable, n * (n - 1) / 2 - sum(g.islands.map((m) => m.length * (m.length - 1) / 2)));
      }
      assert.ok(c.all.unreachable <= c.lowlat.unreachable, `slice ${k}`);
      if (st.routes) assert.equal(st.routes.length, n * (n - 1) - 2 * c.lowlat.unreachable, `slice ${k}: routes`);
    });
    assert.equal(M.neverDirect(trace), 0, "Opera: every pair gets a direct circuit once per cycle");
  });

  test(`${name}: path-length series matches the routes`, () => {
    const s = M.series(trace);
    trace.steps.forEach((st, k) => {
      if (!st.routes) return;
      const lens = st.routes.map((r) => r.hops.length);
      close(s[k].pathMean, sum(lens) / lens.length, `slice ${k} mean`);
      assert.equal(s[k].pathMax, Math.max(...lens));
    });
  });
}

// Scenario claims: A and B are connected in every slice; C splits in exactly one slice per cycle
// into two islands that only the reconfiguring switch bridges.
test("Opera connectivity per scenario", () => {
  const load = (f) => JSON.parse(readFileSync(root + "opera/" + f, "utf8"));
  for (const f of ["1-slices-8racks.trace.json", "2-authors-108racks.trace.json"])
    assert.ok(M.series(load(f)).every((p) => p.unreachable === 0 && p.islands === 1), f);
  const c = load("3-split-8racks.trace.json"), s = M.series(c);
  const split = s.filter((p) => p.unreachable > 0);
  assert.equal(split.length, c.meta.cycles, "one split slice per cycle");
  for (const p of split) {
    assert.equal(p.islands, 2);
    assert.equal(p.unreachable, 16);
    assert.equal(p.unreachableAll, 0, "the reconfiguring switch bridges the islands");
  }
});

test("connectivity of a hand-made split: two islands, and a switch that never connects a pair", () => {
  // 4 racks; S0 pairs {0,1},{2,3}; S1 (reconfiguring) pairs {0,2},{1,3}: lowlat islands {0,1} {2,3}
  const st = (k) => ({ index: k, cycle: 0, slot_in_cycle: k, t_start_ns: k, t_active_end_ns: k + 1, t_end_ns: k + 1,
    switches: [{ id: 0, state: "ACTIVE", matching: 0, pairs: [[0, 1], [2, 3]] },
               { id: 1, state: "RECONFIGURING", matching: 0, pairs: [[0, 2], [1, 3]] }],
    transfers: [], rlb: [], drops: [], queues: { start: [], end: [] }, delivered: [0, 0, 0, 0], throughput_active: 0 });
  const trace = { meta: { n_racks: 4, n_switches: 2, n_m: 1, step: "slice", mode: "schedule" }, steps: [st(0)] };
  const c = M.connectivity(M.stepView(trace, 0), 4);
  assert.deepEqual(c.lowlat.islands, [[0, 1], [2, 3]]);
  assert.equal(c.lowlat.unreachable, 4);
  assert.deepEqual(c.all.islands, [[0, 1, 2, 3]]);
  assert.equal(M.slicePath(M.stepView(trace, 0), 4, 0, 3), null);
  assert.equal(M.neverDirect(trace), 2, "0-3 and 1-2 are never directly connected");
});

// RotorNet connections view (schedule-only RotorNet traces): direct circuits and RotorLB's
// earliest two-hop route (rotortools.scenarios._rn_two_hop is the Python twin).
for (const f of ["7-connections-8racks.trace.json", "8-connections-crossover16.trace.json"]) {
  const trace = JSON.parse(readFileSync(root + "rotornet/" + f, "utf8"));
  const n = trace.meta.n_racks;
  const linked = (st, a, b) => st.switches.some((w) => w.pairs.some(([x, y]) => (x === a && y === b) || (x === b && y === a)));
  const at = (j) => trace.steps[j % trace.meta.n_m];

  test(`${f}: schedule-only RotorNet shows connections; every pair gets a direct circuit per cycle`, () => {
    assert.ok(M.isScheduleOnly(trace) && !M.isOpera(trace) && M.showsConnections(trace) && !M.isSliceTrace(trace));
    assert.equal(M.neverDirect(trace), 0);
    M.series(trace).forEach((p, k) => assert.equal(p.circuits, sum(trace.steps[k].switches.map((w) => w.pairs.length))));
  });

  test(`${f}: twoHop = brute-force earliest (first hop now, second hop strictly later)`, () => {
    for (let k = 0; k < trace.steps.length; k++)
      for (let a = 0; a < n; a++)
        for (let b = 0; b < n; b++) {
          if (a === b) continue;
          const th = M.twoHop(trace, k, a, b);
          let best = Infinity, bestVia = -1;
          for (let via = 0; via < n; via++) {
            if (via === a || via === b || !linked(trace.steps[k], a, via)) continue;
            for (let j = k + 1; j < k + 1 + trace.meta.n_m; j++)
              if (linked(at(j), via, b)) { if (j - k < best) { best = j - k; bestVia = via; } break; }
          }
          assert.ok(th, `slot ${k}: ${a}->${b}`);
          assert.equal(th.ahead, best, `slot ${k}: ${a}->${b}`);
          assert.equal(th.via, bestVia, `slot ${k}: ${a}->${b} tie-break`);
          assert.ok(linked(trace.steps[k], a, th.via) && linked(at(th.step), th.via, th.dst ?? b));
        }
  });
}

test("RotorNet traffic traces keep the traffic view (no connections panels)", () => {
  const t = JSON.parse(readFileSync(root + "rotornet/1-uniform.trace.json", "utf8"));
  assert.ok(!M.showsConnections(t) && !M.isScheduleOnly(t));
});

// PLAN 4.1 stage B: Opera packet traces. The panels show exactly what the trace holds.
{
  const t = JSON.parse(readFileSync(root + "opera/4-packets-8racks.trace.json", "utf8"));
  const n = t.meta.n_racks;

  test("packet trace: kinds, flags, and every step views deterministically", () => {
    assert.ok(M.isPacket(t) && M.isOpera(t) && M.showsConnections(t) && M.isSliceTrace(t));
    assert.deepEqual(M.kindsFor(t), M.PKT_KINDS);
    for (const k of [0, 5, t.steps.length - 1, 5, 0]) {
      const v = M.stepView(t, k);
      assert.deepEqual(v.events, t.steps[k].events);
      assert.equal(v.transfers, t.steps[k].transfers);
      assert.ok(v.transfers.every((x) => M.PKT_KINDS.includes(x.kind)));
    }
  });

  test("packet trace: rack panel rows and port table equal the snapshot", () => {
    for (const k of [0, 1, 10, t.steps.length - 1])
      for (const which of ["start", "end"])
        for (let r = 0; r < n; r++) {
          const z = new Array(n).fill(0);
          const snap = t.steps[k].pkt_queues[which].find((q) => q.rack === r) ||
            { up: Array.from({ length: t.meta.n_switches }, () => [0, 0, 0]), nic: [0, 0, 0], down: [0, 0, 0], ll: z, rl: z, rn: z };
          const pr = M.pktRack(M.stepView(t, k), r, which);
          pr.rows.forEach((row, d) => {
            assert.equal(row.ll, snap.ll[d]);
            assert.equal(row.rl, snap.rl[d] * M.RLB_PKT_BYTES);
            assert.equal(row.rn, snap.rn[d] * M.RLB_PKT_BYTES);
          });
          snap.up.forEach((c, s) => assert.deepEqual([pr.ports[s].high, pr.ports[s].low, pr.ports[s].bulk], c));
          assert.deepEqual([pr.ports.at(-2).high, pr.ports.at(-2).low, pr.ports.at(-2).bulk], snap.nic);
        }
  });

  test("packet trace: queued series = totals of the end snapshots; all low-latency drains", () => {
    const s = M.series(t);
    t.steps.forEach((st, k) => {
      const tot = M.pktTotals(st.pkt_queues.end);
      assert.equal(s[k].queuedLowlat, tot.lowlat);
      assert.equal(s[k].queuedBulk, tot.bulk);
    });
    assert.equal(s.at(-1).queuedLowlat, 0);
    assert.ok(s.at(-1).queuedBulk > 0, "the 20 MB bulk flow is still running");
  });

  test("packet trace: the FCT chart reveals each flow at its completion, never before", () => {
    let prev = 0;
    for (const st of t.steps) {
      const pts = M.fctPoints(t, st.t_end_ns);
      const done = pts.filter((p) => p.fct_ns !== null);
      assert.ok(done.length >= prev);
      prev = done.length;
      for (const p of done) {
        assert.ok(p.end_ns <= st.t_end_ns);
        assert.equal(p.fct_ns, p.end_ns - p.start_ns);
      }
      const doneHere = st.events.filter((e) => e.type === "done").map((e) => e.flow);
      for (const id of doneHere) assert.ok(done.some((p) => p.id === id), `flow ${id} shown when done`);
    }
    const cls = Object.fromEntries(t.flows.map((f) => [f.id, `${f.class}/${f.by}`]));
    assert.ok(Object.values(cls).includes("bulk/size") && Object.values(cls).includes("bulk/tag"));
    for (const f of t.flows.filter((x) => x.by === "size"))    // the 15 MB classifier (Opera Sec 4.2)
      assert.equal(f.class, f.bytes >= t.meta.lowlat_cutoff ? "bulk" : "lowlat", `flow ${f.id}`);
  });
}

// PLAN 4.2: a trace shorter than a cycle (Opera H: 16 of 108 slices) still answers "never direct"
// for the whole cycle, and its last slice keeps its end-of-slice queue snapshot.
test("Opera H: never-direct uses the full schedule; the last slice has its end snapshot", () => {
  const t = JSON.parse(readFileSync(root + "opera/8-authors-108racks-packets.trace.json", "utf8"));
  assert.ok(t.steps.length < t.meta.n_m);
  assert.equal(M.neverDirect(t), 0);
  const s = M.series(t);
  assert.ok(s.at(-1).queuedBulk > 0, "the 20 MB flow is still queued at the end");
  assert.ok(t.steps.at(-1).pkt_queues.end.length > 0);
});

test("switchesAt: the schedule reproduces every traced step (so it can stand in beyond the trace)", () => {
  for (const f of ["opera/1-slices-8racks.trace.json", "opera/2-authors-108racks.trace.json",
                   "rotornet/8-connections-crossover16.trace.json"]) {
    const t = JSON.parse(readFileSync(root + f, "utf8"));
    const short = { ...t, steps: t.steps.slice(0, 1) };          // force the schedule path
    t.steps.forEach((st, j) => {
      const want = st.switches.map((w) => JSON.stringify([w.id, w.pairs])).sort();
      const got = M.switchesAt(short, j).map((w) => JSON.stringify([w.id, w.pairs])).sort();
      if (j > 0) assert.deepEqual(got, want, `${f} step ${j}`);
    });
  }
});
