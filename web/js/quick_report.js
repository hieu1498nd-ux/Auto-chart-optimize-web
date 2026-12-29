/**
 * Quick Summary Report Studio (Phase 3):
 * - 11 Fleet Metric Regex Templates + Generic 2-vendor fallback + 4x4 pagination
 * - Custom Templates JSON modal (Cancel left of Apply, Import/Export JSON)
 * - Live 1920x1080 (16:9 scaled) Executive Slide Preview (HTML Tabulate + Dual Canvas 2D previews)
 * - Native Editable OOXML <a:tbl> .pptx export via Rust `export_summary_pptx`
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, stripDisplayPrefix, icons,
    openModal, createDisclosureBox, TableBus, ThemeBus,
    toast, setStatus, downloadBytes, DualLayerCanvasRenderer, renderOffscreenPngBytes
  } = window.Aco;

  let detectedMetrics = [];
  let selectedMetricKeys = new Set();
  let defaultTemplates = [];
  let customTemplates = [];
  let findingsByMetric = {};
  let slidePages = []; // [{ metric, gxIdx, gyIdx, gxSubset, gySubset, pageLabel }]
  let activeSlideIdx = 0;
  let lastSlideData = null;
  let mlPreviewRenderer = null;
  let bpPreviewRenderer = null;
  let refs = {};

  function todayIso() {
    return new Date().toISOString().slice(0, 10);
  }

  function chunkArr(arr, size) {
    if (!Array.isArray(arr) || !arr.length) return [null];
    const out = [];
    for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size));
    return out;
  }

  function rebuildSlidePages() {
    slidePages = [];
    for (const m of detectedMetrics) {
      if (!selectedMetricKeys.has(m.key)) continue;
      const gxChunks = chunkArr(m.gx_levels || [], 4);
      const gyChunks = chunkArr(m.gy_levels || [], 4);
      const total = gxChunks.length * gyChunks.length;
      let pNum = 0;
      for (let gi = 0; gi < gxChunks.length; gi++) {
        for (let gj = 0; gj < gyChunks.length; gj++) {
          pNum += 1;
          slidePages.push({
            metric: m,
            gxSubset: gxChunks[gi],
            gySubset: gyChunks[gj],
            pageNum: pNum,
            pageTotal: total,
            pageLabel: total > 1 ? `(${pNum}/${total})` : ""
          });
        }
      }
    }
    if (activeSlideIdx >= slidePages.length) activeSlideIdx = Math.max(0, slidePages.length - 1);
    updatePageCounter();
  }

  function updatePageCounter() {
    if (!refs.pageCounter) return;
    refs.pageCounter.textContent = slidePages.length
      ? `${activeSlideIdx + 1} / ${slidePages.length}`
      : "0 / 0";
    if (refs.btnPrev) refs.btnPrev.disabled = activeSlideIdx <= 0;
    if (refs.btnNext) refs.btnNext.disabled = activeSlideIdx >= slidePages.length - 1;
  }

  function syncRoleOverrides() {
    if (!refs.gxSel || !refs.gySel) return;
    const cols = state.schema ? state.schema.columns.map((c) => c.name) : [];
    const fill = (sel) => {
      const prev = sel.value;
      sel.innerHTML = `<option value="">AUTO</option>` +
        cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("");
      if (prev && cols.includes(prev)) sel.value = prev;
    };
    fill(refs.gxSel);
    fill(refs.gySel);
  }

  function renderMetricList() {
    const wrap = refs.metricList;
    if (!wrap) return;
    const q = (refs.metricSearch ? refs.metricSearch.value : "").trim().toLowerCase();
    if (refs.metricsDisc) {
      refs.metricsDisc.setTitle(`Detected Metric Groups (${detectedMetrics.length})`);
    }
    if (!detectedMetrics.length) {
      wrap.innerHTML = `<div class="muted" style="font-size:11px;padding:6px;">Click Detect Metrics after loading a dataset.</div>`;
      return;
    }
    wrap.innerHTML = "";
    for (const m of detectedMetrics) {
      const title = m.friendly_title || m.key;
      if (q && !title.toLowerCase().includes(q) && !m.key.toLowerCase().includes(q)) continue;
      const gx = m.default_group_x ? stripDisplayPrefix(m.default_group_x) : "—";
      const gy = m.default_group_y ? stripDisplayPrefix(m.default_group_y) : "—";
      const failPct = Number(m.fail_rate_pct || 0).toFixed(1);
      const colTxt = `${m.columns.length} ${m.columns.length === 1 ? "col" : "cols"}`;
      const item = document.createElement("label");
      item.className = "rpt-metric-item jmp-check";
      item.innerHTML =
        `<input type="checkbox" value="${escapeHtml(m.key)}"${selectedMetricKeys.has(m.key) ? " checked" : ""}>` +
        `<div class="rpt-metric-meta">` +
        `<div class="rpt-metric-title"><span>${escapeHtml(title)}</span><span class="chip${m.is_template ? " accent" : ""}">${colTxt}</span></div>` +
        `<div class="muted" style="font-size:10px;">${escapeHtml(gx)} × ${escapeHtml(gy)} · Fail ${failPct}% · ${m.page_count || 1}p</div>` +
        `</div>`;
      item.querySelector("input").onchange = (e) => {
        if (e.target.checked) selectedMetricKeys.add(m.key);
        else selectedMetricKeys.delete(m.key);
        rebuildSlidePages();
        if (slidePages.length) previewCurrentSlide();
      };
      wrap.appendChild(item);
    }
  }

  async function detectMetrics() {
    if (!state.activeTableId) return toast(t("msg_load_first", "Load a dataset first."), true);
    try {
      const payload = { op: "detect_report_metrics", table_id: state.activeTableId };
      if (customTemplates.length) payload.custom_templates = customTemplates;
      const { meta } = await window.AcoEngine.exec(payload);
      detectedMetrics = meta.metrics || [];
      if (Array.isArray(meta.default_templates)) defaultTemplates = meta.default_templates;
      selectedMetricKeys = new Set(detectedMetrics.map((m) => m.key));
      for (const m of detectedMetrics) {
        if (!(m.key in findingsByMetric)) findingsByMetric[m.key] = "• Blank";
      }
      syncRoleOverrides();
      renderMetricList();
      rebuildSlidePages();
      if (slidePages.length) {
        activeSlideIdx = 0;
        await previewCurrentSlide();
      }
      const msg = `Detected ${detectedMetrics.length} metric group(s) (${slidePages.length} slides)`;
      setStatus(msg, "ok");
      toast(msg);
    } catch (err) {
      toast(`Detect error: ${err.message}`, true);
    }
  }

  function renderHtmlTabulate(tab) {
    if (!tab || !Array.isArray(tab.header_rows)) return `<div class="muted">No tabulate rows.</div>`;
    const thead = `<thead>` + tab.header_rows.map((row) =>
      `<tr>` + row.map((cell) =>
        `<th colspan="${cell.colspan || 1}" rowspan="${cell.rowspan || 1}">${escapeHtml(stripDisplayPrefix(cell.label || ""))}</th>`
      ).join("") + `</tr>`
    ).join("") + `</thead>`;
    const isAll = Array.isArray(tab.is_all_row) ? tab.is_all_row : [];
    const aligns = Array.isArray(tab.col_alignments) ? tab.col_alignments : [];
    const tbody = `<tbody>` + (tab.rows || []).slice(0, 24).map((r, ri) =>
      `<tr${isAll[ri] ? ' class="rpt-all-row"' : ""}>` + r.map((v, ci) => {
        const cls = aligns[ci] === "right" ? ' class="num"' : "";
        return `<td${cls}>${escapeHtml(v)}</td>`;
      }).join("") + `</tr>`
    ).join("") + `</tbody>`;
    return `<table class="flat-table rpt-tbl">${thead}${tbody}</table>`;
  }

  function syncFindingsEditor(metricKey) {
    if (!refs.findingsText) return;
    refs.findingsText.dataset.metricKey = metricKey || "";
    refs.findingsText.value = metricKey ? (findingsByMetric[metricKey] ?? "• Blank") : "• Blank";
  }

  async function fetchSlideData(sp) {
    const gxOverride = refs.gxSel && refs.gxSel.value ? refs.gxSel.value : sp.metric.default_group_x;
    const gyOverride = refs.gySel && refs.gySel.value ? refs.gySel.value : sp.metric.default_group_y;
    const { meta, bin } = await window.AcoEngine.exec({
      op: "build_report_slide_data",
      table_id: state.activeTableId,
      metric_key: sp.metric.key,
      columns: sp.metric.columns,
      group_x: gxOverride || null,
      group_y: gyOverride || null,
      gx_subset: sp.gxSubset || null,
      gy_subset: sp.gySubset || null
    });
    const mlLen = Number(meta.multiline_bin_len || 0);
    const bpLen = Number(meta.boxplot_bin_len || 0);
    const mlBin = bin.slice(0, mlLen);
    const bpBin = bin.slice(mlLen, mlLen + bpLen);
    return { meta, mlBin, bpBin };
  }

  function updateSlidePreviewChrome(sp, slideData) {
    const proj = (refs.projectIn && refs.projectIn.value.trim()) || "Project / Build";
    const by = (refs.byIn && refs.byIn.value.trim()) || "Engineer";
    const on = (refs.onIn && refs.onIn.value.trim()) || todayIso();
    const titleMetric = `${sp.metric.friendly_title || sp.metric.key}${sp.pageLabel ? " " + sp.pageLabel : ""}`;
    const findings = findingsByMetric[sp.metric.key] ?? "• Blank";

    refs.slProj.textContent = proj;
    refs.slMetric.textContent = ` | ${titleMetric}`;
    refs.slMetaBy.textContent = `Last Updated by: ${by}`;
    refs.slMetaOn.textContent = `Last Updated on: ${on}`;
    refs.slFailRate.textContent = slideData ? (slideData.meta.failure_rate_line || "") : "—";
    refs.slFindings.textContent = findings;
    if (refs.slTableWrap) {
      const showTbl = refs.incTblChk ? refs.incTblChk.checked : true;
      refs.slTableWrap.style.display = showTbl ? "block" : "none";
      refs.slTableWrap.innerHTML = slideData ? renderHtmlTabulate(slideData.meta.tabulate) : "";
    }
  }

  async function previewCurrentSlide() {
    if (!slidePages.length || !state.activeTableId) return;
    const sp = slidePages[activeSlideIdx];
    syncFindingsEditor(sp.metric.key);
    updatePageCounter();
    try {
      const sd = await fetchSlideData(sp);
      lastSlideData = sd;
      updateSlidePreviewChrome(sp, sd);

      if (mlPreviewRenderer && sd.meta.multiline_meta) {
        mlPreviewRenderer.setOptions({ elements: ["Line"], showSpecs: true, customTitles: { main: "Multi-Line (Pass / Fail)" } });
        mlPreviewRenderer.setData(sd.meta.multiline_meta, sd.mlBin);
      }
      if (bpPreviewRenderer && sd.meta.boxplot_meta) {
        bpPreviewRenderer.setOptions({ elements: ["Box Plot", "Smoother", "Line"], showSpecs: true, customTitles: { main: "Box Plot + Mean" } });
        bpPreviewRenderer.setData(sd.meta.boxplot_meta, sd.bpBin);
      }
    } catch (err) {
      toast(`Slide preview error: ${err.message}`, true);
    }
  }

  async function exportSummaryPptx() {
    if (!slidePages.length) return toast("Detect and select at least one metric group first.", true);
    const proj = (refs.projectIn && refs.projectIn.value.trim()) || "Summary_Report";
    const by = (refs.byIn && refs.byIn.value.trim()) || "Engineer";
    const on = (refs.onIn && refs.onIn.value.trim()) || todayIso();
    const includeTable = refs.incTblChk ? refs.incTblChk.checked : true;

    const binParts = [];
    const slidesMeta = [];
    let offset = 0;

    try {
      refs.progressEl.textContent = `Rendering 0 / ${slidePages.length}…`;
      for (let i = 0; i < slidePages.length; i++) {
        const sp = slidePages[i];
        refs.progressEl.textContent = `Rendering ${i + 1} / ${slidePages.length}…`;
        const sd = await fetchSlideData(sp);
        const mlPng = await renderOffscreenPngBytes(sd.meta.multiline_meta, sd.mlBin, {
          width: 953, height: 595, scale: 2, elements: ["Line"], showSpecs: true,
          includeLegend: true, forceLight: true, customTitles: { main: "Multi-Line (Pass / Fail)" }
        });
        const bpPng = await renderOffscreenPngBytes(sd.meta.boxplot_meta, sd.bpBin, {
          width: 926, height: 595, scale: 2, elements: ["Box Plot", "Smoother", "Line"], showSpecs: true,
          includeLegend: true, forceLight: true, customTitles: { main: "Box Plot + Mean" }
        });
        const mlOff = offset;
        binParts.push(mlPng);
        offset += mlPng.length;
        const bpOff = offset;
        binParts.push(bpPng);
        offset += bpPng.length;

        slidesMeta.push({
          kind: "summary",
          project_build: proj,
          metric_title: `${sp.metric.friendly_title || sp.metric.key}${sp.pageLabel ? " " + sp.pageLabel : ""}`,
          updated_by: by,
          updated_on: on,
          failure_rate_line: sd.meta.failure_rate_line || "",
          findings_text: findingsByMetric[sp.metric.key] ?? "• Blank",
          include_table: includeTable,
          tabulate: sd.meta.tabulate || null,
          multiline_offset: mlOff,
          multiline_len: mlPng.length,
          boxplot_offset: bpOff,
          boxplot_len: bpPng.length
        });
      }

      const merged = new Uint8Array(offset);
      let pos = 0;
      for (const p of binParts) { merged.set(p, pos); pos += p.length; }

      refs.progressEl.textContent = "Building OOXML .pptx…";
      const { bin } = await window.AcoEngine.exec({ op: "export_summary_pptx", slides: slidesMeta }, merged);
      const safeName = proj.replace(/[^\w.\- ]+/g, "_");
      downloadBytes(
        bin,
        `${safeName}_Summary_Report.pptx`,
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
      );
      const msg = `Exported ${safeName}_Summary_Report.pptx (${slidesMeta.length} slides, ${(bin.length / 1024).toFixed(1)} KB)`;
      refs.progressEl.textContent = msg;
      setStatus(msg, "ok");
      toast(msg);
    } catch (err) {
      refs.progressEl.textContent = "";
      toast(`PPTX export failed: ${err.message}`, true);
    }
  }

  function openCustomTemplatesModal() {
    const initial = customTemplates.length ? customTemplates : defaultTemplates;
    const body = document.createElement("div");
    body.className = "col-flex";
    body.innerHTML =
      `<div class="muted" style="font-size:11.5px;">Edit metric regex template rules as JSON array (<code>key</code>, <code>pattern</code>, <code>group_x</code>, <code>group_y</code>, <code>group_y_fallbacks</code>).</div>` +
      `<textarea id="rpt-tpl-json" class="ctrl mono" rows="12" style="width:100%;">${escapeHtml(JSON.stringify(initial, null, 2))}</textarea>` +
      `<div class="row-flex">` +
      `<label class="btn btn-sm" style="cursor:pointer;">Import JSON…<input type="file" id="rpt-tpl-imp" accept=".json" style="display:none"></label>` +
      `<button type="button" class="btn btn-sm" id="rpt-tpl-exp">Export JSON</button>` +
      `</div>`;
    const ta = body.querySelector("#rpt-tpl-json");
    body.querySelector("#rpt-tpl-imp").onchange = async (e) => {
      const f = e.target.files && e.target.files[0];
      if (!f) return;
      ta.value = await f.text();
    };
    body.querySelector("#rpt-tpl-exp").onclick = () => {
      downloadBytes(new TextEncoder().encode(ta.value), "metric_templates.json", "application/json");
    };

    openModal({
      title: "Custom Metric Templates JSON",
      bodyEl: body,
      width: 640,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          id: "rpt-tpl-apply",
          label: t("btn_apply", "Apply"),
          primary: true,
          onClick: (c) => {
            try {
              const parsed = JSON.parse(ta.value);
              if (!Array.isArray(parsed)) throw new Error("Expected a JSON array.");
              customTemplates = parsed;
              c();
              toast(`Saved ${customTemplates.length} custom template(s).`);
              if (state.activeTableId) detectMetrics();
            } catch (err) {
              toast(`Invalid JSON: ${err.message}`, true);
            }
          }
        }
      ]
    });
  }

  function buildQuickReportUI() {
    const view = $("view-report");
    if (!view) return;
    view.innerHTML = "";

    const layout = document.createElement("div");
    layout.className = "rpt-layout";

    // Left Sidebar
    const sidebar = document.createElement("aside");
    sidebar.className = "rpt-sidebar";

    const metaEl = document.createElement("div");
    metaEl.className = "form-grid";
    metaEl.style.gridTemplateColumns = "98px 1fr";
    metaEl.innerHTML =
      `<label class="form-label" for="rpt-project">Project / Build</label><input id="rpt-project" class="ctrl" value="Build_Review">` +
      `<label class="form-label" for="rpt-by">Updated by</label><input id="rpt-by" class="ctrl" value="QA Team">` +
      `<label class="form-label" for="rpt-on">Updated on</label><input id="rpt-on" class="ctrl tabular-nums" value="${todayIso()}">` +
      `<label class="form-label" for="rpt-gx">Group X</label><select id="rpt-gx" class="ctrl"><option value="">AUTO</option></select>` +
      `<label class="form-label" for="rpt-gy">Group Y</label><select id="rpt-gy" class="ctrl"><option value="">AUTO</option></select>` +
      `<span class="form-label">Table</span><label class="jmp-check"><input id="rpt-inc-tbl" type="checkbox" checked> <span>Editable Tabulate</span></label>`;
    sidebar.appendChild(createDisclosureBox({ title: "Report Metadata", contentEl: metaEl }));

    const metricsEl = document.createElement("div");
    metricsEl.className = "col-flex";
    metricsEl.innerHTML =
      `<div class="row-flex"><input id="rpt-metric-search" class="ctrl flex-1" placeholder="Search metrics…"><button type="button" class="btn btn-sm" id="rpt-btn-tpl">JSON…</button></div>` +
      `<div class="row-flex"><button type="button" class="btn btn-sm" id="rpt-sel-all">All</button><button type="button" class="btn btn-sm" id="rpt-sel-none">None</button></div>` +
      `<div id="rpt-metric-list" class="rpt-metric-list"></div>`;
    const metricsDisc = createDisclosureBox({ title: "Detected Metric Groups (0)", contentEl: metricsEl });
    sidebar.appendChild(metricsDisc);

    const findEl = document.createElement("div");
    findEl.className = "col-flex";
    findEl.innerHTML = `<textarea id="rpt-findings" class="ctrl" rows="4" placeholder="• Blank">• Blank</textarea>`;
    sidebar.appendChild(createDisclosureBox({ title: "Findings Editor", contentEl: findEl }));

    // Right Stage
    const stage = document.createElement("div");
    stage.className = "rpt-stage";
    stage.innerHTML =
      `<div class="toolbar">` +
      `<button type="button" class="btn" id="rpt-btn-detect">${icons.search(12)} Detect Metrics</button>` +
      `<button type="button" class="btn" id="rpt-btn-preview">Preview Slide</button>` +
      `<button type="button" class="btn btn-primary" id="rpt-btn-export">${icons.export(12)} Export Editable PPTX (.pptx)</button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm" id="rpt-prev-page">◀</button>` +
      `<span id="rpt-page-counter" class="chip tabular-nums">0 / 0</span>` +
      `<button type="button" class="btn btn-sm" id="rpt-next-page">▶</button>` +
      `<span id="rpt-progress" class="muted" style="font-size:11px;margin-left:6px;"></span>` +
      `</div>` +
      `<div class="rpt-slide-viewport">` +
      `<div class="rpt-slide-16x9" id="rpt-slide-canvas">` +
      `<div class="rpt-sl-header">` +
      `<div class="rpt-sl-title"><span id="rpt-sl-proj" class="rpt-blue">Project / Build</span><span id="rpt-sl-metric" class="rpt-gray"> | Metric</span></div>` +
      `<div class="rpt-sl-badge"><div id="rpt-sl-by">Last Updated by: QA Team</div><div id="rpt-sl-on">Last Updated on: ${todayIso()}</div></div>` +
      `</div>` +
      `<div class="rpt-sl-divider"></div>` +
      `<div class="rpt-sl-top">` +
      `<div class="rpt-sl-summary">` +
      `<div class="rpt-sl-sec-hdr">Failure rate</div>` +
      `<div id="rpt-sl-failrate" class="rpt-sl-copy">—</div>` +
      `<div class="rpt-sl-sec-hdr" style="margin-top:8px;">Findings</div>` +
      `<div id="rpt-sl-findings" class="rpt-sl-copy" style="white-space:pre-line;">• Blank</div>` +
      `</div>` +
      `<div id="rpt-sl-table-wrap" class="rpt-sl-table-wrap"></div>` +
      `</div>` +
      `<div class="rpt-sl-bottom">` +
      `<div class="rpt-sl-chart"><canvas id="rpt-ml-static"></canvas><canvas id="rpt-ml-overlay"></canvas></div>` +
      `<div class="rpt-sl-chart"><canvas id="rpt-bp-static"></canvas><canvas id="rpt-bp-overlay"></canvas></div>` +
      `</div>` +
      `</div></div>`;

    layout.appendChild(sidebar);
    layout.appendChild(stage);
    view.appendChild(layout);

    refs = {
      metricsDisc,
      projectIn: sidebar.querySelector("#rpt-project"),
      byIn: sidebar.querySelector("#rpt-by"),
      onIn: sidebar.querySelector("#rpt-on"),
      gxSel: sidebar.querySelector("#rpt-gx"),
      gySel: sidebar.querySelector("#rpt-gy"),
      incTblChk: sidebar.querySelector("#rpt-inc-tbl"),
      metricSearch: sidebar.querySelector("#rpt-metric-search"),
      metricList: sidebar.querySelector("#rpt-metric-list"),
      findingsText: sidebar.querySelector("#rpt-findings"),
      btnPrev: stage.querySelector("#rpt-prev-page"),
      btnNext: stage.querySelector("#rpt-next-page"),
      pageCounter: stage.querySelector("#rpt-page-counter"),
      progressEl: stage.querySelector("#rpt-progress"),
      slProj: stage.querySelector("#rpt-sl-proj"),
      slMetric: stage.querySelector("#rpt-sl-metric"),
      slMetaBy: stage.querySelector("#rpt-sl-by"),
      slMetaOn: stage.querySelector("#rpt-sl-on"),
      slFailRate: stage.querySelector("#rpt-sl-failrate"),
      slFindings: stage.querySelector("#rpt-sl-findings"),
      slTableWrap: stage.querySelector("#rpt-sl-table-wrap")
    };

    mlPreviewRenderer = new DualLayerCanvasRenderer(
      stage.querySelector("#rpt-ml-static"),
      stage.querySelector("#rpt-ml-overlay"),
      null,
      { headless: true }
    );
    bpPreviewRenderer = new DualLayerCanvasRenderer(
      stage.querySelector("#rpt-bp-static"),
      stage.querySelector("#rpt-bp-overlay"),
      null,
      { headless: true }
    );

    stage.querySelector("#rpt-btn-detect").onclick = detectMetrics;
    stage.querySelector("#rpt-btn-preview").onclick = previewCurrentSlide;
    stage.querySelector("#rpt-btn-export").onclick = exportSummaryPptx;
    refs.btnPrev.onclick = () => {
      if (activeSlideIdx > 0) { activeSlideIdx -= 1; previewCurrentSlide(); }
    };
    refs.btnNext.onclick = () => {
      if (activeSlideIdx < slidePages.length - 1) { activeSlideIdx += 1; previewCurrentSlide(); }
    };
    sidebar.querySelector("#rpt-btn-tpl").onclick = openCustomTemplatesModal;
    sidebar.querySelector("#rpt-sel-all").onclick = () => {
      selectedMetricKeys = new Set(detectedMetrics.map((m) => m.key));
      renderMetricList();
      rebuildSlidePages();
    };
    sidebar.querySelector("#rpt-sel-none").onclick = () => {
      selectedMetricKeys.clear();
      renderMetricList();
      rebuildSlidePages();
    };
    refs.metricSearch.oninput = renderMetricList;

    const refreshChromeOnly = () => {
      if (slidePages.length) updateSlidePreviewChrome(slidePages[activeSlideIdx], lastSlideData);
    };
    [refs.projectIn, refs.byIn, refs.onIn].forEach((inp) => { inp.oninput = refreshChromeOnly; });
    refs.incTblChk.onchange = refreshChromeOnly;
    refs.gxSel.onchange = previewCurrentSlide;
    refs.gySel.onchange = previewCurrentSlide;
    refs.findingsText.oninput = () => {
      const k = refs.findingsText.dataset.metricKey;
      if (k) findingsByMetric[k] = refs.findingsText.value;
      refreshChromeOnly();
    };

    TableBus.on((ev) => {
      if (ev.type === "active-changed") {
        syncRoleOverrides();
        detectedMetrics = [];
        selectedMetricKeys.clear();
        slidePages = [];
        lastSlideData = null;
        renderMetricList();
        updatePageCounter();
      }
    });
    ThemeBus.on((th) => {
      const dark = th === "dark";
      if (mlPreviewRenderer) { mlPreviewRenderer.dark = dark; mlPreviewRenderer.staticDirty = true; if (mlPreviewRenderer.meta) mlPreviewRenderer.render(); }
      if (bpPreviewRenderer) { bpPreviewRenderer.dark = dark; bpPreviewRenderer.staticDirty = true; if (bpPreviewRenderer.meta) bpPreviewRenderer.render(); }
    });

    renderMetricList();
    updatePageCounter();
  }

  window.Aco.initQuickReport = buildQuickReportUI;
  window.Aco.quickReportApi = { detectMetrics, previewCurrentSlide, exportSummaryPptx };
})();
