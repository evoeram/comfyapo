/* ComfyAPO graph engine — node editor written from scratch (no litegraph).
   Sigma Studio style: per-channel pins, colored wires, pan/zoom canvas. */
"use strict";

window.APO = { defs: {}, presets: {}, state: null, api: {} };

/* ---------------------------------------------------------------- state */

function defaultParams(type) {
  const def = APO.defs[type];
  const p = {};
  (def ? def.fields : []).forEach(f => p[f.key] = f.default);
  return p;
}

function makeState() {
  return {
    nodes: [], links: [],
    view: { x: 60, y: 40, z: 1 },
    sel: null, selLink: null,
  };
}

let nextId = 1;
function addNode(type, x, y, params) {
  const st = APO.state;
  const def = APO.defs[type];
  const n = {
    id: "n" + (nextId++), type,
    name: def ? def.label : type,
    x, y, params: Object.assign(defaultParams(type), params || {}),
  };
  st.nodes.push(n);
  refreshPins(n);
  return n;
}

function nodeById(id) { return APO.state.nodes.find(n => n.id === id); }

function deleteNode(id) {
  const st = APO.state;
  st.links = st.links.filter(l => l.from.node !== id && l.to.node !== id);
  st.nodes = st.nodes.filter(n => n.id !== id);
  if (st.sel && st.sel.id === id) { st.sel = null; UI.inspector(); }
  relayoutPins();
}

/* ------------------------------------------------------- dynamic pins */

/* Filters are in-place: their pins mirror the channels routed into them. */
/* canonical channel ordering (server-provided, fallback mirrors it) */
function sortChans(arr) {
  const order = APO.chanOrder || ["L", "R", "C", "LFE", "SL", "SR", "RL", "RR", "BL", "BR"];
  return [...arr].sort((a, b) => {
    const ia = order.indexOf(a), ib = order.indexOf(b);
    if (ia !== ib) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    return ia < 0 ? String(a).localeCompare(String(b)) : 0;
  });
}

function refreshPins(n) {
  const st = APO.state;
  const incoming = st.links.filter(l => l.to.node === n.id);
  const outgoing = st.links.filter(l => l.from.node === n.id);

  const uniq = arr => [...new Set(arr)];
  let ins = [], outs = [];

  if (n.type === "Comment") {
    // annotation: no pins at all
    n.ghostPins = false;
    n.activeChans = null;
    n.inPins = []; n.outPins = [];
    return;
  }
  if (n.type === "DeviceIn") {
    outs = sortChans(deviceChannelsOf(n));
  } else if (n.type === "DeviceOut") {
    // terminal node: always show ALL device channels as inputs;
    // wired channels are colored, the rest stay grey until connected
    const dev = st.nodes.find(x => x.type === "DeviceIn");
    ins = sortChans(uniq(dev ? deviceChannelsOf(dev) : ["L", "R"]));
    n.ghostPins = false;
    n.activeChans = sortChans(uniq(incoming.map(l => l.to.ch)));
    n.inPins = ins; n.outPins = outs;
    return;
  } else if (n.type === "Copy") {
    const routes = String(n.params.routing || "").split("\n")
      .map(s => s.split("=")[0].trim()).filter(Boolean);
    const srcChans = incoming.map(l => l.from.ch);
    String(n.params.routing || "").split("\n").forEach(s => {
      if (!s.includes("=")) return;
      s.split("=")[1].replace(/[-+]/g, "+").split("+").forEach(t => {
        const name = t.trim().replace(/^[0-9.]+\s*/, "");
        if (name) srcChans.push(name);
      });
    });
    // APO semantics: Copy overwrites target channels, all other channels
    // pass through unchanged (targets + inputs are available at the output)
    ins = sortChans(uniq(srcChans));
    outs = sortChans(uniq([...ins, ...routes]));
  } else {
    // generic in-place filter
    let chans = sortChans(uniq(incoming.map(l => l.to.ch)));
    if (!chans.length) {
      // nothing connected: show device channels greyed
      const dev = st.nodes.find(x => x.type === "DeviceIn");
      chans = sortChans(dev ? deviceChannelsOf(dev) : ["L", "R"]);
      ins = chans; outs = chans; n.ghostPins = true;
      n.activeChans = null;
      n.inPins = ins; n.outPins = outs;
      return;
    }
    n.ghostPins = false;
    const sel = String(n.params.channels || "").trim();
    let active = chans;
    if (sel) {
      const wanted = sel.split(/[\s,]+/);
      active = chans.filter(c => wanted.includes(c));
    }
    ins = chans; outs = chans;
    n.activeChans = active;
    n.inPins = ins; n.outPins = outs;
    return;
  }
  n.ghostPins = false;
  n.inPins = ins; n.outPins = outs;
  if (n.type === "DeviceIn") n.activeChans = outs;
  else if (n.type !== "Copy" && n.type !== "DeviceOut") n.activeChans = ins;
  else n.activeChans = null;
}

function deviceChannelsOf(dev) {
  if (dev.params.preset === "Custom")
    return String(dev.params.channels || "").split(/\s+/).filter(Boolean);
  return (APO.presets[dev.params.preset] || ["L", "R"]).slice();
}

function relayoutPins() { APO.state.nodes.forEach(refreshPins); }

/* channels that a link may carry from src node */
function nodeHasOutChan(n, ch) {
  return (n.outPins || []).includes(ch);
}

/* ------------------------------------------------------- geometry */

const NODE_W = 190, HEAD_H = 26, ROW_H = 22, PIN_R = 5;
const WGT_H = 18, WGT_GAP = 3, WGT_MARGIN = 6;
const EQ_H = 82;   // GraphicEQ: response-curve area between widgets and pins

/* on-card widgets (ComfyUI style): every filter field is rendered on the node */
function widgetFields(n) {
  const d = APO.defs[n.type];
  if (d && n.type === "Liveprog") return liveprogFields(n);
  return (d && d.fields) ? d.fields : [];
}

/* ---------- Liveprog: one value widget per key=value pair ---------- */

function parseLiveprogParams(s) {
  const pairs = [];
  String(s || "").split(/\s+/).forEach(tok => {
    if (!tok) return;
    const m = tok.match(/^(\w+)=(.*)$/);
    if (m && m[2] !== "" && isFinite(parseFloat(m[2])))
      pairs.push({ k: m[1], v: parseFloat(m[2]), raw: tok });
    else
      pairs.push({ k: tok, v: 0, raw: tok, fixed: true }); // non-numeric: keep as-is
  });
  return pairs;
}

function serializeLiveprogParams(pairs) {
  return pairs.map(pr => pr.fixed ? pr.raw : (pr.k + "=" + pr.v)).join(" ");
}

