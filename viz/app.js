// rotorsim step-through visualizer (PLAN 2.1). Static ES module, no build step, no CDN.
// Data logic lives in model.js (pure, unit-tested); this file only renders and handles input.
import * as M from "./model.js";

const SVGNS = "http://www.w3.org/2000/svg";
// Bulk keeps the validated categorical slots 1-3. Low-latency traffic is drawn in ink (not a 4th
// hue: none passes the palette validator next to slots 1-3), headers dashed, control thin gray.
const COLOR = { direct: "#2a78d6", second_hop: "#eb6834", indirect: "#1baf7a",
                lowlat: "#2b2b29", header: "#2b2b29", ctrl: "#8a8a86" };
const KIND_DASH = { header: "5 4", ctrl: "2 3" };
const ARROW_LEN = 11;            // arrowhead length and width in px (fixed, independent of line width)
const CRITICAL = "#d03b3b";   // dataviz status 'critical': always with an icon and a label
const GOOD = "#0ca30c";       // dataviz status 'good'
const PATH = "#6250d6";      // Opera path tool (categorical slot 7: unused by transfer kinds)
const QCOLOR = { L: COLOR.direct, N: COLOR.second_hop, H: COLOR.indirect };
const QLABEL = {
  L: "L: local, waiting for a circuit",
  N: "N: stored two-hop, forwardable now",
  H: "H: two-hop arrived this slot (held)",
};

const $ = (id) => document.getElementById(id);
const state = { trace: null, series: null, k: 0, rack: 0, dst: 1, which: "start", timer: null, name: "",
                kinds: new Set(M.KINDS), focus: false, traffic: true, scenarios: [], scenario: null };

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
const unit = () => (M.isSliceTrace(state.trace) ? "slice" : "slot");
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

/** A filled arrowhead whose base sits at the end of the line, so the line never shows through
 *  its tip; the line is drawn ARROW_LEN short of the target to leave room for it. */
