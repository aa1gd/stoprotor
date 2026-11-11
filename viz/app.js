// rotorsim step-through visualizer (PLAN 2.1). Static ES module, no build step, no CDN.
// Data logic lives in model.js (pure, unit-tested); this file only renders and handles input.
import * as M from "./model.js";

const SVGNS = "http://www.w3.org/2000/svg";
const COLOR = { direct: "#2a78d6", second_hop: "#eb6834", indirect: "#1baf7a" };
const QCOLOR = { L: COLOR.direct, N: COLOR.second_hop, H: COLOR.indirect };
const QLABEL = {
  L: "L: local, waiting for a circuit",
  N: "N: stored two-hop, forwardable now",
  H: "H: two-hop arrived this slot (held)",
};

const $ = (id) => document.getElementById(id);
const state = { trace: null, series: null, k: 0, rack: 0, which: "start", timer: null, name: "",
                kinds: new Set(M.KINDS), focus: false, scenarios: [], scenario: null };

// ---------------------------------------------------------------------------------- helpers
function el(tag, attrs = {}, parent = null, text = null) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== null) e.textContent = text;
  if (parent) parent.appendChild(e);
  return e;
}
const clear = (node) => { while (node.firstChild) node.removeChild(node.firstChild); };
const circuitBytes = () => state.trace.meta.circuit_bytes;
const fmtB = (b) => `${M.fmtBytes(b)} (${M.fmtCS(b, circuitBytes())})`;

const tip = $("tooltip");
function showTip(evt, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  const pad = 14;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  const r = tip.getBoundingClientRect();
  if (x + r.width > innerWidth - 8) x = evt.clientX - r.width - pad;
  if (y + r.height > innerHeight - 8) y = evt.clientY - r.height - pad;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };
function hover(node, htmlFn) {
  node.addEventListener("mousemove", (e) => showTip(e, htmlFn()));
  node.addEventListener("mouseleave", hideTip);
}

function legend(container, items) {
  clear(container);
  for (const it of items) {
    const key = document.createElement("span");
    key.className = "key" + (it.off ? " off" : "");
    if (it.onClick) {
      key.setAttribute("role", "switch");
      key.setAttribute("aria-checked", String(!it.off));
      key.tabIndex = 0;
      key.title = "click to show/hide";
      key.addEventListener("click", it.onClick);
      key.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); it.onClick(); } });
    }
    const sw = document.createElement("span");
    if (it.line) {
      sw.className = "line";
      sw.style.borderTopStyle = it.dash ? "dashed" : "solid";
      sw.style.borderTopColor = it.color;
    } else {
      sw.className = "swatch";
      sw.style.background = it.color;
    }
    key.append(sw, document.createTextNode(it.label));
    container.appendChild(key);
  }
}

// ---------------------------------------------------------------------------------- loading
function showError(msg) {
  $("error").textContent = msg;
  $("error").hidden = !msg;
}

function setTrace(trace, name) {
  try {
    M.checkTrace(trace);
  } catch (e) {
    showError(`Cannot show "${name}": ${e.message}`);
    return;
  }
  showError("");
  stop();
  state.trace = trace;
  state.series = M.series(trace);
  state.name = name;
  const params = new URLSearchParams(location.search);
  state.k = Math.min(trace.steps.length - 1, Math.max(0, parseInt(params.get("step") || "0", 10) || 0));
  state.rack = Math.min(trace.meta.n_racks - 1, Math.max(0, parseInt(params.get("rack") || "0", 10) || 0));
  state.focus = params.get("focus") === "1";
  $("focus").checked = state.focus;
  if (params.get("kinds")) state.kinds = new Set(params.get("kinds").split(",").filter((k) => M.KINDS.includes(k)));
  if (params.get("which") === "end") { state.which = "end"; document.querySelector('input[value="end"]').checked = true; }
  $("trace-name").textContent = name;
  $("description").textContent = trace.meta.description || "";
  $("slider").max = String(trace.steps.length - 1);
  render();
}