function liveprogFields(n) {
  const d = APO.defs["Liveprog"] || { fields: [] };
  const out = [];
  for (const f of d.fields) {
    if (f.key === "params") {
      parseLiveprogParams(n.params.params).forEach((pr, i) => {
        if (!pr.fixed)
          out.push({ key: "params", label: pr.k, type: "float", step: 0.01, lpi: i });
      });
    } else out.push(f);
  }
  return out;
}

/* widget value read/write (Liveprog pairs live inside the params string) */
function widgetVal(n, f) {
  if (f.lpi !== undefined) {
    const pr = parseLiveprogParams(n.params.params)[f.lpi];
    return pr ? pr.v : 0;
  }
  return n.params[f.key];
}

function setWidgetVal(n, f, v) {
  if (f.lpi !== undefined) {
    const pairs = parseLiveprogParams(n.params.params);
    if (pairs[f.lpi]) pairs[f.lpi].v = v;
    n.params.params = serializeLiveprogParams(pairs);
    return;
  }
  n.params[f.key] = v;
}

function widgetRectW(n, i) {
  return { x: n.x + WGT_MARGIN, y: n.y + HEAD_H + 4 + i * (WGT_H + WGT_GAP),
           w: NODE_W - WGT_MARGIN * 2, h: WGT_H };
}

function widgetsHeight(n) {
  const f = widgetFields(n);
  return f.length ? f.length * (WGT_H + WGT_GAP) + 2 : 0;
}

/* y offset (world) of the first pin row center */
function pinsTop(n) {
  if (n.type === "Comment") return HEAD_H + 4;
  if (n.type === "DeviceOut") return HEAD_H + 10 + 18; // + summary row
  return HEAD_H + 10 + widgetsHeight(n) + (n.type === "GraphicEQ" ? EQ_H : 0);
}

function nodeHeight(n) {
  if (n.type === "Comment") {
    return HEAD_H + 4 + commentLines(n).length * 13 + 4;
  }
  const rows = Math.max(n.inPins.length, n.outPins.length, 1);
  return pinsTop(n) + rows * ROW_H + 8;
}

/* word-wrap comment text to the node width (world units, 10px font) */
function commentLines(n) {
  const maxPx = NODE_W - 16;
  const lines = [];
  ctx.save();
  ctx.font = "10px Consolas, monospace";
  String((n.params && n.params.text) || "").split("\n").forEach(raw => {
    if (!raw.trim()) { lines.push(""); return; }
    let line = "";
    for (let word of raw.split(" ")) {
      if (!word) continue;
      const cand = line ? line + " " + word : word;
      if (ctx.measureText(cand).width <= maxPx) { line = cand; continue; }
      if (line) { lines.push(line); line = ""; }
      // hard-break a word wider than the node
      while (ctx.measureText(word).width > maxPx && word.length > 1) {
        let lo = 1, hi = word.length, fit = 1;
        while (lo <= hi) {
          const mid = (lo + hi) >> 1;
          if (ctx.measureText(word.slice(0, mid)).width <= maxPx) { fit = mid; lo = mid + 1; }
          else hi = mid - 1;
        }
        lines.push(word.slice(0, fit));
        word = word.slice(fit);
      }
      line = word;
    }
    if (line) lines.push(line);
  });
  ctx.restore();
  return lines;
}

function summaryOffset(n) {
  return (n.type === "DeviceOut") ? 18 : 0;
}

function pinPos(n, side, idx) {
  const y = n.y + pinsTop(n) + idx * ROW_H;
  return { x: side === "in" ? n.x - 0 : n.x + NODE_W, y };
}

function channelColor(ch) {
  return APO.colors[ch] || APO.defaultColor;
}

/* view transform */
function w2s(p) { const v = APO.state.view; return { x: p.x * v.z + v.x, y: p.y * v.z + v.y }; }
function s2w(p) { const v = APO.state.view; return { x: (p.x - v.x) / v.z, y: (p.y - v.y) / v.z }; }

/* ------------------------------------------------------- rendering */

const canvas = document.getElementById("graph");
const ctx = canvas.getContext("2d");

function resizeCanvas() {
  const wrap = document.getElementById("canvas-wrap");
  const dpr = window.devicePixelRatio || 1;
  canvas.width = wrap.clientWidth * dpr;
  canvas.height = wrap.clientHeight * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  draw();
}

function draw() {
  const st = APO.state;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  ctx.setLineDash([]);
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, W, H);
  drawGrid(W, H);
  drawLinks();
  st.nodes.forEach(drawNode);
  if (drag.wire) {
    // wire stretches from the source pin (origin) to the cursor,
    // or snaps to the highlighted target pin
    drawWire(drag.wire.origin, drag.wire.targetPos || drag.wire.pos,
             drag.wire.color || channelColor(drag.wire.from.ch));
    const tip = drag.wire.targetPos || drag.wire.pos;
    ctx.beginPath();
    ctx.arc(tip.x, tip.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = drag.wire.color || channelColor(drag.wire.from.ch);
    ctx.fill();
  }
}

function drawGrid(W, H) {
  const v = APO.state.view;
  const step = 26 * v.z;
  if (step < 8) return;
  ctx.strokeStyle = "rgba(255,255,255,0.035)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = v.x % step; x < W; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, H); }
  for (let y = v.y % step; y < H; y += step) { ctx.moveTo(0, y); ctx.lineTo(W, y); }
  ctx.stroke();
}

function bezier(a, b) {
  if (!b) b = a;
  const dx = Math.max(40, Math.abs(b.x - a.x) * 0.5);
  return [a, { x: a.x + dx, y: a.y }, { x: b.x - dx, y: b.y }, b];
}

function pathWire(a, b) {
  const [p0, p1, p2, p3] = bezier(a, b);
  ctx.beginPath();
  ctx.moveTo(p0.x, p0.y);
  ctx.bezierCurveTo(p1.x, p1.y, p2.x, p2.y, p3.x, p3.y);
}

function drawLinks() {
  const st = APO.state;
  st.links.forEach(l => {
    const src = nodeById(l.from.node), dst = nodeById(l.to.node);
    if (!src || !dst) return;
    const si = (src.outPins || []).indexOf(l.from.ch);
    const di = (dst.inPins || []).indexOf(l.to.ch);
    if (si < 0 || di < 0) return;
    const a = pinPos(src, "out", si), b = pinPos(dst, "in", di);
    const col = channelColor(l.from.ch);
    const selected = st.selLink === l;
    ctx.lineWidth = selected ? 3.5 : 2;
    ctx.strokeStyle = col;
    ctx.globalAlpha = selected ? 1 : 0.85;
    pathWire(w2s(a), w2s(b));
    ctx.stroke();
    ctx.globalAlpha = 1;
    if (selected) { // glow
      ctx.lineWidth = 7; ctx.strokeStyle = col; ctx.globalAlpha = 0.18;
      pathWire(w2s(a), w2s(b)); ctx.stroke(); ctx.globalAlpha = 1;
    }
  });
}

