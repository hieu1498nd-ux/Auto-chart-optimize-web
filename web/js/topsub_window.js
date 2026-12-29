/**
 * TopSub vs FATP Comparison Workspace (`#view-topsub`).
 * 3-source loader (TopSub, FATP Fleet, Mapping List + optional Build Matrix),
 * fuzzy SN bridging with sn_aliases, paired TopSub (#9E0B22) vs FATP (#1F5AA6) Canvas 2D chart,
 * Fail SN diagnostics table, and Open in JMP Data Table (`topsub_to_table`).
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, escapeHtml, formatNum, icons, createDisclosureBox,
    ThemeBus, toast, setStatus, registerTable
  } = window.Aco;

  let tsId = null, fatpId = null, mapId = null, bmId = null;
  let tsCols = [], fatpCols = [], mapCols = [];
  let bridged = null;
  let selectedPairIdx = 0;
  let refs = {};

  async function loadSourceTable(file, slot) {
    if (!file) return;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const low = file.name.toLowerCase();
      const isExcel = low.endsWith(".xlsx") || low.endsWith(".xlsm") || low.endsWith(".xlsb") || low.endsWith(".xls");
      let meta;
      if (isExcel) {
        const { meta: sh } = await window.AcoEngine.exec({ op: "list_sheets" }, bytes);
        const sheet = (sh.sheets && sh.sheets[0]) || undefined;
        ({ meta } = await window.AcoEngine.exec({
          op: slot === "bm" ? "load_bm" : "load_excel",
          sheet, name: `${slot.toUpperCase()}:${file.name}`, header_row: 1, auto_clean: true, extra_sentinels: ""
        }, bytes));
      } else {
        ({ meta } = await window.AcoEngine.exec({
          op: "load_csv", name: `${slot.toUpperCase()}:${file.name}`, auto_clean: true, extra_sentinels: ""
        }, bytes));
      }
      const cols = (meta.schema && meta.schema.columns || []).map((c) => c.name);
      if (slot === "ts") { tsId = meta.table_id; tsCols = cols; refs.tsBadge.textContent = `${file.name} (${meta.schema.row_count})`; }
      else if (slot === "fatp") { fatpId = meta.table_id; fatpCols = cols; refs.fatpBadge.textContent = `${file.name} (${meta.schema.row_count})`; }
      else if (slot === "map") { mapId = meta.table_id; mapCols = cols; refs.mapBadge.textContent = `${file.name} (${meta.schema.row_count})`; }
      else if (slot === "bm") { bmId = meta.table_id; refs.bmBadge.textContent = `${file.name}`; }
      syncKeyCombos();
      setStatus(`Loaded ${slot.toUpperCase()} source: ${file.name}`, "ok");
    } catch (err) {
      toast(`${slot.toUpperCase()} load error: ${err.message}`, true);
    }
  }

  function fillCombo(sel, cols, re, excludeCol) {
    const prev = sel.value;
    sel.innerHTML = `<option value="">(Auto)</option>` + cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    if (prev && cols.includes(prev)) sel.value = prev;
    else {
      const hit = cols.find((c) => c !== excludeCol && re.test(c)) || cols.find((c) => re.test(c));
      if (hit) sel.value = hit;
    }
  }

  function syncKeyCombos() {
    fillCombo(refs.tsSn, tsCols, /tc|top|serial|sn/i);
    fillCombo(refs.fatpSn, fatpCols, /serial|sn|unit/i);
    fillCombo(refs.mapTc, mapCols, /^(tc|top)/i);
    fillCombo(refs.mapUnit, mapCols, /(serial|unit.?id|fatp|unit)/i, refs.mapTc.value);
  }

  async function runBridge() {
    if (!tsId || !fatpId || !mapId) {
      return toast("Load TopSub, FATP Fleet, and Mapping List files first.", true);
    }
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "topsub_bridge",
        topsub_table_id: tsId,
        fatp_table_id: fatpId,
        mapping_table_id: mapId,
        bm_table_id: bmId || null,
        topsub_sn_col: refs.tsSn.value || null,
        fatp_sn_col: refs.fatpSn.value || null,
        map_tc_col: refs.mapTc.value || null,
        map_unit_col: refs.mapUnit.value || null,
        fuzzy: refs.fuzzyChk.checked,
        fuzzy_threshold: Number(refs.fuzzyThr.value) || 85
      });
      bridged = meta;
      selectedPairIdx = 0;
      refs.openDtBtn.disabled = false;
      refs.pairSel.innerHTML = (meta.paired_columns || []).map((p, i) =>
        `<option value="${i}">${escapeHtml(p.label)} (${escapeHtml(p.topsub_col)} ↔ ${escapeHtml(p.fatp_col)})</option>`
      ).join("");
      refs.kpiStrip.innerHTML =
        `<span class="chip ok">Matched: ${meta.matched_units}</span>` +
        `<span class="chip accent">Fuzzy: ${meta.fuzzy_matches || 0}</span>` +
        `<span class="chip">Pairs: ${(meta.paired_columns || []).length}</span>`;
      renderFailTable();
      drawCanvas();
      setStatus(`Bridged ${meta.matched_units} units (${(meta.paired_columns || []).length} paired columns)`, "ok");
    } catch (err) {
      toast(`Bridge failed: ${err.message}`, true);
    }
  }

  function renderFailTable() {
    const fails = (bridged && bridged.fail_sns) || [];
    if (!fails.length) {
      refs.failWrap.innerHTML = `<div class="muted" style="padding:10px;">No bridged Fail SNs detected.</div>`;
      return;
    }
    refs.failWrap.innerHTML =
      `<table class="flat-table"><thead><tr><th>FATP SN</th><th>Unit Alias (sn_aliases)</th><th>Failed Points</th></tr></thead><tbody>` +
      fails.map((f) =>
        `<tr><td class="mono">${escapeHtml(f.fatp_sn)}</td><td class="mono">${escapeHtml(f.unit_key)}</td><td>${escapeHtml((f.failed_points || []).join(", "))}</td></tr>`
      ).join("") + `</tbody></table>`;
  }

  function drawCanvas() {
    const c = refs.canvas;
    if (!c || !c.parentElement) return;
    const r = c.parentElement.getBoundingClientRect();
    const w = Math.max(300, Math.floor(r.width));
    const h = Math.max(200, Math.floor(r.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    c.width = w * dpr; c.height = h * dpr;
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const isDark = state.theme === "dark";
    const bg = isDark ? "#0f172a" : "#ffffff";
    const fg = isDark ? "#f1f5f9" : "#111111";
    const border = isDark ? "#334155" : "#d0d2d6";
    ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);

    if (!bridged || !(bridged.paired_columns || []).length) {
      ctx.fillStyle = isDark ? "#94a3b8" : "#555652";
      ctx.font = "13px -apple-system, sans-serif"; ctx.textAlign = "center";
      ctx.fillText("Load TopSub + FATP + Mapping List and click Bridge.", w / 2, h / 2);
      return;
    }

    const pair = bridged.paired_columns[selectedPairIdx] || bridged.paired_columns[0];
    const fails = bridged.fail_sns || [];
    const valsTs = fails.map((f) => f.topsub_values ? f.topsub_values[pair.topsub_col] : NaN);
    const valsFa = fails.map((f) => f.fatp_values ? f.fatp_values[pair.fatp_col] : NaN);
    const finite = [...valsTs, ...valsFa].filter(Number.isFinite);
    let lo = finite.length ? Math.min(...finite) : 0;
    let hi = finite.length ? Math.max(...finite) : 1;
    if (pair.spec && Number.isFinite(pair.spec.lsl)) lo = Math.min(lo, pair.spec.lsl);
    if (pair.spec && Number.isFinite(pair.spec.usl)) hi = Math.max(hi, pair.spec.usl);
    if (!(hi > lo)) { lo = 0; hi = 1; }
    const pad = (hi - lo) * 0.14; lo -= pad; hi += pad;

    const m = { l: 60, r: 46, t: 30, b: 36 };
    const pw = Math.max(60, w - m.l - m.r), ph = Math.max(60, h - m.t - m.b);
    const padX = Math.min(48, pw * 0.1);
    const toX = (i) => m.l + padX + (fails.length > 1 ? (i / (fails.length - 1)) * Math.max(10, pw - padX * 2) : Math.max(10, pw - padX * 2) / 2);
    const toY = (v) => m.t + ph - ((v - lo) / (hi - lo)) * ph;

    ctx.fillStyle = fg; ctx.font = "700 12px -apple-system, sans-serif"; ctx.textAlign = "center";
    ctx.fillText(`TopSub (#9E0B22) vs FATP (#1F5AA6) — ${pair.label}`, m.l + pw / 2, 16);
    ctx.strokeStyle = border; ctx.strokeRect(m.l, m.t, pw, ph);

    if (pair.spec) {
      ["usl", "lsl"].forEach((k) => {
        const v = pair.spec[k];
        if (!Number.isFinite(v)) return;
        ctx.strokeStyle = "#c8372d"; ctx.setLineDash([4, 2]);
        ctx.beginPath(); ctx.moveTo(m.l, toY(v)); ctx.lineTo(m.l + pw, toY(v)); ctx.stroke();
        ctx.setLineDash([]);
      });
    }

    const drawSeries = (arr, col) => {
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1.8;
      ctx.beginPath();
      let down = false;
      arr.forEach((v, i) => {
        if (!Number.isFinite(v)) { down = false; return; }
        if (!down) { ctx.moveTo(toX(i), toY(v)); down = true; } else ctx.lineTo(toX(i), toY(v));
      });
      ctx.stroke();
      arr.forEach((v, i) => {
        if (!Number.isFinite(v)) return;
        ctx.beginPath(); ctx.arc(toX(i), toY(v), 3, 0, Math.PI * 2); ctx.fill();
      });
    };
    drawSeries(valsTs, "#9E0B22");
    drawSeries(valsFa, "#1F5AA6");

    ctx.fillStyle = isDark ? "#94a3b8" : "#555652";
    ctx.font = "9.5px -apple-system, sans-serif"; ctx.textAlign = "center";
    fails.forEach((f, i) => {
      const sn = String(f.fatp_sn || "");
      const lbl = fails.length <= 8 ? sn : sn.slice(0, 16);
      ctx.fillText(lbl, toX(i), m.t + ph + 14);
    });
  }

  async function openInDataTable() {
    if (!bridged || !bridged.bridged_id) return;
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "topsub_to_table", bridged_id: bridged.bridged_id, name: "TopSub vs FATP"
      });
      registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
      window.Aco.activateTab("data");
      setStatus("Opened bridged TopSub vs FATP in JMP Data Table", "ok");
    } catch (err) {
      toast(err.message, true);
    }
  }

  function buildTopSubUI() {
    const view = $("view-topsub");
    if (!view) return;
    view.innerHTML = "";

    const layout = document.createElement("div");
    layout.className = "p4-layout";

    const sidebar = document.createElement("aside");
    sidebar.className = "p4-sidebar";

    const srcEl = document.createElement("div");
    srcEl.className = "col-flex";
    srcEl.innerHTML =
      `<button type="button" class="btn btn-sm" id="ts-btn-ts">${icons.open(11)} Top Sub File…</button><span id="ts-badge-ts" class="file-badge">not loaded</span>` +
      `<button type="button" class="btn btn-sm" id="ts-btn-fatp">${icons.open(11)} FATP Fleet File…</button><span id="ts-badge-fatp" class="file-badge">not loaded</span>` +
      `<button type="button" class="btn btn-sm" id="ts-btn-map">${icons.open(11)} Mapping List…</button><span id="ts-badge-map" class="file-badge">not loaded</span>` +
      `<button type="button" class="btn btn-sm" id="ts-btn-bm">${icons.open(11)} Build Matrix (opt)…</button><span id="ts-badge-bm" class="file-badge">optional</span>` +
      `<input type="file" id="ts-inp-ts" accept=".xlsx,.xlsm,.xls,.csv" style="display:none">` +
      `<input type="file" id="ts-inp-fatp" accept=".xlsx,.xlsm,.xls,.csv" style="display:none">` +
      `<input type="file" id="ts-inp-map" accept=".xlsx,.xlsm,.xls,.csv" style="display:none">` +
      `<input type="file" id="ts-inp-bm" accept=".xlsx,.xlsm,.xls" style="display:none">`;
    sidebar.appendChild(createDisclosureBox({ title: "3-Source Bridge Files", contentEl: srcEl }));

    const keyEl = document.createElement("div");
    keyEl.className = "col-flex";
    keyEl.innerHTML =
      `<div class="form-grid" style="grid-template-columns:86px 1fr;">` +
      `<label class="form-label">TS SN</label><select id="ts-sn" class="ctrl"></select>` +
      `<label class="form-label">FATP SN</label><select id="ts-fatp-sn" class="ctrl"></select>` +
      `<label class="form-label">Map TC</label><select id="ts-map-tc" class="ctrl"></select>` +
      `<label class="form-label">Map Unit</label><select id="ts-map-unit" class="ctrl"></select>` +
      `</div>` +
      `<div class="row-flex"><label class="jmp-check"><input id="ts-fuzzy" type="checkbox" checked> <span>Fuzzy</span></label><input id="ts-fuzzy-thr" type="number" min="0" max="100" value="85" class="ctrl tabular-nums" style="width:56px;"></div>` +
      `<button type="button" class="btn btn-primary btn-sm" id="ts-btn-bridge">Bridge TopSub ↔ FATP</button>`;
    sidebar.appendChild(createDisclosureBox({ title: "Bridge Keys & Match", contentEl: keyEl }));

    const main = document.createElement("div");
    main.className = "p4-main";
    main.innerHTML =
      `<div class="toolbar">` +
      `<select id="ts-pair-sel" class="ctrl" style="min-width:190px;"><option value="">(Bridge to view pairs)</option></select>` +
      `<div id="ts-kpis" class="row-flex"></div>` +
      `<span class="spacer"></span>` +
      `<button type="button" class="btn btn-primary btn-sm" id="ts-open-dt" disabled>Open in JMP Data Table</button>` +
      `</div>` +
      `<div class="p4-chart-stage"><canvas id="ts-canvas"></canvas></div>` +
      `<div id="ts-fail-wrap" class="p4-bottom-table"></div>`;

    layout.appendChild(sidebar);
    layout.appendChild(main);
    view.appendChild(layout);

    refs = {
      tsBadge: srcEl.querySelector("#ts-badge-ts"),
      fatpBadge: srcEl.querySelector("#ts-badge-fatp"),
      mapBadge: srcEl.querySelector("#ts-badge-map"),
      bmBadge: srcEl.querySelector("#ts-badge-bm"),
      tsSn: keyEl.querySelector("#ts-sn"),
      fatpSn: keyEl.querySelector("#ts-fatp-sn"),
      mapTc: keyEl.querySelector("#ts-map-tc"),
      mapUnit: keyEl.querySelector("#ts-map-unit"),
      fuzzyChk: keyEl.querySelector("#ts-fuzzy"),
      fuzzyThr: keyEl.querySelector("#ts-fuzzy-thr"),
      pairSel: main.querySelector("#ts-pair-sel"),
      kpiStrip: main.querySelector("#ts-kpis"),
      openDtBtn: main.querySelector("#ts-open-dt"),
      canvas: main.querySelector("#ts-canvas"),
      failWrap: main.querySelector("#ts-fail-wrap")
    };

    [["ts", "ts"], ["fatp", "fatp"], ["map", "map"], ["bm", "bm"]].forEach(([btn, slot]) => {
      const inp = srcEl.querySelector(`#ts-inp-${btn}`);
      srcEl.querySelector(`#ts-btn-${btn}`).onclick = () => inp.click();
      inp.onchange = (e) => { if (e.target.files[0]) loadSourceTable(e.target.files[0], slot); e.target.value = ""; };
    });
    keyEl.querySelector("#ts-btn-bridge").onclick = runBridge;
    refs.pairSel.onchange = () => { selectedPairIdx = Number(refs.pairSel.value) || 0; drawCanvas(); };
    refs.openDtBtn.onclick = openInDataTable;

    ThemeBus.on(drawCanvas);
    drawCanvas();
  }

  window.Aco.initTopSubWindow = buildTopSubUI;
  window.Aco.topSubApi = { loadSourceTable, runBridge, openInDataTable, getBridged: () => bridged };
})();