async function loadUrl(url) {
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    state.scenario = state.scenarios.find((s) => `scenarios/${s.file}` === url) || null;
    const u = new URL(location.href);
    u.searchParams.set("trace", url);
    history.replaceState(null, "", u);
    setTrace(await r.json(), url.split("/").pop());
    renderGuide();
  } catch (e) {
    showError(`Could not load ${url}: ${e.message}. ` +
      `If you opened this page as a file, use "Open trace…" or serve it with scripts/dev.sh viz.`);
  }
}

$("file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try {
    state.scenario = null;
    setTrace(JSON.parse(await f.text()), f.name);
    renderGuide();
  } catch (err) {
    showError(`Cannot read ${f.name}: ${err.message}`);
  }
});

async function initScenarios() {
  const params = new URLSearchParams(location.search);
  let list = [];
  try {
    const r = await fetch("scenarios/index.json");
    if (r.ok) list = await r.json();
  } catch { /* file:// or no index: fine */ }
  const sel = $("scenario");
  state.scenarios = list;
  if (list.length) {
    sel.hidden = false;
    for (const s of list) {
      const o = document.createElement("option");
      o.value = s.file;
      o.textContent = s.title;
      sel.appendChild(o);
    }
    sel.addEventListener("change", () => {
      const u = new URL(location.href);
      for (const k of ["step", "rack", "focus", "kinds", "which"]) u.searchParams.delete(k);
      history.replaceState(null, "", u);
      loadUrl(`scenarios/${sel.value}`);
    });
  }
  const wanted = params.get("trace");
  if (wanted) {
    if (list.some((s) => `scenarios/${s.file}` === wanted)) sel.value = wanted.replace(/^scenarios\//, "");
    loadUrl(wanted);
  } else if (list.length) {
    loadUrl(`scenarios/${list[0].file}`);
  } else {
    showError('No trace loaded. Use "Open trace…" to pick a rotorsim-trace JSON file.');
  }
}

// ---------------------------------------------------------------------------------- guide
function renderGuide() {
  const g = state.scenario;
  $("guide").hidden = !g;
  if (!g) return;
  $("guide-title").textContent = g.title;
  $("guide-summary").textContent = g.summary;
  const ul = $("guide-watch");
  clear(ul);
  for (const w of g.watch) {
    const li = document.createElement("li");
    li.textContent = w;
    ul.appendChild(li);
  }
  const tour = $("guide-tour");
  clear(tour);
  $("guide-tour-text").textContent = g.tour.length ? "Tour: click a stop to jump there." : "";
  g.tour.forEach((stop, i) => {
    const b = document.createElement("button");
    b.textContent = `${i + 1}. ${stop.label}`;
    b.onclick = () => applyStop(stop, b);
    tour.appendChild(b);
  });
}

function applyStop(stop, button) {
  stopPlaying();
  state.rack = stop.rack ?? state.rack;
  state.focus = !!stop.focus;
  $("focus").checked = state.focus;
  state.kinds = new Set(stop.kinds || M.KINDS);
  state.which = stop.which || "start";
  document.querySelector(`input[name="which"][value="${state.which}"]`).checked = true;
  for (const b of $("guide-tour").children) b.classList.toggle("active", b === button);
  $("guide-tour-text").textContent = stop.text || "";
  go(stop.step ?? 0);
}

// ---------------------------------------------------------------------------------- controls
function go(k) {
  if (!state.trace) return;
  state.k = Math.max(0, Math.min(state.trace.steps.length - 1, k));
  render();
}
function stopPlaying() { stop(); }
function stop() {
  if (state.timer) clearInterval(state.timer);
  state.timer = null;
  $("play").textContent = "▶";
}
function play() {
  if (!state.trace) return;
  if (state.timer) return stop();
  if (state.k >= state.trace.steps.length - 1) state.k = -1;
  $("play").textContent = "⏸";
  const tick = () => {
    if (state.k >= state.trace.steps.length - 1) return stop();
    go(state.k + 1);
  };
  tick();
  state.timer = setInterval(tick, 1000 / parseFloat($("speed").value));
}
$("first").onclick = () => { stop(); go(0); };
$("prev").onclick = () => { stop(); go(state.k - 1); };
$("next").onclick = () => { stop(); go(state.k + 1); };
$("last").onclick = () => { stop(); go(Infinity); };
$("play").onclick = play;
$("speed").onchange = () => { if (state.timer) { stop(); play(); } };
$("slider").oninput = (e) => { stop(); go(parseInt(e.target.value, 10)); };
$("focus").onchange = (e) => { state.focus = e.target.checked; render(); };
for (const r of document.querySelectorAll('input[name="which"]'))
  r.onchange = (e) => { state.which = e.target.value; render(); };
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" && e.target.type !== "range") return;
  const keys = { ArrowLeft: () => go(state.k - 1), ArrowRight: () => go(state.k + 1),
                 Home: () => go(0), End: () => go(Infinity), " ": play };
  if (keys[e.key]) {
    e.preventDefault();
    if (e.key !== " ") stop();
    keys[e.key]();
  }
});