function drawWire(a, b, col) {
  ctx.setLineDash([6, 4]);
  ctx.lineWidth = 2; ctx.strokeStyle = col;
  pathWire(a, b); ctx.stroke();
  ctx.setLineDash([]);
}

function drawNode(n) {
  const st = APO.state;
  const def = APO.defs[n.type];
  const col = def ? def.color : "#555";
  const p = w2s({ x: n.x, y: n.y });
  const w = NODE_W * st.view.z, h = nodeHeight(n) * st.view.z;
  const z = st.view.z;
  const selected = st.sel === n;

  // shadow
  ctx.fillStyle = "rgba(0,0,0,0.4)";
  roundRect(p.x + 3 * z, p.y + 4 * z, w, h, 7 * z); ctx.fill();

  // body
  ctx.fillStyle = n.ghostPins ? "#242830" : "#2b303a";
  roundRect(p.x, p.y, w, h, 7 * z); ctx.fill();
  ctx.strokeStyle = selected ? "#f0b45c" : "rgba(0,0,0,0.55)";
  ctx.lineWidth = selected ? 2 : 1;
  roundRect(p.x, p.y, w, h, 7 * z); ctx.stroke();

  // header
  ctx.fillStyle = col;
  roundRectTop(p.x, p.y, w, HEAD_H * z, 7 * z); ctx.fill();
  ctx.fillStyle = "#fff";
  ctx.font = `600 ${11.5 * z}px "Segoe UI", sans-serif`;
  ctx.textBaseline = "middle";
  const label = (def && def.icon ? def.icon + "  " : "") + (n.name || n.type);
  ctx.fillText(fitText(label, w / z - 44), p.x + 8 * z, p.y + HEAD_H * z / 2 + 1);

  // summary / widgets
  if (n.type === "Comment") {
    const lines = commentLines(n);
    ctx.fillStyle = "#aab3c0";
    ctx.font = `${10 * z}px Consolas, monospace`;
    ctx.textBaseline = "top";
    lines.forEach((ln, i) =>
      ctx.fillText(ln, p.x + 8 * z, p.y + (HEAD_H + 5 + i * 13) * z));
    ctx.textBaseline = "middle";
  } else if (n.type === "DeviceOut") {
    const sum = nodeSummary(n);
    if (sum) {
      ctx.fillStyle = "#9aa4b2";
      ctx.font = `${10 * z}px Consolas, monospace`;
      ctx.fillText(fitText(sum, w / z - 16), p.x + 8 * z, p.y + (HEAD_H + 14) * z);
    }
  } else {
    drawWidgets(n, p, z);
    if (n.type === "GraphicEQ") drawEqCurve(n, p, z);
  }

  // pins
  const drawPins = (pins, side) => pins.forEach((ch, i) => {
    const pos = w2s(pinPos(n, side, i));
    const active = !(side === "in" ? n.ghostPins : false) &&
      (side === "out" ? nodeHasOutChan(n, ch) : true) &&
      (n.activeChans ? n.activeChans.includes(ch) : true);
    ctx.beginPath();
    ctx.arc(pos.x, pos.y, PIN_R * z, 0, 7);
    ctx.fillStyle = active ? channelColor(ch) : "#3a414d";
    ctx.fill();
    ctx.strokeStyle = "#12151a"; ctx.lineWidth = 1; ctx.stroke();
    ctx.fillStyle = active ? "#c4ccd8" : "#57606d";
    ctx.font = `${9.5 * z}px "Segoe UI"`;
    ctx.textAlign = side === "in" ? "left" : "right";
    ctx.fillText(ch, side === "in" ? pos.x + 8 * z : pos.x - 8 * z, pos.y + 1);
    ctx.textAlign = "left";
  });
  drawPins(n.inPins || [], "in");
  drawPins(n.outPins || [], "out");
}

function widgetValueText(f, v) {
  if (f.type === "float" || f.type === "int") return fnum(v);
  if (f.type === "bool") return v ? "on" : "off";
  return String(v ?? "").replace(/\n+/g, " ⏎ ");
}

/* LoudnessCorrection: "volume" follows the live Windows master volume */
function isLiveVolume(n, f) {
  return n.type === "LoudnessCorrection" && f.key === "volume" &&
         n.params.liveVolume;
}

/* ---------- GraphicEQ curve on the card ---------- */

const EQ_F0 = 20, EQ_F1 = 20000, EQ_GMAX = 24;

/* points from the multiline widget: "freq gain" per line / ";"-separated */
function eqPoints(n) {
  return String(n.params.points || "").split(/[\n;]/).map(s => {
    const t = s.trim().split(/\s+/);
    return t.length >= 2 ? [parseFloat(t[0]), parseFloat(t[1])] : null;
  }).filter(pt => pt && isFinite(pt[0]) && isFinite(pt[1]))
    .sort((a, b) => a[0] - b[0]);
}

function setEqPoints(n, pts) {
  n.params.points = pts.map(pt => pt[0] + " " + pt[1]).join("\n");
}

/* curve area in world coords + dB scale (auto from points, min ±6) */
function eqCurveRect(n) {
  return { x: n.x + 6, y: n.y + HEAD_H + 4 + widgetsHeight(n),
           w: NODE_W - 12, h: EQ_H - 8 };
}

function eqRange(n) {
  const pts = eqPoints(n);
  let lo = -6, hi = 6;
  pts.forEach(pt => { if (pt[1] > hi) hi = pt[1]; if (pt[1] < lo) lo = pt[1]; });
  const pad = Math.max(2, (hi - lo) * 0.15);
  return { lo: lo - pad, hi: hi + pad };
}

/* port of APO helpers/GainIterator.cpp: linear in dB, log-frequency,
   constant gain outside the point range */
function eqGainAt(pts, f) {
  if (!pts.length) return 0;
  if (f <= pts[0][0]) return pts[0][1];
  if (f >= pts[pts.length - 1][0]) return pts[pts.length - 1][1];
  for (let i = 1; i < pts.length; i++) {
    if (f <= pts[i][0]) {
      const lf = Math.log(f);
      const t = (lf - Math.log(pts[i - 1][0])) /
                (Math.log(pts[i][0]) - Math.log(pts[i - 1][0]));
      return pts[i - 1][1] + t * (pts[i][1] - pts[i - 1][1]);
    }
  }
  return pts[pts.length - 1][1];
}

