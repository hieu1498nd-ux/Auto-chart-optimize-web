/**
 * JMP 17/18 Pro Graph Builder Workspace:
 * - 12-Icon Top-Right JMP Tool Strip + Undo/Redo/Start Over/Done/Export menu
 * - Full-width Graph Builder disclosure header w/ red-triangle menu
 * - Grouped 15-Icon Element Toolbar + `+ More` (all 21 elements)
 * - Resizable left Columns panel (238px default) + collapsible element cards
 * - 11 Independent Bidirectional Drag-Drop Zones (strictly custom MIME, ZERO text/plain!)
 * - Fixed right Legend rail (104px) with true JMP miniature hollow-boxplot & line glyphs
 * - Local Data Filter panel + Axis Settings Dialog + Inline Title double-click rename
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, stripDisplayPrefix, getModelingType,
    icons, openModal, createDisclosureBox, openDropdown,
    TableBus, ThemeBus, toast, setStatus, downloadBytes,
    refreshActiveSchema, axisDialog, localFilter, DualLayerCanvasRenderer
  } = window.Aco;

  const ZONE_DEFS = [
    { key: "x", label: "X", edge: true },
    { key: "y", label: "Y", edge: true },
    { key: "group_x", label: "Group X", edge: true },
    { key: "group_y", label: "Group Y", edge: true },
    { key: "overlay", label: "Overlay", edge: false },
    { key: "color", label: "Color", edge: false },
    { key: "size", label: "Size", edge: false },
    { key: "map_shape", label: "Map Shape", edge: false },
    { key: "freq", label: "Freq", edge: false },
    { key: "wrap", label: "Wrap", edge: false },
    { key: "page", label: "Page", edge: false }
  ];

  const ELEMENT_GROUPS = [
    [
      { name: "Points", icon: "el_points", tip: "Points" },
      { name: "Smoother", icon: "el_smoother", tip: "Smoother (LOESS / Spline)" },
      { name: "Line of Fit", icon: "el_fit", tip: "Line of Fit (OLS + 95% CI)" },
      { name: "Ellipse", icon: "el_ellipse", tip: "95% Confidence Ellipse" },
      { name: "Contour", icon: "el_contour", tip: "Contour (2D KDE)" }
    ],
    [
      { name: "Line", icon: "el_line", tip: "Line / Connect Through" },
      { name: "Bar", icon: "el_bar", tip: "Bar" },
      { name: "Area", icon: "el_area", tip: "Area" },
      { name: "Box Plot", icon: "el_box", tip: "Box Plot (N >= 3)" },
      { name: "Histogram", icon: "el_hist", tip: "Histogram" }
    ],
    [
      { name: "Heatmap", icon: "el_heatmap", tip: "Heatmap" },
      { name: "Pie", icon: "el_pie", tip: "Pie" },
      { name: "Treemap", icon: "el_treemap", tip: "Treemap" },
      { name: "Mosaic", icon: "el_mosaic", tip: "Mosaic" }
    ],
    [
      { name: "Caption Box (Per Factor)", icon: "el_caption", tip: "Caption Box (Per Factor)" }
    ]
  ];

  const MORE_ELEMENTS = [
    "Violin",
    "CDF",
    "Hexbin",
    "Variability",
    "Control Chart (Xbar-R)",
    "Control Chart (I-MR)"
  ];

  const TOOLS_12 = [
    { key: "arrow", icon: "tool_arrow", tip: "Arrow" },
    { key: "help", icon: "tool_help", tip: "Help" },
    { key: "select", icon: "tool_select", tip: "Selection (Box)" },
    { key: "scroller", icon: "tool_scroller", tip: "Scroller (Pan)" },
    { key: "grabber", icon: "tool_grabber", tip: "Grabber (Hand)" },
    { key: "brush", icon: "tool_brush", tip: "Brush" },
    { key: "lasso", icon: "tool_lasso", tip: "Lasso" },
    { key: "magnifier", icon: "tool_magnifier", tip: "Magnifier (Zoom)" },
    { key: "crosshair", icon: "tool_crosshair", tip: "Crosshair" },
    { key: "ruler", icon: "tool_ruler", tip: "Ruler" },
    { key: "datatable", icon: "table", tip: "Show Data Table" },
    { key: "filter", icon: "filter", tip: "Local Data Filter" }
  ];

  const MIME_COL = "application/x-aco-col";
  const MIME_ZONE = "application/x-aco-zone";

  let gbRefs = {};
  let filterPanel = null;
  let undoHist = [];
  let redoHist = [];
  let doneLocked = false;
  let activeDragPayload = null;
  let dragDropSucceeded = false;
  let activePageVal = null;
  let gbOpts = {
    box: { show_outliers: true, box_style: "Outlier", width_prop: 0.55 },
    smoother: { kind: "loess", span: 0.35 },
    line: { summary: "Mean", connect_through: true, unit_col: "" },
    caption: { stat: "Mean", decimals: 3, label: "Mean" },
    control: { subgroup_size: 5 }
  };

  function ensureZones() {
    ZONE_DEFS.forEach((z) => {
      if (!(z.key in state.zones)) state.zones[z.key] = "";
    });
  }

  function snapshotConfig() {
    return {
      zones: { ...state.zones },
      elements: [...state.elements],
      gbOpts: JSON.parse(JSON.stringify(gbOpts)),
      pageVal: activePageVal
    };
  }

  function pushUndo() {
    undoHist.push(snapshotConfig());
    if (undoHist.length > 50) undoHist.shift();
    redoHist = [];
  }

  function restoreSnapshot(snap) {
    if (!snap) return;
    state.zones = { ...snap.zones };
    state.elements = new Set(snap.elements);
    gbOpts = JSON.parse(JSON.stringify(snap.gbOpts));
    activePageVal = snap.pageVal || null;
    syncAllUI();
    refreshChart();
  }

  function syncSelectionBadge() {
    const el = $("gb-sel-badge");
    if (!el) return;
    const sel = state.schema ? (state.schema.selected_count || 0) : 0;
    el.textContent = `${sel.toLocaleString()} ${t("gb_sel_unit", "selected")}`;
  }

  function syncLegend() {
    const rail = gbRefs.legendRail;
    if (!rail) return;
    const m = state.chartMeta;
    const labels = (m && Array.isArray(m.overlay_labels) && m.overlay_labels.length)
      ? m.overlay_labels
      : [];
    if (!labels.length) {
      rail.innerHTML = `<div class="muted" style="font-size:10.5px;padding:4px;">Legend</div>`;
      return;
    }
    const isDark = state.theme === "dark";
    const palObj = window.Aco.themePalette
      ? window.Aco.themePalette(isDark)
      : {
          pass: isDark ? "#60A5FA" : "#1F5AA6",
          fail: isDark ? "#F43F5E" : "#9E0B22",
          overlay: isDark
            ? ["#60A5FA", "#F87171", "#4ADE80", "#C084FC", "#FBBF24", "#22D3EE", "#F472B6", "#A3E635"]
            : ["#406EC8", "#C84B59", "#2E8B57", "#D97706", "#7C3AED", "#0891B2", "#BE185D", "#4B5563"]
        };
    const hasBox = state.elements.has("Box Plot");
    const hasLine = state.elements.has("Line") || state.elements.has("Smoother");

    rail.innerHTML = `<div class="gb-legend-title">${escapeHtml(stripDisplayPrefix(m.overlay_title || "Legend"))}</div>`;
    labels.slice(0, 24).forEach((lbl, i) => {
      const col = window.Aco.resolveOverlayColor
        ? window.Aco.resolveOverlayColor(lbl, i, palObj)
        : palObj.overlay[i % palObj.overlay.length];
      let glyph;
      if (hasBox) {
        glyph =
          `<svg width="16" height="14" viewBox="0 0 16 14" aria-hidden="true">` +
          `<line x1="8" y1="1" x2="8" y2="4" stroke="${col}" stroke-width="1.2"/>` +
          `<line x1="8" y1="10" x2="8" y2="13" stroke="${col}" stroke-width="1.2"/>` +
          `<rect x="4" y="4" width="8" height="6" fill="${isDark ? "#0f172a" : "#ffffff"}" stroke="${col}" stroke-width="1.2"/>` +
          `<line x1="4" y1="7" x2="12" y2="7" stroke="${col}" stroke-width="1.6"/>` +
          `</svg>`;
      } else if (hasLine) {
        glyph =
          `<svg width="16" height="14" viewBox="0 0 16 14" aria-hidden="true">` +
          `<line x1="1" y1="7" x2="15" y2="7" stroke="${col}" stroke-width="2.1"/>` +
          `</svg>`;
      } else {
        glyph =
          `<svg width="16" height="14" viewBox="0 0 16 14" aria-hidden="true">` +
          `<circle cx="8" cy="7" r="3.6" fill="${col}"/>` +
          `</svg>`;
      }
      const row = document.createElement("button");
      row.type = "button";
      const isHl = state.renderer && state.renderer.highlightedOverlay === i;
      row.className = "gb-legend-item" + (isHl ? " active" : "");
      row.innerHTML = `${glyph}<span class="col-name-txt">${escapeHtml(lbl)}</span>`;
      row.onclick = () => {
        if (!state.renderer) return;
        const next = state.renderer.highlightedOverlay === i ? null : i;
        state.renderer.setOptions({ highlightedOverlay: next });
        syncLegend();
      };
      rail.appendChild(row);
    });
  }

  function syncZonesUI() {
    ensureZones();
    const wrap = gbRefs.zonesWrap;
    if (!wrap) return;
    wrap.classList.toggle("hidden", doneLocked);
    wrap.innerHTML = "";

    for (const z of ZONE_DEFS) {
      const slot = document.createElement("div");
      slot.className = "gb-zone-slot";
      slot.dataset.zone = z.key;
      const assigned = state.zones[z.key] || "";
      slot.innerHTML =
        `<span class="gb-zone-label">${escapeHtml(z.label)}</span>` +
        `<div class="gb-zone-body">${assigned
          ? `<span class="gb-zone-chip" draggable="true" data-zone="${z.key}" data-col="${escapeHtml(assigned)}" title="Drag off to remove">` +
            `<span class="col-name-txt">${escapeHtml(stripDisplayPrefix(assigned))}</span>` +
            `<button type="button" class="gb-chip-rm" aria-label="Clear ${escapeHtml(z.label)}">×</button>` +
            `</span>`
          : `<span class="gb-zone-empty">Drop</span>`
        }</div>`;

      // Drag from assigned zone chip (custom MIME ONLY — zero text/plain!)
      const chip = slot.querySelector(".gb-zone-chip");
      if (chip) {
        chip.querySelector(".gb-chip-rm").onclick = (e) => {
          e.stopPropagation();
          pushUndo();
          state.zones[z.key] = "";
          if (z.key === "page") activePageVal = null;
          syncZonesUI();
          refreshChart();
        };
        chip.addEventListener("dragstart", (e) => {
          dragDropSucceeded = false;
          activeDragPayload = { source: "zone", zone: z.key, col: assigned };
          e.dataTransfer.setData(MIME_ZONE, JSON.stringify({ zone: z.key, col: assigned }));
          e.dataTransfer.effectAllowed = "move";
        });
        chip.addEventListener("dragend", () => {
          // Drag-out-to-delete if not dropped on any valid zone!
          if (!dragDropSucceeded && activeDragPayload && activeDragPayload.source === "zone") {
            pushUndo();
            state.zones[z.key] = "";
            if (z.key === "page") activePageVal = null;
            syncZonesUI();
            refreshChart();
          }
          activeDragPayload = null;
          if (state.renderer) state.renderer.setDropHighlight(null);
        });
      }

      // Drop target (bidirectional!)
      slot.addEventListener("dragover", (e) => {
        if (!e.dataTransfer || (!e.dataTransfer.types.includes(MIME_COL) && !e.dataTransfer.types.includes(MIME_ZONE))) return;
        e.preventDefault();
        slot.classList.add("drag-over");
      });
      slot.addEventListener("dragleave", () => slot.classList.remove("drag-over"));
      slot.addEventListener("drop", (e) => {
        e.preventDefault();
        slot.classList.remove("drag-over");
        const colRaw = e.dataTransfer.getData(MIME_COL);
        const zoneRaw = e.dataTransfer.getData(MIME_ZONE);
        if (zoneRaw) {
          const parsed = JSON.parse(zoneRaw);
          if (parsed.zone === z.key) { dragDropSucceeded = true; return; }
          pushUndo();
          const prevHere = state.zones[z.key] || "";
          state.zones[z.key] = parsed.col;
          state.zones[parsed.zone] = prevHere;
          dragDropSucceeded = true;
          syncZonesUI();
          refreshChart();
        } else if (colRaw) {
          pushUndo();
          state.zones[z.key] = colRaw;
          dragDropSucceeded = true;
          syncZonesUI();
          refreshChart();
        }
      });

      wrap.appendChild(slot);
    }
  }

  function syncColumnsList() {
    if (!gbRefs.colList) return;
    if (!state.schema) {
      gbRefs.colList.innerHTML = `<div class="muted" style="font-size:11px;padding:6px;">No table loaded.</div>`;
      return;
    }
    const q = (gbRefs.colSearch ? gbRefs.colSearch.value : "").trim().toLowerCase();
    gbRefs.colList.innerHTML = "";
    for (const c of state.schema.columns) {
      const disp = stripDisplayPrefix(c.name);
      if (q && !c.name.toLowerCase().includes(q) && !disp.toLowerCase().includes(q)) continue;
      const mt = getModelingType(c);
      const item = document.createElement("div");
      item.className = "col-chip";
      item.draggable = !doneLocked;
      item.dataset.col = c.name;
      item.innerHTML = `<span class="row-flex" style="gap:4px;overflow:hidden;">${icons.modelingTypeIcon(mt, 12)}<span class="col-name-txt">${escapeHtml(disp)}</span></span>`;

      // Strictly custom MIME — ZERO text/plain leakage!
      item.addEventListener("dragstart", (e) => {
        dragDropSucceeded = false;
        activeDragPayload = { source: "col", col: c.name };
        e.dataTransfer.setData(MIME_COL, c.name);
        e.dataTransfer.effectAllowed = "copy";
      });
      item.addEventListener("dragend", () => {
        activeDragPayload = null;
        if (state.renderer) state.renderer.setDropHighlight(null);
      });
      item.onclick = () => {
        if (doneLocked) return;
        pushUndo();
        if (c.dtype === "numeric") state.zones.y = c.name;
        else state.zones.x = c.name;
        syncZonesUI();
        refreshChart();
      };
      gbRefs.colList.appendChild(item);
    }
  }

  function syncElementButtons() {
    if (!gbRefs.elemBar) return;
    gbRefs.elemBar.querySelectorAll("[data-el]").forEach((btn) => {
      const nm = btn.getAttribute("data-el");
      btn.classList.toggle("active", state.elements.has(nm));
    });
    if (gbRefs.moreBtn) {
      const activeMore = MORE_ELEMENTS.filter((e) => state.elements.has(e));
      gbRefs.moreBtn.classList.toggle("active", activeMore.length > 0);
      gbRefs.moreBtn.textContent = activeMore.length ? `+ More (${activeMore.length})` : "+ More";
    }
  }

  function syncPageBar() {
    const bar = gbRefs.pageBar;
    if (!bar) return;
    const pvals = (state.chartMeta && Array.isArray(state.chartMeta.page_values))
      ? state.chartMeta.page_values
      : [];
    if (!state.zones.page || !pvals.length) {
      bar.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    const sel = bar.querySelector("#gb-page-sel");
    sel.innerHTML = pvals.map((v) => `<option value="${escapeHtml(v)}"${v === activePageVal ? " selected" : ""}>${escapeHtml(v)}</option>`).join("");
  }

  function syncAllUI() {
    syncSelectionBadge();
    syncColumnsList();
    syncZonesUI();
    syncElementButtons();
    syncLegend();
    syncPageBar();
    if (filterPanel) filterPanel.sync();
  }

  function buildChartPayload() {
    const filtersClean = state.filters.map((f) => {
      if (f.kind === "range") return { col: f.col, kind: "range", min: f.min, max: f.max };
      return { col: f.col, kind: "categorical", include: f.include || [] };
    });
    return {
      op: "query_chart",
      table_id: state.activeTableId,
      zones: {
        x: state.zones.x || null,
        y: state.zones.y || null,
        group_x: state.zones.group_x || null,
        group_y: state.zones.group_y || null,
        overlay: state.zones.overlay || null,
        color: state.zones.color || null,
        size: state.zones.size || null,
        map_shape: state.zones.map_shape || null,
        freq: state.zones.freq || null,
        wrap: state.zones.wrap || null,
        page: state.zones.page || null
      },
      elements: [...state.elements],
      filters: filtersClean,
      filter_combinator: state.filterCombinator || "AND",
      page_value: activePageVal,
      max_points: 80000,
      show_specs: gbRefs.showSpecs ? gbRefs.showSpecs.checked : true,
      box_options: gbOpts.box,
      smoother_options: gbOpts.smoother,
      line_options: {
        summary: gbOpts.line.summary,
        connect_through: gbOpts.line.connect_through,
        unit_col: gbOpts.line.unit_col || null
      },
      caption_options: { stat: gbOpts.caption.stat, decimals: gbOpts.caption.decimals },
      control_options: gbOpts.control
    };
  }

  async function refreshChart() {
    if (!state.activeTableId || !state.schema || !state.renderer) return;
    if (!state.zones.y && !state.zones.x) return;
    syncSelectionBadge();
    const t0 = performance.now();
    try {
      const { meta, bin } = await window.AcoEngine.exec(buildChartPayload());
      state.chartMeta = meta.meta;
      if (meta.meta.active_page && !activePageVal) activePageVal = meta.meta.active_page;
      state.renderer.setOptions({
        elements: [...state.elements],
        showSpecs: gbRefs.showSpecs ? gbRefs.showSpecs.checked : true,
        boxOptions: gbOpts.box,
        captionOptions: gbOpts.caption
      });
      state.renderer.setData(meta.meta, bin);
      const dt = performance.now() - t0;
      if (gbRefs.renderMs) gbRefs.renderMs.textContent = `${dt.toFixed(1)} ms`;
      if (gbRefs.infoRight) {
        gbRefs.infoRight.textContent = `${meta.meta.total_points_rendered.toLocaleString()} / ${meta.meta.total_rows_filtered.toLocaleString()} pts`;
      }
      syncLegend();
      syncPageBar();
    } catch (err) {
      toast(`Chart error: ${err.message}`, true);
    }
  }

  function promptRenameTitle(role) {
    if (!state.renderer) return;
    const cur = role === "main"
      ? state.renderer.getMainTitle()
      : (state.renderer.customTitles[role] || (state.chartMeta ? state.chartMeta[`${role}_title`] : "") || "");
    const body = document.createElement("div");
    body.innerHTML = `<input id="gb-title-inp" class="ctrl" style="width:100%;" value="${escapeHtml(cur)}">`;
    openModal({
      title: `Rename ${role === "main" ? "Chart" : role.toUpperCase() + " Axis"} Title`,
      bodyEl: body,
      width: 400,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: (c) => {
            const val = body.querySelector("#gb-title-inp").value.trim();
            state.renderer.setOptions({ customTitles: { [role]: val || null } });
            c();
          }
        }
      ]
    });
  }

  function buildGraphBuilderUI() {
    const view = $("view-graph");
    if (!view) return;
    view.innerHTML = "";

    // Top Action Bar + 12-Icon JMP Tool Strip
    const topBar = document.createElement("div");
    topBar.className = "toolbar gb-topbar";
    const toolStripHtml = TOOLS_12.map((tl) =>
      `<button type="button" class="btn btn-sm btn-icon gb-tool-btn${tl.key === "arrow" ? " active" : ""}" data-tool="${tl.key}" title="${escapeHtml(tl.tip)}">${icons[tl.icon](12)}</button>`
    ).join("");

    topBar.innerHTML =
      `<button type="button" class="btn btn-sm" id="gb-undo" title="Undo (Ctrl+Z)">${icons.undo(11)} Undo</button>` +
      `<button type="button" class="btn btn-sm" id="gb-redo" title="Redo (Ctrl+Y)">${icons.redo(11)} Redo</button>` +
      `<button type="button" class="btn btn-sm" id="gb-start-over">Start Over</button>` +
      `<button type="button" class="btn btn-sm btn-primary" id="gb-done">Done</button>` +
      `<button type="button" class="btn btn-sm" id="gb-export-menu">Export ${icons.caret(9)}</button>` +
      `<label class="jmp-check" style="margin-left:2px;"><input type="checkbox" id="gb-show-specs" checked> <span data-i18n="web_show_specs">Spec Lines</span></label>` +
      `<span id="gb-sel-badge" class="chip accent">0 selected</span>` +
      `<span id="gb-render-ms" class="chip">-</span>` +
      `<span class="spacer"></span>` +
      `<div class="gb-tool-strip">${toolStripHtml}</div>`;
    view.appendChild(topBar);

    // Full-width JMP Disclosure Header + Grouped 15-Icon Element Toolbar
    const elemHdr = document.createElement("div");
    elemHdr.className = "gb-elem-bar";
    const groupHtml = ELEMENT_GROUPS.map((grp) =>
      `<div class="gb-el-group">` +
      grp.map((el) =>
        `<button type="button" class="btn btn-sm btn-icon gb-el-btn${state.elements.has(el.name) ? " active" : ""}" data-el="${escapeHtml(el.name)}" title="${escapeHtml(el.tip)}">${icons[el.icon](14)}</button>`
      ).join("") +
      `</div>`
    ).join(`<span class="toolbar-sep"></span>`);

    elemHdr.innerHTML =
      `<button type="button" class="gb-disc-trigger" id="gb-red-menu">${icons.redTriangleSvg(8)} <strong>Graph Builder</strong></button>` +
      `<span class="toolbar-sep"></span>` +
      groupHtml +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm" id="gb-more-el">+ More</button>` +
      `<span class="spacer"></span>` +
      `<button type="button" class="btn btn-sm" id="gb-dl-pptx">PPTX (0)</button>`;
    view.appendChild(elemHdr);

    // Main Graph Builder Layout
    const layout = document.createElement("div");
    layout.className = "gb-layout";

    // Resizable Left Columns & Element Controls Sidebar (238px default)
    const sidebar = document.createElement("aside");
    sidebar.className = "gb-sidebar";
    sidebar.id = "gb-sidebar";

    const colsContent = document.createElement("div");
    colsContent.className = "col-flex";
    colsContent.innerHTML =
      `<input type="text" class="ctrl" id="gb-col-search" placeholder="Search columns…">` +
      `<div id="gb-col-list" class="col-list"></div>`;
    sidebar.appendChild(createDisclosureBox({
      title: "Columns",
      contentEl: colsContent,
      className: "gb-cols-disc"
    }));

    // Collapsible Element Control Cards
    const boxCtrl = document.createElement("div");
    boxCtrl.className = "col-flex";
    boxCtrl.innerHTML =
      `<label class="jmp-check"><input type="checkbox" id="opt-box-outliers" checked> <span>Show Outliers</span></label>` +
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Style</span><select id="opt-box-style" class="ctrl flex-1"><option value="Outlier">Outlier</option><option value="Quantile">Quantile</option><option value="Solid">Solid</option></select></div>` +
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Width</span><input id="opt-box-width" type="range" min="0.2" max="0.9" step="0.05" value="0.55" class="flex-1"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Box Plot", contentEl: boxCtrl, collapsed: true }));

    const lineCtrl = document.createElement("div");
    lineCtrl.className = "col-flex";
    lineCtrl.innerHTML =
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:58px;">Summary</span><select id="opt-line-sum" class="ctrl flex-1"><option value="Mean">Mean</option><option value="Median">Median</option><option value="Connect">Connect</option></select></div>` +
      `<label class="jmp-check"><input type="checkbox" id="opt-line-conn" checked> <span>Connect Through Missing</span></label>`;
    sidebar.appendChild(createDisclosureBox({ title: "Line", contentEl: lineCtrl, collapsed: true }));

    const smCtrl = document.createElement("div");
    smCtrl.className = "col-flex";
    smCtrl.innerHTML =
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Kind</span><select id="opt-sm-kind" class="ctrl flex-1"><option value="loess">LOESS</option><option value="spline">Spline</option></select></div>` +
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Span</span><input id="opt-sm-span" type="range" min="0.1" max="1" step="0.05" value="0.35" class="flex-1"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Smoother", contentEl: smCtrl, collapsed: true }));

    const capCtrl = document.createElement("div");
    capCtrl.className = "col-flex";
    capCtrl.innerHTML =
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Stat</span><select id="opt-cap-stat" class="ctrl flex-1"><option value="Mean">Mean</option><option value="Median">Median</option><option value="Std Dev">Std Dev</option><option value="N">N</option><option value="Min">Min</option><option value="Max">Max</option><option value="Cpk">Cpk</option></select></div>` +
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Label</span><input id="opt-cap-lbl" class="ctrl flex-1" value="Mean"></div>` +
      `<div class="row-flex"><span class="muted" style="font-size:10.5px;width:48px;">Dec</span><input id="opt-cap-dec" type="number" min="0" max="6" value="3" class="ctrl tabular-nums" style="width:62px;"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Caption Box", contentEl: capCtrl, collapsed: true }));

    // Left Splitter
    const resizer = document.createElement("div");
    resizer.className = "dt-resizer";
    resizer.title = "Drag to resize Graph Builder sidebar";

    // Center: 11-zone drop rail + page bar + Dual-Layer Canvas Stage
    const main = document.createElement("div");
    main.className = "gb-main";

    const zonesWrap = document.createElement("div");
    zonesWrap.className = "gb-zones-bar";
    zonesWrap.id = "gb-zones-bar";
    main.appendChild(zonesWrap);

    const pageBar = document.createElement("div");
    pageBar.className = "gb-page-bar hidden";
    pageBar.id = "gb-page-bar";
    pageBar.innerHTML = `<span class="muted" style="font-size:11px;font-weight:600;">Page:</span><select id="gb-page-sel" class="ctrl"></select>`;
    main.appendChild(pageBar);

    const stage = document.createElement("div");
    stage.className = "chart-stage";
    stage.id = "chart-stage";
    stage.innerHTML =
      `<canvas id="gb-canvas-static"></canvas>` +
      `<canvas id="gb-canvas-overlay"></canvas>` +
      `<div id="chart-tooltip" class="chart-tooltip"></div>`;
    main.appendChild(stage);

    const hint = document.createElement("div");
    hint.className = "chart-hint";
    hint.innerHTML =
      `<span data-i18n="web_chart_hint">Drag along X/Y axis to stretch · Scroll to zoom · Double-click axis for Settings · Shift+Drag to pan</span>` +
      `<span id="chart-info-right">0 pts</span>`;
    main.appendChild(hint);

    // Fixed Right Legend Rail (104px)
    const legendRail = document.createElement("aside");
    legendRail.className = "gb-legend-rail";
    legendRail.id = "gb-legend-rail";

    // Collapsible Local Data Filter Panel (toggled from 12-icon strip)
    filterPanel = localFilter.createLocalFilterPanel(() => {
      TableBus.emit({ type: "filters-changed", tableId: state.activeTableId, schema: state.schema });
      refreshChart();
    });

    layout.appendChild(sidebar);
    layout.appendChild(resizer);
    layout.appendChild(main);
    layout.appendChild(legendRail);
    layout.appendChild(filterPanel.el);
    view.appendChild(layout);

    gbRefs = {
      sidebar,
      colSearch: colsContent.querySelector("#gb-col-search"),
      colList: colsContent.querySelector("#gb-col-list"),
      zonesWrap,
      pageBar,
      elemBar: elemHdr,
      moreBtn: elemHdr.querySelector("#gb-more-el"),
      showSpecs: topBar.querySelector("#gb-show-specs"),
      renderMs: topBar.querySelector("#gb-render-ms"),
      infoRight: hint.querySelector("#chart-info-right"),
      legendRail,
      doneBtn: topBar.querySelector("#gb-done")
    };

    // Instantiate Dual-Layer Canvas 2D Engine
    state.renderer = new DualLayerCanvasRenderer(
      stage.querySelector("#gb-canvas-static"),
      stage.querySelector("#gb-canvas-overlay"),
      stage.querySelector("#chart-tooltip"),
      {
        onSelectRegion: async (mode, pts) => {
          if (!state.activeTableId) return;
          const { meta } = await window.AcoEngine.exec({
            op: "select_region",
            table_id: state.activeTableId,
            mode,
            points: pts,
            zones: { x: state.zones.x || null, y: state.zones.y || null },
            filters: state.filters.map((f) => f.kind === "range" ? { col: f.col, kind: "range", min: f.min, max: f.max } : { col: f.col, kind: "categorical", include: f.include || [] }),
            filter_combinator: state.filterCombinator || "AND",
            additive: false
          });
          await refreshActiveSchema("selection-changed");
          toast(`Selected ${meta.selected_count.toLocaleString()} rows`);
        },
        onAxisDblClick: (axis, dataRange) => {
          const cur = axis === "x" ? state.renderer.axisX : state.renderer.axisY;
          axisDialog.openAxisSettingsDialog(axis, cur, dataRange, (next) => {
            state.renderer.setOptions(axis === "x" ? { axisX: next } : { axisY: next });
          });
        },
        onEditTitle: (role) => promptRenameTitle(role)
      }
    );

    // 4-edge canvas drop targets (strictly custom MIME!)
    const overlayEl = stage.querySelector("#gb-canvas-overlay");
    const detectEdge = (e) => {
      const r = overlayEl.getBoundingClientRect();
      const fx = (e.clientX - r.left) / Math.max(1, r.width);
      const fy = (e.clientY - r.top) / Math.max(1, r.height);
      if (fy > 0.78) return "x";
      if (fx < 0.16) return "y";
      if (fy < 0.18) return "group_x";
      if (fx > 0.84) return "group_y";
      return "y";
    };
    overlayEl.addEventListener("dragover", (e) => {
      if (doneLocked || !e.dataTransfer || (!e.dataTransfer.types.includes(MIME_COL) && !e.dataTransfer.types.includes(MIME_ZONE))) return;
      e.preventDefault();
      state.renderer.setDropHighlight(detectEdge(e));
    });
    overlayEl.addEventListener("dragleave", () => state.renderer.setDropHighlight(null));
    overlayEl.addEventListener("drop", (e) => {
      if (doneLocked) return;
      e.preventDefault();
      const edge = detectEdge(e);
      state.renderer.setDropHighlight(null);
      const colRaw = e.dataTransfer.getData(MIME_COL);
      const zoneRaw = e.dataTransfer.getData(MIME_ZONE);
      if (zoneRaw) {
        const parsed = JSON.parse(zoneRaw);
        pushUndo();
        const prev = state.zones[edge] || "";
        state.zones[edge] = parsed.col;
        state.zones[parsed.zone] = prev;
        dragDropSucceeded = true;
      } else if (colRaw) {
        pushUndo();
        state.zones[edge] = colRaw;
        dragDropSucceeded = true;
      }
      syncZonesUI();
      refreshChart();
    });

    // Escape cancels drag
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && activeDragPayload) {
        activeDragPayload = null;
        dragDropSucceeded = true; // prevent unintended delete on Escape
        if (state.renderer) state.renderer.setDropHighlight(null);
      }
    });

    // Splitter drag with rAF throttled live redraw
    let resizeRaf = 0;
    resizer.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const sx = e.clientX;
      const sw = sidebar.getBoundingClientRect().width;
      const onMove = (me) => {
        const w = Math.max(170, Math.min(420, sw + (me.clientX - sx)));
        sidebar.style.width = `${w}px`;
        sidebar.style.flexBasis = `${w}px`;
        if (!resizeRaf) {
          resizeRaf = requestAnimationFrame(() => {
            resizeRaf = 0;
            if (state.renderer) state.renderer.render();
          });
        }
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    // Tool strip bindings
    topBar.querySelectorAll(".gb-tool-btn").forEach((btn) => {
      btn.onclick = () => {
        const k = btn.getAttribute("data-tool");
        if (k === "datatable") { window.Aco.activateTab("data"); return; }
        if (k === "filter") {
          const open = filterPanel.toggle();
          btn.classList.toggle("active", open);
          setTimeout(() => state.renderer && state.renderer.render(), 20);
          return;
        }
        if (k === "help") { window.Aco.openGuidedTour(); return; }
        topBar.querySelectorAll(".gb-tool-btn").forEach((b) => {
          if (b.getAttribute("data-tool") !== "filter") b.classList.remove("active");
        });
        btn.classList.add("active");
        state.renderer.setTool(k);
      };
    });

    // Element buttons (shift/click toggles; supports multi-element layering)
    elemHdr.querySelectorAll(".gb-el-btn").forEach((btn) => {
      btn.onclick = (e) => {
        const el = btn.getAttribute("data-el");
        pushUndo();
        if (e.shiftKey || state.elements.size === 0 || el === "Box Plot" || el === "Caption Box (Per Factor)" || el === "Smoother" || el === "Line of Fit" || el === "Points" || el === "Line") {
          if (state.elements.has(el) && state.elements.size > 1) state.elements.delete(el);
          else state.elements.add(el);
        } else {
          if (state.elements.has(el)) state.elements.delete(el);
          else state.elements.add(el);
        }
        syncElementButtons();
        refreshChart();
      };
    });

    gbRefs.moreBtn.onclick = (e) => {
      openDropdown(e.currentTarget, MORE_ELEMENTS.map((name) => ({
        label: (state.elements.has(name) ? "✓ " : "   ") + name,
        onClick: () => {
          pushUndo();
          if (state.elements.has(name)) state.elements.delete(name);
          else state.elements.add(name);
          syncElementButtons();
          refreshChart();
        }
      })));
    };

    // Undo / Redo / Start Over / Done
    topBar.querySelector("#gb-undo").onclick = () => {
      if (undoHist.length) {
        redoHist.push(snapshotConfig());
        restoreSnapshot(undoHist.pop());
      } else if (state.renderer) state.renderer.undoView();
    };
    topBar.querySelector("#gb-redo").onclick = () => {
      if (redoHist.length) {
        undoHist.push(snapshotConfig());
        restoreSnapshot(redoHist.pop());
      } else if (state.renderer) state.renderer.redoView();
    };
    topBar.querySelector("#gb-start-over").onclick = () => {
      pushUndo();
      ZONE_DEFS.forEach((z) => { state.zones[z.key] = ""; });
      state.elements = new Set(["Points", "Box Plot"]);
      activePageVal = null;
      doneLocked = false;
      gbRefs.doneBtn.textContent = "Done";
      syncAllUI();
      if (state.renderer) state.renderer.resetAxes();
    };
    gbRefs.doneBtn.onclick = () => {
      doneLocked = !doneLocked;
      gbRefs.doneBtn.textContent = doneLocked ? "Edit" : "Done";
      gbRefs.sidebar.classList.toggle("hidden", doneLocked);
      syncZonesUI();
      syncColumnsList();
      setTimeout(() => state.renderer && state.renderer.render(), 20);
    };

    topBar.querySelector("#gb-export-menu").onclick = (e) => {
      openDropdown(e.currentTarget, [
        {
          label: "Export 300-DPI PNG",
          onClick: async () => {
            const png = await state.renderer.toPngBytes(3);
            downloadBytes(png, `graph_${stripDisplayPrefix(state.zones.y || "plot")}.png`, "image/png");
            setStatus(`Exported 300-DPI PNG (${(png.length / 1024).toFixed(1)} KB)`, "ok");
          }
        },
        {
          label: "Export Vector SVG",
          onClick: () => {
            const svg = state.renderer.toSvgString();
            if (svg) downloadBytes(new TextEncoder().encode(svg), `graph_${stripDisplayPrefix(state.zones.y || "plot")}.svg`, "image/svg+xml");
          }
        },
        {
          label: "Export Single-Page PDF",
          onClick: async () => {
            const pdf = await state.renderer.toPdfBytes();
            downloadBytes(pdf, `graph_${stripDisplayPrefix(state.zones.y || "plot")}.pdf`, "application/pdf");
            setStatus(`Exported PDF (${(pdf.length / 1024).toFixed(1)} KB)`, "ok");
          }
        },
        {
          label: "Copy Image to Clipboard",
          onClick: async () => {
            try {
              const ok = await state.renderer.copyImageToClipboard();
              toast(ok ? "Copied chart image to clipboard." : "Clipboard image API unavailable in this context.", !ok);
            } catch (err) {
              toast(`Copy failed: ${err.message}`, true);
            }
          }
        },
        { sep: true },
        {
          label: "+ Add Slide to PPTX",
          onClick: () => window.Aco.exportBench && window.Aco.exportBench.addCurrentSlide()
        }
      ]);
    };

    elemHdr.querySelector("#gb-red-menu").onclick = (e) => {
      openDropdown(e.currentTarget, [
        { label: "Y Axis Settings…", onClick: () => state.renderer && axisDialog.openAxisSettingsDialog("y", state.renderer.axisY, state.chartMeta ? { min: state.chartMeta.y_min, max: state.chartMeta.y_max } : null, (s) => state.renderer.setOptions({ axisY: s })) },
        { label: "X Axis Settings…", onClick: () => state.renderer && axisDialog.openAxisSettingsDialog("x", state.renderer.axisX, state.chartMeta ? { min: state.chartMeta.x_min, max: state.chartMeta.x_max } : null, (s) => state.renderer.setOptions({ axisX: s })) },
        { label: "Reset Axes", onClick: () => state.renderer && state.renderer.resetAxes() },
        { sep: true },
        { label: "Toggle Local Data Filter", onClick: () => { filterPanel.toggle(); setTimeout(() => state.renderer && state.renderer.render(), 20); } }
      ]);
    };

    elemHdr.querySelector("#gb-dl-pptx").onclick = () => window.Aco.exportBench && window.Aco.exportBench.downloadPptx();

    gbRefs.showSpecs.onchange = () => refreshChart();
    gbRefs.colSearch.oninput = syncColumnsList;
    pageBar.querySelector("#gb-page-sel").onchange = (e) => {
      activePageVal = e.target.value;
      refreshChart();
    };

    // Element control cards
    boxCtrl.querySelector("#opt-box-outliers").onchange = (e) => { gbOpts.box.show_outliers = e.target.checked; refreshChart(); };
    boxCtrl.querySelector("#opt-box-style").onchange = (e) => { gbOpts.box.box_style = e.target.value; refreshChart(); };
    boxCtrl.querySelector("#opt-box-width").oninput = (e) => { gbOpts.box.width_prop = Number(e.target.value); refreshChart(); };
    lineCtrl.querySelector("#opt-line-sum").onchange = (e) => { gbOpts.line.summary = e.target.value; refreshChart(); };
    lineCtrl.querySelector("#opt-line-conn").onchange = (e) => { gbOpts.line.connect_through = e.target.checked; refreshChart(); };
    smCtrl.querySelector("#opt-sm-kind").onchange = (e) => { gbOpts.smoother.kind = e.target.value; refreshChart(); };
    smCtrl.querySelector("#opt-sm-span").oninput = (e) => { gbOpts.smoother.span = Number(e.target.value); refreshChart(); };
    capCtrl.querySelector("#opt-cap-stat").onchange = (e) => {
      gbOpts.caption.stat = e.target.value;
      if (!capCtrl.querySelector("#opt-cap-lbl").dataset.edited) {
        gbOpts.caption.label = e.target.value;
        capCtrl.querySelector("#opt-cap-lbl").value = e.target.value;
      }
      refreshChart();
    };
    capCtrl.querySelector("#opt-cap-lbl").oninput = (e) => {
      e.target.dataset.edited = "1";
      gbOpts.caption.label = e.target.value || "Mean";
      if (state.renderer) state.renderer.setOptions({ captionOptions: gbOpts.caption });
    };
    capCtrl.querySelector("#opt-cap-dec").onchange = (e) => {
      gbOpts.caption.decimals = Math.max(0, Math.min(6, parseInt(e.target.value, 10) || 0));
      refreshChart();
    };

    // Reactive bus subscriptions
    ThemeBus.on((th) => {
      if (state.renderer) state.renderer.setTheme(th === "dark");
      syncLegend();
    });
    TableBus.on((ev) => {
      if (ev.type === "active-changed") {
        activePageVal = null;
        syncAllUI();
        if (state.activeTab === "graph" || state.splitView) setTimeout(refreshChart, 20);
      } else if (ev.type === "specs-updated" || ev.type === "schema-updated" || ev.type === "selection-changed" || ev.type === "row-state-changed") {
        syncSelectionBadge();
        syncColumnsList();
        if (state.activeTab === "graph" || state.splitView) refreshChart();
      }
    });

    syncAllUI();
  }

  window.Aco.initGraphBuilder = buildGraphBuilderUI;
  window.Aco.refreshChart = refreshChart;
  window.Aco.syncGraphControls = syncAllUI;
  window.Aco.syncSelectionBadge = syncSelectionBadge;
})();