// ---------------------------------------------------------------------------------- render
function render() {
  const t = state.trace;
  const v = M.stepView(t, state.k);
  $("slider").value = String(v.index);
  const m = t.meta;
  $("clock").textContent =
    `slot ${v.index + 1}/${v.count} · cycle ${v.cycle + 1}, slot ${v.slotInCycle + 1} of ${m.n_m} · ` +
    `${M.fmtUs(v.tStartNs)}–${M.fmtUs(v.tEndNs)} · delivered ${M.fmtBytes(v.deliveredTotal)}`;
  $("net-sub").textContent = `${m.n_racks} racks · ${m.n_switches} rotor switches · bulk: ${m.bulk}`;
  const url = new URL(location.href);
  url.searchParams.set("step", v.index);
  url.searchParams.set("rack", state.rack);
  if (state.focus) url.searchParams.set("focus", "1"); else url.searchParams.delete("focus");
  if (state.kinds.size < M.KINDS.length) url.searchParams.set("kinds", [...state.kinds].join(","));
  else url.searchParams.delete("kinds");
  history.replaceState(null, "", url);
  renderNetwork(v);
  renderSwitches(v);
  renderRack(v);
  renderTimeline(v);
  renderTable(v);
}

function rackPos(r, n, radius = 245) {
  const a = -Math.PI / 2 + (2 * Math.PI * r) / n;
  return [radius * Math.cos(a), radius * Math.sin(a)];
}