function eqX(r, f) { return r.x + Math.log(Math.max(f, EQ_F0) / EQ_F0) / Math.log(EQ_F1 / EQ_F0) * r.w; }
function eqY(r, g, sc) { return r.y + (1 - (g - sc.lo) / (sc.hi - sc.lo)) * r.h; }
function eqFreqOf(r, wx) { return EQ_F0 * Math.pow(EQ_F1 / EQ_F0, (wx - r.x) / r.w); }
function eqGainOf(r, wy, sc) { return sc.lo + (1 - (wy - r.y) / r.h) * (sc.hi - sc.lo); }
function eqSnapFreq(f) {
  if (f >= 1000) return Math.round(f / 10) * 10;
  if (f >= 100) return Math.round(f);
  return Math.round(f * 10) / 10;
}
function eqSnapGain(g) { return Math.round(g * 10) / 10; }

function drawEqCurve(n, p, z) {
  const x0 = p.x + 6 * z, y0 = p.y + (HEAD_H + 4 + widgetsHeight(n)) * z;
  const ww = (NODE_W - 12) * z, hh = (EQ_H - 8) * z;

  ctx.fillStyle = "#171b22";
  roundRect(x0, y0, ww, hh, 3.5 * z); ctx.fill();
  ctx.strokeStyle = "rgba(0,0,0,0.45)"; ctx.lineWidth = 1;
  roundRect(x0, y0, ww, hh, 3.5 * z); ctx.stroke();

  // frozen dB scale (from a previous drag) — points are always fresh
  const sc = (drag.mode === "eqpoint" && drag.eq.node === n) ? drag.eq.sc
           : (n._eqFrozen || eqRange(n));
  const pts = eqPoints(n);
  const X = f => x0 + Math.log(Math.max(f, EQ_F0) / EQ_F0) / Math.log(EQ_F1 / EQ_F0) * ww;
  const Y = g => y0 + (1 - (g - sc.lo) / (sc.hi - sc.lo)) * hh;

  // everything below is clipped to the panel: a point dragged beyond the
  // frozen range must not paint outside the card
  ctx.save();
  roundRect(x0, y0, ww, hh, 3.5 * z); ctx.clip();

  // 0 dB reference
  ctx.strokeStyle = "rgba(255,255,255,0.14)";
  ctx.beginPath(); ctx.moveTo(x0 + 1, Y(0)); ctx.lineTo(x0 + ww - 1, Y(0)); ctx.stroke();

  // response curve
  const col = (APO.defs[n.type] || {}).color || "#0e7490";
  ctx.beginPath();
  const N = 48;
  for (let i = 0; i <= N; i++) {
    const f = EQ_F0 * Math.pow(EQ_F1 / EQ_F0, i / N);
    const x = X(f), y = Y(eqGainAt(pts, f));
    if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
  }
  ctx.strokeStyle = col; ctx.lineWidth = 1.6 * z; ctx.stroke();

  // node dots (the one being dragged is highlighted)
  for (let i = 0; i < pts.length; i++) {
    const pt = pts[i];
    ctx.beginPath();
    ctx.arc(X(pt[0]), Y(pt[1]),
            (drag.mode === "eqpoint" && drag.eq.node === n && drag.eq.idx === i
             ? 3.6 : 2.4) * z, 0, 7);
    ctx.fillStyle = (drag.mode === "eqpoint" && drag.eq.node === n &&
                     drag.eq.idx === i) ? "#f0b45c" : "#e6ebf2";
    ctx.fill();
    ctx.strokeStyle = "#12151a"; ctx.lineWidth = 1; ctx.stroke();
  }
  ctx.restore();
}

function drawWidgets(n, p, z) {
  const fields = widgetFields(n);
  if (!fields.length) return;
  const def = APO.defs[n.type];
  fields.forEach((f, i) => {
    const r = widgetRectW(n, i);
    const a = w2s({ x: r.x, y: r.y });
    const ww = r.w * z, wh = r.h * z;
    const v = widgetVal(n, f);

    // strip
    ctx.fillStyle = "#1c2028";
    roundRect(a.x, a.y, ww, wh, 3.5 * z); ctx.fill();
    ctx.strokeStyle = "rgba(0,0,0,0.45)"; ctx.lineWidth = 1;
    roundRect(a.x, a.y, ww, wh, 3.5 * z); ctx.stroke();

    // numeric progress fill (min..max)
    if ((f.type === "float" || f.type === "int") &&
        f.min !== undefined && f.max !== undefined) {
      const num = Number(v) || 0;
      const frac = Math.min(1, Math.max(0, (num - f.min) / (f.max - f.min)));
      if (frac > 0.01) {
        ctx.save();
        roundRect(a.x, a.y, ww, wh, 3.5 * z); ctx.clip();
        ctx.fillStyle = (def ? def.color : "#555") + "55";
        ctx.fillRect(a.x, a.y, ww * frac, wh);
        ctx.restore();
      }
    }

    ctx.textBaseline = "middle";
    ctx.font = `${9 * z}px "Segoe UI"`;
    ctx.fillStyle = "#8f99a8";
    ctx.fillText(fitText(f.label, ww / z * 0.55), a.x + 6 * z, a.y + wh / 2 + 0.5);

    ctx.font = `${9.5 * z}px Consolas, monospace`;
    const live = isLiveVolume(n, f);
    ctx.fillStyle = live ? "#7bc96f" : "#e6ebf2";
    const val = live ? "⟳ " + widgetValueText(f, v) : widgetValueText(f, v);
    const arrowW = f.type === "combo" ? 11 * z : 0;
    ctx.textAlign = "right";
    ctx.fillText(fitText(val, ww / z - 12 - (arrowW / z)), a.x + ww - arrowW - 5 * z, a.y + wh / 2 + 0.5);
    ctx.textAlign = "left";
    if (f.type === "combo") { // dropdown caret
      ctx.fillStyle = "#8f99a8";
      const cx = a.x + ww - 8 * z, cy = a.y + wh / 2;
      ctx.beginPath();
      ctx.moveTo(cx - 3.2 * z, cy - 2 * z);
      ctx.lineTo(cx + 3.2 * z, cy - 2 * z);
      ctx.lineTo(cx, cy + 2.4 * z);
      ctx.closePath(); ctx.fill();
    }
  });
}

