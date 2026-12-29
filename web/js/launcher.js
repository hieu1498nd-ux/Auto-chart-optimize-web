/**
 * Home — Unit Mapping Launcher (Phase 1 JMP 17/18 Pro Parity).
 * Multi-file / multi-sheet batch drop, Insight Raw / PE 50x30 header preview modal,
 * Pre-Mapping Error Cleaning, Mapping List (*vendor* filter + fuzzy SN), and 2-Part Build Matrix.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, stripDisplayPrefix, getModelingType, formatNum,
    icons, openModal, createDisclosureBox, createHelpBadge,
    TableBus, LanguageBus, toast, setStatus, registerTable, switchTable,
    exportXlsx
  } = window.Aco;

  let rawFileBytes = null;
  let rawFileSheets = [];
  let rawCurrentSheet = "";
  let mlFilterCols = [];
  let refs = {};

  function excelColLetter(idx) {
    let s = "";
    let n = idx + 1;
    while (n > 0) {
      const rem = (n - 1) % 26;
      s = String.fromCharCode(65 + rem) + s;
      n = Math.floor((n - 1) / 26);
    }
    return s;
  }

  function isExcelName(name) {
    const low = String(name || "").toLowerCase();
    return low.endsWith(".xlsx") || low.endsWith(".xlsm") || low.endsWith(".xlsb") || low.endsWith(".xls");
  }

  function addBatchDataset(entry) {
    const idx = state.batchDatasets.findIndex((b) => b.table_id === entry.table_id);
    if (idx >= 0) state.batchDatasets[idx] = entry;
    else state.batchDatasets.push(entry);
    renderBatchList();
  }

  function renderBatchList() {
    const list = refs.batchList;
    if (!list) return;
    if (!state.batchDatasets.length) {
      list.innerHTML = `<div class="muted" style="font-size:11px;padding:4px;">${escapeHtml(t("lnc_no_datasets", "No datasets loaded yet."))}</div>`;
      return;
    }
    list.innerHTML = "";
    for (const ds of state.batchDatasets) {
      const row = document.createElement("div");
      row.className = "batch-item" + (ds.table_id === state.activeTableId ? " active" : "");
      row.innerHTML =
        `<span class="col-name-txt" title="${escapeHtml(ds.name)}">${escapeHtml(ds.name)}${ds.sheet ? ` [${escapeHtml(ds.sheet)}]` : ""}</span>` +
        `<span class="chip">${ds.schema.row_count.toLocaleString()}×${ds.schema.col_count}</span>` +
        (ds.detected_limits_count > 0 ? `<span class="chip ok">${ds.detected_limits_count} specs</span>` : "") +
        (ds.cleaned_count > 0 ? `<span class="chip warn">${ds.cleaned_count} clean</span>` : "");
      row.onclick = async () => {
        try {
          await switchTable(ds.table_id);
          renderBatchList();
          renderRightSummary();
        } catch (err) {
          toast(err.message, true);
        }
      };
      list.appendChild(row);
    }
  }

  function updateBadges() {
    if (refs.rawBadge) {
      refs.rawBadge.textContent = state.rawFileName
        ? `${state.rawFileName}${rawCurrentSheet ? " [" + rawCurrentSheet + "]" : ""}`
        : t("lnc_raw_none", "Measurement: not loaded");
    }
    if (refs.mlBadge) {
      refs.mlBadge.textContent = state.mlFileName
        ? state.mlFileName
        : t("lnc_ml_none", "Mapping List: optional");
    }
    if (refs.bmBadge) {
      refs.bmBadge.textContent = state.bmFileName
        ? state.bmFileName
        : t("lnc_bm_none", "Build Matrix: optional");
    }
    if (refs.cleanedBadge) {
      refs.cleanedBadge.textContent = `${t("lnc_cleaned", "Cleaned")}: ${state.rawCleanedCount.toLocaleString()}`;
      refs.cleanedBadge.className = state.rawCleanedCount > 0 ? "chip ok" : "chip";
    }
    if (refs.repreviewBtn) {
      refs.repreviewBtn.disabled = !rawFileBytes;
    }
  }

  function populateFilterableSelect(sel, items, filterText, prefix, preferredValue) {
    if (!sel) return;
    const prev = sel.value;
    const needle = String(filterText || "").trim().toLowerCase();
    const filtered = items.filter((n) => !needle || n.toLowerCase().includes(needle));
    sel.innerHTML = `<option value="">${escapeHtml(t("opt_auto_none", "(Select…)"))}</option>` +
      filtered.map((n) => {
        const label = prefix ? `${prefix}: ${stripDisplayPrefix(n)}` : stripDisplayPrefix(n);
        return `<option value="${escapeHtml(n)}">${escapeHtml(label)}</option>`;
      }).join("");
    if (preferredValue && filtered.includes(preferredValue)) sel.value = preferredValue;
    else if (prev && filtered.includes(prev)) sel.value = prev;
  }

  function getEligibleMlCols() {
    if (!state.mlSchema) return [];
    const vendorOnly = refs.mlVendorChk ? refs.mlVendorChk.checked : true;
    const q = refs.mlColSearch ? refs.mlColSearch.value.trim().toLowerCase() : "";
    return state.mlSchema.columns
      .map((c) => c.name)
      .filter((name) => {
        if (vendorOnly && !name.toLowerCase().includes("vendor")) return false;
        if (q && !name.toLowerCase().includes(q)) return false;
        return true;
      });
  }

  function renderMlColTags() {
    if (!refs.mlColTags) return;
    mlFilterCols = getEligibleMlCols();
    if (!state.mlSchema) {
      refs.mlColTags.innerHTML = `<span class="muted" style="font-size:11px;">${escapeHtml(t("lnc_ml_hint", "Load a Mapping List workbook to preview matching columns."))}</span>`;
      return;
    }
    if (!mlFilterCols.length) {
      refs.mlColTags.innerHTML = `<span class="muted" style="font-size:11px;">${escapeHtml(t("lnc_ml_no_cols", "No columns match filter."))}</span>`;
      return;
    }
    refs.mlColTags.innerHTML = mlFilterCols
      .map((n) => `<span class="chip accent">ML: ${escapeHtml(stripDisplayPrefix(n))}</span>`)
      .join("");
  }

  async function refreshKeyDetection() {
    if (!state.rawSchema && !state.mlSchema) return;
    let rawSuggested = "";
    let mlSuggested = "";
    try {
      const payload = { op: "detect_keys" };
      if (state.rawTableId) payload.raw_table_id = state.rawTableId;
      if (state.mlTableId) payload.ml_table_id = state.mlTableId;
      if (state.activeTableId) payload.table_id = state.activeTableId;
      const { meta } = await window.AcoEngine.exec(payload);
      rawSuggested = meta.raw_key || meta.key_col || "";
      mlSuggested = meta.ml_key || meta.mapping_key || "";
      if (meta.config_col && refs.bmConfigSel) {
        refs.bmConfigSel.dataset.suggested = meta.config_col;
      }
    } catch (_err) {
      // Fallback heuristic if opcode accepts subset
      const findSn = (cols) => cols.find((c) => /^(serial|sn|unit.?id)/i.test(c)) || cols[0] || "";
      if (state.rawSchema) rawSuggested = findSn(state.rawSchema.columns.map((c) => c.name));
      if (state.mlSchema) mlSuggested = findSn(state.mlSchema.columns.map((c) => c.name));
    }

    if (state.rawSchema) {
      const rawCols = state.rawSchema.columns.map((c) => c.name);
      populateFilterableSelect(refs.rawKeySel, rawCols, refs.rawKeyFilter ? refs.rawKeyFilter.value : "", "Raw", rawSuggested);
    }
    if (state.mlSchema) {
      const mlCols = state.mlSchema.columns.map((c) => c.name);
      populateFilterableSelect(refs.mlKeySel, mlCols, refs.mlKeyFilter ? refs.mlKeyFilter.value : "", "ML", mlSuggested);
    }
    refreshBmConfigCombo();
  }

  function refreshBmConfigCombo() {
    if (!refs.bmConfigSel) return;
    const schema = state.schema || state.rawSchema;
    if (!schema) {
      refs.bmConfigSel.innerHTML = `<option value="">${escapeHtml(t("opt_auto_none", "(Select…)"))}</option>`;
      return;
    }
    const cols = schema.columns.map((c) => c.name);
    const preferred = refs.bmConfigSel.dataset.suggested ||
      cols.find((c) => /config|build|sku|variant/i.test(c)) || "";
    const needle = refs.bmConfigFilter ? refs.bmConfigFilter.value.trim().toLowerCase() : "";
    const filtered = cols.filter((c) => !needle || c.toLowerCase().includes(needle));
    refs.bmConfigSel.innerHTML = `<option value="">${escapeHtml(t("opt_auto_none", "(Select…)"))}</option>` +
      filtered.map((c) => {
        const prefix = state.bmAddedCols.has(c) ? "BM" : (state.mlAddedCols.has(c) ? "ML" : "Raw");
        return `<option value="${escapeHtml(c)}">${escapeHtml(prefix)}: ${escapeHtml(stripDisplayPrefix(c))}</option>`;
      }).join("");
    if (preferred && filtered.includes(preferred)) refs.bmConfigSel.value = preferred;
  }

  function renderRightSummary() {
    const wrap = refs.rightSummary;
    if (!wrap) return;
    const s = state.schema;
    if (!s) {
      wrap.innerHTML =
        `<div class="muted" style="padding:18px;text-align:center;">` +
        `${escapeHtml(t("lnc_empty_summary", "Load a measurement file (.xlsx/.csv) or click Demo 50k to inspect detected spec limits, column schema, and data quality."))}` +
        `</div>`;
      return;
    }
    const specCols = s.columns.filter((c) => c.spec && (c.spec.lsl != null || c.spec.nominal != null || c.spec.usl != null));
    const numCount = s.columns.filter((c) => c.dtype === "numeric").length;
    const catCount = s.columns.length - numCount;

    const kpiHtml =
      `<div class="summary-kv">` +
      `<div class="kv-box"><div class="kv-label">${escapeHtml(t("kv_rows", "Rows"))}</div><div class="kv-val">${s.row_count.toLocaleString()}</div></div>` +
      `<div class="kv-box"><div class="kv-label">${escapeHtml(t("kv_cols", "Columns"))}</div><div class="kv-val">${s.col_count}</div></div>` +
      `<div class="kv-box"><div class="kv-label">${escapeHtml(t("kv_num_cat", "Num / Cat"))}</div><div class="kv-val">${numCount} / ${catCount}</div></div>` +
      `<div class="kv-box"><div class="kv-label">${escapeHtml(t("kv_specs", "Spec Limits"))}</div><div class="kv-val">${specCols.length}</div></div>` +
      `<div class="kv-box"><div class="kv-label">${escapeHtml(t("kv_stack", "Stack Depth"))}</div><div class="kv-val">${s.stack_depth || 0}</div></div>` +
      `</div>`;

    const specTableHtml = specCols.length
      ? `<div style="max-height:210px;overflow:auto;border:1px solid var(--border);">` +
        `<table class="flat-table"><thead><tr><th>Column</th><th class="num">LSL</th><th class="num">Nominal</th><th class="num">USL</th></tr></thead><tbody>` +
        specCols.slice(0, 80).map((c) =>
          `<tr><td>${escapeHtml(stripDisplayPrefix(c.name))}</td>` +
          `<td class="num">${escapeHtml(formatNum(c.spec.lsl))}</td>` +
          `<td class="num">${escapeHtml(formatNum(c.spec.nominal))}</td>` +
          `<td class="num">${escapeHtml(formatNum(c.spec.usl))}</td></tr>`
        ).join("") +
        `</tbody></table></div>`
      : `<div class="muted" style="font-size:11.5px;">${escapeHtml(t("lnc_no_specs", "No spec limits attached yet. Open Spec Limits in Data Table or load a sheet containing USL/Nominal/LSL rows."))}</div>`;

    const colPreviewHtml =
      `<div style="max-height:210px;overflow:auto;border:1px solid var(--border);">` +
      `<table class="flat-table"><thead><tr><th>Column</th><th>Type</th><th class="num">Unique</th><th class="num">Missing</th></tr></thead><tbody>` +
      s.columns.slice(0, 120).map((c) => {
        const mt = getModelingType(c);
        const origin = state.bmAddedCols.has(c.name) ? "BM" : (state.mlAddedCols.has(c.name) ? "ML" : "");
        return `<tr>` +
          `<td><span class="row-flex" style="gap:5px;">${icons.modelingTypeIcon(mt, 12)}<span>${escapeHtml(stripDisplayPrefix(c.name))}</span>${origin ? `<span class="chip">${origin}</span>` : ""}</span></td>` +
          `<td>${escapeHtml(mt)}</td>` +
          `<td class="num">${(c.unique_count || 0).toLocaleString()}</td>` +
          `<td class="num">${(c.missing_count || 0).toLocaleString()}</td>` +
          `</tr>`;
      }).join("") +
      `</tbody></table></div>`;

    wrap.innerHTML =
      kpiHtml +
      `<div style="margin-top:10px;font-weight:700;font-size:11.5px;margin-bottom:4px;">${escapeHtml(t("lnc_specs_hdr", "Detected Specification Limits"))}</div>` +
      specTableHtml +
      `<div style="margin-top:10px;font-weight:700;font-size:11.5px;margin-bottom:4px;">${escapeHtml(t("lnc_cols_hdr", "Schema Preview"))}</div>` +
      colPreviewHtml;
  }

  // ---------------- Insight Raw / PE Header Preview Modal ----------------
  async function openExcelPreviewModal(bytes, fileName, sheets, initialSheet) {
    const sheetList = sheets && sheets.length ? sheets : [""];
    let currentSheet = initialSheet && sheetList.includes(initialSheet) ? initialSheet : sheetList[0];

    const root = document.createElement("div");
    root.className = "col-flex";
    root.innerHTML =
      `<div class="row-flex" style="flex-wrap:wrap;gap:8px;">` +
      `<span class="form-label">${escapeHtml(t("prev_sheet", "Sheet"))}:</span>` +
      `<select id="preview-sheet-sel" class="ctrl">${sheetList.map((s) => `<option value="${escapeHtml(s)}"${s === currentSheet ? " selected" : ""}>${escapeHtml(s || "(Sheet 1)")}</option>`).join("")}</select>` +
      `<span class="form-label" style="margin-left:6px;">${escapeHtml(t("prev_header_row", "Header Row (1-based)"))}:</span>` +
      `<input id="preview-header-row" type="number" min="1" max="100000" value="1" class="ctrl tabular-nums" style="width:74px;">` +
      `<label class="jmp-check" style="margin-left:6px;"><input type="checkbox" id="preview-auto-clean"${state.autoClean ? " checked" : ""}> <span>${escapeHtml(t("lnc_auto_clean", "Auto-clean error values"))}</span></label>` +
      `</div>` +
      `<div class="row-flex" style="gap:6px;">` +
      `<span class="form-label">${escapeHtml(t("lnc_extra_sent", "Extra sentinels"))}:</span>` +
      `<input id="preview-extra-sent" type="text" class="ctrl flex-1" value="${escapeHtml(state.extraSentinels)}" placeholder="e.g. -1, -999, ERR_PROBE">` +
      `</div>` +
      `<div id="preview-limits-summary" class="preview-limits-bar">Loading preview…</div>` +
      `<div class="muted" style="font-size:11px;">${escapeHtml(t("prev_click_hint", "Click any row in the 50×30 preview below to set it as the header row."))}</div>` +
      `<div id="preview-grid-wrap" class="preview-scroll"></div>`;

    const sheetSel = root.querySelector("#preview-sheet-sel");
    const hdrSpin = root.querySelector("#preview-header-row");
    const cleanChk = root.querySelector("#preview-auto-clean");
    const extraIn = root.querySelector("#preview-extra-sent");
    const limBar = root.querySelector("#preview-limits-summary");
    const gridWrap = root.querySelector("#preview-grid-wrap");
    let previewRows = [];

    function highlightHeaderRow() {
      const target = Math.max(1, Number(hdrSpin.value) || 1);
      gridWrap.querySelectorAll("tbody tr").forEach((tr) => {
        const r = Number(tr.dataset.row);
        tr.classList.toggle("header-picked", r === target);
      });
    }

    async function loadPreview(sheetName) {
      limBar.textContent = "Reading worksheet preview…";
      gridWrap.innerHTML = "";
      try {
        const { meta } = await window.AcoEngine.exec({
          op: "preview_excel",
          sheet: sheetName || undefined,
          max_rows: 50,
          max_cols: 30
        }, bytes);
        previewRows = meta.rows || [];
        const suggested = Math.max(1, Number(meta.suggested_header_row) || 1);
        hdrSpin.value = String(suggested);

        const detected = meta.detected_limits || {};
        const detKeys = Array.isArray(detected) ? detected : Object.keys(detected);
        const limitCount = meta.detected_limits_count != null ? meta.detected_limits_count : detKeys.length;
        if (limitCount > 0) {
          const sample = Array.isArray(detected)
            ? detected.slice(0, 6).map((d) => {
                const nm = d.col || d.name || "";
                const parts = [];
                if (d.lsl != null) parts.push(`LSL:${formatNum(d.lsl)}`);
                if (d.nominal != null) parts.push(`Nom:${formatNum(d.nominal)}`);
                if (d.usl != null) parts.push(`USL:${formatNum(d.usl)}`);
                return `<span class="chip ok">${escapeHtml(nm)} ${escapeHtml(parts.join(" "))}</span>`;
              }).join(" ")
            : detKeys.slice(0, 6).map((k) => {
                const d = detected[k] || {};
                const parts = [];
                if (d.lsl != null) parts.push(`LSL:${formatNum(d.lsl)}`);
                if (d.nominal != null) parts.push(`Nom:${formatNum(d.nominal)}`);
                if (d.usl != null) parts.push(`USL:${formatNum(d.usl)}`);
                return `<span class="chip ok">${escapeHtml(k)} ${escapeHtml(parts.join(" "))}</span>`;
              }).join(" ");
          limBar.innerHTML =
            `<strong>Suggested Header Row: ${suggested}</strong> · ` +
            `<span class="chip accent">${limitCount} spec limit(s) detected</span> ${sample}`;
        } else {
          limBar.innerHTML =
            `<strong>Suggested Header Row: ${suggested}</strong> · ` +
            `<span class="muted">No USL/Nominal/LSL rows detected in first 10 rows below header.</span>`;
        }

        const maxCols = previewRows.reduce((m, r) => Math.max(m, r.length), 0);
        const thead = `<thead><tr><th class="num" style="width:48px;">Row</th>` +
          Array.from({ length: maxCols }, (_, i) => `<th>${excelColLetter(i)}</th>`).join("") +
          `</tr></thead>`;
        const tbody = `<tbody>` + previewRows.map((row, ri) => {
          const rNum = ri + 1;
          const rowText = (row || []).join(" ").toLowerCase();
          const isLimit = /\b(usl|lsl|nominal|target|upper limit|lower limit|spec high|spec low)\b/.test(rowText);
          const cells = Array.from({ length: maxCols }, (_, ci) => `<td>${escapeHtml(row[ci] ?? "")}</td>`).join("");
          return `<tr data-row="${rNum}" class="${rNum === suggested ? "header-picked" : (isLimit ? "limit-row" : "")}"><td class="num">${rNum}</td>${cells}</tr>`;
        }).join("") + `</tbody>`;
        gridWrap.innerHTML = `<table class="flat-table">${thead}${tbody}</table>`;

        gridWrap.querySelectorAll("tbody tr").forEach((tr) => {
          tr.onclick = () => {
            hdrSpin.value = tr.dataset.row;
            highlightHeaderRow();
          };
        });
      } catch (err) {
        limBar.innerHTML = `<span style="color:var(--fail-fg);">Preview error: ${escapeHtml(err.message)}</span>`;
      }
    }

    sheetSel.onchange = () => {
      currentSheet = sheetSel.value;
      loadPreview(currentSheet);
    };
    hdrSpin.oninput = highlightHeaderRow;

    const footerButtons = [
      { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() }
    ];
    if (sheetList.length > 1) {
      footerButtons.push({
        label: t("prev_load_all", "Load All Sheets"),
        role: "secondary",
        onClick: async (close) => {
          const hRow = Math.max(1, Number(hdrSpin.value) || 1);
          const autoClean = cleanChk.checked;
          const extra = extraIn.value.trim();
          state.autoClean = autoClean;
          state.extraSentinels = extra;
          if (refs.autoCleanChk) refs.autoCleanChk.checked = autoClean;
          if (refs.extraSentIn) refs.extraSentIn.value = extra;
          close();
          let last = null;
          for (const sh of sheetList) {
            last = await loadMeasurementExcelSheet(bytes, fileName, sh, hRow, autoClean, extra);
          }
          if (last) {
            toast(`Loaded ${sheetList.length} sheets from ${fileName}`);
            setStatus(`Loaded ${sheetList.length} sheets from ${fileName}`, "ok");
          }
        }
      });
    }
    footerButtons.push({
      id: "preview-btn-load",
      label: t("prev_load_btn", "Load Sheet"),
      primary: true,
      onClick: async (close) => {
        const hRow = Math.max(1, Number(hdrSpin.value) || 1);
        const autoClean = cleanChk.checked;
        const extra = extraIn.value.trim();
        state.autoClean = autoClean;
        state.extraSentinels = extra;
        if (refs.autoCleanChk) refs.autoCleanChk.checked = autoClean;
        if (refs.extraSentIn) refs.extraSentIn.value = extra;
        close();
        await loadMeasurementExcelSheet(bytes, fileName, currentSheet, hRow, autoClean, extra);
      }
    });

    openModal({
      title: `${t("prev_title", "Excel Header Preview")} — ${fileName}`,
      bodyEl: root,
      width: 960,
      footerButtons
    });

    await loadPreview(currentSheet);
  }

  async function loadMeasurementExcelSheet(bytes, fileName, sheet, headerRow, autoClean, extraSentinels) {
    try {
      const t0 = performance.now();
      const { meta } = await window.AcoEngine.exec({
        op: "load_excel",
        sheet: sheet || undefined,
        name: sheet ? `${fileName} [${sheet}]` : fileName,
        header_row: headerRow,
        auto_clean: Boolean(autoClean),
        extra_sentinels: extraSentinels || ""
      }, bytes);
      rawFileBytes = bytes;
      rawCurrentSheet = sheet || "";
      state.rawFileName = fileName;
      state.rawTableId = meta.table_id;
      state.rawSchema = meta.schema;
      state.rawCleanedCount = Number(meta.cleaned_count || 0);
      state.mlAddedCols = new Set();
      state.bmAddedCols = new Set();

      registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
      addBatchDataset({
        id: `${fileName}:${sheet || "0"}:${meta.table_id}`,
        name: fileName,
        sheet: sheet || "",
        table_id: meta.table_id,
        schema: meta.schema,
        cleaned_count: Number(meta.cleaned_count || 0),
        detected_limits_count: Number(meta.detected_limits_count || 0)
      });
      updateBadges();
      renderRightSummary();
      await refreshKeyDetection();
      const dt = (performance.now() - t0).toFixed(0);
      const msg = `Loaded ${fileName}${sheet ? " [" + sheet + "]" : ""}: ${meta.schema.row_count.toLocaleString()} rows, ${meta.detected_limits_count || 0} specs, ${meta.cleaned_count || 0} cleaned (${dt} ms)`;
      setStatus(msg, "ok");
      toast(msg);
      return meta;
    } catch (err) {
      setStatus(`Import failed: ${err.message}`, "error");
      toast(`Import failed: ${err.message}`, true);
      return null;
    }
  }

  async function handleMeasurementFiles(fileList) {
    const files = Array.from(fileList || []);
    for (const file of files) {
      try {
        const bytes = new Uint8Array(await file.arrayBuffer());
        if (isExcelName(file.name)) {
          const { meta: shMeta } = await window.AcoEngine.exec({ op: "list_sheets" }, bytes);
          const sheets = shMeta.sheets || [];
          rawFileBytes = bytes;
          rawFileSheets = sheets;
          state.rawFileName = file.name;
          updateBadges();
          await openExcelPreviewModal(bytes, file.name, sheets, sheets[0]);
        } else {
          const low = file.name.toLowerCase();
          const t0 = performance.now();
          const { meta } = await window.AcoEngine.exec({
            op: "load_csv",
            name: file.name,
            delimiter: low.endsWith(".tsv") ? "\t" : null,
            auto_clean: Boolean(state.autoClean),
            extra_sentinels: state.extraSentinels || ""
          }, bytes);
          state.rawFileName = file.name;
          state.rawTableId = meta.table_id;
          state.rawSchema = meta.schema;
          state.rawCleanedCount = Number(meta.cleaned_count || 0);
          registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
          addBatchDataset({
            id: `${file.name}:${meta.table_id}`,
            name: file.name,
            sheet: "",
            table_id: meta.table_id,
            schema: meta.schema,
            cleaned_count: Number(meta.cleaned_count || 0),
            detected_limits_count: Number(meta.detected_limits_count || 0)
          });
          updateBadges();
          renderRightSummary();
          await refreshKeyDetection();
          const msg = `Loaded ${file.name}: ${meta.schema.row_count.toLocaleString()} rows (${(performance.now() - t0).toFixed(0)} ms)`;
          setStatus(msg, "ok");
          toast(msg);
        }
      } catch (err) {
        setStatus(`Import failed: ${err.message}`, "error");
        toast(`Import failed: ${err.message}`, true);
      }
    }
  }

  async function handleMappingFile(file) {
    if (!file) return;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let meta;
      if (isExcelName(file.name)) {
        const { meta: shMeta } = await window.AcoEngine.exec({ op: "list_sheets" }, bytes);
        const sheet = (shMeta.sheets && shMeta.sheets[0]) || undefined;
        ({ meta } = await window.AcoEngine.exec({
          op: "load_excel",
          sheet,
          name: `ML:${file.name}`,
          header_row: 1,
          auto_clean: false,
          extra_sentinels: ""
        }, bytes));
      } else {
        ({ meta } = await window.AcoEngine.exec({
          op: "load_csv",
          name: `ML:${file.name}`,
          delimiter: file.name.toLowerCase().endsWith(".tsv") ? "\t" : null,
          auto_clean: false,
          extra_sentinels: ""
        }, bytes));
      }
      state.mlTableId = meta.table_id;
      state.mlSchema = meta.schema;
      state.mlFileName = file.name;
      updateBadges();
      renderMlColTags();
      await refreshKeyDetection();
      const msg = `Mapping List loaded: ${file.name} (${meta.schema.row_count.toLocaleString()} rows, ${meta.schema.col_count} cols)`;
      setStatus(msg, "ok");
      toast(msg);
    } catch (err) {
      toast(`Mapping List load error: ${err.message}`, true);
    }
  }

  async function runAutoMap() {
    if (!state.rawTableId && !state.activeTableId) {
      return toast(t("msg_load_raw_first", "Load a measurement dataset first."), true);
    }
    if (!state.mlTableId) {
      return toast(t("msg_load_ml_first", "Load a Mapping List workbook first."), true);
    }
    const rawId = state.rawTableId || state.activeTableId;
    const rawKey = stripDisplayPrefix(refs.rawKeySel.value || "");
    const mlKey = stripDisplayPrefix(refs.mlKeySel.value || "");
    if (!rawKey || !mlKey) {
      return toast(t("msg_pick_keys", "Select SN key columns for both Raw and Mapping List."), true);
    }
    try {
      const t0 = performance.now();
      const vendorOnly = refs.mlVendorChk.checked;
      const selectedCols = getEligibleMlCols();
      const { meta } = await window.AcoEngine.exec({
        op: "auto_map",
        raw_table_id: rawId,
        ml_table_id: state.mlTableId,
        raw_key: rawKey,
        ml_key: mlKey,
        fuzzy_enabled: refs.fuzzyChk.checked,
        fuzzy_threshold: Number(refs.fuzzyThr.value) || 85,
        dedup_mode: refs.dupModeSel.value || "Keep last + NG",
        vendor_only: vendorOnly,
        selected_cols: selectedCols
      });
      if (Array.isArray(meta.added_cols)) {
        meta.added_cols.forEach((c) => state.mlAddedCols.add(stripDisplayPrefix(c)));
      }
      registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
      renderRightSummary();
      refreshBmConfigCombo();
      const exact = meta.exact_count ?? meta.matched_exact ?? 0;
      const fuzzy = meta.fuzzy_count ?? meta.matched_fuzzy ?? 0;
      const matched = meta.matched_count ?? (exact + fuzzy);
      const unmatched = meta.unmatched_count ?? 0;
      const summary = `Mapped ${matched.toLocaleString()} units (exact: ${exact}, fuzzy: ${fuzzy}, unmatched: ${unmatched}) in ${(performance.now() - t0).toFixed(0)} ms`;
      if (refs.mlResultBox) refs.mlResultBox.textContent = summary;
      setStatus(summary, "ok");
      toast(summary);
    } catch (err) {
      setStatus(`Auto-Map failed: ${err.message}`, "error");
      toast(`Auto-Map failed: ${err.message}`, true);
    }
  }

  async function inspectBmSheet(sheet) {
    if (!state.bmBytes) return;
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "inspect_bm",
        sheet: sheet || undefined
      }, state.bmBytes);
      const info = meta.info || meta;
      state.bmInfo = info;
      state.bmSelectedSheet = info.sheet_name || sheet || "";
      if (Array.isArray(info.sheet_names) && info.sheet_names.length) {
        state.bmSheets = info.sheet_names;
        refs.bmSheetSel.innerHTML = state.bmSheets
          .map((s) => `<option value="${escapeHtml(s)}"${s === state.bmSelectedSheet ? " selected" : ""}>${escapeHtml(s)}</option>`)
          .join("");
      }
      const cfgCount = info.config_count ?? (info.config_names ? info.config_names.length : 0);
      const compCount = info.component_count ?? (info.components ? info.components.length : 0);
      const sampleCfg = (info.config_names || []).slice(0, 6).join(", ");
      const t1 = info.has_table1 ? "Table 1: Yes" : "Table 1: No";
      const t2 = info.has_table2 ? "Table 2: Yes" : (info.is_legacy ? "Legacy single-table" : "Table 2: No");
      refs.bmSummaryBox.innerHTML =
        `<div><strong>${escapeHtml(state.bmSelectedSheet)}</strong> — <span class="chip ok">${t1}</span> <span class="chip ok">${t2}</span></div>` +
        `<div style="margin-top:3px;">Configs: <strong>${cfgCount}</strong> · Components: <strong>${compCount}</strong>${sampleCfg ? ` · ${escapeHtml(sampleCfg)}` : ""}</div>` +
        (info.summary ? `<div class="muted" style="margin-top:2px;">${escapeHtml(info.summary)}</div>` : "");
    } catch (err) {
      refs.bmSummaryBox.innerHTML = `<span style="color:var(--fail-fg);">BM inspect error: ${escapeHtml(err.message)}</span>`;
    }
  }

  async function handleBmFile(file) {
    if (!file) return;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      state.bmBytes = bytes;
      state.bmFileName = file.name;
      const { meta: shMeta } = await window.AcoEngine.exec({ op: "list_sheets" }, bytes);
      state.bmSheets = shMeta.sheets || [];
      refs.bmSheetSel.innerHTML = state.bmSheets
        .map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`)
        .join("");
      updateBadges();
      await inspectBmSheet(state.bmSheets[0] || "");
      setStatus(`Build Matrix loaded: ${file.name}`, "ok");
    } catch (err) {
      toast(`Build Matrix load error: ${err.message}`, true);
    }
  }

  async function runMapBm() {
    if (!state.bmBytes) return toast(t("msg_load_bm_first", "Load a Build Matrix file first."), true);
    if (!state.activeTableId) return toast(t("msg_load_raw_first", "Load a measurement dataset first."), true);
    const configCol = stripDisplayPrefix(refs.bmConfigSel.value || "");
    if (!configCol) return toast(t("msg_pick_config", "Select a Config column for Build Matrix mapping."), true);
    try {
      const t0 = performance.now();
      const sheet = refs.bmSheetSel.value || state.bmSelectedSheet || undefined;
      const mode = refs.bmModeSel.value || "table2";
      const { meta: bmLoaded } = await window.AcoEngine.exec({
        op: "load_bm",
        sheet,
        mode,
        name: `BM:${state.bmFileName}`
      }, state.bmBytes);
      state.bmTableId = bmLoaded.table_id;

      const { meta } = await window.AcoEngine.exec({
        op: "map_bm",
        table_id: state.activeTableId,
        bm_table_id: bmLoaded.table_id,
        config_col: configCol
      });
      if (Array.isArray(meta.added_cols)) {
        meta.added_cols.forEach((c) => state.bmAddedCols.add(stripDisplayPrefix(c)));
      }
      registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
      renderRightSummary();
      const msg = `Mapped Build Matrix (${mode}) in ${(performance.now() - t0).toFixed(0)} ms`;
      setStatus(msg, "ok");
      toast(msg);
    } catch (err) {
      setStatus(`Build Matrix mapping failed: ${err.message}`, "error");
      toast(`Build Matrix mapping failed: ${err.message}`, true);
    }
  }

  function buildLauncherUI() {
    const view = $("view-home");
    if (!view) return;
    view.innerHTML = "";

    // File Source Bar
    const sourceBar = document.createElement("div");
    sourceBar.className = "launcher-source-bar";
    sourceBar.innerHTML =
      `<button type="button" class="btn" id="lnc-btn-raw">${icons.open(12)} <span data-i18n="lnc_open_raw">Open Measurements…</span></button>` +
      `<span class="file-badge" id="lnc-raw-badge">Measurement: not loaded</span>` +
      `<button type="button" class="btn btn-sm" id="lnc-btn-repreview" disabled data-i18n="lnc_preview_btn">Preview…</button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn" id="lnc-btn-ml">${icons.open(12)} <span data-i18n="lnc_open_ml">Open Mapping List…</span></button>` +
      `<span class="file-badge" id="lnc-ml-badge">Mapping List: optional</span>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn" id="lnc-btn-bm">${icons.open(12)} <span data-i18n="lnc_open_bm">Open Build Matrix…</span></button>` +
      `<span class="file-badge" id="lnc-bm-badge">Build Matrix: optional</span>` +
      `<span class="spacer"></span>` +
      `<button type="button" class="btn btn-sm" id="lnc-btn-reset">${icons.reset(12)} <span data-i18n="btn_reset">Reset</span></button>` +
      `<input type="file" id="lnc-ml-input" accept=".xlsx,.xlsm,.xlsb,.xls,.csv,.tsv" style="display:none">` +
      `<input type="file" id="lnc-bm-input" accept=".xlsx,.xlsm,.xlsb,.xls" style="display:none">`;
    view.appendChild(sourceBar);

    const grid = document.createElement("div");
    grid.className = "launcher-grid";

    const left = document.createElement("div");
    left.className = "launcher-left";

    // 1. Multi-File / Multi-Sheet Batch Drop Zone & Loaded Datasets
    const dropWrap = document.createElement("div");
    dropWrap.className = "col-flex";
    dropWrap.innerHTML =
      `<div id="lnc-drop-zone" class="launcher-drop">` +
      `<div style="font-weight:700;font-size:12.5px;" data-i18n="web_welcome_title">Drop Excel (.xlsx/.xlsm/.xlsb/.xls) or CSV/TSV here</div>` +
      `<div class="muted" style="font-size:11px;" data-i18n="web_welcome_desc">100% offline in your browser powered by Rust/WebAssembly. No Python, no server, no upload.</div>` +
      `<div class="row-flex" style="margin-top:4px;flex-wrap:wrap;justify-content:center;">` +
      `<button type="button" class="btn btn-primary" id="lnc-drop-open" data-i18n="web_open_file">Open File…</button>` +
      `<button type="button" class="btn" id="lnc-drop-demo50" data-i18n="web_demo_50k">Demo 50k</button>` +
      `<button type="button" class="btn" id="lnc-drop-demo200" data-i18n="web_demo_200k">Demo 200k</button>` +
      `</div></div>` +
      `<div style="font-size:11px;font-weight:700;color:var(--muted);margin-top:4px;" data-i18n="lnc_loaded_list">Loaded Datasets (independent specs per sheet)</div>` +
      `<div id="lnc-batch-list" class="batch-list"></div>`;
    left.appendChild(createDisclosureBox({
      title: t("lnc_sec_files", "1. Import Files & Batch Sheets"),
      titleKey: "lnc_sec_files",
      contentEl: dropWrap
    }));

    // 2. Pre-Mapping Error Cleaning Disclosure Box
    const cleanEl = document.createElement("div");
    cleanEl.className = "col-flex";
    cleanEl.innerHTML =
      `<div class="row-flex" style="justify-content:space-between;">` +
      `<label class="jmp-check"><input type="checkbox" id="chk-auto-clean" checked> <span data-i18n="lnc_auto_clean">Auto-scrub error & sentinel values on load</span></label>` +
      `<span class="chip" id="badge-cleaned-count">Cleaned: 0</span>` +
      `</div>` +
      `<div class="form-grid" style="grid-template-columns:125px 1fr;">` +
      `<label class="form-label" for="ed-extra-sentinels" data-i18n="lnc_extra_sent">Extra sentinels</label>` +
      `<input type="text" id="ed-extra-sentinels" class="ctrl" placeholder="e.g. -1, -999, ERR_PROBE">` +
      `</div>`;
    left.appendChild(createDisclosureBox({
      title: t("lnc_sec_clean", "2. Pre-Mapping Error Cleaning"),
      titleKey: "lnc_sec_clean",
      contentEl: cleanEl,
      headerExtra: createHelpBadge(
        "Scale-Guarded Sentinel Cleaning",
        "Always scrubs unmistakable probe codes (e.g. 99999, 123456789) and non-data strings. Scale-guarded codes (999, 9999) are scrubbed only when the column bounds/median < 100, preserving real high-magnitude measurements."
      )
    }));

    // 3. Unit Mapping List Card
    const mlEl = document.createElement("div");
    mlEl.className = "col-flex";
    mlEl.innerHTML =
      `<div class="form-grid" style="grid-template-columns:130px 1fr;">` +
      `<label class="form-label" data-i18n="lnc_raw_key">Raw SN Key</label>` +
      `<div class="row-flex"><input id="ed-raw-key-flt" class="ctrl" style="width:92px;" placeholder="Filter…"><select id="sel-raw-key" class="ctrl flex-1"></select></div>` +
      `<label class="form-label" data-i18n="lnc_ml_key">Mapping SN Key</label>` +
      `<div class="row-flex"><input id="ed-ml-key-flt" class="ctrl" style="width:92px;" placeholder="Filter…"><select id="sel-ml-key" class="ctrl flex-1"></select></div>` +
      `<label class="form-label" data-i18n="lnc_fuzzy">Matching Mode</label>` +
      `<div class="row-flex" style="flex-wrap:wrap;gap:8px;">` +
      `<label class="jmp-check"><input type="checkbox" id="chk-fuzzy-enabled" checked> <span data-i18n="lnc_fuzzy_chk">Exact + Fuzzy SN</span></label>` +
      `<input type="number" id="ed-fuzzy-threshold" class="ctrl tabular-nums" min="0" max="100" step="5" value="85" style="width:62px;" title="Fuzzy ratio threshold (0-100)">` +
      `<span class="muted" style="font-size:11px;">%</span>` +
      `</div>` +
      `<label class="form-label" for="sel-dup-mode" data-i18n="lnc_dup_mode">Duplicate SN</label>` +
      `<select id="sel-dup-mode" class="ctrl">` +
      `<option value="Keep last + NG" selected>Keep last + NG</option>` +
      `<option value="Keep last">Keep last</option>` +
      `<option value="Keep first">Keep first</option>` +
      `</select>` +
      `</div>` +
      `<div class="row-flex" style="margin-top:4px;">` +
      `<label class="jmp-check"><input type="checkbox" id="chk-ml-vendor-filter" checked> <span data-i18n="lnc_vendor_filter">Smart *vendor* filter</span></label>` +
      `<input type="text" id="ed-ml-col-search" class="ctrl flex-1" placeholder="Search mapping columns…">` +
      `</div>` +
      `<div id="ml-col-tags" class="ml-col-tags"></div>` +
      `<div class="row-flex">` +
      `<button type="button" class="btn btn-primary" id="btn-auto-map" data-i18n="lnc_auto_map_btn">Auto-Map Units</button>` +
      `<span id="ml-result-box" class="muted" style="font-size:11px;"></span>` +
      `</div>`;
    left.appendChild(createDisclosureBox({
      title: t("lnc_sec_ml", "3. Unit Mapping List"),
      titleKey: "lnc_sec_ml",
      contentEl: mlEl
    }));

    // 4. 2-Part Build Matrix Card
    const bmEl = document.createElement("div");
    bmEl.className = "col-flex";
    bmEl.innerHTML =
      `<div class="form-grid" style="grid-template-columns:130px 1fr;">` +
      `<label class="form-label" for="sel-bm-sheet" data-i18n="lnc_bm_sheet">BM Sheet</label>` +
      `<select id="sel-bm-sheet" class="ctrl"><option value="">(None)</option></select>` +
      `<label class="form-label" for="sel-bm-mode" data-i18n="lnc_bm_mode">BM Mode</label>` +
      `<select id="sel-bm-mode" class="ctrl">` +
      `<option value="table2" selected>Table 2 — Detailed BOM (Component -> Vendor)</option>` +
      `<option value="table1">Table 1 — Summary / Notes</option>` +
      `</select>` +
      `<label class="form-label" data-i18n="lnc_bm_cfg_col">Config Column</label>` +
      `<div class="row-flex"><input id="ed-bm-cfg-flt" class="ctrl" style="width:92px;" placeholder="Filter…"><select id="sel-bm-config" class="ctrl flex-1"></select></div>` +
      `</div>` +
      `<div id="bm-structure-summary" class="bm-summary-box">${escapeHtml(t("lnc_bm_empty", "Load a 2-Part Build Matrix (.xlsx) with merged cells to detect Table 1 & Table 2."))}</div>` +
      `<div class="row-flex">` +
      `<button type="button" class="btn btn-primary" id="btn-map-bm" data-i18n="lnc_map_bm_btn">Map Build Matrix</button>` +
      `</div>`;
    left.appendChild(createDisclosureBox({
      title: t("lnc_sec_bm", "4. 2-Part Build Matrix"),
      titleKey: "lnc_sec_bm",
      contentEl: bmEl
    }));

    // 5. Uniform Launch Bar
    const launchEl = document.createElement("div");
    launchEl.className = "launch-bar";
    launchEl.innerHTML =
      `<button type="button" class="btn btn-workspace" id="lnc-open-dt">${icons.table(14)} <span data-i18n="lnc_go_dt">Open JMP Data Table</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-gb">${icons.chart(14)} <span data-i18n="lnc_go_gb">Open Graph Builder</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-tab">${icons.tabulate(14)} <span data-i18n="lnc_go_tab">Open Tabulate</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-export-xlsx">${icons.export(14)} <span data-i18n="lnc_go_xlsx">Export Mapped Excel (.xlsx)</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-qg">${icons.el_line(14)} <span data-i18n="lnc_go_qg">Quick Graph</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-rpt">${icons.el_bar(14)} <span data-i18n="lnc_go_rpt">Summary Report</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-cpk">${icons.el_box(14)} <span data-i18n="web_tab_cpk">CPK</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-fa">${icons.el_points(14)} <span data-i18n="web_tab_fa">Swap Test</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-flat">${icons.el_heatmap(14)} <span data-i18n="web_tab_flat">Flatness</span></button>` +
      `<button type="button" class="btn btn-workspace" id="lnc-open-ts">${icons.el_fit(14)} <span data-i18n="web_tab_ts">TopSub</span></button>`;
    left.appendChild(createDisclosureBox({
      title: t("lnc_sec_launch", "5. Launch Workspace"),
      titleKey: "lnc_sec_launch",
      contentEl: launchEl
    }));

    // Right summary panel
    const right = document.createElement("div");
    right.className = "launcher-right";
    const summaryContent = document.createElement("div");
    summaryContent.id = "lnc-right-summary";
    right.appendChild(createDisclosureBox({
      title: t("lnc_sec_summary", "Dataset Overview & Spec Limits"),
      titleKey: "lnc_sec_summary",
      contentEl: summaryContent
    }));

    grid.appendChild(left);
    grid.appendChild(right);
    view.appendChild(grid);

    // Cache element refs
    refs = {
      rawBadge: view.querySelector("#lnc-raw-badge"),
      mlBadge: view.querySelector("#lnc-ml-badge"),
      bmBadge: view.querySelector("#lnc-bm-badge"),
      repreviewBtn: view.querySelector("#lnc-btn-repreview"),
      batchList: view.querySelector("#lnc-batch-list"),
      autoCleanChk: view.querySelector("#chk-auto-clean"),
      extraSentIn: view.querySelector("#ed-extra-sentinels"),
      cleanedBadge: view.querySelector("#badge-cleaned-count"),
      rawKeyFilter: view.querySelector("#ed-raw-key-flt"),
      rawKeySel: view.querySelector("#sel-raw-key"),
      mlKeyFilter: view.querySelector("#ed-ml-key-flt"),
      mlKeySel: view.querySelector("#sel-ml-key"),
      fuzzyChk: view.querySelector("#chk-fuzzy-enabled"),
      fuzzyThr: view.querySelector("#ed-fuzzy-threshold"),
      dupModeSel: view.querySelector("#sel-dup-mode"),
      mlVendorChk: view.querySelector("#chk-ml-vendor-filter"),
      mlColSearch: view.querySelector("#ed-ml-col-search"),
      mlColTags: view.querySelector("#ml-col-tags"),
      mlResultBox: view.querySelector("#ml-result-box"),
      bmSheetSel: view.querySelector("#sel-bm-sheet"),
      bmModeSel: view.querySelector("#sel-bm-mode"),
      bmConfigFilter: view.querySelector("#ed-bm-cfg-flt"),
      bmConfigSel: view.querySelector("#sel-bm-config"),
      bmSummaryBox: view.querySelector("#bm-structure-summary"),
      rightSummary: summaryContent
    };

    // Event bindings
    view.querySelector("#lnc-btn-raw").onclick = () => $("file-input").click();
    view.querySelector("#lnc-drop-open").onclick = () => $("file-input").click();
    view.querySelector("#lnc-drop-demo50").onclick = () => window.Aco.loadDemo(50000);
    view.querySelector("#lnc-drop-demo200").onclick = () => window.Aco.loadDemo(200000);
    refs.repreviewBtn.onclick = () => {
      if (rawFileBytes) openExcelPreviewModal(rawFileBytes, state.rawFileName, rawFileSheets, rawCurrentSheet);
    };

    const mlInput = view.querySelector("#lnc-ml-input");
    view.querySelector("#lnc-btn-ml").onclick = () => mlInput.click();
    mlInput.onchange = (e) => {
      if (e.target.files && e.target.files[0]) handleMappingFile(e.target.files[0]);
      e.target.value = "";
    };

    const bmInput = view.querySelector("#lnc-bm-input");
    view.querySelector("#lnc-btn-bm").onclick = () => bmInput.click();
    bmInput.onchange = (e) => {
      if (e.target.files && e.target.files[0]) handleBmFile(e.target.files[0]);
      e.target.value = "";
    };

    view.querySelector("#lnc-btn-reset").onclick = () => {
      state.tables = [];
      state.activeTableId = null;
      state.schema = null;
      state.batchDatasets = [];
      state.rawTableId = null;
      state.rawSchema = null;
      state.rawFileName = "";
      state.rawCleanedCount = 0;
      state.mlTableId = null;
      state.mlSchema = null;
      state.mlFileName = "";
      state.mlAddedCols = new Set();
      state.bmBytes = null;
      state.bmFileName = "";
      state.bmSheets = [];
      state.bmInfo = null;
      state.bmAddedCols = new Set();
      rawFileBytes = null;
      rawFileSheets = [];
      rawCurrentSheet = "";
      updateBadges();
      renderBatchList();
      renderMlColTags();
      renderRightSummary();
      refs.bmSheetSel.innerHTML = `<option value="">(None)</option>`;
      refs.bmSummaryBox.textContent = t("lnc_bm_empty", "Load a 2-Part Build Matrix (.xlsx) with merged cells to detect Table 1 & Table 2.");
      refs.mlResultBox.textContent = "";
      TableBus.emit({ type: "active-changed", tableId: null, schema: null });
      setStatus(t("status_ready", "Ready"), "info");
    };

    // Drop zone interactions
    const dz = view.querySelector("#lnc-drop-zone");
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("drag-over");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("drag-over"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      dz.classList.remove("drag-over");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        handleMeasurementFiles(e.dataTransfer.files);
      }
    });

    refs.autoCleanChk.onchange = () => { state.autoClean = refs.autoCleanChk.checked; };
    refs.extraSentIn.oninput = () => { state.extraSentinels = refs.extraSentIn.value; };
    refs.rawKeyFilter.oninput = () => {
      if (state.rawSchema) {
        populateFilterableSelect(refs.rawKeySel, state.rawSchema.columns.map((c) => c.name), refs.rawKeyFilter.value, "Raw");
      }
    };
    refs.mlKeyFilter.oninput = () => {
      if (state.mlSchema) {
        populateFilterableSelect(refs.mlKeySel, state.mlSchema.columns.map((c) => c.name), refs.mlKeyFilter.value, "ML");
      }
    };
    refs.mlVendorChk.onchange = renderMlColTags;
    refs.mlColSearch.oninput = renderMlColTags;
    view.querySelector("#btn-auto-map").onclick = runAutoMap;

    refs.bmSheetSel.onchange = () => inspectBmSheet(refs.bmSheetSel.value);
    refs.bmConfigFilter.oninput = refreshBmConfigCombo;
    view.querySelector("#btn-map-bm").onclick = runMapBm;

    view.querySelector("#lnc-open-dt").onclick = () => window.Aco.activateTab("data");
    view.querySelector("#lnc-open-gb").onclick = () => window.Aco.activateTab("graph");
    view.querySelector("#lnc-open-tab").onclick = () => window.Aco.activateTab("tabulate");
    view.querySelector("#lnc-export-xlsx").onclick = () => exportXlsx(false);
    view.querySelector("#lnc-open-qg").onclick = () => window.Aco.activateTab("quickgraph");
    view.querySelector("#lnc-open-rpt").onclick = () => window.Aco.activateTab("report");
    view.querySelector("#lnc-open-cpk").onclick = () => window.Aco.activateTab("cpk");
    view.querySelector("#lnc-open-fa").onclick = () => window.Aco.activateTab("fa");
    view.querySelector("#lnc-open-flat").onclick = () => window.Aco.activateTab("flatness");
    view.querySelector("#lnc-open-ts").onclick = () => window.Aco.activateTab("topsub");

    TableBus.on(() => {
      renderBatchList();
      renderRightSummary();
      refreshBmConfigCombo();
    });
    LanguageBus.on(() => {
      updateBadges();
      renderBatchList();
      renderMlColTags();
      renderRightSummary();
    });

    updateBadges();
    renderBatchList();
    renderMlColTags();
    renderRightSummary();
  }

  window.Aco.initLauncher = buildLauncherUI;
  window.Aco.handleMeasurementFiles = handleMeasurementFiles;
  window.Aco.openExcelPreviewModal = openExcelPreviewModal;
})();
