/**
 * Multi-Vendor CPK Comparison Workspace (Rev 7-22 anchor parser + flat fallback).
 * Dynamic Vendor A/B/C/D cards, multi-sheet FAI tabs, SingleSide vs Match Excel MIN,
 * Data Health Log modal, and interactive Canvas 2D Box Plot + Dots + Outliers + Mean Line.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, formatNum, icons, openModal, createDisclosureBox,
    ThemeBus, toast, setStatus, downloadBytes, buildSinglePagePdfFromJpeg
  } = window.Aco;

  const V_COLORS = ["#1F5AA6", "#C84B59", "#2E8B57", "#D97706", "#7C3AED", "#0891B2"];
  const V_COLORS_DARK = ["#60A5FA", "#F87171", "#4ADE80", "#FBBF24", "#C084FC", "#22D3EE"];

  let vendors = []; // [{ id, name, file_name, format_type, sheets, item_count, issue_count }]
  let lastData = null;
  let activeSheet = "";
  let selectedGroupId = "";
  let matchExcelMin = false;
  let highlightedVendorId = null;
  let viewY = null;
  let refs = {};

  function nextVendorLabel() {
    const idx = vendors.length;
    const ch = idx < 26 ? String.fromCharCode(65 + idx) : String(idx + 1);
    return `Vendor ${ch}`;
  }

  async function addVendorFile(file, customId, customName) {
    if (!file) return;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const vid = customId || `v_${Date.now()}_${vendors.length}`;
      const vname = customName || nextVendorLabel();
      const { meta } = await window.AcoEngine.exec({
        op: "cpk_load_vendor", vendor_id: vid, vendor_name: vname, file_name: file.name
      }, bytes);
      const ex = vendors.findIndex((v) => v.id === vid);
      const entry = {
        id: meta.vendor_id, name: meta.vendor_name, file_name: file.name,
        format_type: meta.format_type, sheets: meta.sheets_loaded || [],
        item_count: meta.item_count || 0, issue_count: meta.issue_count || 0
      };
      if (ex >= 0) vendors[ex] = entry; else vendors.push(entry);
      renderVendorCards();
      await refreshComparison();
      setStatus(`CPK loaded ${vname}: ${entry.item_count} items (${entry.issue_count} issues)`, "ok");
    } catch (err) {
      toast(`CPK load failed: ${err.message}`, true);
    }
  }

  async function removeVendor(vid) {
    try {
      await window.AcoEngine.exec({ op: "cpk_remove_vendor", vendor_id: vid });
      vendors = vid === "*" ? [] : vendors.filter((v) => v.id !== vid);
      if (highlightedVendorId === vid) highlightedVendorId = null;
      renderVendorCards();
      await refreshComparison();
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function refreshComparison() {
    if (!vendors.length) {
      lastData = null;
      renderSheetTabs();
      renderGroupList();
      renderStatsTable();
      drawCanvas();
      return;
    }
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "cpk_get_comparison",
        sheet_filter: activeSheet || null,
        match_excel_min_cpk: matchExcelMin,
        selected_group_id: selectedGroupId || null
      });
      lastData = meta;
      if (meta.active_group) selectedGroupId = meta.active_group.group_id;
      viewY = null;
      if (refs.healthBtn) {
        const cnt = (meta.health_issues || []).length;
        refs.healthBtn.textContent = `Health Log (${cnt})`;
      }
      renderSheetTabs();
      renderGroupList();
      renderStatsTable();
      drawCanvas();
    } catch (err) {
      toast(`CPK comparison error: ${err.message}`, true);
    }
  }

  function renderVendorCards() {
    if (!refs.vendorList) return;
    const isDark = state.theme === "dark";
    const pal = isDark ? V_COLORS_DARK : V_COLORS;
    refs.vendorList.innerHTML = vendors.length ? "" : `<div class="muted" style="font-size:11px;padding:4px;">Click + Add Vendor to load Rev 7-22 or flat .xlsx/.csv.</div>`;
    vendors.forEach((v, i) => {
      const card = document.createElement("div");
      card.className = "p4-vendor-card" + (highlightedVendorId === v.id ? " active" : "");
      card.innerHTML =
        `<span class="p4-swatch" style="background:${pal[i % pal.length]}"></span>` +
        `<div class="flex-1" style="min-width:0;">` +
        `<div style="font-weight:700;font-size:11px;">${escapeHtml(v.name)} <span class="chip">${v.item_count}</span></div>` +
        `<div class="muted col-name-txt" style="font-size:10px;">${escapeHtml(v.file_name)} · ${escapeHtml(v.format_type)}</div>` +
        `</div>` +
        `<button type="button" class="btn btn-sm btn-icon" title="Remove">${icons.close(10)}</button>`;
      card.onclick = (e) => {
        if (e.target.closest("button")) return;
        highlightedVendorId = highlightedVendorId === v.id ? null : v.id;
        renderVendorCards();
        drawCanvas();
      };
      card.querySelector("button").onclick = () => removeVendor(v.id);
      refs.vendorList.appendChild(card);
    });
  }

  function renderSheetTabs() {
    if (!refs.sheetBar) return;
    const sheets = (lastData && lastData.sheets) || [];
    refs.sheetBar.innerHTML = `<button type="button" class="btn btn-sm${activeSheet === "" ? " active" : ""}" data-sh="">All Sheets</button>` +
      sheets.map((s) => `<button type="button" class="btn btn-sm${activeSheet === s ? " active" : ""}" data-sh="${escapeHtml(s)}">${escapeHtml(s)}</button>`).join("");
    refs.sheetBar.querySelectorAll("button").forEach((b) => {
      b.onclick = () => { activeSheet = b.getAttribute("data-sh"); selectedGroupId = ""; refreshComparison(); };
    });
  }

  function renderGroupList() {
    if (!refs.groupList) return;
    const groups = (lastData && lastData.groups) || [];
    const q = (refs.groupSearch ? refs.groupSearch.value : "").trim().toLowerCase();
    const filtered = groups.filter((g) => !q || g.display_name.toLowerCase().includes(q) || (g.dim_no || "").toLowerCase().includes(q));
    refs.groupList.innerHTML = filtered.length
      ? filtered.map((g) =>
          `<div class="col-sidebar-item${g.group_id === selectedGroupId ? " active" : ""}" data-gid="${escapeHtml(g.group_id)}">` +
          `<span class="col-name-txt">${escapeHtml(g.display_name)}</span>` +
          `<span class="chip">${g.point_count}pt</span>` +
          `</div>`
        ).join("")
      : `<div class="muted" style="font-size:11px;padding:6px;">No FAI groups loaded.</div>`;
    refs.groupList.querySelectorAll("[data-gid]").forEach((el) => {
      el.onclick = () => { selectedGroupId = el.getAttribute("data-gid"); refreshComparison(); };
    });
  }

  function renderStatsTable() {
    if (!refs.statsWrap) return;
    const ag = lastData && lastData.active_group;
    if (!ag || !ag.points || !ag.points.length) {
      refs.statsWrap.innerHTML = `<div class="muted" style="padding:8px;">Select a vendor FAI group to inspect CPK stats.</div>`;
      return;
    }
    const rows = [];
    for (const pt of ag.points) {
      for (const v of (pt.vendors || [])) {
        const fmtOpt = (x) => (x === null || x === undefined || !Number.isFinite(Number(x))) ? "—" : Number(x).toFixed(3);
        rows.push(
          `<tr><td>${escapeHtml(pt.point_label)}</td><td>${escapeHtml(v.vendor_name)}</td>` +
          `<td class="num">${v.n}</td><td class="num">${fmtOpt(v.mean)}</td><td class="num">${fmtOpt(v.std)}</td>` +
          `<td class="num">${fmtOpt(v.cp)}</td><td class="num" style="font-weight:700;">${fmtOpt(v.cpk)}</td>` +
          `<td class="num"${v.oos_count > 0 ? ' style="color:var(--fail-fg);font-weight:600;"' : ""}>${Number(v.oos_pct || 0).toFixed(1)}%</td>` +
          `<td class="num">${(v.outliers || []).length}</td></tr>`
        );
      }
    }
    refs.statsWrap.innerHTML =
      `<table class="flat-table"><thead><tr>` +
      `<th>Point</th><th>Vendor</th><th class="num">N</th><th class="num">μ</th><th class="num">σ</th>` +
      `<th class="num">Cp</th><th class="num">Cpk</th><th class="num">OOS%</th><th class="num">Out</th>` +
      `</tr></thead><tbody>${rows.join("")}</tbody></table>`;
  }

  function drawScene(ctx, w, h, forceLight) {
    const isDark = forceLight ? false : state.theme === "dark";
    const bg = isDark ? "#0f172a" : "#ffffff";
    const fg = isDark ? "#f1f5f9" : "#111111";
    const muted = isDark ? "#94a3b8" : "#555652";
    const border = isDark ? "#334155" : "#d0d2d6";
    const specCol = isDark ? "#f87171" : "#c8372d";
    const nomCol = isDark ? "#4ade80" : "#166534";
    const pal = isDark ? V_COLORS_DARK : V_COLORS;

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);
    const ag = lastData && lastData.active_group;
    if (!ag || !ag.points || !ag.points.length) {
      ctx.fillStyle = muted;
      ctx.font = "13px -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Load Vendor A / B Rev 7-22 or flat CPK workbooks to compare.", w / 2, h / 2);
      return;
    }

    let lo = Infinity, hi = -Infinity;
    for (const pt of ag.points) {
      for (const v of (pt.vendors || [])) {
        if (Number.isFinite(v.min)) lo = Math.min(lo, v.min);
        if (Number.isFinite(v.max)) hi = Math.max(hi, v.max);
        if (Array.isArray(v.samples)) for (const s of v.samples) if (Number.isFinite(s)) { lo = Math.min(lo, s); hi = Math.max(hi, s); }
      }
    }
    if (Number.isFinite(ag.lsl)) lo = Math.min(lo, ag.lsl);
    if (Number.isFinite(ag.usl)) hi = Math.max(hi, ag.usl);
    if (Number.isFinite(ag.nominal)) { lo = Math.min(lo, ag.nominal); hi = Math.max(hi, ag.nominal); }
    if (!(hi > lo)) { lo = 0; hi = 1; }
    const pad = (hi - lo) * 0.14;
    lo = viewY ? viewY.min : lo - pad;
    hi = viewY ? viewY.max : hi + pad;
    if (!(hi > lo)) hi = lo + 1;

    const m = { l: 58, r: 16, t: 32, b: 44 };
    const pw = Math.max(60, w - m.l - m.r);
    const ph = Math.max(60, h - m.t - m.b);
    const toY = (y) => m.t + ph - ((y - lo) / (hi - lo)) * ph;

    // Title
    ctx.fillStyle = fg;
    ctx.font = "700 12.5px -apple-system, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(`${ag.display_name} (${ag.dist_type || "Two-Sided"})`, m.l + pw / 2, 16);

    ctx.strokeStyle = border;
    ctx.strokeRect(m.l, m.t, pw, ph);

    // Y ticks
    ctx.fillStyle = muted;
    ctx.font = "10px -apple-system, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 5; i++) {
      const val = lo + ((hi - lo) * i) / 5;
      const py = toY(val);
      ctx.fillText(formatNum(val), m.l - 6, py);
      ctx.strokeStyle = isDark ? "rgba(148,163,184,0.12)" : "rgba(17,17,17,0.06)";
      ctx.beginPath(); ctx.moveTo(m.l, py); ctx.lineTo(m.l + pw, py); ctx.stroke();
    }

    // Spec lines
    [[ag.usl, specCol, "USL", [5, 3]], [ag.nominal, nomCol, "Nom", [2, 3]], [ag.lsl, specCol, "LSL", [5, 3]]].forEach(([val, col, lbl, dash]) => {
      if (!Number.isFinite(val)) return;
      const py = toY(val);
      if (py < m.t || py > m.t + ph) return;
      ctx.strokeStyle = col; ctx.lineWidth = 1.3; ctx.setLineDash(dash);
      ctx.beginPath(); ctx.moveTo(m.l, py); ctx.lineTo(m.l + pw, py); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = col; ctx.font = "700 9.5px -apple-system, sans-serif"; ctx.textAlign = "right";
      ctx.fillText(`${lbl} (${formatNum(val)})`, m.l + pw - 4, py - 6);
    });

    const nPts = ag.points.length;
    const slotW = pw / nPts;
    const vendorOrder = (lastData.vendors || []).map((v) => v.id);
    const meanTrajs = new Map();

    ag.points.forEach((pt, pi) => {
      const cxSlot = m.l + (pi + 0.5) * slotW;
      const vs = pt.vendors || [];
      const bw = Math.max(8, Math.min(26, (slotW * 0.65) / Math.max(1, vs.length)));

      vs.forEach((v, vi) => {
        const vIdx = Math.max(0, vendorOrder.indexOf(v.vendor_id));
        const col = pal[vIdx % pal.length];
        const dim = highlightedVendorId && highlightedVendorId !== v.vendor_id;
        const cx = cxSlot + (vi - (vs.length - 1) / 2) * (bw + 5);
        ctx.globalAlpha = dim ? 0.18 : 1;

        // Capless boxplot
        if (Number.isFinite(v.q1) && Number.isFinite(v.q3)) {
          const yWhi = toY(v.whisker_high ?? v.max);
          const yWlo = toY(v.whisker_low ?? v.min);
          const yQ3 = toY(v.q3), yQ1 = toY(v.q1), yMed = toY(v.median);
          ctx.strokeStyle = col; ctx.lineWidth = 1.2;
          ctx.beginPath(); ctx.moveTo(cx, yWhi); ctx.lineTo(cx, yQ3); ctx.moveTo(cx, yQ1); ctx.lineTo(cx, yWlo); ctx.stroke();
          ctx.fillStyle = bg;
          ctx.fillRect(cx - bw / 2, Math.min(yQ3, yQ1), bw, Math.max(1.5, Math.abs(yQ1 - yQ3)));
          ctx.strokeRect(cx - bw / 2, Math.min(yQ3, yQ1), bw, Math.max(1.5, Math.abs(yQ1 - yQ3)));
          ctx.lineWidth = 1.9;
          ctx.beginPath(); ctx.moveTo(cx - bw / 2, yMed); ctx.lineTo(cx + bw / 2, yMed); ctx.stroke();
        }
        // Dots + Outliers
        ctx.fillStyle = col;
        const dots = Array.isArray(v.samples) ? v.samples.slice(0, 80) : [];
        dots.forEach((sv, di) => {
          if (!Number.isFinite(sv)) return;
          const jx = ((di % 5) - 2) * 2.2;
          ctx.globalAlpha = dim ? 0.1 : 0.45;
          ctx.beginPath(); ctx.arc(cx + jx, toY(sv), 2, 0, Math.PI * 2); ctx.fill();
        });
        ctx.globalAlpha = dim ? 0.18 : 1;
        for (const ov of (v.outliers || [])) {
          if (!Number.isFinite(ov)) continue;
          ctx.beginPath(); ctx.arc(cx, toY(ov), 2.8, 0, Math.PI * 2); ctx.fill();
        }
        if (Number.isFinite(v.mean)) {
          if (!meanTrajs.has(v.vendor_id)) meanTrajs.set(v.vendor_id, { col, dim, pts: [] });
          meanTrajs.get(v.vendor_id).pts.push([cx, toY(v.mean)]);
        }
      });
      ctx.globalAlpha = 1;
      ctx.fillStyle = muted;
      ctx.font = "10px -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(pt.point_label || "").slice(0, 14), cxSlot, m.t + ph + 16);
    });

    // Connecting Mean lines
    for (const tr of meanTrajs.values()) {
      if (tr.pts.length < 2) continue;
      ctx.strokeStyle = tr.col; ctx.globalAlpha = tr.dim ? 0.2 : 0.85; ctx.lineWidth = 1.6;
      ctx.beginPath(); tr.pts.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y))); ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  function drawCanvas() {
    const c = refs.canvas;
    if (!c || !c.parentElement) return;
    const rect = c.parentElement.getBoundingClientRect();
    const w = Math.max(300, Math.floor(rect.width));
    const h = Math.max(200, Math.floor(rect.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    c.width = w * dpr; c.height = h * dpr;
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawScene(ctx, w, h, false);
  }

  async function exportCpk(fmt) {
    if (!vendors.length) return toast("Load at least one vendor file first.", true);
    try {
      if (fmt === "png" || fmt === "pdf") {
        const off = document.createElement("canvas");
        off.width = 1600; off.height = 900;
        const ctx = off.getContext("2d");
        ctx.setTransform(2, 0, 0, 2, 0, 0);
        drawScene(ctx, 800, 450, true);
        if (fmt === "png") {
          const blob = await new Promise((res) => off.toBlob(res, "image/png"));
          downloadBytes(new Uint8Array(await blob.arrayBuffer()), "cpk_comparison.png", "image/png");
        } else {
          const blob = await new Promise((res) => off.toBlob(res, "image/jpeg", 0.92));
          downloadBytes(buildSinglePagePdfFromJpeg(new Uint8Array(await blob.arrayBuffer()), 1600, 900), "cpk_comparison.pdf", "application/pdf");
        }
        return;
      }
      const { bin } = await window.AcoEngine.exec({ op: "cpk_export", format: fmt, match_excel_min_cpk: matchExcelMin });
      const mime = fmt === "xlsx" ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : "text/csv;charset=utf-8";
      downloadBytes(bin, `cpk_comparison.${fmt}`, mime);
      setStatus(`Exported cpk_comparison.${fmt} (${(bin.length / 1024).toFixed(1)} KB)`, "ok");
    } catch (err) {
      toast(`Export error: ${err.message}`, true);
    }
  }

  function openHealthLogModal() {
    const issues = (lastData && lastData.health_issues) || [];
    const body = document.createElement("div");
    body.style.cssText = "max-height:360px;overflow:auto;border:1px solid var(--border);";
    body.innerHTML = issues.length
      ? `<table class="flat-table"><thead><tr><th>Severity</th><th>Category</th><th>Sheet</th><th>Row</th><th>FAI Key</th><th>Message</th></tr></thead><tbody>` +
        issues.map((it) => `<tr><td><span class="chip${it.severity === "error" ? " fail" : " warn"}">${escapeHtml(it.severity)}</span></td><td>${escapeHtml(it.category)}</td><td>${escapeHtml(it.sheet)}</td><td class="num">${it.row || ""}</td><td>${escapeHtml(it.fai_key)}</td><td>${escapeHtml(it.message)}</td></tr>`).join("") +
        `</tbody></table>`
      : `<div class="muted" style="padding:14px;">No data health issues detected.</div>`;
    openModal({
      title: `Data Health Log (${issues.length})`,
      bodyEl: body,
      width: 820,
      footerButtons: [
        { label: t("btn_close", "Close"), role: "cancel", onClick: (c) => c() },
        { label: "Export XLSX", primary: true, onClick: (c) => { c(); exportCpk("xlsx"); } }
      ]
    });
  }

  function buildCpkUI() {
    const view = $("view-cpk");
    if (!view) return;
    view.innerHTML = "";

    const layout = document.createElement("div");
    layout.className = "p4-layout";

    const sidebar = document.createElement("aside");
    sidebar.className = "p4-sidebar";

    const vendEl = document.createElement("div");
    vendEl.className = "col-flex";
    vendEl.innerHTML =
      `<div class="row-flex"><button type="button" class="btn btn-primary btn-sm" id="cpk-add-btn">+ Add Vendor</button><button type="button" class="btn btn-sm" id="cpk-clear-btn">Clear</button></div>` +
      `<input type="file" id="cpk-file-inp" accept=".xlsx,.xlsm,.xlsb,.xls,.csv" multiple style="display:none">` +
      `<div id="cpk-vendor-list" class="col-flex"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Vendors (Rev 7-22 / Flat)", contentEl: vendEl }));

    const grpEl = document.createElement("div");
    grpEl.className = "col-flex";
    grpEl.innerHTML =
      `<input id="cpk-group-search" class="ctrl" placeholder="Search FAI / dim…">` +
      `<div id="cpk-group-list" class="col-sidebar-list" style="max-height:260px;"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "FAI / Measurement Groups", contentEl: grpEl }));

    const main = document.createElement("div");
    main.className = "p4-main";
    main.innerHTML =
      `<div class="toolbar">` +
      `<label class="jmp-check"><input type="checkbox" id="cpk-match-min"> <span>Match Excel MIN</span></label>` +
      `<button type="button" class="btn btn-sm" id="cpk-health-btn">Health Log (0)</button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm" id="cpk-exp-xlsx">Export XLSX</button>` +
      `<button type="button" class="btn btn-sm" id="cpk-exp-csv">CSV</button>` +
      `<button type="button" class="btn btn-sm" id="cpk-exp-png">PNG</button>` +
      `<button type="button" class="btn btn-sm" id="cpk-exp-pdf">PDF</button>` +
      `</div>` +
      `<div id="cpk-sheet-bar" class="p4-subbar"></div>` +
      `<div class="p4-chart-stage"><canvas id="cpk-canvas"></canvas></div>` +
      `<div id="cpk-stats-wrap" class="p4-bottom-table"></div>`;

    layout.appendChild(sidebar);
    layout.appendChild(main);
    view.appendChild(layout);

    refs = {
      vendorList: vendEl.querySelector("#cpk-vendor-list"),
      groupSearch: grpEl.querySelector("#cpk-group-search"),
      groupList: grpEl.querySelector("#cpk-group-list"),
      sheetBar: main.querySelector("#cpk-sheet-bar"),
      healthBtn: main.querySelector("#cpk-health-btn"),
      canvas: main.querySelector("#cpk-canvas"),
      statsWrap: main.querySelector("#cpk-stats-wrap")
    };

    const fileInp = vendEl.querySelector("#cpk-file-inp");
    vendEl.querySelector("#cpk-add-btn").onclick = () => fileInp.click();
    fileInp.onchange = async (e) => {
      for (const f of Array.from(e.target.files || [])) await addVendorFile(f);
      e.target.value = "";
    };
    vendEl.querySelector("#cpk-clear-btn").onclick = () => removeVendor("*");
    grpEl.querySelector("#cpk-group-search").oninput = renderGroupList;
    main.querySelector("#cpk-match-min").onchange = (e) => { matchExcelMin = e.target.checked; refreshComparison(); };
    refs.healthBtn.onclick = openHealthLogModal;
    main.querySelector("#cpk-exp-xlsx").onclick = () => exportCpk("xlsx");
    main.querySelector("#cpk-exp-csv").onclick = () => exportCpk("csv");
    main.querySelector("#cpk-exp-png").onclick = () => exportCpk("png");
    main.querySelector("#cpk-exp-pdf").onclick = () => exportCpk("pdf");

    // Zoom & double-click reset on CPK canvas
    refs.canvas.addEventListener("dblclick", () => { viewY = null; drawCanvas(); });
    refs.canvas.addEventListener("wheel", (e) => {
      if (!lastData || !lastData.active_group) return;
      e.preventDefault();
      const ag = lastData.active_group;
      const curMin = viewY ? viewY.min : (Number.isFinite(ag.lsl) ? ag.lsl - 0.1 : 0);
      const curMax = viewY ? viewY.max : (Number.isFinite(ag.usl) ? ag.usl + 0.1 : 1);
      const mid = (curMin + curMax) / 2, half = ((curMax - curMin) / 2) * (e.deltaY > 0 ? 1.15 : 0.87);
      viewY = { min: mid - half, max: mid + half };
      drawCanvas();
    }, { passive: false });

    ThemeBus.on(() => { renderVendorCards(); drawCanvas(); });
    renderVendorCards();
    drawCanvas();
  }

  window.Aco.initCpkWindow = buildCpkUI;
  window.Aco.cpkApi = { addVendorFile, refreshComparison, drawCanvas, getData: () => lastData };
})();