function renderNetwork(v) {
  const svg = $("network");
  clear(svg);
  const n = state.trace.meta.n_racks;
  const nodeR = n > 12 ? 16 : 22;
  const defs = el("defs", {}, svg);
  for (const k of M.KINDS) {
    const mk = el("marker", { id: `arrow-${k}`, viewBox: "0 0 10 10", refX: "8.5", refY: "5",
      markerWidth: "9", markerHeight: "9", markerUnits: "userSpaceOnUse", orient: "auto-start-reverse" }, defs);
    el("path", { d: "M0,0 L10,5 L0,10 z", fill: COLOR[k] }, mk);
  }
  // circuits
  const gC = el("g", {}, svg);
  for (const c of v.circuits) {
    const [x1, y1] = rackPos(c.a, n), [x2, y2] = rackPos(c.b, n);
    const line = el("line", { x1, y1, x2, y2, class: "circuit" }, gC);
    const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const lab = el("text", { x: mx, y: my, class: "circuit-label" }, gC, `S${c.switch}`);
    const halo = el("rect", { x: mx - 11, y: my - 8, width: 22, height: 16, rx: 4, fill: "#fcfcfb" });
    gC.insertBefore(halo, lab);
    hover(line, () => `<b>Circuit</b> rack ${c.a} ↔ rack ${c.b}<br>rotor switch S${c.switch} (${c.state})`);
  }
  // transfers
  const gT = el("g", {}, svg);
  const cb = circuitBytes();
  for (const t of v.transfers) {
    if (!state.kinds.has(t.kind)) continue;
    const touches = t.from === state.rack || t.to === state.rack;
    if (state.focus && !touches) continue;
    const [ax, ay] = rackPos(t.from, n), [bx, by] = rackPos(t.to, n);
    const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len, nx = -uy, ny = ux;   // left normal of a->b
    const bend = 26 + 18 * M.KINDS.indexOf(t.kind);
    const sx = ax + ux * (nodeR + 3), sy = ay + uy * (nodeR + 3);
    const ex = bx - ux * (nodeR + 5), ey = by - uy * (nodeR + 5);
    const cx = (sx + ex) / 2 + nx * bend, cy = (sy + ey) / 2 + ny * bend;
    const d = `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`;
    const w = Math.max(1.5, Math.min(9, 1.5 + 5 * M.cs(t.bytes, cb)));
    el("path", { d, class: "transfer", stroke: COLOR[t.kind], "stroke-width": w,
                 "marker-end": `url(#arrow-${t.kind})`, opacity: 0.9 }, gT);
    const hit = el("path", { d, class: "hit" }, gT);
    hover(hit, () => transferTip(t));
  }
  // racks
  const gR = el("g", {}, svg);
  const q = v.queues[state.which];
  for (let r = 0; r < n; r++) {
    const [x, y] = rackPos(r, n);
    const g = el("g", { class: `rack-node${r === state.rack ? " selected" : ""}`, tabindex: 0,
                        role: "button", "aria-label": `rack ${r}` }, gR);
    el("circle", { cx: x, cy: y, r: nodeR }, g);
    el("text", { x, y }, g, String(r));
    g.addEventListener("click", () => { state.rack = r; render(); });
    g.addEventListener("keydown", (e) => { if (e.key === "Enter") { state.rack = r; render(); } });
    hover(g, () => {
      const s = q[r].totals;
      return `<b>Rack ${r}</b> (queues at slot ${state.which})<br>L ${fmtB(s.L)}<br>N ${fmtB(s.N)}` +
        (s.H ? `<br>H ${fmtB(s.H)}` : "") + `<br>delivered to it this slot: ${M.fmtBytes(v.delivered[r])}`;
    });
  }
  legend($("kind-legend"), M.KINDS.map((k) => ({
    color: COLOR[k], label: k.replace("_", " "), line: true, off: !state.kinds.has(k),
    onClick: () => { state.kinds.has(k) ? state.kinds.delete(k) : state.kinds.add(k); render(); },
  })));
}

function transferTip(t) {
  const cb = circuitBytes();
  let html = `<b>${M.KIND_LABEL[t.kind]}</b><br>rack ${t.from} → rack ${t.to} via switch S${t.switch}` +
    `<br>${fmtB(t.bytes)}`;
  if (t.kind === "second_hop") html += `<br>stored at rack ${t.from}; original source(s):`;
  if (t.kind === "indirect") html += `<br>rack ${t.to} will forward it next slot; final destination(s):`;
  if (t.parts) html += "<br>" + t.parts.map(([i, b]) => `&nbsp;&nbsp;rack ${i}: ${M.fmtCS(b, cb)}`).join("<br>");
  return html;
}

function renderSwitches(v) {
  const box = $("switches");
  clear(box);
  const nm = state.trace.meta.n_m;
  for (const sw of v.switches) {
    const row = document.createElement("div");
    row.className = "sw-row";
    const idle = sw.pairs.length === 0;
    row.innerHTML =
      `<span class="sw-id">S${sw.id}</span>` +
      `<span><span class="state ${idle ? "idle" : sw.state}">${idle ? "idle slot" : sw.state.toLowerCase()}</span> m${sw.matching + 1}/${nm}</span>` +
      `<span class="pairs">${idle ? "no circuits (padding)" : sw.pairs.map(([a, b]) => `${a}↔${b}`).join("  ")}</span>`;
    box.appendChild(row);
  }
}