function nodeSummary(n) {
  const p = n.params;
  switch (n.type) {
    case "DeviceIn": return (p.device || "All") + " · " + (n.outPins || deviceChannelsOf(n)).join(" ");
    case "DeviceOut": {
      const conn = n.activeChans || [];
      return conn.length ? "→ " + conn.join(" ") : "нет подключений";
    }
    case "Copy": return String(p.routing || "").split("\n")[0] + (String(p.routing || "").includes("\n") ? " …" : "");
    case "Preamp": return fnum(p.gain) + " dB";
    case "Peaking": return fnum(p.freq) + " Hz " + (p.gain >= 0 ? "+" : "") + fnum(p.gain) + " dB Q" + fnum(p.q);
    case "LowPass": case "HighPass":
      return fnum(p.freq) + " Hz N" + p.order + (Number(p.order) === 2 ? " Q" + fnum(p.q) : "");
    case "LowShelf": case "HighShelf":
      return fnum(p.freq) + " Hz " + (p.gain >= 0 ? "+" : "") + fnum(p.gain) + " dB";
    case "BandPass": case "Notch": case "AllPass":
      return fnum(p.freq) + " Hz Q" + fnum(p.q);
    case "Linkwitz": return fnum(p.f0) + "→" + fnum(p.fp) + " Hz";
    case "GraphicEQ": return String(p.points || "").split("\n").length + " pts";
    case "Delay": return fnum(p.delay) + " " + p.unit;
    case "Convolution": return p.file;
    case "IIR": return "N" + p.order + " · " +
      String(p.coefficients || "").split(/\s+/).filter(Boolean).length + " coefs";
    case "LoudnessCorrection":
      return (Number(p.state) ? "ON" : "off") + " LS" + fnum(p.lowShelfFreq) +
        " HS" + fnum(p.highShelfFreq) +
        (Number(p.subsonicState) ? " SUB" + fnum(p.subsonicCutoff) : "");
    case "Include": return p.file;
    case "Stage": return p.stage;
    case "Comment": return "";
  }
  return "";
}

function fitText(s, maxPx) {
  s = String(s);
  if (ctx.measureText(s).width <= maxPx) return s;
  while (s.length > 1 && ctx.measureText(s + "…").width > maxPx) s = s.slice(0, -1);
  return s + "…";
}

function fnum(v) {
  const f = Number(v);
  if (!isFinite(f)) return String(v);
  return (Math.round(f * 1000) / 1000).toString();
}

function roundRect(x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function roundRectTop(x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x, y + h);
  ctx.lineTo(x, y + r);
  ctx.arcTo(x, y, x + r, y, r);
  ctx.lineTo(x + w - r, y);
  ctx.arcTo(x + w, y, x + w, y + r, r);
  ctx.lineTo(x + w, y + h);
  ctx.closePath();
}

/* ------------------------------------------------------- hit testing */

function pinAt(sp) {
  /* screen-space hit test: pin stays clickable at any zoom */
  const st = APO.state;
  let best = null, bestD = 12 * 12;
  for (const n of st.nodes) {
    for (const side of ["out", "in"]) {
      const pins = side === "out" ? (n.outPins || []) : (n.inPins || []);
      for (let i = 0; i < pins.length; i++) {
        const pos = w2s(pinPos(n, side, i));
        const dx = sp.x - pos.x, dy = sp.y - pos.y;
        const d = dx * dx + dy * dy;
        if (d <= bestD) { bestD = d; best = { node: n, side, ch: pins[i], idx: i }; }
      }
    }
  }
  return best;
}

function dropTarget(sp, from) {
  /* resolve a wire drop: exact input pin, or the node body —
     a new input pin for the wire's channel is created on drop */
  const pin = pinAt(sp);
  if (pin && pin.side === "in" && pin.node.id !== from.node) return pin;
  const n = nodeAt(s2w(sp));
  if (!n || n.id === from.node) return null;
  return { node: n, side: "in", ch: from.ch, idx: (n.inPins || []).indexOf(from.ch) };
}

function widgetAt(sp) {
  /* screen-space hit test for on-card widgets */
  const st = APO.state;
  for (let i = st.nodes.length - 1; i >= 0; i--) {
    const n = st.nodes[i];
    const fields = widgetFields(n);
    if (!fields.length) continue;
    // GraphicEQ: the curve area acts as the interactive response editor
    if (n.type === "GraphicEQ") {
      const cy = n.y + HEAD_H + 4 + widgetsHeight(n);
      const a = w2s({ x: n.x + 6, y: cy });
      const b = w2s({ x: n.x + NODE_W - 6, y: cy + EQ_H - 8 });
      const pi = fields.findIndex(f => f.key === "points");
      if (pi >= 0 && sp.x >= a.x && sp.x <= b.x && sp.y >= a.y && sp.y <= b.y)
        return { node: n, field: fields[pi], idx: pi, curve: true };
    }
    for (let k = 0; k < fields.length; k++) {
      const r = widgetRectW(n, k);
      const a = w2s({ x: r.x, y: r.y }), b = w2s({ x: r.x + r.w, y: r.y + r.h });
      if (sp.x >= a.x && sp.x <= b.x && sp.y >= a.y && sp.y <= b.y)
        return { node: n, field: fields[k], idx: k };
    }
  }
  return null;
}

function nodeAt(wp) {
  const st = APO.state;
  for (let i = st.nodes.length - 1; i >= 0; i--) {
    const n = st.nodes[i];
    if (wp.x >= n.x && wp.x <= n.x + NODE_W &&
        wp.y >= n.y && wp.y <= n.y + nodeHeight(n)) return n;
  }
  return null;
}

function linkAt(wp) {
  const st = APO.state;
  const tol = 6 / st.view.z;
  for (const l of st.links) {
    const src = nodeById(l.from.node), dst = nodeById(l.to.node);
    if (!src || !dst) continue;
    const si = (src.outPins || []).indexOf(l.from.ch);
    const di = (dst.inPins || []).indexOf(l.to.ch);
    if (si < 0 || di < 0) continue;
    const a = pinPos(src, "out", si), b = pinPos(dst, "in", di);
    // sample bezier
    const [p0, p1, p2, p3] = bezier(a, b);
    for (let t = 0; t <= 1.0001; t += 0.04) {
      const mt = 1 - t;
      const x = mt * mt * mt * p0.x + 3 * mt * mt * t * p1.x + 3 * mt * t * t * p2.x + t * t * t * p3.x;
      const y = mt * mt * mt * p0.y + 3 * mt * mt * t * p1.y + 3 * mt * t * t * p2.y + t * t * t * p3.y;
      if ((wp.x - x) ** 2 + (wp.y - y) ** 2 <= tol * tol) return l;
    }
  }
  return null;
}

