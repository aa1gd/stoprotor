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