function renderRack(v) {
  const r = state.rack;
  const cb = circuitBytes();
  $("rack-title").textContent = `Rack ${r} queues by destination (circuit-slots)`;
  legend($("queue-legend"), ["L", "N", "H"].map((k) => ({ color: QCOLOR[k], label: QLABEL[k] })));
  const rows = M.rackRows(v, r, state.which).filter((row) => row.dst !== r);
  const svg = $("rack-bars");
  clear(svg);
  const W = 440, H = 230, padL = 34, padB = 28, padT = 8;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const nt = M.niceTicks(Math.max(1, ...rows.flatMap((row) => [row.L, row.N, row.H].map((b) => M.cs(b, cb)))));
  const ymax = nt.top;
  const y = (val) => H - padB - (val / ymax) * (H - padB - padT);
  const ax = el("g", { class: "axis" }, svg);
  for (const val of nt.ticks) {
    el("line", { x1: padL, x2: W, y1: y(val), y2: y(val), stroke: "#ecebe6" }, ax);
    el("text", { x: padL - 4, y: y(val), "text-anchor": "end", "dominant-baseline": "central" }, ax, val.toFixed(nt.decimals));
  }
  const groupW = (W - padL) / rows.length;
  const barW = Math.min(16, (groupW - 8) / 3);
  rows.forEach((row, i) => {
    const gx = padL + i * groupW + (groupW - 3 * barW - 4) / 2;
    ["L", "N", "H"].forEach((key, j) => {
      const val = M.cs(row[key], cb);
      const x = gx + j * (barW + 2);
      const h = Math.max(0, y(0) - y(val));
      if (h > 0) {
        const bar = el("rect", { x, y: y(val), width: barW, height: h, rx: Math.min(3, h / 2), fill: QCOLOR[key] }, svg);
        hover(bar, () => `<b>Rack ${r} → destination ${row.dst}</b><br>${QLABEL[key]}<br>${fmtB(row[key])}`);
      }
    });
    el("text", { x: padL + i * groupW + groupW / 2, y: H - 10, "text-anchor": "middle", class: "axis" }, svg,
      `→${row.dst}`).setAttribute("font-size", "11");
  });
  renderRlb(v, r);
}

function renderRlb(v, r) {
  const box = $("rack-rlb");
  const cb = circuitBytes();
  const g = M.rlbFor(v, r);
  if (!v.rlb.length) {
    box.innerHTML = `<p class="muted">No RotorLB messages (bulk policy: ${state.trace.meta.bulk}).</p>`;
    return;
  }
  const peers = [...new Set([...g.offersOut, ...g.offersIn].map((m) => (m.from === r ? m.to : m.from)))].sort((a, b) => a - b);
  const s = (xs) => xs.reduce((a, b) => a + b, 0);
  const csx = (b) => M.cs(b, cb).toFixed(2);
  let html = `<table><thead><tr><th>RotorLB with peer</th><th>switch</th><th>it offers (cap)</th>` +
             `<th>we offer (cap)</th><th>we accept</th><th>it accepts</th></tr></thead><tbody>`;
  for (const p of peers) {
    const oin = g.offersIn.find((m) => m.from === p), oout = g.offersOut.find((m) => m.to === p);
    const aout = g.acceptsOut.find((m) => m.to === p), ain = g.acceptsIn.find((m) => m.from === p);
    html += `<tr><td>rack ${p}</td><td>S${(oin || oout).switch}</td>` +
      `<td>${oin ? `${csx(s(oin.L))} (${csx(oin.capacity)})` : "–"}</td>` +
      `<td>${oout ? `${csx(s(oout.L))} (${csx(oout.capacity)})` : "–"}</td>` +
      `<td>${aout ? csx(s(aout.alloc)) : "–"}</td><td>${ain ? csx(s(ain.alloc)) : "–"}</td></tr>`;
  }
  html += `</tbody></table><p class="muted">Offer = sender's local queue after phase 1 (and spare capacity on the circuit); ` +
          `accept = how much the receiver will relay for it. Units: circuit-slots.</p>`;
  box.innerHTML = html;
}