/* ------------------------------------------------------- widget editors */

let wgtEditor = null;

function closeWidgetEditor() {
  if (!wgtEditor) return;
  const el = wgtEditor; wgtEditor = null;
  el.remove();
}

function widgetScreenRect(hit) {
  const z = APO.state.view.z;
  if (hit.idx < 0) { // node body (comment editing)
    const a = w2s({ x: hit.node.x + WGT_MARGIN, y: hit.node.y + HEAD_H + 4 });
    return { x: a.x, y: a.y, w: (NODE_W - WGT_MARGIN * 2) * z, h: 70 * z };
  }
  const r = widgetRectW(hit.node, hit.idx);
  const a = w2s({ x: r.x, y: r.y });
  return { x: a.x, y: a.y, w: r.w * z, h: r.h * z };
}

function openTextEditor(hit, multiline) {
  closeWidgetEditor();
  const n = hit.node, f = hit.field;
  const rect = widgetScreenRect(hit);
  const ed = document.createElement(multiline ? "textarea" : "input");
  ed.className = "wgt-edit";
  ed.value = widgetVal(n, f) ?? "";
  ed.spellcheck = false;
  ed.style.left = rect.x + "px";
  ed.style.top = rect.y + "px";
  ed.style.width = Math.max(rect.w, 170) + "px";
  if (multiline) { ed.style.height = Math.max(rect.h * 4, 96) + "px"; }
  const wrap = document.getElementById("canvas-wrap");
  const commit = () => {
    if (!ed.parentNode) return;
    if (ed.value !== String(widgetVal(n, f) ?? "")) {
      setWidgetVal(n, f, ed.value);
      delete n._eqFrozen;
      relayoutPins(); UI.inspector(); draw(); scheduleAuto();
    }
    closeWidgetEditor();
  };
  ed.addEventListener("keydown", ev => {
    ev.stopPropagation();
    if (ev.key === "Enter" && (!multiline || ev.ctrlKey)) { ev.preventDefault(); commit(); }
    if (ev.key === "Escape") closeWidgetEditor();
  });
  ed.addEventListener("blur", commit);
  wrap.appendChild(ed);
  wgtEditor = ed;
  ed.focus(); ed.select();
}

function openDropdown(hit) {
  closeWidgetEditor();
  const n = hit.node, f = hit.field;
  const rect = widgetScreenRect(hit);
  const dd = document.createElement("div");
  dd.className = "wgt-drop";
  (f.options || []).forEach(o => {
    const it = document.createElement("div");
    it.textContent = o;
    if (String(n.params[f.key]) === String(o)) it.classList.add("on");
    it.addEventListener("mousedown", ev => {
      ev.stopPropagation();
      if (n.type === "DeviceIn" && f.key === "preset" && o !== "Custom") {
        // switching a preset must never break existing wiring:
        // merge new preset channels with the current ones -> Custom list
        const cur = deviceChannelsOf(n);
        const merged = sortChans([...new Set([...cur, ...(APO.presets[o] || [])])]);
        n.params.preset = "Custom";
        n.params.channels = merged.join(" ");
      } else {
        n.params[f.key] = o; // combos keep their string value ("0"/"1" etc.)
      }
      closeWidgetEditor();
      relayoutPins(); UI.inspector(); draw(); scheduleAuto();
    });
    dd.appendChild(it);
  });
  dd.style.left = rect.x + "px";
  dd.style.top = (rect.y + rect.h) + "px";
  dd.style.minWidth = rect.w + "px";
  document.getElementById("canvas-wrap").appendChild(dd);
  wgtEditor = dd;
  setTimeout(() => document.addEventListener("mousedown", function h(ev) {
    if (wgtEditor === dd && !dd.contains(ev.target)) closeWidgetEditor();
    else if (wgtEditor === dd) document.addEventListener("mousedown", h, { once: true });
  }, { once: true }), 0);
}

/* ------------------------------------------------------- interaction */

const drag = { mode: null, node: null, dx: 0, dy: 0, wire: null, panning: false, sx: 0, sy: 0, vx: 0, vy: 0, space: false };

canvas.addEventListener("mousedown", e => {
  const st = APO.state;
  const rect = canvas.getBoundingClientRect();
  const sp = { x: e.clientX - rect.left, y: e.clientY - rect.top };
  const wp = s2w(sp);
  canvas.focus();

  if (e.button === 1 || drag.space) {
    drag.mode = "pan"; drag.sx = e.clientX; drag.sy = e.clientY;
    drag.vx = st.view.x; drag.vy = st.view.y;
    closeWidgetEditor();
    e.preventDefault(); return;
  }
  if (e.button !== 0) return;

  const pin = pinAt(sp);
  if (pin && pin.side === "out") {
    // start a NEW wire from this output (fan-out allowed);
    // existing wires can be moved by dragging their input end
    drag.mode = "wire";
    drag.wire = { from: { node: pin.node.id, ch: pin.ch }, pos: sp, origin: sp,
                  color: channelColor(pin.ch) };
    relayoutPins(); UI.inspector(); draw();
    return;
  }
  if (pin && pin.side === "in") {
    // drag existing link end away
    const l = st.links.find(l => l.to.node === pin.node.id && l.to.ch === pin.ch);
    if (l) {
      drag.mode = "wire";
      drag.wire = { from: { node: l.from.node, ch: l.from.ch }, pos: sp, origin: sp,
                    color: channelColor(l.from.ch), detach: l };
      st.links = st.links.filter(x => x !== l);
      relayoutPins(); draw();
      return;
    }
  }

  // on-card widgets (ComfyUI style)
  const wgt = widgetAt(sp);
  if (wgt) {
    const f = wgt.field;
    st.sel = wgt.node; st.selLink = null;
    closeWidgetEditor();
    // GraphicEQ curve: grab a point (or just select the node)
    if (wgt.curve && f.key === "points") {
      const n = wgt.node;
      // continue with the frozen dB scale from the previous drag (no jump);
      // rescale only happens when points change from elsewhere
      const sc = n._eqFrozen || eqRange(n), r = eqCurveRect(n);
      const pts = eqPoints(n);
      let hit = -1;
      pts.forEach((pt, i) => {
        const a = w2s({ x: eqX(r, pt[0]), y: eqY(r, pt[1], sc) });
        if (Math.hypot(sp.x - a.x, sp.y - a.y) <= 10) hit = i;
      });
      if (hit >= 0) {
        drag.mode = "eqpoint";
        drag.eq = { node: n, idx: hit, sc, r };
        UI.inspector(); draw();
        return;
      }
      // empty curve area: drag the node itself (not a dead zone)
      drag.mode = "node"; drag.node = n;
      const wpc = s2w(sp);
      drag.dx = wpc.x - n.x; drag.dy = wpc.y - n.y;
      UI.inspector(); draw();
      return;
    }
    if (f.type === "combo") {
      UI.inspector(); draw(); openDropdown(wgt);
      return;
    }
    if (f.type === "bool") {
      wgt.node.params[f.key] = !wgt.node.params[f.key];
      relayoutPins(); UI.inspector(); draw(); scheduleAuto();
      if (f.key === "liveVolume" && wgt.node.params[f.key] && UI.syncLiveVolume)
        UI.syncLiveVolume();
      return;
    }
    if (f.type === "float" || f.type === "int") {
      if (isLiveVolume(wgt.node, f)) { // live value: click = re-sync
        if (UI.syncLiveVolume) UI.syncLiveVolume();
        return;
      }
      drag.mode = "widget";
      drag.wgt = { node: wgt.node, field: f, sx: e.clientX,
                   start: Number(widgetVal(wgt.node, f)) || 0,
                   step: f.step || (f.type === "int" ? 1 : 0.1),
                   min: f.min, max: f.max };
      UI.inspector(); draw();
      return;
    }
    // text / points / routing: inline editor right on click
    UI.inspector(); draw();
    openTextEditor(wgt, f.type === "points" || f.type === "routing");
    return;
  }

  const link = linkAt(wp);
  if (link && !nodeAt(wp)) {
    st.selLink = link; st.sel = null; UI.inspector(); draw();
    drag.mode = "linksel";
    return;
  }

  const n = nodeAt(wp);
  if (n) {
    st.sel = n; st.selLink = null;
    drag.mode = "node"; drag.node = n;
    drag.dx = wp.x - n.x; drag.dy = wp.y - n.y;
    UI.inspector(); draw();
  } else {
    st.sel = null; st.selLink = null;
    UI.inspector(); draw();
  }
});

