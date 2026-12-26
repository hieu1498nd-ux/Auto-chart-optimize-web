/**
 * Auto Charting Tool — Zero-Install Offline Web Edition (Wave 1)
 * Powered by Rust/WASM (`aco-core` + `aco-wasm`), zero external network requests.
 */
(function () {
  "use strict";

  const ALL_ELEMENTS = [
    "Points", "Line", "Box Plot", "Smoother (LOESS)",
    "Line of Fit (OLS)", "Histogram", "KDE", "Heatmap"
  ];
  const ALL_TAB_STATS = [
    "N", "Mean", "Std Dev", "Min", "Max", "Range",
    "% of Total", "N Missing", "N Categories", "Sum", "Sum Wgt", "Variance",
    "Std Err", "CV", "Median", "Median Absolute Deviation", "Geometric Mean",
    "Interquartile Range", "Quantiles", "Column %", "Row %", "All"
  ];
  const ROW_HEIGHT = 26;

  const state = {
    lang: "en",
    dark: false,
    tables: [], // [{ id, name, stack_depth, row_count }]
    activeTableId: null,
    schema: null,
    filters: [], // [{ col, kind, include?, min?, max? }]
    elements: new Set(["Points", "Box Plot"]),
    zones: { x: "", y: "", group_x: "", group_y: "", overlay: "", color: "" },
    slides: [], // [{ title, subtitle, pngBytes, previewUrl }]
    lastTabulateReq: null,
    totalFiltered: 0,
    vtableCacheStart: -1,
    vtableCacheRows: [],
    vtableCacheStates: [],
    vtableCacheIndices: [],
    hoverTimer: null,
    renderer: null,
    chartMeta: null
  };

  function $(id) { return document.getElementById(id); }

  function t(key, fallback) {
    const dict = (window.__ACO_I18N__ && window.__ACO_I18N__[state.lang]) || {};
    return dict[key] || (window.__ACO_I18N__ && window.__ACO_I18N__.en && window.__ACO_I18N__.en[key]) || fallback || key;
  }

  function applyI18n() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const k = el.getAttribute("data-i18n");
      const val = t(k, el.textContent);
      if (val) el.textContent = val;
    });
  }

  function toast(msg, isErr) {
    const el = $("toast");
    el.textContent = msg;
    el.style.background = isErr ? "#b91c1c" : "var(--header-bg)";
    el.classList.add("show");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  function escapeHtml(s) {
    return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function downloadBytes(bytes, filename, mime) {
    const blob = new Blob([bytes], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  function openModal(title, bodyEl, footerButtons) {
    $("modal-title").textContent = title;
    const body = $("modal-body");
    body.innerHTML = "";
    body.appendChild(bodyEl);
    const foot = $("modal-footer");
    foot.innerHTML = "";
    for (const btnSpec of footerButtons) {
      const b = document.createElement("button");
      b.className = "btn" + (btnSpec.primary ? " btn-primary" : "");
      b.textContent = btnSpec.label;
      b.onclick = () => btnSpec.onClick(closeModal);
      foot.appendChild(b);
    }
    $("modal-backdrop").classList.add("open");
  }

  function closeModal() {
    $("modal-backdrop").classList.remove("open");
  }

  function registerTable(id, schema) {
    const idx = state.tables.findIndex((tb) => tb.id === id);
    const entry = { id, name: schema.name, stack_depth: schema.stack_depth, row_count: schema.row_count };
    if (idx >= 0) state.tables[idx] = entry;
    else state.tables.push(entry);
    state.activeTableId = id;
    state.schema = schema;
    state.filters = [];
    syncTableSwitcher();
    autoSelectDefaultZones(schema);
    syncGraphControls();
    syncTabulateControls();
    refreshDataTable(true);
  }

  function syncTableSwitcher() {
    const sel = $("table-select");
    sel.innerHTML = "";
    for (const tb of state.tables) {
      const opt = document.createElement("option");
      opt.value = String(tb.id);
      const tag = tb.stack_depth > 0 ? ` [Stack ${tb.stack_depth}]` : "";
      opt.textContent = `${tb.name}${tag} (${tb.row_count.toLocaleString()})`;
      if (tb.id === state.activeTableId) opt.selected = true;
      sel.appendChild(opt);
    }
    if (state.schema) {
      const s = state.schema;
      $("table-stats-badge").textContent =
        `${s.row_count.toLocaleString()} rows · ${s.col_count} cols` +
        (s.selected_count ? ` · ${s.selected_count} sel` : "") +
        (s.excluded_count ? ` · ${s.excluded_count} excl` : "") +
        (s.stack_depth ? ` · Stack ${s.stack_depth}` : "");
    }
  }

  function autoSelectDefaultZones(schema) {
    const cols = schema.columns.map((c) => c.name);
    const numCols = schema.columns.filter((c) => c.dtype === "numeric").map((c) => c.name);
    const catCols = schema.columns.filter((c) => c.dtype === "categorical").map((c) => c.name);
    if (!cols.includes(state.zones.x)) {
      state.zones.x = cols.includes("Label") ? "Label" : (cols.includes("Vendor") ? "Vendor" : (catCols[0] || cols[0] || ""));
    }
    if (!cols.includes(state.zones.y)) {
      state.zones.y = cols.includes("Data") ? "Data" : (numCols[0] || cols[1] || cols[0] || "");
    }
    ["group_x", "group_y", "overlay", "color"].forEach((k) => {
      if (!cols.includes(state.zones[k])) state.zones[k] = "";
    });
  }

  // ---------------- Virtualized Data Table ----------------
  async function refreshDataTable(resetScroll) {
    if (!state.activeTableId || !state.schema) {
      $("empty-welcome").style.display = "block";
      $("vtable-wrap").style.display = "none";
      return;
    }
    $("empty-welcome").style.display = "none";
    $("vtable-wrap").style.display = "block";
    state.vtableCacheStart = -1;

    const header = $("vtable-header");
    let hHtml = `<div class="vtable-cell rn">#</div>`;
    for (const c of state.schema.columns) {
      const sp = c.spec;
      const specTxt = sp ? [
        sp.lsl != null ? `L:${sp.lsl}` : "",
        sp.usl != null ? `U:${sp.usl}` : ""
      ].filter(Boolean).join(" ") : "";
      hHtml += `<div class="vtable-cell" title="${escapeHtml(c.name)}">${escapeHtml(c.name)}<div class="spec-cell">${c.dtype === "numeric" ? "NUM" : "CAT"}${c.is_zero_copy ? " · ZC" : ""}${specTxt ? " · " + specTxt : ""}</div></div>`;
    }
    header.innerHTML = hHtml;
    const totalW = 64 + state.schema.columns.length * 120;
    header.style.minWidth = `${totalW}px`;
    $("vtable-spacer").style.minWidth = `${totalW}px`;

    const wrap = $("vtable-wrap");
    if (resetScroll) wrap.scrollTop = 0;
    await renderVisibleRows();
  }

  async function renderVisibleRows() {
    if (!state.activeTableId || !state.schema) return;
    const wrap = $("vtable-wrap");
    const firstRow = Math.max(0, Math.floor(wrap.scrollTop / ROW_HEIGHT) - 8);
    const needCount = Math.max(50, Math.ceil(wrap.clientHeight / ROW_HEIGHT) + 20);

    const cacheEnd = state.vtableCacheStart + state.vtableCacheRows.length;
    if (state.vtableCacheStart < 0 || firstRow < state.vtableCacheStart || firstRow + 30 > cacheEnd) {
      const { meta } = await window.AcoEngine.exec({
        op: "get_rows",
        table_id: state.activeTableId,
        start: firstRow,
        count: Math.max(needCount, 80),
        filters: state.filters
      });
      state.totalFiltered = meta.total_filtered;
      state.vtableCacheStart = firstRow;
      state.vtableCacheRows = meta.rows;
      state.vtableCacheStates = meta.states;
      state.vtableCacheIndices = meta.row_indices;
    }

    $("vtable-spacer").style.height = `${Math.max(ROW_HEIGHT, state.totalFiltered * ROW_HEIGHT)}px`;
    const layer = $("vtable-rows");
    layer.style.transform = `translateY(${state.vtableCacheStart * ROW_HEIGHT}px)`;

    const cols = state.schema.columns.length;
    const htmlParts = [];
    for (let i = 0; i < state.vtableCacheRows.length; i++) {
      const st = state.vtableCacheStates[i] || 0;
      const ri = state.vtableCacheIndices[i];
      const cls = [
        "vtable-grid-row",
        (st & 1) ? "selected" : "",
        (st & 2) ? "excluded" : "",
        (st & 4) ? "hidden-row" : ""
      ].filter(Boolean).join(" ");
      let rowHtml = `<div class="${cls}" data-ri="${ri}"><div class="vtable-cell rn">${ri + 1}</div>`;
      const cells = state.vtableCacheRows[i];
      for (let c = 0; c < cols; c++) {
        rowHtml += `<div class="vtable-cell">${escapeHtml(cells[c] ?? "")}</div>`;
      }
      rowHtml += `</div>`;
      htmlParts.push(rowHtml);
    }
    layer.innerHTML = htmlParts.join("");
  }

  // ---------------- File Import ----------------
  async function handleFileObject(file) {
    try {
      const buf = new Uint8Array(await file.arrayBuffer());
      const low = file.name.toLowerCase();
      if (low.endsWith(".csv") || low.endsWith(".tsv")) {
        const t0 = performance.now();
        const { meta } = await window.AcoEngine.exec({
          op: "load_csv",
          name: file.name,
          delimiter: low.endsWith(".tsv") ? "\t" : null
        }, buf);
        registerTable(meta.table_id, meta.schema);
        toast(`Loaded ${file.name}: ${meta.schema.row_count.toLocaleString()} rows in ${(performance.now() - t0).toFixed(0)} ms`);
        return;
      }
      // Excel workbook: list sheets first
      const { meta: shMeta } = await window.AcoEngine.exec({ op: "list_sheets" }, buf);
      const sheets = shMeta.sheets || [];
      if (sheets.length <= 1) {
        const t0 = performance.now();
        const { meta } = await window.AcoEngine.exec({
          op: "load_excel",
          sheet: sheets[0] || "",
          name: file.name
        }, buf);
        registerTable(meta.table_id, meta.schema);
        toast(`Loaded ${file.name}: ${meta.schema.row_count.toLocaleString()} rows in ${(performance.now() - t0).toFixed(0)} ms`);
      } else {
        const body = document.createElement("div");
        body.innerHTML = `<p style="margin:0;">Select sheet from <strong>${escapeHtml(file.name)}</strong>:</p>`;
        const sel = document.createElement("select");
        sel.className = "ctrl";
        sheets.forEach((s) => {
          const o = document.createElement("option");
          o.value = s; o.textContent = s;
          sel.appendChild(o);
        });
        body.appendChild(sel);
        openModal("Select Excel Sheet", body, [
          { label: "Cancel", onClick: (close) => close() },
          {
            label: "Load Sheet", primary: true,
            onClick: async (close) => {
              close();
              const t0 = performance.now();
              const { meta } = await window.AcoEngine.exec({
                op: "load_excel", sheet: sel.value, name: file.name
              }, buf);
              registerTable(meta.table_id, meta.schema);
              toast(`Loaded ${sel.value}: ${meta.schema.row_count.toLocaleString()} rows in ${(performance.now() - t0).toFixed(0)} ms`);
            }
          }
        ]);
      }
    } catch (err) {
      toast(`Import failed: ${err.message}`, true);
    }
  }

  async function loadDemo(rows) {
    try {
      const t0 = performance.now();
      const { meta } = await window.AcoEngine.exec({ op: "load_demo", rows });
      registerTable(meta.table_id, meta.schema);
      toast(`Demo ${rows.toLocaleString()} rows ready in ${(performance.now() - t0).toFixed(0)} ms`);
    } catch (err) {
      toast(err.message, true);
    }
  }

  // ---------------- Modals: Clean, Dedup, Multi-Stack, Specs ----------------
  function showCleanModal() {
    if (!state.schema) return toast("Load a dataset first.", true);
    const body = document.createElement("div");
    body.innerHTML = `
      <p style="margin:0;color:var(--muted);">Replaces unmistakable probe sentinels (e.g. 99999, 123456789), scale-guarded codes (999, 9999 when bounds/median &lt; 100), Inf, and error tokens with missing (NaN) without dropping rows.</p>
      <div class="form-row">
        <label>Custom Sentinels</label>
        <input id="m-extra-sent" class="ctrl" placeholder="e.g. -1, -999, ERR_PROBE">
      </div>
    `;
    openModal("Clean Error & Sentinel Values", body, [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Clean Now", primary: true,
        onClick: async (c) => {
          const extra = $("m-extra-sent").value;
          c();
          const t0 = performance.now();
          const { meta } = await window.AcoEngine.exec({
            op: "clean_sentinels", table_id: state.activeTableId, extra_sentinels: extra
          });
          state.schema = meta.schema;
          syncTableSwitcher();
          await refreshDataTable(false);
          refreshChart();
          toast(`Cleaned ${meta.total_cleaned.toLocaleString()} sentinel cells in ${(performance.now() - t0).toFixed(1)} ms`);
        }
      }
    ]);
  }

  function showDedupModal() {
    if (!state.schema) return toast("Load a dataset first.", true);
    const cols = state.schema.columns.map((c) => c.name);
    const defKey = cols.find((n) => /sn|serial/i.test(n)) || cols[0];
    const body = document.createElement("div");
    body.innerHTML = `
      <div class="form-row">
        <label>Unit Key Column</label>
        <select id="m-dedup-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}"${c === defKey ? " selected" : ""}>${escapeHtml(c)}</option>`).join("")}</select>
      </div>
      <div class="form-row">
        <label>Duplicate Handling</label>
        <select id="m-dedup-mode" class="ctrl">
          <option value="Keep last + NG" selected>Keep last + NG</option>
          <option value="Keep last">Keep last</option>
          <option value="Keep first">Keep first</option>
        </select>
      </div>
      <p style="margin:0;color:var(--muted);font-size:11.5px;">Blank keys are always retained as independent rows. Normalized comparison strips punctuation, case, and trailing .0.</p>
    `;
    openModal("Deduplicate Repeated Units (SN)", body, [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Deduplicate", primary: true,
        onClick: async (c) => {
          const key_col = $("m-dedup-col").value;
          const mode = $("m-dedup-mode").value;
          c();
          const t0 = performance.now();
          const { meta } = await window.AcoEngine.exec({
            op: "deduplicate", table_id: state.activeTableId, key_col, mode
          });
          registerTable(meta.table_id, meta.schema);
          toast(`Kept ${meta.kept_rows.toLocaleString()} / ${meta.original_rows.toLocaleString()} rows (removed ${meta.removed_rows.toLocaleString()}) in ${(performance.now() - t0).toFixed(1)} ms`);
        }
      }
    ]);
  }

  function showStackModal() {
    if (!state.schema) return toast("Load a dataset first.", true);
    const cols = state.schema.columns.map((c) => c.name);
    const numCols = state.schema.columns.filter((c) => c.dtype === "numeric").map((c) => c.name);
    const existingSet = new Set(cols);

    const nextDisambig = (base, used) => {
      if (!used.has(base)) return base;
      let k = 2;
      while (used.has(`${base} ${k}`)) k++;
      return `${base} ${k}`;
    };

    const body = document.createElement("div");
    body.innerHTML = `
      <div style="font-size:12px;color:var(--muted);">
        Current stack depth: <strong>${state.schema.stack_depth}</strong>.
        Select columns to stack into rows (zero-copy 1-hop index view for kept columns).
      </div>
      <div>
        <label style="font-weight:600;display:block;margin-bottom:4px;">Columns to Stack</label>
        <div id="m-stack-list" class="checklist">
          ${cols.map((c) => `<label><input type="checkbox" value="${escapeHtml(c)}"${numCols.slice(0, 3).includes(c) ? " checked" : ""}> ${escapeHtml(c)}</label>`).join("")}
        </div>
      </div>
      <div class="form-row">
        <label>Label Column Name</label>
        <input id="m-stack-label" class="ctrl" value="Label">
      </div>
      <div class="form-row">
        <label>Data Column Name</label>
        <input id="m-stack-data" class="ctrl" value="Data">
      </div>
      <div class="form-row">
        <label>Non-stacked columns</label>
        <select id="m-stack-keep" class="ctrl">
          <option value="keep_all" selected>Keep All</option>
          <option value="drop_all">Drop All</option>
        </select>
      </div>
      <div id="m-stack-preview" class="preview-box"></div>
    `;

    const updatePreview = () => {
      const checked = new Set([...body.querySelectorAll("#m-stack-list input:checked")].map((x) => x.value));
      const keepMode = body.querySelector("#m-stack-keep").value;
      const used = new Set();
      if (keepMode === "keep_all") {
        cols.forEach((c) => { if (!checked.has(c)) used.add(c); });
      }
      const lblName = nextDisambig(body.querySelector("#m-stack-label").value.trim() || "Label", used);
      used.add(lblName);
      const datName = nextDisambig(body.querySelector("#m-stack-data").value.trim() || "Data", used);
      const outRows = state.schema.row_count * checked.size;
      body.querySelector("#m-stack-preview").innerHTML =
        `Output: <strong>${outRows.toLocaleString()}</strong> rows · New columns: <strong>${escapeHtml(lblName)}</strong>, <strong>${escapeHtml(datName)}</strong>` +
        (existingSet.has("Label") && keepMode === "keep_all" ? ` (prior <code>Label</code>/<code>Data</code> preserved!)` : "");
    };
    body.addEventListener("input", updatePreview);
    body.addEventListener("change", updatePreview);
    setTimeout(updatePreview, 0);

    openModal("Stack Columns (JMP Multi-Stack)", body, [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Create Stacked Table", primary: true,
        onClick: async (c) => {
          const stack_cols = [...body.querySelectorAll("#m-stack-list input:checked")].map((x) => x.value);
          if (!stack_cols.length) return toast("Select at least one column to stack.", true);
          const label_col = body.querySelector("#m-stack-label").value.trim() || "Label";
          const data_col = body.querySelector("#m-stack-data").value.trim() || "Data";
          const keep_mode = body.querySelector("#m-stack-keep").value; // defaults strictly to keep_all
          c();
          try {
            const t0 = performance.now();
            const { meta } = await window.AcoEngine.exec({
              op: "stack",
              table_id: state.activeTableId,
              stack_cols,
              label_col,
              data_col,
              keep_mode
            });
            registerTable(meta.table_id, meta.schema);
            toast(`Stacked → ${meta.schema.row_count.toLocaleString()} rows (Stack ${meta.schema.stack_depth}) in ${(performance.now() - t0).toFixed(1)} ms`);
          } catch (err) {
            toast(err.message, true);
          }
        }
      }
    ]);
  }

  function showSpecsModal() {
    if (!state.schema) return toast("Load a dataset first.", true);
    const numCols = state.schema.columns.filter((c) => c.dtype === "numeric");
    if (!numCols.length) return toast("No numeric columns available.", true);
    const body = document.createElement("div");
    const first = numCols[0];
    body.innerHTML = `
      <div class="form-row"><label>Column</label>
        <select id="m-sp-col" class="ctrl">${numCols.map((c) => `<option value="${escapeHtml(c.name)}">${escapeHtml(c.name)}</option>`).join("")}</select>
      </div>
      <div class="form-row"><label>LSL</label><input id="m-sp-lsl" type="number" step="any" class="ctrl" value="${first.spec?.lsl ?? ""}"></div>
      <div class="form-row"><label>Nominal</label><input id="m-sp-nom" type="number" step="any" class="ctrl" value="${first.spec?.nominal ?? ""}"></div>
      <div class="form-row"><label>USL</label><input id="m-sp-usl" type="number" step="any" class="ctrl" value="${first.spec?.usl ?? ""}"></div>
    `;
    body.querySelector("#m-sp-col").onchange = (e) => {
      const col = numCols.find((c) => c.name === e.target.value);
      body.querySelector("#m-sp-lsl").value = col?.spec?.lsl ?? "";
      body.querySelector("#m-sp-nom").value = col?.spec?.nominal ?? "";
      body.querySelector("#m-sp-usl").value = col?.spec?.usl ?? "";
    };
    openModal("Edit Spec Limits", body, [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Save Spec", primary: true,
        onClick: async (c) => {
          const parseOpt = (id) => {
            const v = $(id).value.trim();
            return v === "" ? null : Number(v);
          };
          const col = $("m-sp-col").value;
          const lsl = parseOpt("m-sp-lsl");
          const nominal = parseOpt("m-sp-nom");
          const usl = parseOpt("m-sp-usl");
          c();
          const { meta } = await window.AcoEngine.exec({
            op: "set_specs", table_id: state.activeTableId, col, lsl, nominal, usl
          });
          state.schema = meta.schema;
          await refreshDataTable(false);
          refreshChart();
          toast(`Updated spec limits for ${col}`);
        }
      }
    ]);
  }

  // ---------------- Graph Builder ----------------
  function syncGraphControls() {
    if (!state.schema) return;
    const cols = state.schema.columns;
    const colList = $("gb-col-list");
    colList.innerHTML = cols.map((c) =>
      `<div class="col-chip" data-col="${escapeHtml(c.name)}" data-dtype="${c.dtype}">
        <span>${escapeHtml(c.name)}</span>
        <span class="dtype ${c.dtype === "numeric" ? "num" : "cat"}">${c.dtype === "numeric" ? "N" : "C"}</span>
      </div>`
    ).join("");
    colList.querySelectorAll(".col-chip").forEach((chip) => {
      chip.onclick = () => {
        const cn = chip.getAttribute("data-col");
        const dt = chip.getAttribute("data-dtype");
        if (dt === "numeric") state.zones.y = cn;
        else state.zones.x = cn;
        syncZoneSelects();
        refreshChart();
      };
    });

    syncZoneSelects();

    const elemDiv = $("gb-elements");
    elemDiv.innerHTML = ALL_ELEMENTS.map((el) =>
      `<label class="elem-toggle"><input type="checkbox" value="${escapeHtml(el)}"${state.elements.has(el) ? " checked" : ""}> ${escapeHtml(el)}</label>`
    ).join("");
    elemDiv.querySelectorAll("input").forEach((inp) => {
      inp.onchange = () => {
        if (inp.checked) state.elements.add(inp.value);
        else state.elements.delete(inp.value);
        refreshChart();
      };
    });
    renderFilterUI();
  }

  function syncZoneSelects() {
    if (!state.schema) return;
    const cols = state.schema.columns.map((c) => c.name);
    const ids = [
      ["zone-x", "x", false],
      ["zone-y", "y", false],
      ["zone-gx", "group_x", true],
      ["zone-gy", "group_y", true],
      ["zone-ov", "overlay", true],
      ["zone-color", "color", true]
    ];
    for (const [id, key, allowNone] of ids) {
      const sel = $(id);
      sel.innerHTML = (allowNone ? `<option value="">(None)</option>` : `<option value="">(Auto)</option>`) +
        cols.map((c) => `<option value="${escapeHtml(c)}"${state.zones[key] === c ? " selected" : ""}>${escapeHtml(c)}</option>`).join("");
    }
  }

  async function refreshChart() {
    if (!state.activeTableId || !state.schema) return;
    if (!state.zones.y && !state.zones.x) return;
    const t0 = performance.now();
    try {
      const { meta, bin } = await window.AcoEngine.exec({
        op: "query_chart",
        table_id: state.activeTableId,
        zones: {
          x: state.zones.x || null,
          y: state.zones.y || null,
          group_x: state.zones.group_x || null,
          group_y: state.zones.group_y || null,
          overlay: state.zones.overlay || null,
          color: state.zones.color || null
        },
        elements: [...state.elements],
        filters: state.filters,
        max_points: 80000,
        show_specs: $("gb-show-specs").checked
      });
      state.chartMeta = meta.meta;
      state.renderer.setData(meta.meta, bin);
      const dt = performance.now() - t0;
      $("gb-render-ms").textContent = `${dt.toFixed(1)} ms`;
      $("chart-info-right").textContent = `${meta.meta.total_points_rendered.toLocaleString()} / ${meta.meta.total_rows_filtered.toLocaleString()} pts`;
    } catch (err) {
      toast(`Chart error: ${err.message}`, true);
    }
  }

  async function addFilterModal() {
    if (!state.schema) return;
    const cols = state.schema.columns.map((c) => c.name);
    const body = document.createElement("div");
    body.innerHTML = `
      <div class="form-row"><label>Filter Column</label>
        <select id="m-flt-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("")}</select>
      </div>
    `;
    openModal("Add Local Data Filter", body, [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Add Filter", primary: true,
        onClick: async (c) => {
          const col = $("m-flt-col").value;
          c();
          const { meta } = await window.AcoEngine.exec({
            op: "get_column_values", table_id: state.activeTableId, col, max_uniques: 120
          });
          if (meta.info.kind === "range") {
            state.filters.push({ col, kind: "range", min: meta.info.min, max: meta.info.max });
          } else {
            state.filters.push({ col, kind: "categorical", include: [...(meta.info.values || [])], _all: [...(meta.info.values || [])] });
          }
          renderFilterUI();
          refreshChart();
          refreshDataTable(true);
        }
      }
    ]);
  }

  function renderFilterUI() {
    const wrap = $("gb-filters");
    wrap.innerHTML = "";
    state.filters.forEach((f, idx) => {
      const box = document.createElement("div");
      box.className = "filter-box";
      box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;"><strong>${escapeHtml(f.col)}</strong><button class="btn" style="padding:1px 5px;font-size:10px;">×</button></div>`;
      box.querySelector("button").onclick = () => {
        state.filters.splice(idx, 1);
        renderFilterUI();
        refreshChart();
        refreshDataTable(true);
      };
      if (f.kind === "range") {
        const row = document.createElement("div");
        row.style.cssText = "display:flex;gap:4px;margin-top:4px;";
        row.innerHTML = `<input class="ctrl" style="width:48%" type="number" step="any" value="${f.min ?? ""}"><input class="ctrl" style="width:48%" type="number" step="any" value="${f.max ?? ""}">`;
        const [loIn, hiIn] = row.querySelectorAll("input");
        const applyRange = () => {
          f.min = loIn.value === "" ? null : Number(loIn.value);
          f.max = hiIn.value === "" ? null : Number(hiIn.value);
          refreshChart();
          refreshDataTable(true);
        };
        loIn.onchange = applyRange;
        hiIn.onchange = applyRange;
        box.appendChild(row);
      } else {
        const valsDiv = document.createElement("div");
        valsDiv.className = "filter-vals";
        for (const v of (f._all || f.include || [])) {
          const lbl = document.createElement("label");
          const chk = document.createElement("input");
          chk.type = "checkbox";
          chk.checked = (f.include || []).includes(v);
          chk.onchange = () => {
            if (chk.checked) {
              if (!f.include.includes(v)) f.include.push(v);
            } else {
              f.include = f.include.filter((x) => x !== v);
            }
            refreshChart();
            refreshDataTable(true);
          };
          lbl.appendChild(chk);
          lbl.appendChild(document.createTextNode(v));
          valsDiv.appendChild(lbl);
        }
        box.appendChild(valsDiv);
      }
      wrap.appendChild(box);
    });
  }

  // ---------------- Tabulate (22 stats) ----------------
  function syncTabulateControls() {
    if (!state.schema) return;
    const cols = state.schema.columns;
    const cats = cols.filter((c) => c.dtype === "categorical");
    const defCat =
      cats.find((c) => c.name === "Vendor" || c.name === "Lot" || c.name === "Label") ||
      cats.find((c) => c.unique_count >= 2 && c.unique_count <= 200) ||
      cats[0] ||
      cols[0];
    const nums = cols.filter((c) => c.dtype === "numeric").map((c) => c.name);
    const defNum = nums.includes("Data") ? "Data" : nums[0];

    $("tab-row-cols").innerHTML = cols.map((c) =>
      `<label><input type="checkbox" value="${escapeHtml(c.name)}"${defCat && defCat.name === c.name ? " checked" : ""}> ${escapeHtml(c.name)}</label>`
    ).join("");
    $("tab-col-cols").innerHTML = cols.map((c) =>
      `<label><input type="checkbox" value="${escapeHtml(c.name)}"> ${escapeHtml(c.name)}</label>`
    ).join("");
    $("tab-analysis-cols").innerHTML = cols.map((c) =>
      `<label><input type="checkbox" value="${escapeHtml(c.name)}"${defNum === c.name ? " checked" : ""}> ${escapeHtml(c.name)}</label>`
    ).join("");
    $("tab-weight-col").innerHTML = `<option value="">(None)</option>` +
      nums.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");

    const defaultStats = new Set(["N", "Mean", "Std Dev", "Min", "Max", "Median", "Interquartile Range", "% of Total"]);
    $("tab-stats-list").innerHTML = ALL_TAB_STATS.map((s) =>
      `<label><input type="checkbox" value="${escapeHtml(s)}"${defaultStats.has(s) ? " checked" : ""}> ${escapeHtml(s)}</label>`
    ).join("");
  }

  async function runTabulate() {
    if (!state.activeTableId) return toast("Load data first.", true);
    const checked = (id) => [...$(id).querySelectorAll("input:checked")].map((x) => x.value);
    const req = {
      op: "tabulate",
      table_id: state.activeTableId,
      row_cols: checked("tab-row-cols"),
      col_cols: checked("tab-col-cols"),
      analysis_cols: checked("tab-analysis-cols"),
      weight_col: $("tab-weight-col").value || null,
      stats: checked("tab-stats-list"),
      filters: state.filters,
      quantile_p: Number($("tab-quant-p").value) || 0.9
    };
    state.lastTabulateReq = req;
    const t0 = performance.now();
    try {
      const { meta } = await window.AcoEngine.exec(req);
      const res = meta.result;
      const previewRows = res.rows.slice(0, 500);
      const truncNote = res.rows.length > 500
        ? `<p style="color:var(--muted);margin:6px 0 0;font-size:11px;">Showing first 500 of ${res.rows.length.toLocaleString()} groups (export XLSX for full pivot table).</p>`
        : "";
      const html = [
        `<table class="pivot-table"><thead><tr>`,
        ...res.headers.map((h) => `<th>${escapeHtml(h)}</th>`),
        `</tr></thead><tbody>`,
        ...previewRows.map((r) => `<tr>${r.map((c) => `<td>${escapeHtml(c)}</td>`).join("")}</tr>`),
        `</tbody></table>`,
        truncNote
      ].join("");
      $("tab-output").innerHTML = html;
      $("tab-info").textContent = `${res.rows.length.toLocaleString()} groups · ${res.total_rows.toLocaleString()} rows · ${(performance.now() - t0).toFixed(1)} ms`;
    } catch (err) {
      toast(`Tabulate error: ${err.message}`, true);
    }
  }

  // ---------------- Exports & Benchmarks ----------------
  async function exportCsv() {
    if (!state.activeTableId) return toast("Load data first.", true);
    const { bin } = await window.AcoEngine.exec({ op: "export_csv", table_id: state.activeTableId, only_visible: false });
    downloadBytes(bin, `${state.schema.name}.csv`, "text/csv;charset=utf-8");
  }

  async function exportXlsx(includeTabulate) {
    if (!state.activeTableId) return toast("Load data first.", true);
    const { bin } = await window.AcoEngine.exec({
      op: "export_xlsx",
      table_id: state.activeTableId,
      tabulate_req: includeTabulate ? state.lastTabulateReq : null
    });
    downloadBytes(bin, `${state.schema.name}.xlsx`, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    toast(`Exported XLSX (${(bin.length / 1024).toFixed(1)} KB)`);
  }

  async function addCurrentSlide() {
    if (!state.chartMeta) return toast("Render a chart first.", true);
    const pngBytes = await state.renderer.toPngBytes();
    const previewUrl = URL.createObjectURL(new Blob([pngBytes], { type: "image/png" }));
    const title = `${state.schema.name}: ${state.zones.y || ""} vs ${state.zones.x || ""}`.trim();
    const p0 = state.chartMeta.panels[0];
    const subtitle = p0 ? `N=${p0.summary.n} · Mean=${p0.summary.mean.toFixed(4)} · SD=${p0.summary.std.toFixed(4)} · OOS=${p0.summary.oos_pct.toFixed(2)}%` : "";
    state.slides.push({ title, subtitle, pngBytes, previewUrl });
    syncSlidesUI();
    toast(`Added slide ${state.slides.length} to PPTX deck`);
  }

  function syncSlidesUI() {
    $("gb-dl-pptx").textContent = `PPTX (${state.slides.length})`;
    const wrap = $("slide-list");
    wrap.innerHTML = "";
    state.slides.forEach((s, i) => {
      const card = document.createElement("div");
      card.className = "slide-card";
      card.innerHTML = `<img src="${s.previewUrl}" alt="Slide ${i + 1}"><div class="meta"><span>#${i + 1} ${escapeHtml(s.title).slice(0, 26)}</span><button class="btn" style="padding:1px 5px;font-size:10px;">×</button></div>`;
      card.querySelector("button").onclick = () => {
        URL.revokeObjectURL(s.previewUrl);
        state.slides.splice(i, 1);
        syncSlidesUI();
      };
      wrap.appendChild(card);
    });
  }

  async function downloadPptx() {
    if (!state.slides.length) {
      if (state.chartMeta) await addCurrentSlide();
      else return toast("Add at least one chart slide first.", true);
    }
    const totalLen = state.slides.reduce((acc, s) => acc + s.pngBytes.length, 0);
    const merged = new Uint8Array(totalLen);
    const slidesMeta = [];
    let off = 0;
    for (const s of state.slides) {
      merged.set(s.pngBytes, off);
      slidesMeta.push({ title: s.title, subtitle: s.subtitle, png_offset: off, png_len: s.pngBytes.length });
      off += s.pngBytes.length;
    }
    const { bin } = await window.AcoEngine.exec({ op: "export_pptx", slides: slidesMeta }, merged);
    downloadBytes(bin, `auto_chart_report.pptx`, "application/vnd.openxmlformats-officedocument.presentationml.presentation");
    toast(`Downloaded PPTX (${state.slides.length} slides, ${(bin.length / 1024).toFixed(1)} KB)`);
  }

  async function runBench(rows) {
    const tbody = $("bench-table").querySelector("tbody");
    tbody.innerHTML = `<tr><td colspan="2">Running Rust/WASM benchmark (${rows.toLocaleString()} rows)…</td></tr>`;
    const steps = [
      ["generate", `Generate Demo (${rows / 1000}k)`],
      ["clean", "Clean Sentinels"],
      ["dedup", "Deduplicate SN (Keep last + NG)"],
      ["stack1", "1st Multi-Stack (Keep All)"],
      ["stack2", "2nd Multi-Stack (Label 2/Data 2)"],
      ["stats", "LOESS + LTTB + OOS + Xbar-R + Variability"],
      ["tabulate", "Tabulate (All 22 Stats)"]
    ];
    const html = [];
    for (const [step, label] of steps) {
      const t0 = performance.now();
      await window.AcoEngine.exec({ op: "bench_step", rows, step });
      const ms = performance.now() - t0;
      html.push(`<tr><td>${escapeHtml(label)}</td><td>${ms.toFixed(1)} ms</td></tr>`);
      tbody.innerHTML = html.join("");
    }
    toast(`Browser WASM ${rows / 1000}k benchmark finished`);
  }

  // ---------------- Init & Events ----------------
  async function init() {
    state.renderer = new ChartRenderer(
      $("chart-gl"),
      $("chart-2d"),
      $("chart-tooltip"),
      {
        onHover: (dx, dy, xs, ys, cx, cy) => {
          clearTimeout(state.hoverTimer);
          state.hoverTimer = setTimeout(async () => {
            if (!state.activeTableId || !state.chartMeta) return;
            try {
              const { meta } = await window.AcoEngine.exec({
                op: "hit_test",
                table_id: state.activeTableId,
                x: dx, y: dy, x_scale: xs, y_scale: ys, radius_px: 14,
                zones: { x: state.zones.x || null, y: state.zones.y || null },
                filters: state.filters
              });
              state.renderer.showTooltip(cx, cy, meta.hit);
            } catch (_e) {}
          }, 30);
        },
        onSelectRegion: async (mode, pts) => {
          if (!state.activeTableId) return;
          const { meta } = await window.AcoEngine.exec({
            op: "select_region",
            table_id: state.activeTableId,
            mode, points: pts,
            zones: { x: state.zones.x || null, y: state.zones.y || null },
            filters: state.filters, additive: false
          });
          const sc = await window.AcoEngine.exec({ op: "get_schema", table_id: state.activeTableId });
          state.schema = sc.meta.schema;
          syncTableSwitcher();
          await refreshChart();
          await refreshDataTable(false);
          toast(`Selected ${meta.selected_count.toLocaleString()} rows`);
        }
      }
    );

    // Navigation Tabs
    document.querySelectorAll(".navtab").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll(".navtab").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
        btn.classList.add("active");
        const target = btn.getAttribute("data-tab");
        $(`view-${target}`).classList.add("active");
        if (target === "graph") {
          setTimeout(() => { state.renderer.render(); if (state.activeTableId && !state.chartMeta) refreshChart(); }, 20);
        }
      };
    });

    // Header actions
    $("btn-open-file").onclick = () => $("file-input").click();
    $("btn-welcome-open").onclick = () => $("file-input").click();
    $("file-input").onchange = (e) => {
      if (e.target.files && e.target.files[0]) handleFileObject(e.target.files[0]);
      e.target.value = "";
    };
    $("btn-demo-50k").onclick = () => loadDemo(50000);
    $("btn-welcome-demo").onclick = () => loadDemo(50000);
    $("btn-demo-200k").onclick = () => loadDemo(200000);
    $("lang-select").onchange = (e) => { state.lang = e.target.value; applyI18n(); };
    $("btn-theme").onclick = () => {
      state.dark = !state.dark;
      document.documentElement.setAttribute("data-theme", state.dark ? "dark" : "light");
      state.renderer.setTheme(state.dark);
    };
    $("table-select").onchange = async (e) => {
      const id = Number(e.target.value);
      const { meta } = await window.AcoEngine.exec({ op: "get_schema", table_id: id });
      state.activeTableId = id;
      state.schema = meta.schema;
      state.filters = [];
      autoSelectDefaultZones(state.schema);
      syncTableSwitcher();
      syncGraphControls();
      syncTabulateControls();
      refreshDataTable(true);
      refreshChart();
    };

    // Virtual table scroll & row click select
    $("vtable-wrap").addEventListener("scroll", () => {
      requestAnimationFrame(renderVisibleRows);
    });
    $("vtable-rows").addEventListener("click", async (e) => {
      const rn = e.target.closest(".vtable-cell.rn");
      if (!rn) return;
      const ri = Number(rn.parentElement.getAttribute("data-ri"));
      await window.AcoEngine.exec({
        op: "update_row_state", table_id: state.activeTableId,
        action: e.shiftKey || e.metaKey || e.ctrlKey ? "select_add" : "select_replace",
        indices: [ri]
      });
      const sc = await window.AcoEngine.exec({ op: "get_schema", table_id: state.activeTableId });
      state.schema = sc.meta.schema;
      syncTableSwitcher();
      await refreshDataTable(false);
    });

    // Data Table toolbar
    $("btn-clean").onclick = showCleanModal;
    $("btn-dedup").onclick = showDedupModal;
    $("btn-stack").onclick = showStackModal;
    $("btn-specs").onclick = showSpecsModal;
    const rowStateBtn = (id, action) => {
      $(id).onclick = async () => {
        if (!state.activeTableId) return;
        await window.AcoEngine.exec({ op: "update_row_state", table_id: state.activeTableId, action });
        const sc = await window.AcoEngine.exec({ op: "get_schema", table_id: state.activeTableId });
        state.schema = sc.meta.schema;
        syncTableSwitcher();
        await refreshDataTable(false);
        refreshChart();
      };
    };
    rowStateBtn("btn-exclude-sel", "exclude_selected");
    rowStateBtn("btn-hide-sel", "hide_selected");
    rowStateBtn("btn-clear-sel", "clear_selection");
    rowStateBtn("btn-clear-states", "clear_states");
    $("btn-export-csv-dt").onclick = exportCsv;
    $("btn-export-xlsx-dt").onclick = () => exportXlsx(false);

    // Graph Builder toolbar
    $("gb-tool").onchange = (e) => state.renderer.setTool(e.target.value);
    $("gb-undo").onclick = () => state.renderer.undo();
    $("gb-redo").onclick = () => state.renderer.redo();
    $("gb-reset-axes").onclick = () => state.renderer.resetAxes();
    $("gb-show-specs").onchange = () => refreshChart();
    $("btn-add-filter").onclick = addFilterModal;
    [["zone-x", "x"], ["zone-y", "y"], ["zone-gx", "group_x"], ["zone-gy", "group_y"], ["zone-ov", "overlay"], ["zone-color", "color"]].forEach(([id, k]) => {
      $(id).onchange = (e) => { state.zones[k] = e.target.value; refreshChart(); };
    });
    $("gb-export-png").onclick = async () => {
      const png = await state.renderer.toPngBytes();
      downloadBytes(png, `chart_${state.zones.y || "plot"}.png`, "image/png");
    };
    $("gb-export-svg").onclick = () => {
      const svg = state.renderer.toSvgString();
      if (svg) downloadBytes(new TextEncoder().encode(svg), `chart_${state.zones.y || "plot"}.svg`, "image/svg+xml");
    };
    $("gb-add-slide").onclick = addCurrentSlide;
    $("gb-dl-pptx").onclick = downloadPptx;

    // Tabulate toolbar
    $("btn-run-tabulate").onclick = runTabulate;
    $("btn-tab-select-all").onclick = () => $("tab-stats-list").querySelectorAll("input").forEach((c) => c.checked = true);
    $("btn-tab-select-core").onclick = () => {
      const core = new Set(["N", "Mean", "Std Dev", "Min", "Max", "Median"]);
      $("tab-stats-list").querySelectorAll("input").forEach((c) => c.checked = core.has(c.value));
    };
    $("btn-tab-export-xlsx").onclick = () => exportXlsx(true);

    // Export & Bench tab
    $("btn-exp-pptx").onclick = downloadPptx;
    $("btn-exp-xlsx").onclick = () => exportXlsx(Boolean(state.lastTabulateReq));
    $("btn-exp-csv").onclick = exportCsv;
    $("btn-clear-slides").onclick = () => {
      state.slides.forEach((s) => URL.revokeObjectURL(s.previewUrl));
      state.slides = [];
      syncSlidesUI();
    };
    $("btn-bench-50k").onclick = () => runBench(50000);
    $("btn-bench-200k").onclick = () => runBench(200000);

    // Modal close & Keyboard Undo/Redo
    $("modal-close").onclick = closeModal;
    $("modal-backdrop").onclick = (e) => { if (e.target.id === "modal-backdrop") closeModal(); };
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        if (e.shiftKey) state.renderer.redo(); else state.renderer.undo();
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "y") {
        state.renderer.redo();
      }
    });

    // Global Drag & Drop
    let dragCounter = 0;
    window.addEventListener("dragenter", (e) => {
      e.preventDefault();
      dragCounter++;
      $("drop-overlay").classList.add("visible");
    });
    window.addEventListener("dragleave", () => {
      dragCounter = Math.max(0, dragCounter - 1);
      if (dragCounter === 0) $("drop-overlay").classList.remove("visible");
    });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => {
      e.preventDefault();
      dragCounter = 0;
      $("drop-overlay").classList.remove("visible");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleFileObject(e.dataTransfer.files[0]);
      }
    });

    // Boot Rust/WASM engine
    try {
      const t0 = performance.now();
      const mode = await window.AcoEngine.init();
      const dt = (performance.now() - t0).toFixed(0);
      const b = $("engine-badge");
      b.textContent = `Rust WASM · ${mode === "worker" ? "Worker" : "Main"} · ${dt} ms`;
      b.className = "badge ok";
    } catch (err) {
      const b = $("engine-badge");
      b.textContent = "WASM Error";
      b.className = "badge warn";
      toast(`Failed to initialize WASM: ${err.message}`, true);
    }
  }

  window.addEventListener("DOMContentLoaded", init);
})();
