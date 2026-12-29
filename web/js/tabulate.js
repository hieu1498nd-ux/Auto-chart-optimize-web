/**
 * Dual-State JMP Tabulate Clone:
 * - 12-Icon Tabulate toolbar + red-triangle menu + persistent action bar (Done, Export, Copy Image)
 * - Empty State -> Populated State (nested multi-level pivot w/ open-right-edge JMP borders,
 *   18px header / 16px data density, ZERO zebra striping) -> Done State (collapses control panel)
 * - Bidirectional drag-drop (strictly custom MIME `application/x-aco-tab-*`, ZERO `text/plain`!)
 * - Draggable `All` node, drag-out-to-delete, numeric-validated Freq / Weight / Page role boxes
 * - Undo / Recall / Start Over / Add Aggregate Statistics + DefaultStatistics & ChangeFormat dialogs
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, stripDisplayPrefix, getModelingType,
    icons, openModal, openDropdown, TableBus, toast, setStatus, downloadBytes
  } = window.Aco;

  const ALL_TAB_STATS = [
    "N", "Mean", "Std Dev", "Min", "Max", "Range",
    "% of Total", "N Missing", "N Categories", "Sum", "Sum Wgt", "Variance",
    "Std Err", "CV", "Median", "Median Absolute Deviation", "Geometric Mean",
    "Interquartile Range", "Quantiles", "Column %", "Row %", "All"
  ];

  const MIME_COL = "application/x-aco-tab-col";
  const MIME_STAT = "application/x-aco-tab-stat";
  const MIME_NODE = "application/x-aco-tab-node";

  const TOOLS_12 = [
    "tool_arrow", "tool_help", "tool_select", "tool_scroller",
    "tool_grabber", "tool_brush", "tool_lasso", "tool_magnifier",
    "tool_crosshair", "tool_ruler", "home", "table"
  ];

  let tabState = {
    rowCols: [],
    colCols: [],
    analysisCols: [],
    stats: ["N", "Mean", "Std Dev", "Min", "Max"],
    weightCol: "",
    freqCol: "",
    pageCol: "",
    pageVal: null,
    includeRowAll: false,
    includeColAll: false,
    quantileP: 0.9,
    decimals: null,
    defaultStats: ["N", "Mean", "Std Dev", "Min", "Max"],
    done: false
  };
  let undoStack = [];
  let lastResult = null;
  let lastRecall = null;
  let refs = {};
  let dragOutOk = false;

  function cloneState() {
    return JSON.parse(JSON.stringify(tabState));
  }

  function pushUndo() {
    undoStack.push(cloneState());
    if (undoStack.length > 40) undoStack.shift();
  }

  function isPopulated() {
    return tabState.rowCols.length > 0 || tabState.colCols.length > 0 || tabState.analysisCols.length > 0;
  }

  function isNumericCol(name) {
    if (!state.schema) return false;
    const c = state.schema.columns.find((x) => x.name === name);
    return Boolean(c && c.dtype === "numeric");
  }

  function buildReq() {
    const req = {
      op: "tabulate",
      table_id: state.activeTableId,
      row_cols: tabState.rowCols.slice(),
      col_cols: tabState.colCols.slice(),
      analysis_cols: tabState.analysisCols.slice(),
      stats: tabState.stats.slice(),
      weight_col: tabState.weightCol || null,
      freq_col: tabState.freqCol || null,
      page_col: tabState.pageCol || null,
      page_value: tabState.pageVal || null,
      include_row_all: Boolean(tabState.includeRowAll),
      include_col_all: Boolean(tabState.includeColAll),
      quantile_p: Number(tabState.quantileP) || 0.9,
      format_decimals: tabState.decimals,
      filter_combinator: state.filterCombinator || "AND",
      filters: state.filters.map((f) => f.kind === "range" ? { col: f.col, kind: "range", min: f.min, max: f.max } : { col: f.col, kind: "categorical", include: f.include || [] })
    };
    state.lastTabulateReq = req;
    return req;
  }

  async function runTabulate() {
    if (!state.activeTableId || !isPopulated()) {
      renderPivot();
      return;
    }
    const t0 = performance.now();
    try {
      const { meta } = await window.AcoEngine.exec(buildReq());
      lastResult = meta.result;
      lastRecall = cloneState();
      renderPivot();
      const dt = (performance.now() - t0).toFixed(1);
      const info = `${lastResult.rows.length.toLocaleString()} groups · ${lastResult.total_rows.toLocaleString()} rows · ${dt} ms`;
      if (refs.infoBadge) refs.infoBadge.textContent = info;
      setStatus(`Tabulate computed: ${info}`, "ok");
    } catch (err) {
      toast(`Tabulate error: ${err.message}`, true);
    }
  }

  function renderColumns() {
    if (!refs.colList) return;
    if (!state.schema) {
      refs.colList.innerHTML = `<div class="muted" style="font-size:11px;padding:6px;">No table loaded.</div>`;
      return;
    }
    const q = (refs.colSearch.value || "").trim().toLowerCase();
    refs.colList.innerHTML = "";
    for (const c of state.schema.columns) {
      const disp = stripDisplayPrefix(c.name);
      if (q && !c.name.toLowerCase().includes(q) && !disp.toLowerCase().includes(q)) continue;
      const item = document.createElement("div");
      item.className = "col-chip";
      item.draggable = true;
      item.dataset.col = c.name;
      item.innerHTML = `<span class="row-flex" style="gap:4px;overflow:hidden;">${icons.modelingTypeIcon(getModelingType(c), 12)}<span class="col-name-txt">${escapeHtml(disp)}</span></span>`;
      item.addEventListener("dragstart", (e) => {
        e.dataTransfer.setData(MIME_COL, c.name);
        e.dataTransfer.effectAllowed = "copy";
      });
      item.ondblclick = () => {
        pushUndo();
        if (c.dtype === "numeric") {
          if (!tabState.analysisCols.includes(c.name)) tabState.analysisCols.push(c.name);
        } else {
          if (!tabState.rowCols.includes(c.name)) tabState.rowCols.push(c.name);
        }
        renderZones();
        runTabulate();
      };
      refs.colList.appendChild(item);
    }
  }

  function renderStatsList() {
    if (!refs.statList) return;
    refs.statList.innerHTML = "";
    for (const st of ALL_TAB_STATS) {
      const chip = document.createElement("div");
      chip.className = "tab-stat-chip" + (tabState.stats.includes(st) ? " active" : "");
      chip.draggable = true;
      chip.textContent = st;
      chip.dataset.stat = st;
      chip.addEventListener("dragstart", (e) => {
        e.dataTransfer.setData(MIME_STAT, st);
        e.dataTransfer.effectAllowed = "copy";
      });
      chip.onclick = () => {
        pushUndo();
        if (st === "All") {
          tabState.includeRowAll = !tabState.includeRowAll;
          tabState.includeColAll = tabState.includeRowAll;
        } else {
          if (tabState.stats.includes(st)) tabState.stats = tabState.stats.filter((x) => x !== st);
          else tabState.stats.push(st);
        }
        renderStatsList();
        runTabulate();
      };
      refs.statList.appendChild(chip);
    }
  }

  function renderRoleBox(el, zoneKey, value, allowOnlyNumeric, label) {
    if (!el) return;
    el.innerHTML =
      `<span class="tab-role-lbl">${escapeHtml(label)}</span>` +
      `<div class="tab-role-drop">${value
        ? `<span class="gb-zone-chip" draggable="true">${escapeHtml(stripDisplayPrefix(value))}<button type="button" class="gb-chip-rm">×</button></span>`
        : `<span class="gb-zone-empty">Drop${allowOnlyNumeric ? " numeric" : ""}</span>`
      }</div>`;
    const rm = el.querySelector(".gb-chip-rm");
    if (rm) {
      rm.onclick = () => {
        pushUndo();
        tabState[zoneKey] = "";
        if (zoneKey === "pageCol") tabState.pageVal = null;
        renderZones();
        runTabulate();
      };
    }
    el.ondragover = (e) => {
      if (e.dataTransfer && e.dataTransfer.types.includes(MIME_COL)) {
        e.preventDefault();
        el.classList.add("drag-over");
      }
    };
    el.ondragleave = () => el.classList.remove("drag-over");
    el.ondrop = (e) => {
      e.preventDefault();
      el.classList.remove("drag-over");
      const col = e.dataTransfer.getData(MIME_COL);
      if (!col) return;
      if (allowOnlyNumeric && !isNumericCol(col)) {
        toast(`${label} requires a Numeric column.`, true);
        return;
      }
      pushUndo();
      tabState[zoneKey] = col;
      if (zoneKey === "pageCol") tabState.pageVal = null;
      renderZones();
      runTabulate();
    };
  }

  function renderZones() {
    renderRoleBox(refs.freqBox, "freqCol", tabState.freqCol, true, "Freq");
    renderRoleBox(refs.weightBox, "weightCol", tabState.weightCol, true, "Weight");
    renderRoleBox(refs.pageBox, "pageCol", tabState.pageCol, false, "Page");

    const buildDropChips = (container, listKey, title, items, allFlagKey) => {
      if (!container) return;
      container.innerHTML =
        `<div class="tab-drop-lbl">${escapeHtml(title)}</div>` +
        `<div class="tab-drop-chips"></div>`;
      const chipsWrap = container.querySelector(".tab-drop-chips");
      items.forEach((col, idx) => {
        const chip = document.createElement("span");
        chip.className = "gb-zone-chip";
        chip.draggable = true;
        chip.dataset.idx = String(idx);
        chip.innerHTML = `<span class="col-name-txt">${escapeHtml(stripDisplayPrefix(col))}</span><button type="button" class="gb-chip-rm">×</button>`;
        chip.querySelector(".gb-chip-rm").onclick = () => {
          pushUndo();
          tabState[listKey].splice(idx, 1);
          renderZones();
          runTabulate();
        };
        chip.addEventListener("dragstart", (e) => {
          dragOutOk = false;
          e.dataTransfer.setData(MIME_NODE, JSON.stringify({ listKey, idx, col }));
          e.dataTransfer.effectAllowed = "move";
        });
        chip.addEventListener("dragend", () => {
          if (!dragOutOk) {
            pushUndo();
            tabState[listKey].splice(idx, 1);
            renderZones();
            runTabulate();
          }
        });
        chipsWrap.appendChild(chip);
      });
      if (allFlagKey && tabState[allFlagKey]) {
        const allChip = document.createElement("span");
        allChip.className = "chip accent";
        allChip.draggable = true;
        allChip.innerHTML = `All <button type="button" class="gb-chip-rm">×</button>`;
        allChip.querySelector(".gb-chip-rm").onclick = () => {
          pushUndo();
          tabState[allFlagKey] = false;
          renderZones();
          runTabulate();
        };
        chipsWrap.appendChild(allChip);
      }
      if (!items.length && !(allFlagKey && tabState[allFlagKey])) {
        chipsWrap.innerHTML = `<span class="gb-zone-empty">Drop columns here</span>`;
      }
      container.ondragover = (e) => {
        if (!e.dataTransfer) return;
        const ok = e.dataTransfer.types.includes(MIME_COL) || e.dataTransfer.types.includes(MIME_NODE) || e.dataTransfer.types.includes(MIME_STAT);
        if (ok) { e.preventDefault(); container.classList.add("drag-over"); }
      };
      container.ondragleave = () => container.classList.remove("drag-over");
      container.ondrop = (e) => {
        e.preventDefault();
        container.classList.remove("drag-over");
        const colRaw = e.dataTransfer.getData(MIME_COL);
        const statRaw = e.dataTransfer.getData(MIME_STAT);
        const nodeRaw = e.dataTransfer.getData(MIME_NODE);
        if (statRaw) {
          pushUndo();
          if (statRaw === "All" && allFlagKey) tabState[allFlagKey] = true;
          else if (!tabState.stats.includes(statRaw)) tabState.stats.push(statRaw);
          renderStatsList();
          renderZones();
          runTabulate();
        } else if (nodeRaw) {
          const parsed = JSON.parse(nodeRaw);
          dragOutOk = true;
          pushUndo();
          tabState[parsed.listKey].splice(parsed.idx, 1);
          if (!tabState[listKey].includes(parsed.col)) tabState[listKey].push(parsed.col);
          renderZones();
          runTabulate();
        } else if (colRaw) {
          pushUndo();
          if (!tabState[listKey].includes(colRaw)) tabState[listKey].push(colRaw);
          renderZones();
          runTabulate();
        }
      };
    };

    buildDropChips(refs.rowDrop, "rowCols", "Drop zone for rows", tabState.rowCols, "includeRowAll");
    buildDropChips(refs.colDrop, "colCols", "Drop zone for columns", tabState.colCols, "includeColAll");
    buildDropChips(refs.analysisDrop, "analysisCols", "Analysis Columns", tabState.analysisCols, null);
  }

  function renderPivot() {
    const out = refs.output;
    if (!out) return;

    const pBar = refs.pageBar;
    const pvals = (lastResult && Array.isArray(lastResult.page_values)) ? lastResult.page_values : [];
    if (pBar) {
      if (tabState.pageCol && pvals.length) {
        pBar.classList.remove("hidden");
        const sel = pBar.querySelector("#tab-page-sel");
        sel.innerHTML = pvals.map((v) => `<option value="${escapeHtml(v)}"${v === tabState.pageVal ? " selected" : ""}>${escapeHtml(v)}</option>`).join("");
      } else {
        pBar.classList.add("hidden");
      }
    }

    if (!lastResult || !isPopulated()) {
      out.innerHTML =
        `<div class="tab-empty-state">` +
        `<div class="muted" style="font-size:12.5px;font-weight:600;">Drop columns into Row, Column, or Analysis zones (or double-click a column) to build a JMP Tabulate summary.</div>` +
        `</div>`;
      return;
    }

    const r = lastResult;
    const rowHdrCols = r.row_header_cols != null ? r.row_header_cols : Math.max(1, tabState.rowCols.length);
    const isAllRow = Array.isArray(r.is_all_row) ? r.is_all_row : [];

    let thead = "";
    if (Array.isArray(r.col_header_rows) && r.col_header_rows.length > 0) {
      thead = `<thead>` + r.col_header_rows.map((hRow) =>
        `<tr>` + hRow.map((cell) =>
          `<th colspan="${cell.colspan || 1}" rowspan="${cell.rowspan || 1}">${escapeHtml(stripDisplayPrefix(cell.label))}</th>`
        ).join("") + `</tr>`
      ).join("") + `</thead>`;
    } else {
      thead = `<thead><tr>` + r.headers.map((h) => `<th>${escapeHtml(stripDisplayPrefix(h))}</th>`).join("") + `</tr></thead>`;
    }

    const preview = r.rows.slice(0, 600);
    const tbody = `<tbody>` + preview.map((row, ri) => {
      const trCls = isAllRow[ri] ? " class=\"tab-all-row\"" : "";
      return `<tr${trCls}>` + row.map((cell, ci) =>
        `<td${ci >= rowHdrCols ? ' class="num"' : ""}>${escapeHtml(cell)}</td>`
      ).join("") + `</tr>`;
    }).join("") + `</tbody>`;

    out.innerHTML = `<table class="flat-table jmp-tabulate-table">${thead}${tbody}</table>`;
  }

  function renderTableToPngBytes() {
    if (!lastResult) throw new Error("Compute Tabulate first.");
    const headers = lastResult.headers.map(stripDisplayPrefix);
    const rows = lastResult.rows.slice(0, 200);
    const cellW = 110;
    const headerH = 26;
    const rowH = 22;
    const w = Math.max(360, headers.length * cellW + 16);
    const h = headerH + rows.length * rowH + 24;
    const sc = 3;
    const c = document.createElement("canvas");
    c.width = w * sc;
    c.height = h * sc;
    const ctx = c.getContext("2d");
    ctx.setTransform(sc, 0, 0, sc, 0, 0);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#ebece7";
    ctx.fillRect(8, 8, headers.length * cellW, headerH);
    ctx.strokeStyle = "#c9cac4";
    ctx.lineWidth = 1;
    ctx.font = "700 11px -apple-system, Arial, sans-serif";
    ctx.textBaseline = "middle";
    headers.forEach((hd, i) => {
      ctx.fillStyle = "#111111";
      ctx.fillText(String(hd).slice(0, 16), 14 + i * cellW, 8 + headerH * 0.5);
    });
    ctx.beginPath();
    ctx.moveTo(8, 8 + headerH);
    ctx.lineTo(8 + headers.length * cellW, 8 + headerH);
    ctx.stroke();

    ctx.font = "11px -apple-system, Arial, sans-serif";
    rows.forEach((r, ri) => {
      const y = 8 + headerH + ri * rowH;
      r.forEach((val, ci) => {
        ctx.fillStyle = "#111111";
        ctx.fillText(String(val ?? "").slice(0, 16), 14 + ci * cellW, y + rowH * 0.5);
      });
    });
    return new Promise((resolve) => c.toBlob(async (b) => resolve(new Uint8Array(await b.arrayBuffer())), "image/png"));
  }

  function openDefaultStatsDialog() {
    const body = document.createElement("div");
    body.className = "stat-grid";
    body.innerHTML = ALL_TAB_STATS.filter((s) => s !== "All").map((s) =>
      `<label class="jmp-check"><input type="checkbox" value="${escapeHtml(s)}"${tabState.defaultStats.includes(s) ? " checked" : ""}> <span>${escapeHtml(s)}</span></label>`
    ).join("");
    openModal({
      title: "Default Statistics…",
      bodyEl: body,
      width: 460,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: (c) => {
            const picked = [...body.querySelectorAll("input:checked")].map((x) => x.value);
            if (!picked.length) return toast("Select at least one statistic.", true);
            tabState.defaultStats = picked;
            tabState.stats = picked.slice();
            renderStatsList();
            runTabulate();
            c();
          }
        }
      ]
    });
  }

  function openChangeFormatDialog() {
    const body = document.createElement("div");
    body.className = "form-grid";
    body.innerHTML =
      `<label class="form-label" for="fmt-dec">Decimal places</label>` +
      `<input id="fmt-dec" type="number" min="0" max="8" class="ctrl tabular-nums" value="${tabState.decimals != null ? tabState.decimals : 3}">` +
      `<label class="form-label" for="fmt-qp">Quantile p</label>` +
      `<input id="fmt-qp" type="number" min="0" max="1" step="0.05" class="ctrl tabular-nums" value="${tabState.quantileP}">`;
    openModal({
      title: "Change Format…",
      bodyEl: body,
      width: 420,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: (c) => {
            tabState.decimals = Math.max(0, Math.min(8, parseInt(body.querySelector("#fmt-dec").value, 10) || 0));
            tabState.quantileP = Math.max(0, Math.min(1, Number(body.querySelector("#fmt-qp").value) || 0.9));
            runTabulate();
            c();
          }
        }
      ]
    });
  }

  function exportTabCsv() {
    if (!lastResult) return toast("Compute Tabulate first.", true);
    const csvLines = [lastResult.headers.map(stripDisplayPrefix).join(",")];
    for (const r of lastResult.rows) {
      csvLines.push(r.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(","));
    }
    downloadBytes(new TextEncoder().encode(csvLines.join("\n")), "tabulate.csv", "text/csv;charset=utf-8");
  }

  function buildTabulateUI() {
    const view = $("view-tabulate");
    if (!view) return;
    view.innerHTML = "";

    // 12-Icon Tabulate Toolbar
    const tb = document.createElement("div");
    tb.className = "toolbar";
    tb.innerHTML =
      `<button type="button" class="gb-disc-trigger" id="tab-red-menu">${icons.redTriangleSvg(8)} <strong>Tabulate</strong></button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm btn-primary" id="btn-run-tabulate" data-i18n="web_run_tabulate">Compute</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-done">Done</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-undo">Undo</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-recall">Recall</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-start-over">Start Over</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-add-agg">+ Aggregate Stats</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-export">Export XLSX</button>` +
      `<button type="button" class="btn btn-sm" id="tab-btn-copy-img">${icons.copy(11)} Copy Image</button>` +
      `<span id="tab-info" class="chip">-</span>` +
      `<span class="spacer"></span>` +
      `<div class="gb-tool-strip">${TOOLS_12.map((ic) => `<button type="button" class="btn btn-sm btn-icon" disabled title="Tabulate tool">${icons[ic](12)}</button>`).join("")}</div>`;
    view.appendChild(tb);

    // Dual-State Layout
    const layout = document.createElement("div");
    layout.className = "tab-layout";

    const ctrl = document.createElement("aside");
    ctrl.className = "tab-controls";
    ctrl.id = "tab-controls";
    ctrl.innerHTML =
      `<div class="gb-section"><h4>Columns</h4><input id="tab-col-search" class="ctrl" style="width:100%;margin-bottom:4px;" placeholder="Search columns…"><div id="tab-col-list" class="col-list" style="max-height:145px;"></div></div>` +
      `<div class="gb-section"><h4>Statistics (22)</h4><div id="tab-stat-list" class="tab-stat-grid"></div></div>` +
      `<div class="gb-section col-flex">` +
      `<div id="tab-role-freq" class="tab-role-box"></div>` +
      `<div id="tab-role-weight" class="tab-role-box"></div>` +
      `<div id="tab-role-page" class="tab-role-box"></div>` +
      `</div>`;

    const main = document.createElement("div");
    main.className = "tab-main";
    main.innerHTML =
      `<div id="tab-page-bar" class="gb-page-bar hidden"><span class="muted" style="font-size:11px;font-weight:600;">Page:</span><select id="tab-page-sel" class="ctrl"></select></div>` +
      `<div class="tab-drop-grid" id="tab-drop-grid">` +
      `<div id="tab-drop-analysis" class="tab-drop-zone"></div>` +
      `<div id="tab-drop-col" class="tab-drop-zone"></div>` +
      `<div id="tab-drop-row" class="tab-drop-zone"></div>` +
      `</div>` +
      `<div id="tab-output" class="tab-output"></div>`;

    layout.appendChild(ctrl);
    layout.appendChild(main);
    view.appendChild(layout);

    refs = {
      ctrlPanel: ctrl,
      colSearch: ctrl.querySelector("#tab-col-search"),
      colList: ctrl.querySelector("#tab-col-list"),
      statList: ctrl.querySelector("#tab-stat-list"),
      freqBox: ctrl.querySelector("#tab-role-freq"),
      weightBox: ctrl.querySelector("#tab-role-weight"),
      pageBox: ctrl.querySelector("#tab-role-page"),
      dropGrid: main.querySelector("#tab-drop-grid"),
      analysisDrop: main.querySelector("#tab-drop-analysis"),
      colDrop: main.querySelector("#tab-drop-col"),
      rowDrop: main.querySelector("#tab-drop-row"),
      pageBar: main.querySelector("#tab-page-bar"),
      output: main.querySelector("#tab-output"),
      infoBadge: tb.querySelector("#tab-info"),
      doneBtn: tb.querySelector("#tab-btn-done")
    };

    tb.querySelector("#btn-run-tabulate").onclick = runTabulate;
    refs.doneBtn.onclick = () => {
      tabState.done = !tabState.done;
      refs.doneBtn.textContent = tabState.done ? "Show Control Panel" : "Done";
      refs.ctrlPanel.classList.toggle("hidden", tabState.done);
      refs.dropGrid.classList.toggle("hidden", tabState.done);
    };
    tb.querySelector("#tab-btn-undo").onclick = () => {
      if (!undoStack.length) return;
      tabState = undoStack.pop();
      renderColumns();
      renderStatsList();
      renderZones();
      runTabulate();
    };
    tb.querySelector("#tab-btn-recall").onclick = () => {
      if (!lastRecall) return toast("No previous Tabulate layout to recall.");
      pushUndo();
      tabState = JSON.parse(JSON.stringify(lastRecall));
      renderColumns();
      renderStatsList();
      renderZones();
      runTabulate();
    };
    tb.querySelector("#tab-btn-start-over").onclick = () => {
      pushUndo();
      tabState.rowCols = [];
      tabState.colCols = [];
      tabState.analysisCols = [];
      tabState.weightCol = "";
      tabState.freqCol = "";
      tabState.pageCol = "";
      tabState.pageVal = null;
      tabState.includeRowAll = false;
      tabState.includeColAll = false;
      tabState.done = false;
      refs.doneBtn.textContent = "Done";
      refs.ctrlPanel.classList.remove("hidden");
      refs.dropGrid.classList.remove("hidden");
      lastResult = null;
      renderZones();
      renderPivot();
    };
    tb.querySelector("#tab-btn-add-agg").onclick = () => {
      pushUndo();
      tabState.includeRowAll = true;
      tabState.includeColAll = true;
      renderZones();
      runTabulate();
    };
    tb.querySelector("#tab-btn-export").onclick = () => window.Aco.exportXlsx(true);
    tb.querySelector("#tab-btn-copy-img").onclick = async () => {
      try {
        const bytes = await renderTableToPngBytes();
        const blob = new Blob([bytes], { type: "image/png" });
        if (navigator.clipboard && window.ClipboardItem) {
          await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
          toast("Copied Tabulate image to clipboard.");
        } else {
          downloadBytes(bytes, "tabulate.png", "image/png");
          toast("Downloaded tabulate.png (clipboard API unavailable).");
        }
      } catch (err) {
        toast(err.message, true);
      }
    };

    tb.querySelector("#tab-red-menu").onclick = (e) => {
      openDropdown(e.currentTarget, [
        { label: "Export Excel (.xlsx)", onClick: () => window.Aco.exportXlsx(true) },
        { label: "Export CSV", onClick: exportTabCsv },
        { label: "Copy Table as Image (300-DPI PNG)", onClick: () => tb.querySelector("#tab-btn-copy-img").click() },
        { sep: true },
        { label: "Default Statistics…", onClick: openDefaultStatsDialog },
        { label: "Change Format…", onClick: openChangeFormatDialog }
      ]);
    };

    refs.colSearch.oninput = renderColumns;
    refs.pageBar.querySelector("#tab-page-sel").onchange = (e) => {
      tabState.pageVal = e.target.value;
      runTabulate();
    };

    TableBus.on((ev) => {
      if (ev.type === "active-changed") {
        renderColumns();
        renderStatsList();
        renderZones();
        lastResult = null;
        renderPivot();
      } else if (ev.type === "filters-changed" || ev.type === "selection-changed" || ev.type === "row-state-changed") {
        if (isPopulated()) runTabulate();
      }
    });

    renderColumns();
    renderStatsList();
    renderZones();
    renderPivot();
  }

  window.Aco.initTabulate = buildTabulateUI;
  window.Aco.runTabulate = runTabulate;
  window.Aco.tabulateApi = {
    getState: () => tabState,
    setState: (patch) => { Object.assign(tabState, patch); renderZones(); runTabulate(); },
    exportPngBytes: renderTableToPngBytes,
    exportCsv: exportTabCsv
  };
})();