window.addEventListener("mousemove", e => {
  const st = APO.state;
  if (!drag.mode) {
    // hover feedback: grab cursor over a GraphicEQ point
    const rect = canvas.getBoundingClientRect();
    const sp = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    let cur = "";
    const wgt = widgetAt(sp);
    if (wgt && wgt.curve) {
      const n = wgt.node, sc = n._eqFrozen || eqRange(n), r = eqCurveRect(n);
      for (const pt of eqPoints(n)) {
        const a = w2s({ x: eqX(r, pt[0]), y: eqY(r, pt[1], sc) });
        if (Math.hypot(sp.x - a.x, sp.y - a.y) <= 10) { cur = "grab"; break; }
      }
    }
    if (canvas.style.cursor !== cur) canvas.style.cursor = cur;
    return;
  }
  const rect = canvas.getBoundingClientRect();
  const sp = { x: e.clientX - rect.left, y: e.clientY - rect.top };

  if (drag.mode === "pan") {
    st.view.x = drag.vx + (e.clientX - drag.sx);
    st.view.y = drag.vy + (e.clientY - drag.sy);
    draw(); return;
  }
  if (drag.mode === "widget") {
    const d = drag.wgt;
    const dx = e.clientX - d.sx;
    const steps = Math.round(dx / 6);
    let v = d.start + steps * d.step;
    v = Math.max(d.min ?? -Infinity, Math.min(d.max ?? Infinity, v));
    const dec = (String(d.step).split(".")[1] || "").length;
    v = Number(v.toFixed(dec));
    if (d.field.type === "int") v = Math.round(v);
    if (String(widgetVal(d.node, d.field)) !== String(v)) {
      setWidgetVal(d.node, d.field, v);
      draw(); scheduleAuto();
    }
    return;
  }
  if (drag.mode === "node") {
    const wp = s2w(sp);
    drag.node.x = Math.round(wp.x - drag.dx);
    drag.node.y = Math.round(wp.y - drag.dy);
    draw(); return;
  }
  if (drag.mode === "eqpoint") {
    const wp = s2w(sp);
    const d = drag.eq, n = d.node;
    const pts = eqPoints(n);
    if (pts[d.idx]) {
      let f = eqFreqOf(d.r, wp.x);
      // keep the point between its neighbours (no crossing)
      const flo = d.idx > 0 ? pts[d.idx - 1][0] : EQ_F0;
      const fhi = d.idx < pts.length - 1 ? pts[d.idx + 1][0] : EQ_F1;
      f = Math.min(fhi, Math.max(flo, Math.min(EQ_F1, Math.max(EQ_F0, f))));
      const g = Math.min(EQ_GMAX, Math.max(-EQ_GMAX, eqGainOf(d.r, wp.y, d.sc)));
      pts[d.idx] = [eqSnapFreq(f), eqSnapGain(g)];
      setEqPoints(n, pts);
      draw(); scheduleAuto();
      UI.analyzeLive();            // bottom plot follows the point live
    }
    return;
  }
  if (drag.mode === "wire") {
    const wp = s2w(sp);
    const pin = pinAt(sp);
    let targetPos = null;
    if (pin && ((drag.wire.from.node !== pin.node.id && pin.side === "in") ||
                (pin.side === "out" && !(pin.node.id === drag.wire.from.node && pin.ch === drag.wire.from.ch)))) {
      const t = pinPos(pin.node, pin.side, pin.idx);
      targetPos = w2s(t);
    }
    drag.wire.pos = sp;
    drag.wire.targetPos = targetPos;
    drag.wire.target = pin && pin.side === "in" && pin.node.id !== drag.wire.from.node ? pin : null;
    drag.wire.color = channelColor(drag.wire.from.ch);
    draw(); return;
  }
});

window.addEventListener("mouseup", e => {
  const st = APO.state;
  if (drag.mode === "wire" && drag.wire) {
    const rect = canvas.getBoundingClientRect();
    const sp = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    const target = dropTarget(sp, drag.wire.from);
    if (target) {
      connect(drag.wire.from, { node: target.node.id, ch: target.ch });
    }
    drag.wire = null; relayoutPins(); UI.inspector(); draw(); scheduleAuto();
  }
  if (drag.mode === "widget" || drag.mode === "eqpoint") {
    if (drag.mode === "eqpoint") {
      // keep the dB scale frozen until the next grab (no jump on release),
      // unless a point was dragged outside the range — then rescale to fit
      const pts = eqPoints(drag.eq.node), s = drag.eq.sc;
      if (pts.every(pt => pt[1] >= s.lo && pt[1] <= s.hi))
        drag.eq.node._eqFrozen = { lo: s.lo, hi: s.hi };
      else
        delete drag.eq.node._eqFrozen;
      if (UI.autoAnalyze) UI.analyze();   // immediate final analysis
    }
    relayoutPins(); UI.inspector(); draw(); scheduleAuto();
  }
  drag.mode = null;
});

