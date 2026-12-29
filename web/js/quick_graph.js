/**
 * Quick Graph / Classic Mode (Phase 3):
 * - Guided measurement picker (search, Select All Numeric, metric-group shortcuts)
 * - Strict Single-Spec Auto-Fill strictly from selected columns + Multi-Spec Editor modal
 * - Multi-SN Highlight comma-separated search + checkable SN list
 * - JMPChartControlsBar (Y Min/Max, Major Step, Minor Ticks, Pass/Fail/Highlight colors, Reset, Batch PNG/PDF/Editable PPTX)
 * - Dual-Layer Canvas 2D Chart + bottom Fail SN Table & Vendor Commonality diagnostics (zero zebra striping)
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, stripDisplayPrefix, getModelingType, formatNum,
    icons, createDisclosureBox, TableBus, ThemeBus,
    toast, setStatus, downloadBytes, openSpecLimitsDialog,
    DualLayerCanvasRenderer, renderOffscreenPngBytes
  } = window.Aco;

  let qgRenderer = null;
  let lastSummary = null;
  let lastChartData = null; // { meta, bin }
  let selectedCols = new Set();
  let selectedFailSns = new Set();
  let highlightedSns = new Set();
  let failViewMode = "summary"; // "summary" | "detailed"
  let activeDiagTab = "fails"; // "fails" | "vendor"
  let refs = {};

  function getSelectedColList() {
    if (!state.schema) return [];
    return state.schema.columns.map((c) => c.name).filter((n) => selectedCols.has(n));
  }

  function syncSchemaControls() {
    if (!refs.colList) return;
    if (!state.schema) {
      refs.colList.innerHTML = `<div class="muted" style="font-size:11px;padding:4px;">Load data first.</div>`;
      return;
    }
    const cols = state.schema.columns;
    const colNames = cols.map((c) => c.name);
    const fillSelect = (sel, allowNone, preferredRe) => {
      if (!sel) return;
      const prev = sel.value;
      sel.innerHTML = (allowNone ? `<option value="">(None)</option>` : `<option value="">(Auto)</option>`) +
        colNames.map((n) => `<option value="${escapeHtml(n)}">${escapeHtml(stripDisplayPrefix(n))}</option>`).join("");
      if (prev && colNames.includes(prev)) sel.value = prev;
      else if (preferredRe) {
        const hit = colNames.find((n) => preferredRe.test(n));
        if (hit) sel.value = hit;
      }
    };
    fillSelect(refs.snSel, false, /^(serial|sn|unit.?id)/i);
    fillSelect(refs.gxSel, true, /vendor/i);
    fillSelect(refs.gySel, true, /bottom|housing|trackpad|io\s*vendor/i);

    renderColChecklist();
    renderGroupShortcuts();
  }

  function renderGroupShortcuts() {
    if (!refs.groupChips || !state.schema) return;
    const prefixes = new Map();
    for (const c of state.schema.columns) {
      if (c.dtype !== "numeric") continue;
      const m = c.name.match(/^(\d+(?:\.\d+)?)/);
      if (m) {
        const p = m[1];
        if (!prefixes.has(p)) prefixes.set(p, []);
        prefixes.get(p).push(c.name);
      }
    }
    refs.groupChips.innerHTML = [...prefixes.entries()].slice(0, 12).map(([p, list]) =>
      `<button type="button" class="btn btn-sm" data-grp="${escapeHtml(p)}" title="${escapeHtml(list.join(", "))}">${escapeHtml(p)} (${list.length})</button>`
    ).join("");
    refs.groupChips.querySelectorAll("[data-grp]").forEach((btn) => {
      btn.onclick = () => {
        const list = prefixes.get(btn.getAttribute("data-grp")) || [];
        selectedCols = new Set(list);
        renderColChecklist();
        refreshQuickGraph(true);
      };
    });
  }

  function renderColChecklist() {
    if (!refs.colList || !state.schema) return;
    const q = (refs.colSearch ? refs.colSearch.value : "").trim().toLowerCase();
    refs.colList.innerHTML = "";
    for (const c of state.schema.columns) {
      if (c.dtype !== "numeric") continue;
      const disp = stripDisplayPrefix(c.name);
      if (q && !c.name.toLowerCase().includes(q) && !disp.toLowerCase().includes(q)) continue;
      const lbl = document.createElement("label");
      lbl.className = "jmp-check qg-col-item";
      lbl.innerHTML =
        `<input type="checkbox" value="${escapeHtml(c.name)}"${selectedCols.has(c.name) ? " checked" : ""}>` +
        `${icons.modelingTypeIcon(getModelingType(c), 11)}` +
        `<span class="col-name-txt">${escapeHtml(disp)}</span>`;
      lbl.querySelector("input").onchange = (e) => {
        if (e.target.checked) selectedCols.add(c.name);
        else selectedCols.delete(c.name);
        refreshQuickGraph(true);
      };
      refs.colList.appendChild(lbl);
    }
  }

  function readSingleSpecOverride() {
    const parseOpt = (inp) => {
      if (!inp) return null;
      const s = inp.value.trim();
      if (s === "") return null;
      const v = Number(s);
      return Number.isFinite(v) ? v : null;
    };
    const lsl = parseOpt(refs.specLsl);
    const nominal = parseOpt(refs.specNom);
    const usl = parseOpt(refs.specUsl);
    if (lsl === null && nominal === null && usl === null) return null;
    return { lsl, nominal, usl };
  }

  function renderSnChecklist(allSns) {
    if (!refs.snList) return;
    const q = (refs.snSearch ? refs.snSearch.value : "").trim().toLowerCase();
    const tokens = q ? q.split(",").map((s) => s.trim()).filter(Boolean) : [];
    const list = Array.isArray(allSns) ? allSns : [];
    const filtered = tokens.length
      ? list.filter((sn) => tokens.some((tok) => sn.toLowerCase().includes(tok)))
      : list;
    refs.snList.innerHTML = filtered.slice(0, 120).map((sn) =>
      `<label class="jmp-check"><input type="checkbox" value="${escapeHtml(sn)}"${highlightedSns.has(sn) ? " checked" : ""}> <span class="mono" style="font-size:10.5px;">${escapeHtml(sn)}</span></label>`
    ).join("");
    refs.snList.querySelectorAll("input").forEach((chk) => {
      chk.onchange = () => {
        if (chk.checked) highlightedSns.add(chk.value);
        else highlightedSns.delete(chk.value);
        renderChartOnly();
      };
    });
  }

  function renderDiagnostics() {
    if (!refs.diagTableWrap || !lastSummary) {
      if (refs.diagTableWrap) refs.diagTableWrap.innerHTML = `<div class="muted" style="padding:10px;">Select measurement columns to compute diagnostics.</div>`;
      return;
    }

    if (activeDiagTab === "vendor") {
      const vc = lastSummary.vendor_commonality || [];
      refs.diagTableWrap.innerHTML =
        `<table class="flat-table"><thead><tr>` +
        `<th>Vendor</th><th>Breakdown</th><th class="num">Total</th><th class="num">Pass</th><th class="num">Fail</th><th class="num">Fail Rate %</th><th class="num">OOS Points</th>` +
        `</tr></thead><tbody>` +
        vc.map((r) =>
          `<tr><td>${escapeHtml(r.vendor)}</td><td>${escapeHtml(r.breakdown)}</td>` +
          `<td class="num">${r.total_units}</td><td class="num">${r.pass_units}</td>` +
          `<td class="num"${r.fail_units > 0 ? ' style="color:var(--fail-fg);font-weight:600;"' : ""}>${r.fail_units}</td>` +
          `<td class="num">${Number(r.fail_rate_pct || 0).toFixed(2)}%</td><td class="num">${r.oos_points}</td></tr>`
        ).join("") +
        `</tbody></table>`;
      return;
    }

    if (failViewMode === "detailed") {
      const rows = lastSummary.fail_sn_detailed || [];
      refs.diagTableWrap.innerHTML =
        `<table class="flat-table"><thead><tr>` +
        `<th style="width:28px;">Show</th><th>SN</th><th>Position</th><th class="num">Value</th><th class="num">LSL</th><th class="num">USL</th><th>Vendor</th>` +
        `</tr></thead><tbody>` +
        rows.slice(0, 300).map((r) =>
          `<tr><td><input type="checkbox" class="qg-fail-chk" value="${escapeHtml(r.sn)}"${selectedFailSns.has(r.sn) ? " checked" : ""}></td>` +
          `<td class="mono">${escapeHtml(r.sn)}</td><td>${escapeHtml(r.position)}</td>` +
          `<td class="num" style="color:var(--fail-fg);font-weight:600;">${escapeHtml(formatNum(r.value))}</td>` +
          `<td class="num">${escapeHtml(formatNum(r.lsl))}</td><td class="num">${escapeHtml(formatNum(r.usl))}</td>` +
          `<td>${escapeHtml(r.vendor)}</td></tr>`
        ).join("") +
        `</tbody></table>`;
    } else {
      const rows = lastSummary.fail_sn_summary || [];
      refs.diagTableWrap.innerHTML =
        `<table class="flat-table"><thead><tr>` +
        `<th style="width:28px;">Show</th><th>SN</th><th>Failed Points</th><th class="num">Fail Count</th><th>Vendor</th>` +
        `</tr></thead><tbody>` +
        rows.map((r) =>
          `<tr><td><input type="checkbox" class="qg-fail-chk" value="${escapeHtml(r.sn)}"${selectedFailSns.has(r.sn) ? " checked" : ""}></td>` +
          `<td class="mono">${escapeHtml(r.sn)}</td><td>${escapeHtml(r.failed_points)}</td>` +
          `<td class="num" style="color:var(--fail-fg);font-weight:600;">${r.fail_count}</td>` +
          `<td>${escapeHtml(r.vendor)}</td></tr>`
        ).join("") +
        `</tbody></table>`;
    }

    refs.diagTableWrap.querySelectorAll(".qg-fail-chk").forEach((chk) => {
      chk.onchange = () => {
        if (chk.checked) selectedFailSns.add(chk.value);
        else selectedFailSns.delete(chk.value);
        refs.diagTableWrap.querySelectorAll(`.qg-fail-chk[value="${CSS.escape(chk.value)}"]`).forEach((o) => { o.checked = chk.checked; });
        renderChartOnly();
      };
    });
  }

  function applyControlsToRenderer() {
    if (!qgRenderer) return;
    const parseOpt = (inp) => {
      if (!inp || inp.value.trim() === "") return null;
      const v = Number(inp.value);
      return Number.isFinite(v) ? v : null;
    };
    const nextY = {
      ...qgRenderer.axisY,
      min: parseOpt(refs.yMin),
      max: parseOpt(refs.yMax),
      increment: parseOpt(refs.yStep),
      minorTicks: parseInt(refs.yMinor ? refs.yMinor.value : "4", 10) || 4
    };
    qgRenderer.setOptions({
      axisY: nextY,
      customColors: {
        pass: refs.colPass ? refs.colPass.value : null,
        fail: refs.colFail ? refs.colFail.value : null,
        sel: refs.colHi ? refs.colHi.value : null
      },
      elements: refs.chartKind && refs.chartKind.value === "boxplot_mean"
        ? ["Box Plot", "Line", "Smoother"]
        : ["Line"],
      showSpecs: true
    });
  }

  async function renderChartOnly() {
    const columns = getSelectedColList();
    if (!state.activeTableId || !columns.length || !qgRenderer) return;
    try {
      const { meta, bin } = await window.AcoEngine.exec({
        op: "quick_graph_chart",
        table_id: state.activeTableId,
        columns,
        chart_kind: refs.chartKind ? refs.chartKind.value : "multiline",
        sn_col: refs.snSel && refs.snSel.value ? refs.snSel.value : null,
        group_x: refs.gxSel && refs.gxSel.value ? refs.gxSel.value : null,
        group_y: refs.gySel && refs.gySel.value ? refs.gySel.value : null,
        single_spec: readSingleSpecOverride(),
        selected_fail_sns: [...selectedFailSns],
        highlighted_sns: [...highlightedSns]
      });
      lastChartData = { meta: meta.meta, bin };
      applyControlsToRenderer();
      qgRenderer.setData(meta.meta, bin);
    } catch (err) {
      toast(`Quick Graph chart error: ${err.message}`, true);
    }
  }

  async function refreshQuickGraph(autoFillSpec) {
    const columns = getSelectedColList();
    if (!state.activeTableId || !columns.length) {
      lastSummary = null;
      renderDiagnostics();
      return;
    }
    try {
      const specOverride = autoFillSpec ? null : readSingleSpecOverride();
      const { meta } = await window.AcoEngine.exec({
        op: "quick_graph_summary",
        table_id: state.activeTableId,
        columns,
        sn_col: refs.snSel && refs.snSel.value ? refs.snSel.value : null,
        vendor_col: refs.gxSel && refs.gxSel.value ? refs.gxSel.value : null,
        facet_col: refs.gySel && refs.gySel.value ? refs.gySel.value : null,
        single_spec: specOverride
      });
      lastSummary = meta;

      // Strict single-spec auto-fill strictly from selected columns
      if (autoFillSpec && meta.auto_spec) {
        refs.specLsl.value = meta.auto_spec.lsl != null ? formatNum(meta.auto_spec.lsl) : "";
        refs.specNom.value = meta.auto_spec.nominal != null ? formatNum(meta.auto_spec.nominal) : "";
        refs.specUsl.value = meta.auto_spec.usl != null ? formatNum(meta.auto_spec.usl) : "";
      }

      if (autoFillSpec) {
        selectedFailSns = new Set((meta.fail_sn_summary || []).map((r) => r.sn));
      }
      if (refs.kpiStrip) {
        refs.kpiStrip.innerHTML =
          `<span class="chip">Units: ${meta.total_units}</span>` +
          `<span class="chip ok">Pass: ${meta.pass_units}</span>` +
          `<span class="chip${meta.fail_units > 0 ? " fail" : ""}">Fail: ${meta.fail_units} (${Number(meta.fail_rate_pct || 0).toFixed(2)}%)</span>`;
      }
      renderSnChecklist(meta.all_sns || []);
      renderDiagnostics();
      await renderChartOnly();
    } catch (err) {
      toast(`Quick Graph error: ${err.message}`, true);
    }
  }

  async function exportQuickGraphPptx() {
    if (!lastSummary || !lastChartData) return toast("Select measurement columns first.", true);
    try {
      const chartPng = await renderOffscreenPngBytes(lastChartData.meta, lastChartData.bin, {
        width: 1200, height: 680, scale: 2,
        elements: refs.chartKind && refs.chartKind.value === "boxplot_mean" ? ["Box Plot", "Line", "Smoother"] : ["Line"],
        showSpecs: true, includeLegend: true, forceLight: true,
        customColors: { pass: refs.colPass.value, fail: refs.colFail.value, sel: refs.colHi.value }
      });

      const vcRows = (lastSummary.vendor_commonality || []).map((r) => [
        String(r.vendor || ""), String(r.breakdown || ""), String(r.total_units),
        String(r.pass_units), String(r.fail_units), `${Number(r.fail_rate_pct || 0).toFixed(2)}%`, String(r.oos_points)
      ]);
      const failRows = (lastSummary.fail_sn_summary || []).map((r) => [
        String(r.sn || ""), String(r.failed_points || ""), String(r.fail_count), String(r.vendor || "")
      ]);
      const today = new Date().toISOString().slice(0, 10);

      const slides = [
        {
          kind: "chart_only",
          project_build: "Quick Graph",
          metric_title: `${getSelectedColList().slice(0, 4).join(", ")}`,
          updated_by: "QA Team",
          updated_on: today,
          multiline_offset: 0,
          multiline_len: chartPng.length,
          include_table: false
        },
        {
          kind: "table_only",
          project_build: "Quick Graph",
          metric_title: "Vendor Commonality",
          updated_by: "QA Team",
          updated_on: today,
          include_table: true,
          tabulate: {
            header_rows: [[
              { label: "Vendor", colspan: 1, rowspan: 1 },
              { label: "Breakdown", colspan: 1, rowspan: 1 },
              { label: "Total", colspan: 1, rowspan: 1 },
              { label: "Pass", colspan: 1, rowspan: 1 },
              { label: "Fail", colspan: 1, rowspan: 1 },
              { label: "Fail Rate %", colspan: 1, rowspan: 1 },
              { label: "OOS Points", colspan: 1, rowspan: 1 }
            ]],
            rows: vcRows,
            is_all_row: vcRows.map(() => false),
            col_alignments: ["left", "left", "right", "right", "right", "right", "right"]
          }
        },
        {
          kind: "table_only",
          project_build: "Quick Graph",
          metric_title: "Fail SN Summary",
          updated_by: "QA Team",
          updated_on: today,
          include_table: true,
          tabulate: {
            header_rows: [[
              { label: "SN", colspan: 1, rowspan: 1 },
              { label: "Failed Points", colspan: 1, rowspan: 1 },
              { label: "Fail Count", colspan: 1, rowspan: 1 },
              { label: "Vendor", colspan: 1, rowspan: 1 }
            ]],
            rows: failRows.length ? failRows : [["(No Fails)", "", "0", ""]],
            is_all_row: (failRows.length ? failRows : [["x"]]).map(() => false),
            col_alignments: ["left", "left", "right", "left"]
          }
        }
      ];

      const { bin } = await window.AcoEngine.exec({ op: "export_summary_pptx", slides }, chartPng);
      downloadBytes(bin, "quick_graph_editable.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation");
      const msg = `Exported quick_graph_editable.pptx (3 editable slides, ${(bin.length / 1024).toFixed(1)} KB)`;
      setStatus(msg, "ok");
      toast(msg);
    } catch (err) {
      toast(`PPTX export failed: ${err.message}`, true);
    }
  }

  function buildQuickGraphUI() {
    const view = $("view-quickgraph");
    if (!view) return;
    view.innerHTML = "";

    const layout = document.createElement("div");
    layout.className = "qg-layout";

    // Left Guided Sidebar
    const sidebar = document.createElement("aside");
    sidebar.className = "qg-sidebar";

    const colsEl = document.createElement("div");
    colsEl.className = "col-flex";
    colsEl.innerHTML =
      `<div class="row-flex"><input id="qg-col-search" class="ctrl flex-1" placeholder="Search columns…"><button type="button" class="btn btn-sm" id="qg-sel-all-num">All Num</button></div>` +
      `<div id="qg-grp-chips" class="row-flex" style="flex-wrap:wrap;gap:3px;"></div>` +
      `<div id="qg-col-list" class="col-list" style="max-height:160px;"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Measurement Columns", contentEl: colsEl }));

    const rolesEl = document.createElement("div");
    rolesEl.className = "form-grid";
    rolesEl.style.gridTemplateColumns = "88px 1fr";
    rolesEl.innerHTML =
      `<label class="form-label" for="qg-sn">SN Key</label><select id="qg-sn" class="ctrl"></select>` +
      `<label class="form-label" for="qg-kind">Chart Type</label><select id="qg-kind" class="ctrl"><option value="multiline">Multi-Line Pass/Fail</option><option value="boxplot_mean">Box Plot + Mean</option></select>` +
      `<label class="form-label" for="qg-gx">Group X</label><select id="qg-gx" class="ctrl"></select>` +
      `<label class="form-label" for="qg-gy">Group Y</label><select id="qg-gy" class="ctrl"></select>`;
    sidebar.appendChild(createDisclosureBox({ title: "Roles", contentEl: rolesEl }));

    const specEl = document.createElement("div");
    specEl.className = "col-flex";
    specEl.innerHTML =
      `<div class="row-flex" style="gap:4px;">` +
      `<input id="qg-spec-lsl" type="number" step="any" class="ctrl flex-1 tabular-nums" placeholder="LSL">` +
      `<input id="qg-spec-nom" type="number" step="any" class="ctrl flex-1 tabular-nums" placeholder="Nom">` +
      `<input id="qg-spec-usl" type="number" step="any" class="ctrl flex-1 tabular-nums" placeholder="USL">` +
      `</div>` +
      `<div class="row-flex"><button type="button" class="btn btn-sm" id="qg-spec-apply">Apply Spec</button><button type="button" class="btn btn-sm" id="qg-multi-spec">Multi-Spec Editor…</button></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Single-Spec Auto-Fill", contentEl: specEl }));

    const snHiEl = document.createElement("div");
    snHiEl.className = "col-flex";
    snHiEl.innerHTML =
      `<input id="qg-sn-search" class="ctrl" placeholder="e.g. SN001, SN005">` +
      `<div id="qg-sn-list" class="checklist" style="max-height:110px;"></div>` +
      `<div class="row-flex"><button type="button" class="btn btn-sm" id="qg-hi-match">Highlight Match</button><button type="button" class="btn btn-sm" id="qg-hi-clear">Clear Highlights</button></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Multi-SN Highlight", contentEl: snHiEl }));

    // Right Workspace
    const main = document.createElement("div");
    main.className = "qg-main";
    main.innerHTML =
      `<div class="toolbar qg-ctrl-bar">` +
      `<span class="muted" style="font-size:10.5px;">Y Min</span><input id="qg-ymin" type="number" step="any" class="ctrl tabular-nums" style="width:62px;" placeholder="Auto">` +
      `<span class="muted" style="font-size:10.5px;">Y Max</span><input id="qg-ymax" type="number" step="any" class="ctrl tabular-nums" style="width:62px;" placeholder="Auto">` +
      `<span class="muted" style="font-size:10.5px;">Step</span><input id="qg-ystep" type="number" step="any" class="ctrl tabular-nums" style="width:54px;" placeholder="Auto">` +
      `<span class="muted" style="font-size:10.5px;">Minor</span><input id="qg-yminor" type="number" min="0" max="10" value="4" class="ctrl tabular-nums" style="width:44px;">` +
      `<span class="toolbar-sep"></span>` +
      `<label class="row-flex" style="font-size:10.5px;gap:3px;">Pass<input id="qg-col-pass" type="color" value="#1F5AA6" style="width:22px;height:20px;padding:0;border:1px solid var(--border-ctrl);"></label>` +
      `<label class="row-flex" style="font-size:10.5px;gap:3px;">Fail<input id="qg-col-fail" type="color" value="#9E0B22" style="width:22px;height:20px;padding:0;border:1px solid var(--border-ctrl);"></label>` +
      `<label class="row-flex" style="font-size:10.5px;gap:3px;">Hi<input id="qg-col-hi" type="color" value="#D97706" style="width:22px;height:20px;padding:0;border:1px solid var(--border-ctrl);"></label>` +
      `<button type="button" class="btn btn-sm" id="qg-reset-view">Reset</button>` +
      `<span class="spacer"></span>` +
      `<div id="qg-kpis" class="row-flex"></div>` +
      `<button type="button" class="btn btn-sm" id="qg-exp-png">PNG</button>` +
      `<button type="button" class="btn btn-sm" id="qg-exp-pdf">PDF</button>` +
      `<button type="button" class="btn btn-sm btn-primary" id="qg-exp-pptx">Editable PPTX</button>` +
      `</div>` +
      `<div class="qg-chart-stage" id="qg-chart-stage">` +
      `<canvas id="qg-canvas-static"></canvas>` +
      `<canvas id="qg-canvas-overlay"></canvas>` +
      `<div id="qg-tooltip" class="chart-tooltip"></div>` +
      `</div>` +
      `<div class="qg-diag-panel">` +
      `<div class="qg-diag-bar">` +
      `<button type="button" class="btn btn-sm active" id="qg-tab-fails">Fail SN Table</button>` +
      `<button type="button" class="btn btn-sm" id="qg-tab-vendor">Vendor Commonality</button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm" id="qg-fail-all">Show All</button>` +
      `<button type="button" class="btn btn-sm" id="qg-fail-none">None</button>` +
      `<select id="qg-fail-mode" class="ctrl"><option value="summary">Summary (1 row/SN)</option><option value="detailed">Detailed (per point)</option></select>` +
      `</div>` +
      `<div id="qg-diag-wrap" class="qg-diag-wrap"></div>` +
      `</div>`;

    layout.appendChild(sidebar);
    layout.appendChild(main);
    view.appendChild(layout);

    refs = {
      colSearch: colsEl.querySelector("#qg-col-search"),
      groupChips: colsEl.querySelector("#qg-grp-chips"),
      colList: colsEl.querySelector("#qg-col-list"),
      snSel: rolesEl.querySelector("#qg-sn"),
      chartKind: rolesEl.querySelector("#qg-kind"),
      gxSel: rolesEl.querySelector("#qg-gx"),
      gySel: rolesEl.querySelector("#qg-gy"),
      specLsl: specEl.querySelector("#qg-spec-lsl"),
      specNom: specEl.querySelector("#qg-spec-nom"),
      specUsl: specEl.querySelector("#qg-spec-usl"),
      snSearch: snHiEl.querySelector("#qg-sn-search"),
      snList: snHiEl.querySelector("#qg-sn-list"),
      yMin: main.querySelector("#qg-ymin"),
      yMax: main.querySelector("#qg-ymax"),
      yStep: main.querySelector("#qg-ystep"),
      yMinor: main.querySelector("#qg-yminor"),
      colPass: main.querySelector("#qg-col-pass"),
      colFail: main.querySelector("#qg-col-fail"),
      colHi: main.querySelector("#qg-col-hi"),
      kpiStrip: main.querySelector("#qg-kpis"),
      diagTableWrap: main.querySelector("#qg-diag-wrap"),
      tabFails: main.querySelector("#qg-tab-fails"),
      tabVendor: main.querySelector("#qg-tab-vendor")
    };

    qgRenderer = new DualLayerCanvasRenderer(
      main.querySelector("#qg-canvas-static"),
      main.querySelector("#qg-canvas-overlay"),
      main.querySelector("#qg-tooltip"),
      {}
    );

    colsEl.querySelector("#qg-sel-all-num").onclick = () => {
      if (!state.schema) return;
      selectedCols = new Set(state.schema.columns.filter((c) => c.dtype === "numeric").map((c) => c.name));
      renderColChecklist();
      refreshQuickGraph(true);
    };
    refs.colSearch.oninput = renderColChecklist;
    [refs.snSel, refs.gxSel, refs.gySel].forEach((sel) => { sel.onchange = () => refreshQuickGraph(false); });
    refs.chartKind.onchange = renderChartOnly;
    specEl.querySelector("#qg-spec-apply").onclick = () => refreshQuickGraph(false);
    specEl.querySelector("#qg-multi-spec").onclick = openSpecLimitsDialog;

    refs.snSearch.oninput = () => renderSnChecklist(lastSummary ? lastSummary.all_sns : []);
    snHiEl.querySelector("#qg-hi-match").onclick = () => {
      const tokens = refs.snSearch.value.split(",").map((s) => s.trim()).filter(Boolean);
      const all = (lastSummary && lastSummary.all_sns) || [];
      tokens.forEach((tok) => {
        all.filter((sn) => sn.toLowerCase().includes(tok.toLowerCase())).forEach((sn) => highlightedSns.add(sn));
      });
      renderSnChecklist(all);
      renderChartOnly();
    };
    snHiEl.querySelector("#qg-hi-clear").onclick = () => {
      highlightedSns.clear();
      renderSnChecklist(lastSummary ? lastSummary.all_sns : []);
      renderChartOnly();
    };

    [refs.yMin, refs.yMax, refs.yStep, refs.yMinor, refs.colPass, refs.colFail, refs.colHi].forEach((inp) => {
      inp.onchange = () => { applyControlsToRenderer(); qgRenderer.render(); };
    });
    main.querySelector("#qg-reset-view").onclick = () => {
      refs.yMin.value = ""; refs.yMax.value = ""; refs.yStep.value = "";
      applyControlsToRenderer();
      qgRenderer.resetAxes();
    };

    main.querySelector("#qg-exp-png").onclick = async () => {
      if (!lastChartData) return;
      const png = await qgRenderer.toPngBytes(3);
      downloadBytes(png, "quick_graph_300dpi.png", "image/png");
    };
    main.querySelector("#qg-exp-pdf").onclick = async () => {
      if (!lastChartData) return;
      const pdf = await qgRenderer.toPdfBytes();
      downloadBytes(pdf, "quick_graph.pdf", "application/pdf");
    };
    main.querySelector("#qg-exp-pptx").onclick = exportQuickGraphPptx;

    refs.tabFails.onclick = () => {
      activeDiagTab = "fails";
      refs.tabFails.classList.add("active");
      refs.tabVendor.classList.remove("active");
      renderDiagnostics();
    };
    refs.tabVendor.onclick = () => {
      activeDiagTab = "vendor";
      refs.tabVendor.classList.add("active");
      refs.tabFails.classList.remove("active");
      renderDiagnostics();
    };
    main.querySelector("#qg-fail-all").onclick = () => {
      if (lastSummary) selectedFailSns = new Set((lastSummary.fail_sn_summary || []).map((r) => r.sn));
      renderDiagnostics();
      renderChartOnly();
    };
    main.querySelector("#qg-fail-none").onclick = () => {
      selectedFailSns.clear();
      renderDiagnostics();
      renderChartOnly();
    };
    main.querySelector("#qg-fail-mode").onchange = (e) => {
      failViewMode = e.target.value;
      renderDiagnostics();
    };

    TableBus.on((ev) => {
      if (ev.type === "active-changed") {
        selectedCols.clear();
        selectedFailSns.clear();
        highlightedSns.clear();
        lastSummary = null;
        lastChartData = null;
        syncSchemaControls();
        renderDiagnostics();
      } else if (ev.type === "specs-updated" && selectedCols.size) {
        refreshQuickGraph(true);
      }
    });
    ThemeBus.on((th) => {
      if (qgRenderer) qgRenderer.setTheme(th === "dark");
    });

    syncSchemaControls();
    renderDiagnostics();
  }

  window.Aco.initQuickGraph = buildQuickGraphUI;
  window.Aco.quickGraphApi = { refreshQuickGraph, renderChartOnly, getSummary: () => lastSummary };
})();