function arrowMarker(defs, id, fill) {
  const mk = el("marker", { id, viewBox: "0 0 10 10", refX: "0.5", refY: "5", markerWidth: ARROW_LEN,
    markerHeight: ARROW_LEN, markerUnits: "userSpaceOnUse", orient: "auto-start-reverse" }, defs);
  el("path", { d: "M0,0 L10,5 L0,10 z", fill }, mk);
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
    if (it.ring) {
      sw.className = "ring";
      sw.style.borderColor = it.color;
      if (it.dash) sw.style.borderStyle = "dashed";
      if (it.fill) sw.style.background = it.fill;
    } else if (it.line) {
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
  const nR = trace.meta.n_racks;
  state.dst = Math.min(nR - 1, Math.max(0, parseInt(params.get("dst") ?? String(nR - 1), 10) || 0));
  if (state.dst === state.rack) state.dst = (state.rack + 1) % nR;
  const slices = M.isSliceTrace(trace), schedOnly = M.isScheduleOnly(trace);
  const opera = M.isOpera(trace), conns = M.showsConnections(trace);
  $("path-panel").hidden = !conns;
  $("conn-panel").hidden = !conns;
  $("fig-conn").hidden = !conns;
  $("traffic-label").hidden = schedOnly;
  state.neverDirect = conns ? M.neverDirect(trace) : 0;
  state.anySplit = opera && state.series.some((p) => p.unreachable > 0);
  $("path-title").innerHTML = opera ? `Path tool <span class="muted">(Opera low-latency routing)</span>`
    : `Path tool <span class="muted">(RotorNet: direct, or two-hop via RotorLB)</span>`;
  $("rack-panel").hidden = schedOnly;
  $("fig-queued").hidden = schedOnly;
  $("kind-legend").hidden = schedOnly;
  $("focus-label").hidden = schedOnly;
  $("net-legend").hidden = !conns;
  if (conns && !opera) {
    legend($("net-legend"), [
      { color: "#c4c3bb", label: "circuit (label = rotor switch)", line: true },
      { color: PATH, label: "direct circuit, or first hop, now", line: true },
      { color: PATH, label: "second hop, on a later slot's direct circuit", line: true, dash: true },
      { color: "#2a78d6", fill: "#ecebfb", label: "source rack", ring: true },
      { color: PATH, fill: "#ecebfb", label: "destination rack", ring: true },
      { color: "#5b5b57", fill: "#ecebfb", label: "intermediate rack", ring: true },
    ]);
  } else if (conns) {
    legend($("net-legend"), [
      { color: "#c4c3bb", label: "circuit (label = rotor switch)", line: true },
      { color: "#c98500", label: "reconfigures at end of slice; paths avoid it", line: true, dash: true },
      { color: PATH, label: "low-latency path (label = hop: switch)", line: true },
      { color: "#2a78d6", fill: "#ecebfb", label: "source rack", ring: true },
      { color: PATH, fill: "#ecebfb", label: "destination rack", ring: true },
      { color: "#5b5b57", fill: "#ecebfb", label: "relay rack", ring: true },
      ...(state.anySplit ? [{ color: CRITICAL, fill: "#f0efec", label: "✕ no path from source this slice", ring: true, dash: true }] : []),
    ]);
  }
  const u = slices ? "slice" : "slot";
  $("net-hint").textContent = conns
    ? "Click a rack to make it the path source; shift-click a rack to make it the destination." +
      (opera ? "" : " All rotor switches reconfigure together at the end of each slot (RotorNet Fig 3).") +
      (M.isPacket(trace) ? " Arrow width ∝ bytes; hover an arrow or a ✕ badge for flows and counts. The purple path overlay appears when traffic is hidden." : "")
    : "Click a rack to inspect it. Arrow width ∝ bytes. Gray chords = circuits up this slot (label = rotor switch).";
  for (const o of $("speed").options) o.textContent = `${o.value} ${u}${o.value === "1" || o.value === "0.5" ? "" : "s"}/s`;
  for (const id of ["path-src", "path-dst"]) {
    const sel = $(id);
    clear(sel);
    for (let r = 0; r < nR; r++) {
      const o = document.createElement("option");
      o.value = String(r);
      o.textContent = String(r);
      sel.appendChild(o);
    }
  }
  state.focus = params.get("focus") === "1";
  state.traffic = params.get("traffic") !== "0";
  $("traffic").checked = state.traffic;
  $("focus").checked = state.focus;
  state.kinds = new Set(M.kindsFor(trace).filter((k) => k !== "ctrl"));   // control packets: opt in
  if (params.get("kinds")) state.kinds = new Set(params.get("kinds").split(",").filter((k) => M.kindsFor(trace).includes(k)));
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
      for (const k of ["step", "rack", "dst", "focus", "kinds", "which"]) u.searchParams.delete(k);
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
  if (stop.dst !== undefined) state.dst = stop.dst;
  state.focus = !!stop.focus;
  $("focus").checked = state.focus;
  state.kinds = new Set(stop.kinds || M.kindsFor(state.trace).filter((k) => k !== "ctrl"));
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
$("traffic").onchange = (e) => { state.traffic = e.target.checked; render(); };
function setPath(src, dst) {
  const n = state.trace.meta.n_racks;
  state.rack = src;
  state.dst = dst === src ? (src + 1) % n : dst;
  render();
}
$("path-src").onchange = (e) => setPath(parseInt(e.target.value, 10), state.dst);
$("path-dst").onchange = (e) => setPath(state.rack, parseInt(e.target.value, 10));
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
  const u = unit();
  $("clock").textContent =
    `${u} ${v.index + 1}/${v.count} · cycle ${v.cycle + 1}, ${u} ${v.slotInCycle + 1} of ${m.n_m} · ` +
    `${M.fmtUs(v.tStartNs)}–${M.fmtUs(v.tEndNs)}` +
    (M.isScheduleOnly(t) ? (M.isOpera(t) ? ` · S${M.reconfiguringSwitch(v)} reconfigures at ${M.fmtUs(v.tActiveEndNs)}`
                                         : ` · all switches reconfigure at ${M.fmtUs(v.tActiveEndNs)}`)
                         : ` · delivered ${M.fmtBytes(v.deliveredTotal)}`);
  $("net-sub").textContent = `${m.n_racks} racks · ${m.n_switches} rotor switches` +
    (M.isScheduleOnly(t) ? " · schedule only (no traffic)" : ` · bulk: ${m.bulk}`);
  const url = new URL(location.href);
  url.searchParams.set("step", v.index);
  url.searchParams.set("rack", state.rack);
  if (M.showsConnections(t)) url.searchParams.set("dst", state.dst); else url.searchParams.delete("dst");
  if (!state.traffic) url.searchParams.set("traffic", "0"); else url.searchParams.delete("traffic");
  if (state.focus) url.searchParams.set("focus", "1"); else url.searchParams.delete("focus");
  if (state.kinds.size < M.kindsFor(t).length) url.searchParams.set("kinds", [...state.kinds].join(","));
  else url.searchParams.delete("kinds");
  history.replaceState(null, "", url);
  renderNetwork(v);
  renderSwitches(v);
  if (!M.isScheduleOnly(t)) (M.isPacket(t) ? renderPktRack(v) : renderRack(v));
  if (M.showsConnections(t)) { renderConnectivity(v); renderPath(v); }
  renderTimeline(v);
  if (M.isScheduleOnly(t)) renderRoutesTable(v); else if (M.isPacket(t)) renderPktTable(v); else renderTable(v);
}

function rackPos(r, n, radius = 245) {
  const a = -Math.PI / 2 + (2 * Math.PI * r) / n;
  return [radius * Math.cos(a), radius * Math.sin(a)];
}

function renderNetwork(v) {
  const svg = $("network");
  clear(svg);
  const n = state.trace.meta.n_racks;
  const nodeR = n > 40 ? 6 : n > 12 ? 16 : 22;
  const slices = M.showsConnections(state.trace), opera = M.isOpera(state.trace);
  // packet traces: the path overlay only when traffic is hidden (violet would sit next to bulk blue)
  const overlay = slices && !(M.isPacket(state.trace) && state.traffic);
  const path = overlay ? (opera ? M.slicePath(v, n, state.rack, state.dst) : rotorPath(v)) : null;
  const onPath = new Set(path ? path.racks : []);
  const conn = opera ? M.connectivity(v, n) : null;
  const cut = (r) => conn && conn.lowlat.island[r] !== conn.lowlat.island[state.rack];   // no path from source
  const defs = el("defs", {}, svg);
  for (const k of M.kindsFor(state.trace)) {
    arrowMarker(defs, `arrow-${k}`, COLOR[k]);
  }
  // circuits
  const gC = el("g", {}, svg);
  for (const c of v.circuits) {
    const [x1, y1] = rackPos(c.a, n), [x2, y2] = rackPos(c.b, n);
    const cls = "circuit" + (c.state === "RECONFIGURING" ? " reconf" : "") + (n > 16 ? " faint" : "");
    const line = el("line", { x1, y1, x2, y2, class: cls }, gC);
    if (n <= 16) {
      const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
      const lab = el("text", { x: mx, y: my, class: "circuit-label" }, gC, `S${c.switch}`);
      const halo = el("rect", { x: mx - 11, y: my - 8, width: 22, height: 16, rx: 4, fill: "#fcfcfb" });
      gC.insertBefore(halo, lab);
    }
    hover(line, () => `<b>Circuit</b> rack ${c.a} ↔ rack ${c.b}<br>rotor switch S${c.switch} (${c.state})` +
      (c.state === "RECONFIGURING" ? `<br>goes down at ${M.fmtUs(v.tActiveEndNs)}; low-latency routes avoid it this ${unit()}` : ""));
  }
  // Opera path tool: the low-latency path from the selected rack to the destination rack
  if (path) {
    const gP = el("g", {}, svg);
    arrowMarker(defs, "arrow-path", PATH);
    path.hops.forEach((s, i) => {
      const [ax, ay] = rackPos(path.racks[i], n), [bx, by] = rackPos(path.racks[i + 1], n);
      const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
      const sx = ax + ux * (nodeR + 3), sy = ay + uy * (nodeR + 3);
      const ex = bx - ux * (nodeR + 4 + ARROW_LEN), ey = by - uy * (nodeR + 4 + ARROW_LEN);   // the head ends at the node
      el("line", { x1: sx, y1: sy, x2: ex, y2: ey, class: "path-seg", "stroke-width": 2.5, "marker-end": "url(#arrow-path)",
                   ...(path.later && path.later[i] ? { "stroke-dasharray": "7 6" } : {}) }, gP);
      const mx = (sx + ex) / 2, my = (sy + ey) / 2;
      const text = path.labels ? path.labels[i] : `${i + 1}: S${s}`;
      const lab = el("text", { x: mx, y: my, class: "path-label" }, gP, text);
      const w = 8 + 6.2 * text.length;
      gP.insertBefore(el("rect", { x: mx - w / 2, y: my - 8, width: w, height: 16, rx: 4, fill: "#fcfcfb" }), lab);
    });
  }
  // transfers
  const gT = el("g", {}, svg);
  const cb = circuitBytes();
  const kinds = M.kindsFor(state.trace);
  for (const t of state.traffic ? drawGroups(v.transfers) : []) {
    if (!state.kinds.has(t.kind)) continue;
    const touches = t.from === state.rack || t.to === state.rack;
    if (state.focus && !touches) continue;
    const [ax, ay] = rackPos(t.from, n), [bx, by] = rackPos(t.to, n);
    const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len, nx = -uy, ny = ux;   // left normal of a->b
    const bend = 26 + 18 * kinds.indexOf(t.kind);
    const sx = ax + ux * (nodeR + 3), sy = ay + uy * (nodeR + 3);
    const ex = bx - ux * (nodeR + 4 + ARROW_LEN), ey = by - uy * (nodeR + 4 + ARROW_LEN);   // the head ends at the node
    const cx = (sx + ex) / 2 + nx * bend, cy = (sy + ey) / 2 + ny * bend;
    const d = `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`;
    // thin enough that the arrowhead (12 px wide) always reads clearly wider than the line
    const w = t.kind === "ctrl" ? 1 : Math.max(1.25, Math.min(4, 1.25 + 2.75 * M.cs(t.bytes, cb)));
    const nack = t.kind === "ctrl" && t.nacks > 0;
    el("path", { d, class: "transfer", stroke: nack ? CRITICAL : COLOR[t.kind], "stroke-width": w,
                 "marker-end": `url(#arrow-${t.kind})`, opacity: 0.9,
                 ...(KIND_DASH[t.kind] ? { "stroke-dasharray": KIND_DASH[t.kind] } : {}) }, gT);
    if (nack) {
      const lab = el("text", { x: cx, y: cy, class: "event-label" }, gT, `NACK ×${t.nacks}`);
      gT.insertBefore(el("rect", { x: cx - 27, y: cy - 8, width: 54, height: 16, rx: 4, fill: "#fcfcfb" }), lab);
    }
    const hit = el("path", { d, class: "hit" }, gT);
    hover(hit, () => transferTip(t));
  }
  // racks
  const gR = el("g", {}, svg);
  const q = v.queues[state.which];
  for (let r = 0; r < n; r++) {
    const [x, y] = rackPos(r, n);
    const cls = `rack-node${r === state.rack ? " selected" : ""}${path && r === state.dst ? " dst" : ""}` +
                `${onPath.has(r) ? " on-path" : ""}${cut(r) ? " cut" : ""}`;
    const g = el("g", { class: cls, tabindex: 0, role: "button", "aria-label": `rack ${r}` }, gR);
    el("circle", { cx: x, cy: y, r: nodeR }, g);
    if (n <= 40) el("text", { x, y }, g, String(r));
    else if (r === state.rack || onPath.has(r) || (cut(r) && r === state.dst)) {   // large networks: label only the racks in play
      const [lx, ly] = rackPos(r, n, 245 + 18);
      el("text", { x: lx, y: ly, style: "font-size:11px" }, g, String(r));
    }
    g.addEventListener("click", (e) => {
      if (slices && e.shiftKey) setPath(state.rack, r);
      else if (slices) setPath(r, state.dst);
      else { state.rack = r; render(); }
    });
    g.addEventListener("keydown", (e) => { if (e.key === "Enter") { state.rack = r; render(); } });
    hover(g, () => {
      if (M.isScheduleOnly(state.trace)) {
        const nd = r === state.rack ? null : M.nextDirect(state.trace, v.index, state.rack, r);
        return `<b>Rack ${r}</b>` + (cut(r) ? `<br>✕ no low-latency path from rack ${state.rack} this ${unit()}` : "") + (nd ? `<br>direct circuit from rack ${state.rack}: ${nd.ahead === 0 ? "this" : "in " + nd.ahead} ${unit()}${nd.ahead > 1 ? "s" : ""} (S${nd.switch})` : "") +
          `<br>click: path source · shift-click: destination`;
      }
      const s = q[r].totals;
      return `<b>Rack ${r}</b> (queues at slot ${state.which})<br>L ${fmtB(s.L)}<br>N ${fmtB(s.N)}` +
        (s.H ? `<br>H ${fmtB(s.H)}` : "") + `<br>delivered to it this slot: ${M.fmtBytes(v.delivered[r])}`;
    });
  }
  if (state.traffic) eventBadges(svg, v, n, nodeR);
  legend($("kind-legend"), M.kindsFor(state.trace).map((k) => ({
    color: COLOR[k], label: k.replace("_", " "), line: true, off: !state.kinds.has(k), dash: !!KIND_DASH[k],
    onClick: () => { state.kinds.has(k) ? state.kinds.delete(k) : state.kinds.add(k); render(); },
  })));
}

/** Packet traces: one drawn arrow per (kind, from, to, switch), summing the per-flow entries. */
function drawGroups(transfers) {
  if (!M.isPacket(state.trace)) return transfers;
  const g = new Map();
  for (const t of transfers) {
    const key = `${t.kind}|${t.from}|${t.to}|${t.switch}`;
    const x = g.get(key);
    if (!x) { g.set(key, { ...t, flows: t.flow !== undefined ? [t.flow] : [], items: [t] }); continue; }
    x.bytes += t.bytes;
    x.packets += t.packets;
    if (t.flow !== undefined) x.flows.push(t.flow);
    x.items.push(t);
  }
  return [...g.values()];
}

/** Red ✕ badges (status 'critical', always labelled): NDP trims at the rack where they happened,
 *  and RotorLB bulk that missed its circuit (requeued). */
function eventBadges(svg, v, n, nodeR) {
  const per = new Map();
  for (const e of v.events) {
    if (!["trim", "rlb_nack", "rlb_exp", "hdrop"].includes(e.type)) continue;
    const x = per.get(e.rack) || { trim: 0, other: 0, list: [] };
    if (e.type === "trim") x.trim += e.count; else x.other += e.count;
    x.list.push(e);
    per.set(e.rack, x);
  }
  const g = el("g", {}, svg);
  for (const [r, x] of per) {
    const text = x.trim ? `✕ ${x.trim} trim${x.trim > 1 ? "s" : ""}` : `✕ ${x.other}`;
    const w = 10 + 6.4 * text.length;
    // outward from the rack, far enough that the pill clears the node at any angle
    const [rx, ry] = rackPos(r, n), a = Math.atan2(ry, rx);
    const px = rx + Math.cos(a) * (nodeR + 6 + w / 2), py = ry + Math.sin(a) * (nodeR + 14);
    const b = el("g", { class: "badge" }, g);
    el("rect", { x: px - w / 2, y: py - 9, width: w, height: 18, rx: 9, fill: "#fff", stroke: CRITICAL, "stroke-width": 1.5 }, b);
    el("text", { x: px, y: py, class: "badge-label", fill: CRITICAL }, b, text);
    hover(b, () => `<b>Rack ${r}</b> this ${unit()}<br>` + x.list.map((e) =>
      `${EVENT_LABEL[e.type]}: ${e.count} (flow ${e.flow}${e.where ? ", " + e.where : ""})`).join("<br>"));
  }
}

const EVENT_LABEL = {
  trim: "✕ NDP trim (payload cut, header goes on)", nack: "NACK sent by the receiver",
  rtx: "retransmission", bounce: "header returned to sender", hdrop: "✕ header dropped",
  rlb_nack: "✕ bulk missed its circuit (requeued)", rlb_exp: "bulk expired in the NIC (requeued)",
  rlb_store: "bulk stored for its second hop", done: "flow completed",
};

function flowLabel(id) {
  const f = (state.trace.flows || []).find((x) => x.id === id);
  return f ? `flow ${id} (${f.src}→${f.dst}, ${M.fmtBytes(f.bytes)}, ${f.class})` : `flow ${id}`;
}

function transferTip(t) {
  if (M.isPacket(state.trace)) {
    let html = `<b>${M.KIND_LABEL[t.kind]}</b><br>rack ${t.from} → rack ${t.to} via switch S${t.switch}` +
      `<br>${t.packets} packet${t.packets === 1 ? "" : "s"}, ${fmtB(t.bytes)}`;
    if (t.kind === "ctrl") html += `<br>ACKs ${t.acks} · NACKs ${t.nacks} · PULLs ${t.pulls}`;
    if (t.flows && t.flows.length) html += "<br>" + [...new Set(t.flows)].map(flowLabel).join("<br>");
    if (t.parts) html += "<br>" + t.parts.map(([i, b]) => `&nbsp;&nbsp;${t.kind === "second_hop" ? "from" : "for"} rack ${i}: ${M.fmtBytes(b)}`).join("<br>");
    return html;
  }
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
  const n = state.trace.meta.n_racks;
  for (const sw of v.switches) {
    const nm = state.trace.schedule.switches[sw.id]?.matchings.length ?? state.trace.meta.n_m;
    const row = document.createElement("div");
    row.className = "sw-row";
    const idle = sw.pairs.length === 0;
    const label = idle ? "idle slot" : sw.state === "RECONFIGURING" ? `reconfigures at ${M.fmtUs(v.tActiveEndNs)}` : sw.state.toLowerCase();
    const pairs = idle ? "no circuits (padding)" : n > 16 ? `${sw.pairs.length} circuits`
      : sw.pairs.map(([a, b]) => `${a}↔${b}`).join("  ");
    row.innerHTML =
      `<span class="sw-id">S${sw.id}</span>` +
      `<span><span class="state ${idle ? "idle" : sw.state}">${label}</span> m${sw.matching + 1}/${nm}</span>` +
      `<span class="pairs">${pairs}</span>`;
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

const PQ = { ll: COLOR.lowlat, rl: COLOR.direct, rn: COLOR.second_hop };
const PQLABEL = { ll: "low-latency, not yet sent (NDP)", rl: "bulk, local (RotorLB)", rn: "bulk, stored two-hop (RotorLB)" };

function renderPktRack(v) {
  const r = state.rack;
  $("rack-title").textContent = `Rack ${r} queues by destination (bytes)` +
    (state.trace.meta.n_racks > 17 ? " — destinations with data only" : "");
  legend($("queue-legend"), ["ll", "rl", "rn"].map((k) => ({ color: PQ[k], label: PQLABEL[k] })));
  const pr = M.pktRack(v, r, state.which);
  const svg = $("rack-bars");
  clear(svg);
  if (!pr) { $("rack-rlb").innerHTML = `<p class="muted">No queue snapshot at this ${unit()} ${state.which}.</p>`; return; }
  let rows = pr.rows.filter((row) => row.dst !== r);
  const W = 440, H = 230, padL = 46, padB = 28, padT = 8;
  const empty = rows.every((row) => !row.ll && !row.rl && !row.rn);
  // large networks: only the destinations with something queued (up to 24, largest first)
  const big = rows.length > 16;
  if (big) rows = rows.filter((row) => row.ll || row.rl || row.rn)
    .sort((a, b) => (b.ll + b.rl + b.rn) - (a.ll + a.rl + a.rn)).slice(0, 24).sort((a, b) => a.dst - b.dst);
  if (!rows.length) rows = [{ dst: "–", ll: 0, rl: 0, rn: 0 }];
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const nt = M.niceTicks(Math.max(1500, ...rows.flatMap((row) => [row.ll, row.rl, row.rn])));
  const y = (val) => H - padB - (val / nt.top) * (H - padB - padT);
  const ax = el("g", { class: "axis" }, svg);
  for (const val of nt.ticks) {
    el("line", { x1: padL, x2: W, y1: y(val), y2: y(val), stroke: "#ecebe6" }, ax);
    el("text", { x: padL - 4, y: y(val), "text-anchor": "end", "dominant-baseline": "central" }, ax, M.fmtBytes(val));
  }
  const groupW = (W - padL) / rows.length, barW = Math.min(16, (groupW - 8) / 3);
  rows.forEach((row, i) => {
    const gx = padL + i * groupW + (groupW - 3 * barW - 4) / 2;
    ["ll", "rl", "rn"].forEach((key, j) => {
      const h = Math.max(0, y(0) - y(row[key]));
      if (h > 0) {
        const bar = el("rect", { x: gx + j * (barW + 2), y: y(row[key]), width: barW, height: h, rx: Math.min(3, h / 2), fill: PQ[key] }, svg);
        hover(bar, () => `<b>Rack ${r} → destination ${row.dst}</b><br>${PQLABEL[key]}<br>${fmtB(row[key])}`);
      }
    });
    el("text", { x: padL + i * groupW + groupW / 2, y: H - 10, "text-anchor": "middle", class: "axis" }, svg,
      `→${row.dst}`).setAttribute("font-size", "11");
  });
  if (empty) el("text", { x: (W + padL) / 2, y: H / 2, "text-anchor": "middle", class: "axis" }, svg,
                `nothing waiting at rack ${r}'s hosts at ${unit()} ${state.which}`);
  const fmt = (b) => (b ? M.fmtBytes(b) : "–");
  $("rack-rlb").innerHTML = `<table><thead><tr><th>ToR port queue</th><th>HIGH (headers, control)</th>` +
    `<th>LOW (low-latency data)</th><th>BULK</th></tr></thead><tbody>` +
    pr.ports.map((p) => `<tr><td>${p.name}</td><td class="num">${fmt(p.high)}</td><td class="num">${fmt(p.low)}</td>` +
                        `<td class="num">${fmt(p.bulk)}</td></tr>`).join("") +
    `</tbody></table><p class="hint muted">Opera Sec 4.2: HIGH and LOW share each port by weighted round robin; ` +
    `BULK is served only when both are empty. A full LOW queue trims data to a header (NDP).</p>`;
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

function describePath(v, a, b) {
  const p = M.slicePath(v, state.trace.meta.n_racks, a, b);
  if (!p) return "✕ no path this " + unit();
  return p.racks.map((r, i) => (i === 0 ? `${r}` : ` –S${p.hops[i - 1]}→ ${r}`)).join("");
}

function renderPath(v) {
  const t = state.trace, n = t.meta.n_racks, a = state.rack, b = state.dst;
  $("path-src").value = String(a);
  $("path-dst").value = String(b);
  if (!M.isOpera(t)) { renderRotorPath(v); return; }
  const p = M.slicePath(v, n, a, b);
  const nd = M.nextDirect(t, v.index, a, b);
  const skip = M.reconfiguringSwitch(v);
  const sliceNs = t.meta.slot_ns;
  let html = p
    ? `<p><b>Low-latency path this ${unit()}</b> (${p.hops.length} hop${p.hops.length === 1 ? "" : "s"}):<br>` +
      `<span class="hops">${describePath(v, a, b)}</span></p>`
    : `<p><b>Low-latency path this ${unit()}</b>: <span class="status-icon" style="color:${CRITICAL}">✕</span> ` +
      `<b>none</b>. Racks ${a} and ${b} are in different islands of the low-latency graph (see Connectivity).</p>`;
  if (skip >= 0) html += `<p class="muted">Avoids S${skip}, which reconfigures at the end of this ${unit()} ` +
                         `(its circuits are dashed).</p>`;
  if (nd) {
    const when = nd.ahead === 0 ? `this ${unit()}` : `in ${nd.ahead} ${unit()}${nd.ahead > 1 ? "s" : ""} (${M.fmtUs(nd.ahead * sliceNs)})`;
    html += `<p><b>Direct circuit</b> ${a}↔${b}: ${when}, on S${nd.switch}` +
            (nd.step < t.steps.length ? ` — ${unit()} ${nd.step + 1}` : " (next cycle)") + `.</p>` +
            `<p class="muted">Bulk traffic waits for this circuit; ` +
            (p ? `low-latency traffic takes the path above now.</p>` : `low-latency traffic has no path until the graph reconnects.</p>`);
  }
  $("path-info").innerHTML = html;
}

/** RotorNet path for the overlay: the direct circuit if it is up now, else the earliest two-hop
 *  delivery (first hop now, second hop dashed: it waits for a later slot). */
function rotorPath(v) {
  const t = state.trace, a = state.rack, b = state.dst;
  const nd = M.nextDirect(t, v.index, a, b);
  if (nd && nd.ahead === 0) return { racks: [a, b], hops: [nd.switch], labels: [`S${nd.switch} now`], later: [false] };
  const th = M.twoHop(t, v.index, a, b);
  if (!th) return null;
  return { racks: [a, th.via, b], hops: [th.first, th.switch], later: [false, true],
           labels: [`1: S${th.first} now`, `2: S${th.switch}, +${th.ahead} ${unit()}${th.ahead > 1 ? "s" : ""}`] };
}

const inSlots = (ahead) => ahead === 0 ? `this ${unit()}` : `in ${ahead} ${unit()}${ahead > 1 ? "s" : ""}`;

function renderRotorPath(v) {
  const t = state.trace, a = state.rack, b = state.dst, k = v.index;
  const nd = M.nextDirect(t, k, a, b), th = M.twoHop(t, k, a, b);
  const slotOf = (step) => step < t.steps.length ? ` — ${unit()} ${step + 1}` : " (next cycle)";
  let html = nd ? `<p><b>Direct circuit</b> ${a}↔${b}: ${inSlots(nd.ahead)} (${M.fmtUs(nd.ahead * t.meta.slot_ns)}), on S${nd.switch}${slotOf(nd.step)}.</p>`
                : `<p><b>Direct circuit</b> ${a}↔${b}: <span class="status-icon" style="color:${CRITICAL}">✕</span> none in a cycle.</p>`;
  if (th) html += `<p><b>Earliest two-hop</b> (RotorLB): <span class="hops">${a} –S${th.first}→ ${th.via} –S${th.switch}→ ${b}</span><br>` +
                  `first hop this ${unit()}, delivered ${inSlots(th.ahead)}${slotOf(th.step)}.</p>`;
  html += `<p class="muted">RotorNet forwards at most two hops: bulk waits for the direct circuit, and RotorLB ` +
          `spreads skewed demand by sending through an intermediate rack, which stores it until its own direct ` +
          `circuit to the destination (never in the same ${unit()}).</p>`;
  $("path-info").innerHTML = html;
}

function islandList(islands, max = 6) {
  const show = islands.slice(0, max).map((m) => `{${m.length > 12 ? m.slice(0, 12).join(", ") + ", …" : m.join(", ")}}`);
  return show.join(" ") + (islands.length > max ? ` and ${islands.length - max} more` : "");
}

function connLine(ok, title, text) {
  const icon = ok ? `<span class="status-icon" style="color:${GOOD}">✓</span>` : `<span class="status-icon" style="color:${CRITICAL}">✕</span>`;
  return `<p class="conn-line">${icon} <span><b>${title}</b>: ${text}</span></p>`;
}

function renderConnectivity(v) {
  const n = state.trace.meta.n_racks, pairs = n * (n - 1) / 2, u = unit();
  const c = M.connectivity(v, n), skip = M.reconfiguringSwitch(v);
  if (!M.isOpera(state.trace)) {
    const direct = M.circuitCount(v), nd = state.neverDirect;
    let html = connLine(nd === 0, `Direct circuits over a cycle (${state.trace.meta.n_m} ${u}s)`,
                        nd === 0 ? `every rack pair gets one` : `<b>${nd} of ${pairs}</b> rack pairs never get one`);
    html += `<p class="conn-line"><span class="status-icon">·</span> <span><b>Direct circuits this ${u}</b>: ${direct} of ${pairs} rack pairs</span></p>`;
    html += connLine(c.all.islands.length === 1, `Multi-hop through this ${u}'s circuits`,
      (c.all.islands.length === 1 ? `connected: all ${pairs} rack pairs` : `split into ${c.all.islands.length} islands; ` +
       `<b>${c.all.unreachable} of ${pairs}</b> pairs have no path. Islands: ${islandList(c.all.islands)}`) +
      ` <span class="muted">(RotorNet does not route this way; shown to compare with Opera)</span>`);
    $("conn-info").innerHTML = html;
    return;
  }
  const describe = (g) => g.islands.length === 1
    ? `connected: all ${pairs} rack pairs have a path`
    : `split into ${g.islands.length} islands; <b>${g.unreachable} of ${pairs}</b> rack pairs have no path. ` +
      `Islands: ${islandList(g.islands)}`;
  let html = connLine(c.lowlat.islands.length === 1, `Low-latency graph this ${u}` + (skip >= 0 ? ` (without S${skip})` : ""),
                      describe(c.lowlat));
  if (skip >= 0)
    html += connLine(c.all.islands.length === 1, `All circuits up this ${u} (with S${skip}, until ${M.fmtUs(v.tActiveEndNs)})`,
                     describe(c.all));
  const nd = state.neverDirect, cyc = state.trace.meta.n_m;
  html += connLine(nd === 0, `Direct circuits over a cycle (${cyc} ${u}s)`,
                   nd === 0 ? `every rack pair gets one` : `<b>${nd} of ${pairs}</b> rack pairs never get one`);
  const split = state.series.filter((p) => p.unreachable > 0).length;
  html += `<p class="muted">${split === 0 ? `The low-latency graph is connected in every ${u} of this trace.`
    : `The low-latency graph is split in ${split} of ${state.series.length} ${u}s (red in the timeline).`}</p>`;
  $("conn-info").innerHTML = html;
}

function renderRoutesTable(v) {
  const t = state.trace, n = t.meta.n_racks, a = state.rack;
  if (!M.isOpera(t)) { renderRotorRoutesTable(v); return; }
  $("table-title").innerHTML = `Routes from rack ${a} this ${unit()} <span class="muted">(table view)</span>`;
  const table = $("transfers");
  table.querySelector("thead").innerHTML =
    `<tr><th>to rack</th><th>low-latency path</th><th>hops</th><th>next direct circuit</th></tr>`;
  const body = table.querySelector("tbody");
  clear(body);
  for (let b = 0; b < n; b++) {
    if (b === a) continue;
    const p = M.slicePath(v, n, a, b);
    const nd = M.nextDirect(t, v.index, a, b);
    const tr = document.createElement("tr");
    if (b === state.dst) tr.className = "current";
    tr.innerHTML = `<td>${b}</td><td class="hops">${describePath(v, a, b)}</td><td class="num">${p ? p.hops.length : "–"}</td>` +
      `<td>${nd ? `${nd.ahead === 0 ? "now" : `+${nd.ahead} ${unit()}${nd.ahead > 1 ? "s" : ""}`} (S${nd.switch})` : "–"}</td>`;
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => setPath(a, b));
    body.appendChild(tr);
  }
}

function renderRotorRoutesTable(v) {
  const t = state.trace, n = t.meta.n_racks, a = state.rack;
  $("table-title").innerHTML = `Routes from rack ${a} this ${unit()} <span class="muted">(table view)</span>`;
  const table = $("transfers");
  table.querySelector("thead").innerHTML =
    `<tr><th>to rack</th><th>next direct circuit</th><th>earliest two-hop (RotorLB)</th><th>two-hop delivered</th></tr>`;
  const body = table.querySelector("tbody");
  clear(body);
  for (let b = 0; b < n; b++) {
    if (b === a) continue;
    const nd = M.nextDirect(t, v.index, a, b), th = M.twoHop(t, v.index, a, b);
    const tr = document.createElement("tr");
    if (b === state.dst) tr.className = "current";
    tr.innerHTML = `<td>${b}</td><td>${nd ? `${nd.ahead === 0 ? "now" : `+${nd.ahead} ${unit()}${nd.ahead > 1 ? "s" : ""}`} (S${nd.switch})` : "✕ never"}</td>` +
      `<td class="hops">${th ? `${a} –S${th.first}→ ${th.via} –S${th.switch}→ ${b}` : "–"}</td>` +
      `<td>${th ? `+${th.ahead} ${unit()}${th.ahead > 1 ? "s" : ""}` : "–"}</td>`;
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => setPath(a, b));
    body.appendChild(tr);
  }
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
    el("polyline", { points: s.data.map((d, i) => `${x(i)},${y(d)}`).join(" "), fill: "none", stroke: s.color, "stroke-width": 2,
                     ...(s.dash ? { "stroke-dasharray": "5 4" } : {}) }, svg);
    s.data.forEach((d, i) => el("circle", { cx: x(i), cy: y(d), r: i === state.k ? 5 : 3, fill: i === state.k ? s.color : "#fff",
                                             stroke: s.color, "stroke-width": 2 }, svg));
  }
  // hit columns: hover shows all series at that slot; click jumps
  const colW = (W - padL - padR) / Math.max(1, n - 1);
  for (let i = 0; i < n; i++) {
    const hit = el("rect", { x: x(i) - colW / 2, y: padT, width: colW, height: H - padT - padB, fill: "transparent", style: "cursor:pointer" }, svg);
    hit.addEventListener("click", () => { stop(); go(i); });
    hover(hit, () => `<b>${unit()[0].toUpperCase() + unit().slice(1)} ${i + 1}</b><br>` + values.map((s) => `${s.label}: ${opts.fmt(s.data[i], true)}`).join("<br>"));
  }
}

function renderTimeline() {
  const s = state.series;
  const u = unit();
  $("timeline-sub").textContent = `(click a ${u} to jump)`;
  if (M.showsConnections(state.trace) && !M.isOpera(state.trace)) {
    const n = state.trace.meta.n_racks;
    $("cap-conn").textContent = `Rack pairs with no multi-hop path through the ${u}'s circuits (of ${n * (n - 1) / 2})`;
    legend($("conn-legend"), [{ color: CRITICAL, label: "✕ no path this " + u, line: true }]);
    lineChart($("chart-conn"), [{ label: "no path", color: CRITICAL, data: s.map((p) => p.unreachable) }],
      { ymax: Math.max(4, ...s.map((p) => p.unreachable)), fmt: (v, tip, dec) => v.toFixed(tip ? 0 : dec) });
  } else if (M.isOpera(state.trace)) {
    $("cap-conn").textContent = `Rack pairs with no path, per ${u} (of ${state.trace.meta.n_racks * (state.trace.meta.n_racks - 1) / 2})`;
    legend($("conn-legend"), [{ color: CRITICAL, label: "✕ low-latency graph", line: true },
                              { color: "#8a8a86", label: "all circuits up", line: true, dash: true }]);
    lineChart($("chart-conn"), [
      { label: "no low-latency path", color: CRITICAL, data: s.map((p) => p.unreachable) },
      { label: "no path on any circuit", color: "#8a8a86", data: s.map((p) => p.unreachableAll), dash: true },
    ], { ymax: Math.max(4, ...s.map((p) => p.unreachable)), fmt: (v, tip, dec) => v.toFixed(tip ? 0 : dec) });
  }
  if (M.isScheduleOnly(state.trace) && !M.isOpera(state.trace)) {
    const m = state.trace.meta;
    $("cap-thr").textContent = `Circuits up per ${u} (of ${m.n_switches} switches × ${Math.floor(m.n_racks / 2)})`;
    clear($("thr-legend"));
    lineChart($("chart-thr"), [{ label: "circuits", color: PATH, data: s.map((p) => p.circuits) }],
      { ymax: m.n_switches * Math.floor(m.n_racks / 2), fmt: (v, tip, dec) => v.toFixed(tip ? 0 : dec) });
    return;
  }
  if (M.isScheduleOnly(state.trace)) {
    $("cap-thr").textContent = `Low-latency path length per ${u}, over rack pairs that have a path (hops)`;
    legend($("thr-legend"), [{ color: PATH, label: "mean", line: true }, { color: "#8a8a86", label: "max", line: true }]);
    lineChart($("chart-thr"), [
      { label: "mean hops", color: PATH, data: s.map((p) => p.pathMean) },
      { label: "max hops", color: "#8a8a86", data: s.map((p) => p.pathMax) },
    ], { fmt: (v, tip, dec) => v.toFixed(tip ? 2 : dec) });
    return;
  }
  $("fig-fct").hidden = !M.isPacket(state.trace);
  if (M.isPacket(state.trace)) {
    $("cap-thr").textContent = `Delivered per ${u} (relative to all circuits' capacity)`;
    clear($("thr-legend"));
    lineChart($("chart-thr"), [{ label: "delivered", color: COLOR.direct, data: s.map((p) => p.throughput) }],
      { fmt: (v, tip, dec) => v.toFixed(tip ? 3 : dec) });
    $("cap-queued").textContent = `Queued at ${u} end (bytes)`;
    legend($("queued-legend"), [{ color: COLOR.lowlat, label: "low-latency", line: true },
                                { color: COLOR.direct, label: "bulk", line: true }]);
    lineChart($("chart-queued"), [
      { label: "low-latency", color: COLOR.lowlat, data: s.map((p) => p.queuedLowlat ?? 0) },
      { label: "bulk", color: COLOR.direct, data: s.map((p) => p.queuedBulk ?? 0) },
    ], { fmt: (v) => M.fmtBytes(v) });
    renderFct();
    return;
  }
  $("cap-thr").textContent = `Throughput per ${u} (relative to circuit-up capacity)`;
  clear($("thr-legend"));
  lineChart($("chart-thr"), [{ label: "throughput", color: COLOR.direct, data: s.map((p) => p.throughput) }],
    { ymax: 1, fmt: (v, tip, dec) => v.toFixed(tip ? 3 : dec) });
  $("cap-queued").textContent = `Queued at ${u} end (bytes)`;
  legend($("queued-legend"), [
    { color: COLOR.direct, label: "local (L)", line: true },
    { color: COLOR.second_hop, label: "two-hop (N + H)", line: true },
  ]);
  lineChart($("chart-queued"), [
    { label: "local (L)", color: COLOR.direct, data: s.map((p) => p.local) },
    { label: "two-hop (N + H)", color: COLOR.second_hop, data: s.map((p) => p.twoHop) },
  ], { fmt: (v) => M.fmtBytes(v) });
}

function renderPktTable(v) {
  $("table-title").innerHTML = `Transfers and events this ${unit()} <span class="muted">(table view)</span>`;
  $("transfers").querySelector("thead").innerHTML =
    `<tr><th>kind</th><th>switch</th><th>from → to</th><th>flow</th><th>packets</th><th>bytes</th><th>detail</th></tr>`;
  const body = $("transfers").querySelector("tbody");
  clear(body);
  const rows = v.transfers.filter((t) => state.kinds.has(t.kind));
  for (const t of rows) {
    const tr = document.createElement("tr");
    const detail = t.kind === "ctrl" ? `ACK ${t.acks} · NACK ${t.nacks} · PULL ${t.pulls}`
      : t.parts ? t.parts.map(([i, b]) => `${t.kind === "second_hop" ? "from" : "for"} ${i}: ${M.fmtBytes(b)}`).join(", ") : "";
    tr.innerHTML = `<td><span class="kind"><span class="swatch" style="display:inline-block;width:10px;height:3px;background:${COLOR[t.kind]}"></span>${t.kind.replace("_", " ")}</span></td>` +
      `<td>S${t.switch}</td><td>${t.from} → ${t.to}</td><td>${t.flow ?? ""}</td><td class="num">${t.packets}</td>` +
      `<td class="num">${M.fmtBytes(t.bytes)}</td><td>${detail}</td>`;
    body.appendChild(tr);
  }
  for (const e of v.events) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td colspan="2">${EVENT_LABEL[e.type]}</td><td>rack ${e.rack}</td><td>${e.flow}</td>` +
      `<td class="num">${e.count}</td><td></td><td>${e.why ?? e.where ?? ""}</td>`;
    body.appendChild(tr);
  }
  if (!rows.length && !v.events.length) body.innerHTML = `<tr><td colspan="7" class="muted">Nothing this ${unit()}.</td></tr>`;
}

/** FCT vs flow size (log-log), revealed as flows complete. Class by marker (circle = low-latency,
 *  square = bulk) and color (ink / blue); hollow = class set by an application tag rather than
 *  the size cutoff (dashed vertical line, Opera Sec 4.2). */
/** Compact time from ns: 1 µs, 100 µs, 1 ms, 10 ms. */
function fmtTime(ns) {
  if (ns >= 1e6) return `${+(ns / 1e6).toPrecision(3)} ms`;
  if (ns >= 1e3) return `${+(ns / 1e3).toPrecision(3)} µs`;
  return `${+ns.toPrecision(3)} ns`;
}

function renderFct() {
  const svg = $("chart-fct");
  clear(svg);
  const t = state.trace, tNs = t.steps[state.k].t_end_ns, cut = t.meta.lowlat_cutoff;
  const pts = M.fctPoints(t, tNs);
  const done = pts.filter((p) => p.fct_ns !== null);
  const W = 560, H = 200, padL = 52, padR = 12, padT = 10, padB = 28;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const sizes = pts.map((p) => p.bytes).concat(cut ? [cut] : []);
  const fcts = (t.flows || []).filter((f) => f.end_ns !== null).map((f) => f.end_ns - f.start_ns);
  const lx0 = Math.floor(Math.log10(Math.min(...sizes))), lx1 = Math.ceil(Math.log10(Math.max(...sizes) * 1.01));
  const ly0 = Math.floor(Math.log10(Math.max(1, Math.min(...fcts, 1e3)))), ly1 = Math.ceil(Math.log10(Math.max(...fcts, 1e4) * 1.01));
  const x = (b) => padL + (Math.log10(b) - lx0) / Math.max(1, lx1 - lx0) * (W - padL - padR);
  const y = (ns) => H - padB - (Math.log10(ns) - ly0) / Math.max(1, ly1 - ly0) * (H - padT - padB);
  const ax = el("g", { class: "axis" }, svg);
  for (let e = lx0; e <= lx1; e++)
    el("text", { x: x(10 ** e), y: H - 8, "text-anchor": "middle" }, ax, M.fmtBytes(10 ** e));
  for (let e = ly0; e <= ly1; e++) {
    el("line", { x1: padL, x2: W - padR, y1: y(10 ** e), y2: y(10 ** e), stroke: "#ecebe6" }, ax);
    el("text", { x: padL - 5, y: y(10 ** e), "text-anchor": "end", "dominant-baseline": "central" }, ax, fmtTime(10 ** e));
  }
  if (cut) {
    el("line", { x1: x(cut), x2: x(cut), y1: padT, y2: H - padB, stroke: "#5b5b57", "stroke-dasharray": "4 4" }, svg);
    el("text", { x: x(cut) + 4, y: padT + 10, class: "axis" }, svg, `${M.fmtBytes(cut)} cutoff`);
  }
  for (const p of done) {
    const col = p.class === "bulk" ? COLOR.direct : COLOR.lowlat, cx = x(p.bytes), cy = y(Math.max(p.fct_ns, 10 ** ly0));
    const attrs = { fill: p.by === "tag" ? "#fff" : col, stroke: col, "stroke-width": 2 };
    const m = p.class === "bulk" ? el("rect", { x: cx - 5, y: cy - 5, width: 10, height: 10, rx: 1.5, ...attrs }, svg)
                                 : el("circle", { cx, cy, r: 5, ...attrs }, svg);
    hover(m, () => `<b>Flow ${p.id}</b>: rack ${p.src} → ${p.dst}, ${M.fmtBytes(p.bytes)}<br>FCT ${fmtTime(p.fct_ns)}<br>` +
      `${p.class === "bulk" ? "bulk (RotorLB)" : "low-latency (NDP)"}, by ${p.by === "tag" ? "application tag" : "size vs cutoff"}`);
  }
  const running = pts.filter((p) => p.started && p.fct_ns === null).length, waiting = pts.filter((p) => !p.started).length;
  $("fct-sub").textContent = `${done.length} done · ${running} running · ${waiting} not started`;
  legend($("fct-legend"), [{ color: COLOR.lowlat, label: "● low-latency (NDP)" }, { color: COLOR.direct, label: "■ bulk (RotorLB)" },
                           { color: "#5b5b57", label: "hollow = class set by application tag", ring: true }]);
}

function renderTable(v) {
  $("table-title").innerHTML = `Transfers this ${unit()} <span class="muted">(table view)</span>`;
  $("transfers").querySelector("thead").innerHTML =
    `<tr><th>kind</th><th>switch</th><th>from → to</th><th>via</th><th>bytes</th><th>circuit-slots</th><th>parts</th></tr>`;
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