function connect(from, to) {
  const st = APO.state;
  const dup = st.links.find(l => l.from.node === from.node && l.from.ch === from.ch &&
                                 l.to.node === to.node && l.to.ch === to.ch);
  if (dup) return;
  // Sigma-style wiring: several wires into one input pin SUM there;
  // a wire into a pin of another channel remaps the channel
  st.links.push({ from, to });
  relayoutPins();
}

canvas.addEventListener("dblclick", e => {
  const rect = canvas.getBoundingClientRect();
  const sp = { x: e.clientX - rect.left, y: e.clientY - rect.top };
  const wgt = widgetAt(sp);
  if (wgt) {
    const f = wgt.field;
    // GraphicEQ curve: double-click adds a point, on a dot — removes it
    if (wgt.curve && f.key === "points") {
      // dblclick on a dot removes it, on empty space adds a point
      const n = wgt.node;
      const sc = n._eqFrozen || eqRange(n), r = eqCurveRect(n);
      const pts = eqPoints(n);
      let hit = -1;
      pts.forEach((pt, i) => {
        const a = w2s({ x: eqX(r, pt[0]), y: eqY(r, pt[1], sc) });
        if (Math.hypot(sp.x - a.x, sp.y - a.y) <= 8) hit = i;
      });
      if (hit >= 0) {
        if (pts.length > 1) pts.splice(hit, 1);
      } else {
        const wp = s2w(sp);
        const fr = Math.min(EQ_F1, Math.max(EQ_F0, eqFreqOf(r, wp.x)));
        const ga = Math.min(EQ_GMAX, Math.max(-EQ_GMAX, eqGainOf(r, wp.y, sc)));
        pts.push([eqSnapFreq(fr), eqSnapGain(ga)]);
        pts.sort((a, b) => a[0] - b[0]);
      }
      setEqPoints(n, pts);
      delete n._eqFrozen;
      relayoutPins(); UI.inspector(); draw(); scheduleAuto();
      return;
    }
    if (f.type === "float" || f.type === "int" || f.type === "text")
      openTextEditor(wgt, false);
    else if (f.type === "points" || f.type === "routing")
      openTextEditor(wgt, true);
    return;
  }
  const n = nodeAt(s2w(sp));
  if (n && n.type === "Comment")
    openTextEditor({ node: n, field: { key: "text", type: "text" }, idx: -1 }, true);
});

canvas.addEventListener("wheel", e => {
  const st = APO.state;
  e.preventDefault();
  closeWidgetEditor();
  const rect = canvas.getBoundingClientRect();
  const sp = { x: e.clientX - rect.left, y: e.clientY - rect.top };
  const oldZ = st.view.z;
  const z = Math.min(2.5, Math.max(0.25, oldZ * (e.deltaY < 0 ? 1.12 : 0.89)));
  st.view.x = sp.x - (sp.x - st.view.x) * z / oldZ;
  st.view.y = sp.y - (sp.y - st.view.y) * z / oldZ;
  st.view.z = z;
  draw();
}, { passive: false });

window.addEventListener("keydown", e => {
  if (e.code === "Space" && document.activeElement === canvas) { drag.space = true; e.preventDefault(); }
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" ||
      e.target.tagName === "SELECT") return;
  if (e.key === "Delete" || e.key === "Backspace") {
    const st = APO.state;
    if (st.selLink) { st.links = st.links.filter(l => l !== st.selLink); st.selLink = null; relayoutPins(); draw(); scheduleAuto(); }
    else if (st.sel) { deleteNode(st.sel.id); draw(); scheduleAuto(); }
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") {
    e.preventDefault();
    const st = APO.state;
    if (st.sel) {
      const n = st.sel;
      const copy = addNode(n.type, n.x + 30, n.y + 30, JSON.parse(JSON.stringify(n.params)));
      copy.name = n.name + " copy";
      st.sel = copy; UI.inspector(); draw();
    }
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault(); UI.saveGraph();
  }
});
window.addEventListener("keyup", e => { if (e.code === "Space") drag.space = false; });

/* ------------------------------------------------------- API for UI */

APO.api.addNodeAt = (type, x, y) => {
  const n = addNode(type, x, y);
  APO.state.sel = n;
  UI.inspector(); relayoutPins(); draw(); scheduleAuto();
  return n;
};

APO.api.serialize = () => JSON.parse(JSON.stringify({
  nodes: APO.state.nodes, links: APO.state.links, view: APO.state.view,
}));

APO.api.load = (graph) => {
  const st = makeState();
  st.view = graph.view || st.view;
  APO.state = st;
  (graph.nodes || []).forEach(n => {
    const node = addNode(n.type, n.x, n.y, n.params);
    node.id = n.id || node.id;
    node.name = n.name || node.name;
  });
  (graph.links || []).forEach(l => {
    if (nodeById(l.from.node) && nodeById(l.to.node))
      st.links.push({ from: l.from, to: l.to });
  });
  relayoutPins();
  // keep nextId above max numeric id
  APO.state.nodes.forEach(n => {
    const m = /^n(\d+)$/.exec(n.id);
    if (m) nextId = Math.max(nextId, Number(m[1]) + 1);
  });
  draw();
};

APO.api.centerView = () => {
  const st = APO.state;
  if (!st.nodes.length) return;
  let minX = 1e9, minY = 1e9, maxX = -1e9, maxY = -1e9;
  st.nodes.forEach(n => {
    minX = Math.min(minX, n.x); minY = Math.min(minY, n.y);
    maxX = Math.max(maxX, n.x + NODE_W); maxY = Math.max(maxY, n.y + nodeHeight(n));
  });
  const W = canvas.clientWidth, H = canvas.clientHeight;
  const z = Math.min(1.2, Math.max(0.3, Math.min(W / (maxX - minX + 80), H / (maxY - minY + 80))));
  st.view = { z, x: (W - (maxX + minX) * z) / 2, y: (H - (maxY + minY) * z) / 2 };
  draw();
};

/* auto-analyze + autosave hooks (wired by ui.js) */
let autoTimer = null;
function scheduleAuto() {
  if (UI.onGraphChanged) {
    clearTimeout(autoTimer);
    autoTimer = setTimeout(() => UI.onGraphChanged(), 350);
  }
}
const _origConnect = connect;
connect = function (f, t) { _origConnect(f, t); scheduleAuto(); };

window.addEventListener("resize", resizeCanvas);