function lineChart(svg, values, opts) {
  clear(svg);
  const W = 560, H = 170, padL = 46, padR = 10, padT = 10, padB = 24;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const n = values[0].data.length;
  const nt = M.niceTicks(opts.ymax ?? Math.max(1e-9, ...values.flatMap((s) => s.data)));
  const ymax = nt.top;
  const x = (i) => padL + (n === 1 ? 0.5 : i / (n - 1)) * (W - padL - padR);
  const y = (val) => H - padB - (val / ymax) * (H - padT - padB);
  const ax = el("g", { class: "axis" }, svg);
  for (const val of nt.ticks) {
    el("line", { x1: padL, x2: W - padR, y1: y(val), y2: y(val), stroke: "#ecebe6" }, ax);
    el("text", { x: padL - 5, y: y(val), "text-anchor": "end", "dominant-baseline": "central" }, ax, opts.fmt(val, false, nt.decimals));
  }
  const tickEvery = Math.max(1, Math.ceil(n / 12));
  for (let i = 0; i < n; i += tickEvery)
    el("text", { x: x(i), y: H - 6, "text-anchor": "middle" }, ax, String(i + 1));
  el("line", { x1: x(state.k), x2: x(state.k), y1: padT, y2: H - padB, stroke: "#2b2b29", "stroke-width": 1, "stroke-dasharray": "3 3" }, svg);
  for (const s of values) {
    el("polyline", { points: s.data.map((d, i) => `${x(i)},${y(d)}`).join(" "), fill: "none", stroke: s.color, "stroke-width": 2 }, svg);
    s.data.forEach((d, i) => el("circle", { cx: x(i), cy: y(d), r: i === state.k ? 5 : 3, fill: i === state.k ? s.color : "#fff",
                                             stroke: s.color, "stroke-width": 2 }, svg));
  }
  // hit columns: hover shows all series at that slot; click jumps
  const colW = (W - padL - padR) / Math.max(1, n - 1);
  for (let i = 0; i < n; i++) {
    const hit = el("rect", { x: x(i) - colW / 2, y: padT, width: colW, height: H - padT - padB, fill: "transparent", style: "cursor:pointer" }, svg);
    hit.addEventListener("click", () => { stop(); go(i); });
    hover(hit, () => `<b>Slot ${i + 1}</b><br>` + values.map((s) => `${s.label}: ${opts.fmt(s.data[i], true)}`).join("<br>"));
  }
}

function renderTimeline() {
  const s = state.series;
  lineChart($("chart-thr"), [{ label: "throughput", color: COLOR.direct, data: s.map((p) => p.throughput) }],
    { ymax: 1, fmt: (v, tip, dec) => v.toFixed(tip ? 3 : dec) });
  legend($("queued-legend"), [
    { color: COLOR.direct, label: "local (L)", line: true },
    { color: COLOR.second_hop, label: "two-hop (N + H)", line: true },
  ]);
  lineChart($("chart-queued"), [
    { label: "local (L)", color: COLOR.direct, data: s.map((p) => p.local) },
    { label: "two-hop (N + H)", color: COLOR.second_hop, data: s.map((p) => p.twoHop) },
  ], { fmt: (v) => M.fmtBytes(v) });
}

function renderTable(v) {
  const body = $("transfers").querySelector("tbody");
  clear(body);
  const cb = circuitBytes();
  if (!v.transfers.length) {
    body.innerHTML = `<tr><td colspan="7" class="muted">No transfers this slot.</td></tr>`;
    return;
  }
  for (const t of v.transfers) {
    const tr = document.createElement("tr");
    const parts = t.parts ? t.parts.map(([i, b]) => `${t.kind === "second_hop" ? "src" : "dst"} ${i}: ${M.cs(b, cb).toFixed(2)}`).join(", ") : "";
    tr.innerHTML =
      `<td><span class="kind"><span class="swatch" style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${COLOR[t.kind]}"></span>${t.kind.replace("_", " ")}</span></td>` +
      `<td>S${t.switch}</td><td>${t.from} → ${t.to}</td><td>${t.via ?? ""}</td>` +
      `<td class="num">${M.fmtBytes(t.bytes)}</td><td class="num">${M.cs(t.bytes, cb).toFixed(3)}</td><td>${parts}</td>`;
    body.appendChild(tr);
  }
}

initScenarios();
