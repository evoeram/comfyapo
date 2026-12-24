/* ComfyAPO UI layer: palette, inspector, toolbar, analysis plot, server API. */
"use strict";

const UI = window.UI = {
  info: null, graphName: "untitled", autoAnalyze: true, lastAnalysis: null,

  async boot() {
    this.info = await fetch("/api/apo/info").then(r => r.json());
    APO.defs = this.info.filter_defs;
    APO.presets = this.info.channel_presets;
    APO.chanOrder = this.info.channel_order || null;
    APO.colors = CHANNEL_COLORS_SAFE();
    APO.defaultColor = "#9aa4b2";

    APO.state = makeState();
    this.palette();
    this.inspector();
    this.wireToolbar();
    this.wirePlot();
    resizeCanvas();

    // demo graph or last saved
    const demo = this.demoGraph();
    const local = localStorage.getItem("comfyapo.autosave");
    if (local) { try { APO.api.load(JSON.parse(local)); } catch (e) { APO.api.load(demo); } }
    else APO.api.load(demo);
    APO.api.centerView();
    this.refreshGraphList();
    this.onGraphChanged();

    // live Windows volume: initial sync + re-analyze when it changes
    await this.syncLiveVolume();
    setInterval(async () => {
      if (document.hidden || this._volInFlight) return;
      if (!APO.state.nodes.some(n => n.type === "LoudnessCorrection" &&
                                     n.params.liveVolume)) return;
      this._volInFlight = true;
      try {
        const before = APO.liveDb;
        const db = await this.syncLiveVolume();
        if (db !== null && before !== null && db !== before && this.autoAnalyze)
          this.analyze();
      } catch (e) { /* server down: just skip this tick */ }
      finally { this._volInFlight = false; }
    }, 100);
  },

  status(msg, cls) {
    const el = document.getElementById("tb-status");
    el.textContent = msg; el.className = cls || "";
  },

  /* ---------------- palette ---------------- */
  palette() {
    const pal = document.getElementById("palette");
    const kinds = { routing: "Routing", eq: "EQ / Filters", time: "Time", other: "Other" };
    for (const [kind, title] of Object.entries(kinds)) {
      const g = document.createElement("div"); g.className = "pal-group";
      g.innerHTML = `<div class="pal-title">${title}</div>`;
      for (const type of (this.info.filter_kinds || FILTER_KINDS_FALLBACK())[kind] || []) {
        const def = this.info.filter_defs[type];
        const item = document.createElement("div");
        item.className = "pal-item"; item.draggable = true;
        item.innerHTML = `<div class="pal-icon" style="background:${def.color}">${def.icon}</div><span>${def.label}</span>`;
        item.title = def.desc || "";
        item.addEventListener("dragstart", ev => {
          ev.dataTransfer.setData("text/apo-type", type);
        });
        item.addEventListener("dblclick", () => {
          const c = APO.api.centerPos ? APO.api.centerPos() : { x: 100, y: 100 };
          APO.api.addNodeAt(type, c.x, c.y);
        });
        g.appendChild(item);
      }
      pal.appendChild(g);
    }
    // drop on canvas
    const wrap = document.getElementById("canvas-wrap");
    wrap.addEventListener("dragover", e => e.preventDefault());
    wrap.addEventListener("drop", e => {
      e.preventDefault();
      const type = e.dataTransfer.getData("text/apo-type");
      if (!type) return;
      const rect = canvas.getBoundingClientRect();
      const wp = s2w({ x: e.clientX - rect.left, y: e.clientY - rect.top });
      APO.api.addNodeAt(type, Math.round(wp.x), Math.round(wp.y));
    });
  },

  /* ---------------- inspector ---------------- */
  inspector() {
    const el = document.getElementById("inspector");
    const st = APO.state;
    if (st.selLink) {
      const l = st.selLink;
      el.innerHTML = `<div class="insp-title">Wire</div>
        <div class="insp-desc">${l.from.ch} → ${l.to.ch}</div>
        <div class="insp-actions"><button class="del" id="insp-del">Delete wire</button></div>`;
      el.querySelector("#insp-del").onclick = () => {
        st.links = st.links.filter(x => x !== l);
        st.selLink = null; relayoutPins(); this.inspector(); draw(); this.onGraphChanged();
      };
      return;
    }
    const n = st.sel;
    if (!n) { el.innerHTML = `<div class="insp-empty">Выберите узел</div>`; return; }
    const def = this.info.filter_defs[n.type];
    let html = `
      <div class="insp-title">
        <div class="pal-icon" style="background:${def.color}">${def.icon}</div>
        <input id="insp-name" value="${esc(n.name)}">
      </div>
      <div class="insp-desc">${def.desc || ""}</div>`;
    def.fields.forEach(f => { html += this.fieldHTML(f, n.params[f.key]); });
    html += `<div class="insp-actions">
      <button id="insp-del" class="del">Delete</button>
      <button id="insp-dup">Duplicate</button></div>`;
    el.innerHTML = html;

    el.querySelector("#insp-name").oninput = e => { n.name = e.target.value; draw(); scheduleAuto(); };
    def.fields.forEach(f => this.bindField(el, f, n));
    el.querySelector("#insp-del").onclick = () => { deleteNode(n.id); draw(); this.onGraphChanged(); };
    el.querySelector("#insp-dup").onclick = () => {
      const copy = addNode(n.type, n.x + 30, n.y + 30, JSON.parse(JSON.stringify(n.params)));
      copy.name = n.name + " copy"; APO.state.sel = copy;
      this.inspector(); relayoutPins(); draw();
    };
  },

  fieldHTML(f, val) {
    const v = esc(String(val ?? ""));
    if (f.type === "combo") {
      const opts = f.options.map(o => `<option ${o === val ? "selected" : ""}>${esc(o)}</option>`).join("");
      return `<div class="insp-field"><label>${f.label}</label><select data-key="${f.key}">${opts}</select></div>`;
    }
    if (f.type === "float" || f.type === "int") {
      return `<div class="insp-field"><label>${f.label}</label>
        <input type="number" data-key="${f.key}" value="${v}"
          step="${f.step ?? 1}" ${f.min != null ? `min="${f.min}"` : ""} ${f.max != null ? `max="${f.max}"` : ""}></div>`;
    }
    if (f.type === "points" || f.type === "routing") {
      return `<div class="insp-field"><label>${f.label}</label>
        <textarea data-key="${f.key}" rows="5" spellcheck="false">${v}</textarea>
        <div class="insp-hint">${f.hint || ""}</div></div>`;
    }
    return `<div class="insp-field"><label>${f.label}</label>
      <input type="text" data-key="${f.key}" value="${v}" spellcheck="false">
      <div class="insp-hint">${f.hint || ""}</div></div>`;
  },

  bindField(el, f, n) {
    const input = el.querySelector(`[data-key="${f.key}"]`);
    if (!input) return;
    input.addEventListener("input", () => {
      let v = input.value;
      if (f.type === "float") v = parseFloat(v) || 0;
      if (f.type === "int") v = parseInt(v) || 0;
      n.params[f.key] = v;
      if (f.key === "routing" || f.key === "preset" || f.key === "channels") relayoutPins();
      draw(); scheduleAuto();
    });
  },

  /* ---------------- toolbar ---------------- */
  wireToolbar() {
    const $ = id => document.getElementById(id);
    $("tb-new").onclick = () => {
      if (!confirm("Новый граф?")) return;
      APO.api.load({ nodes: [], links: [] });
      addDemoSkeleton();
      this.graphName = "untitled"; $("tb-name").value = "untitled";
      APO.api.centerView(); this.onGraphChanged();
    };
    $("tb-save").onclick = () => this.saveGraph();
    $("tb-open").onclick = () => this.openGraph();
    $("tb-delete").onclick = async () => {
      const name = $("tb-graphs").value;
      if (!name || !confirm("Удалить граф '" + name + "'?")) return;
      await fetch("/api/apo/graph?name=" + encodeURIComponent(name), { method: "DELETE" });
      this.refreshGraphList();
    };
    $("tb-graphs").addEventListener("change", () => {
      if ($("tb-graphs").value) this.openGraph();
    });
    $("tb-compile").onclick = () => this.compile(false);
    $("tb-import").onclick = () => this.importConfig();
    $("tb-install").onclick = () => this.compile(true);
    $("tb-analyze").onclick = () => this.analyze();
    $("tb-autoanalyze").addEventListener("change", e => {
      this.autoAnalyze = e.target.checked;
      if (this.autoAnalyze) this.analyze();
    });
    $("tb-target").value = this.info.default_target || "";
    $("tb-name").value = this.graphName;
    $("modal-close").onclick = () => { document.getElementById("modal-back").hidden = true; };
  },

  async refreshGraphList() {
    const info = await fetch("/api/apo/info").then(r => r.json());
    const sel = document.getElementById("tb-graphs");
    sel.innerHTML = `<option value="">— open —</option>` +
      info.graphs.map(g => `<option>${esc(g)}</option>`).join("");
  },

  async saveGraph() {
    const name = document.getElementById("tb-name").value.trim() || "untitled";
    this.graphName = name;
    const r = await fetch("/api/apo/graph", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, graph: APO.api.serialize() }),
    }).then(r => r.json());
    if (r.error) return this.status(r.error, "err");
    this.status("saved: " + name, "ok");
    this.refreshGraphList();
  },

  async openGraph() {
    const name = document.getElementById("tb-graphs").value;
    if (!name) return;
    const r = await fetch("/api/apo/graph?name=" + encodeURIComponent(name)).then(r => r.json());
    if (r.error) return this.status(r.error, "err");
    APO.api.load(r.graph);
    this.graphName = name;
    document.getElementById("tb-name").value = name;
    APO.api.centerView(); this.inspector(); this.onGraphChanged();
  },

  showModal(title, body, buttons) {
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").textContent = body;
    const foot = document.getElementById("modal-foot");
    foot.innerHTML = "";
    (buttons || []).forEach(b => {
      const btn = document.createElement("button");
      btn.textContent = b.label;
      btn.onclick = () => { document.getElementById("modal-back").hidden = true; b.action && b.action(); };
      foot.appendChild(btn);
    });
    document.getElementById("modal-back").hidden = false;
  },

  async importConfig() {
    const path = document.getElementById("tb-target").value.trim() || this.info.default_target;
    const r = await fetch("/api/apo/import", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    }).then(r => r.json());
    if (r.error) return this.status(r.error, "err");
    APO.api.load(r.graph);
    const name = (path.split(/[\\/]/).pop() || "imported").replace(/\.txt$/i, "");
    this.graphName = name;
    document.getElementById("tb-name").value = name;
    APO.api.centerView(); this.inspector(); this.onGraphChanged();
    this.status("imported: " + path + (r.warnings.length ? " (" + r.warnings.length + " warnings)" : ""),
                r.warnings.length ? "" : "ok");
    if (r.warnings.length)
      this.showModal("Импорт: предупреждения", r.warnings.join("\n"), [{ label: "OK" }]);
  },

  async compile(install) {
    const body = { graph: APO.api.serialize(), install };
    if (install) body.target = document.getElementById("tb-target").value.trim() || undefined;
    const r = await fetch("/api/apo/compile", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(r => r.json());
    if (r.error) return this.status(r.error, "err");
    if (r.errors && r.errors.length) {
      this.status(r.errors[0], "err");
      return this.showModal("Ошибки компиляции", r.errors.join("\n"), [{ label: "OK" }]);
    }
    const warn = (r.warnings || []).length ? "\n\n--- warnings ---\n" + r.warnings.join("\n") : "";
    if (install && r.written) {
      this.status("installed: " + r.path, "ok");
      let hint = "";
      if (r.path && r.path.toLowerCase().endsWith("comfyapo\\config.txt"))
        hint = "\n\nНе забудьте добавить в основной config.txt строку:\nInclude: ComfyAPO/config.txt";
      this.showModal("Конфиг установлен", "Записано: " + r.path + warn + hint,
        [{ label: "OK" }]);
    } else {
      this.showModal("config.txt", r.text + warn, [{ label: "OK" }]);
    }
  },

  async analyze() {
    if (this._anlInFlight) return this._anlInFlight;
    this._anlInFlight = this._analyze().finally(() => { this._anlInFlight = null; });
    return this._anlInFlight;
  },

  async _analyze() {
    await this.syncLiveVolume();
    let r;
    try {
      r = await fetch("/api/apo/analyze", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ graph: APO.api.serialize() }),
      }).then(r => r.json());
    } catch (e) {
      this.status("server unreachable — is standalone.py running?", "err");
      return;
    }
    if (r.error) return this.status(r.error, "err");
    this.lastAnalysis = r;
    if (r.errors && r.errors.length) this.status(r.errors[0], "err");
    else this.status("analysis ok", "ok");
    this.drawPlot();
  },

  /* live update while an EQ point is being dragged (throttled) */
  analyzeLive() {
    if (!this.autoAnalyze || this._anlInFlight) return;
    const now = performance.now();
    if (this._liveAnlAt && now - this._liveAnlAt < 150) return;
    this._liveAnlAt = now;
    fetch("/api/apo/analyze", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ graph: APO.api.serialize() }),
    }).then(r => r.json()).then(r => {
      if (r.error || (r.errors && r.errors.length)) return;
      this.lastAnalysis = r;
      this.drawPlot();
    }).catch(() => {});
  },

  onGraphChanged() {
    localStorage.setItem("comfyapo.autosave", JSON.stringify(APO.api.serialize()));
    if (this.autoAnalyze) this.analyze();
  },

  /* LoudnessCorrection "volume for analysis" follows the live Windows
     master volume when the node's "Volume from Windows" switch is on */
  async syncLiveVolume() {
    try {
      const r = await fetch("/api/apo/volume").then(r => r.json());
      if (!r.ok) return null;
      APO.liveDb = r.db;
      let changed = false;
      APO.state.nodes.forEach(n => {
        if (n.type === "LoudnessCorrection" && n.params.liveVolume &&
            Number(n.params.volume) !== r.db) {
          n.params.volume = r.db;
          changed = true;
        }
      });
      if (changed) { this.inspector(); draw(); }
      return r.db;
    } catch (e) { return null; }
  },

  /* ---------------- analysis plot ---------------- */
  wirePlot() {
    this.plotCanvas = document.getElementById("an-plot");
    this.plotCtx = this.plotCanvas.getContext("2d");
    window.addEventListener("resize", () => this.drawPlot());
  },

  drawPlot() {
    const c = this.plotCanvas; if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    const W = c.clientWidth, H = c.clientHeight;
    c.width = W * dpr; c.height = H * dpr;
    const g = this.plotCtx;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);

    const an = this.lastAnalysis;
    const legend = document.getElementById("an-legend");
    legend.innerHTML = "";
    if (!an || !an.channels || !Object.keys(an.channels).length) {
      g.fillStyle = "#5d6675"; g.font = "12px Segoe UI";
      g.fillText("нет данных — соедините Device In с цепочкой фильтров", 20, H / 2);
      return;
    }

    const m = { l: 46, r: 12, t: 10, b: 20 };
    const freqs = an.freqs;
    const fMin = freqs[0], fMax = freqs[freqs.length - 1];
    let dbMin = -24, dbMax = 24;
    for (const ch of Object.keys(an.channels)) {
      for (const d of an.channels[ch]) { dbMin = Math.min(dbMin, d); dbMax = Math.max(dbMax, d); }
    }
    dbMin = Math.floor(Math.max(dbMin - 3, -60) / 6) * 6;
    dbMax = Math.ceil(Math.min(dbMax + 3, 60) / 6) * 6;

    const xOf = f => m.l + (Math.log10(f) - Math.log10(fMin)) /
      (Math.log10(fMax) - Math.log10(fMin)) * (W - m.l - m.r);
    const yOf = db => m.t + (dbMax - db) / (dbMax - dbMin) * (H - m.t - m.b);

    // grid
    g.strokeStyle = "#23262d"; g.lineWidth = 1;
    g.beginPath();
    for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]) {
      if (f < fMin || f > fMax) continue;
      const x = xOf(f); g.moveTo(x, m.t); g.lineTo(x, H - m.b);
    }
    for (let db = dbMin; db <= dbMax; db += 6) {
      const y = yOf(db); g.moveTo(m.l, y); g.lineTo(W - m.r, y);
    }
    g.stroke();
    g.fillStyle = "#5d6675"; g.font = "10px Segoe UI";
    g.textAlign = "center";
    for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]) {
      if (f < fMin || f > fMax) continue;
      g.fillText(f >= 1000 ? (f / 1000) + "k" : f, xOf(f), H - 6);
    }
    g.textAlign = "right";
    for (let db = dbMin; db <= dbMax; db += 6) g.fillText(db + "", m.l - 5, yOf(db) + 3);
    g.textAlign = "left";

    // 0 dB line
    g.strokeStyle = "#3a414d";
    g.beginPath(); g.moveTo(m.l, yOf(0)); g.lineTo(W - m.r, yOf(0)); g.stroke();

    // curves
    for (const [ch, dbs] of Object.entries(an.channels)) {
      const col = channelColor(ch);
      g.strokeStyle = col; g.lineWidth = 1.6;
      g.beginPath();
      dbs.forEach((db, i) => {
        const x = xOf(freqs[i]), y = yOf(db);
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      });
      g.stroke();
      const lg = document.createElement("span");
      lg.className = "lg";
      lg.innerHTML = `<span class="sw" style="background:${col}"></span>${esc(ch)}`;
      legend.appendChild(lg);
    }
  },

  /* ---------------- demo graph ---------------- */
  demoGraph() {
    return {
      nodes: [
        { id: "n1", type: "DeviceIn", name: "Device In", x: 60, y: 80,
          params: { device: "All", preset: "Stereo", channels: "L R" } },
        { id: "n2", type: "Preamp", name: "Preamp", x: 320, y: 60, params: { gain: -3 } },
        { id: "n3", type: "Peaking", name: "Bass lift", x: 560, y: 40,
          params: { freq: 80, gain: 3.5, q: 1.1, channels: "" } },
        { id: "n4", type: "HighPass", name: "Sub cut", x: 560, y: 170,
          params: { freq: 30, order: 4, q: 0.7071, channels: "L R" } },
        { id: "n5", type: "DeviceOut", name: "Device Out", x: 840, y: 110, params: {} },
      ],
      links: [
        { from: { node: "n1", ch: "L" }, to: { node: "n2", ch: "L" } },
        { from: { node: "n1", ch: "R" }, to: { node: "n2", ch: "R" } },
        { from: { node: "n2", ch: "L" }, to: { node: "n3", ch: "L" } },
        { from: { node: "n2", ch: "R" }, to: { node: "n3", ch: "R" } },
        { from: { node: "n3", ch: "L" }, to: { node: "n4", ch: "L" } },
        { from: { node: "n3", ch: "R" }, to: { node: "n4", ch: "R" } },
        { from: { node: "n4", ch: "L" }, to: { node: "n5", ch: "L" } },
        { from: { node: "n4", ch: "R" }, to: { node: "n5", ch: "R" } },
      ],
      view: { x: 0, y: 0, z: 1 },
    };
  },
};

function addDemoSkeleton() {
  const din = APO.api.addNodeAt("DeviceIn", 60, 80);
  const dout = APO.api.addNodeAt("DeviceOut", 480, 80);
  const st = APO.state;
  const chans = deviceChannelsOf(din);
  chans.forEach(ch => connect({ node: din.id, ch }, { node: dout.id, ch }));
}

function CHANNEL_COLORS_SAFE() {
  // mirror of python CHANNEL_COLORS
  return { L: "#4f9cff", R: "#ff5c5c", C: "#ffd24f", LFE: "#b46bff",
    SL: "#37d6a0", SR: "#37b7d6", BL: "#8fd637", BR: "#d6a137",
    TFL: "#ff9ad5", TFR: "#9affc2" };
}

function FILTER_KINDS_FALLBACK() {
  return { routing: ["DeviceIn", "DeviceOut"],
    eq: ["Preamp", "Peaking", "LowPass", "HighPass", "LowShelf", "HighShelf",
      "BandPass", "Notch", "AllPass", "Linkwitz", "GraphicEQ"],
    time: ["Delay"], other: ["Convolution", "Include", "Stage", "Comment"] };
}

function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

UI.boot();
