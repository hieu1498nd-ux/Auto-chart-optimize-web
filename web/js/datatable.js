/**
 * JMP Data Table Workspace:
 * - Left resizable sidebar: Columns (N) with clickable modeling-type SVG toggle, Rows summary, Info
 * - Top JMP toolbar: Multi-Stack, Spec Limits, Formula, Transforms dropdown, Clean, Dedup, Row states, Split View, Export
 * - Row filter bar: Column dropdown + search text + Fail Only checkbox
 * - 60 FPS virtualized flat grid (ZERO zebra striping) with OOS fail_cells highlight
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, escapeHtml, stripDisplayPrefix, getModelingType, formatNum,
    icons, openModal, createDisclosureBox, openDropdown,
    TableBus, toast, setStatus, registerTable, refreshActiveSchema,
    openStackDialog, openSpecLimitsDialog, exportCsv, exportXlsx
  } = window.Aco;

  const ROW_HEIGHT = 24;
  let vtableCacheStart = -1;
  let vtableCacheRows = [];
  let vtableCacheStates = [];
  let vtableCacheIndices = [];
  let vtableCacheFailCells = [];
  let totalFiltered = 0;
  let filterDebounceTimer = null;
  let dtRefs = {};

  function renderSidebar() {
    if (!dtRefs.colList) return;
    const s = state.schema;
    if (!s) {
      dtRefs.colsDisc.setTitle(`${t("dt_cols", "Columns")} (0)`);
      dtRefs.colList.innerHTML = "";
      dtRefs.infoBox.textContent = "—";
      ["all", "sel", "excl", "hid", "lbl"].forEach((k) => {
        if (dtRefs.rowCounts[k]) dtRefs.rowCounts[k].textContent = "0";
      });
      return;
    }

    const q = (dtRefs.colSearch.value || "").trim().toLowerCase();
    dtRefs.colsDisc.setTitle(`${t("dt_cols", "Columns")} (${s.col_count})`);
    dtRefs.colList.innerHTML = "";
    for (const c of s.columns) {
      const disp = stripDisplayPrefix(c.name);
      if (q && !c.name.toLowerCase().includes(q) && !disp.toLowerCase().includes(q)) continue;
      const mt = getModelingType(c);
      const item = document.createElement("div");
      item.className = "col-sidebar-item";
      item.dataset.col = c.name;
      item.innerHTML =
        `<button type="button" class="col-type-btn" title="Click to toggle Numeric/Character (${escapeHtml(mt)})">${icons.modelingTypeIcon(mt, 12)}</button>` +
        `<span class="col-name-txt" title="${escapeHtml(c.name)}">${escapeHtml(disp)}</span>` +
        (c.spec ? `<span class="col-spec-dot" title="Has Spec Limit"></span>` : "");

      // Click modeling-type SVG icon to toggle Numeric <-> Character via transform_col
      item.querySelector(".col-type-btn").onclick = async (e) => {
        e.stopPropagation();
        const targetType = c.dtype === "numeric" ? "Character" : "Numeric";
        try {
          await window.AcoEngine.exec({
            op: "transform_col",
            table_id: state.activeTableId,
            action: "convert_dtype",
            col: c.name,
            target_type: targetType
          });
          await refreshActiveSchema("schema-updated");
          const msg = `Converted '${disp}' -> ${targetType}`;
          setStatus(msg, "ok");
          toast(msg);
        } catch (err) {
          toast(err.message, true);
        }
      };
      item.onclick = () => {
        // Scroll horizontal grid to column
        const colIdx = s.columns.findIndex((x) => x.name === c.name);
        if (colIdx >= 0 && dtRefs.wrap) {
          dtRefs.wrap.scrollLeft = Math.max(0, colIdx * 124 - 80);
        }
      };
      dtRefs.colList.appendChild(item);
    }

    // Update filter column dropdown
    const prevFlt = state.dtSearchCol;
    dtRefs.filterCol.innerHTML = `<option value="">${escapeHtml(t("dt_all_cols", "All Columns"))}</option>` +
      s.columns.map((c) => `<option value="${escapeHtml(c.name)}"${c.name === prevFlt ? " selected" : ""}>${escapeHtml(stripDisplayPrefix(c.name))}</option>`).join("");

    // Rows summary
    dtRefs.rowCounts.all.textContent = (s.row_count || 0).toLocaleString();
    dtRefs.rowCounts.sel.textContent = (s.selected_count || 0).toLocaleString();
    dtRefs.rowCounts.excl.textContent = (s.excluded_count || 0).toLocaleString();
    dtRefs.rowCounts.hid.textContent = (s.hidden_count || 0).toLocaleString();
    dtRefs.rowCounts.lbl.textContent = (s.labeled_count || 0).toLocaleString();

    // Lineage info
    const lineage = [];
    if (s.root_id != null && s.root_id !== state.activeTableId) lineage.push(`root:${s.root_id}`);
    if (s.parent_id != null) lineage.push(`parent:${s.parent_id}`);
    lineage.push(`id:${state.activeTableId}`);
    dtRefs.infoBox.innerHTML =
      `<div><strong>${escapeHtml(s.name)}</strong></div>` +
      `<div class="muted" style="font-size:10.5px;">Stack: ${s.stack_depth || 0} · ${escapeHtml(lineage.join(" -> "))}</div>`;
  }

  async function refreshDataTable(resetScroll) {
    if (!dtRefs.wrap) return;
    if (!state.activeTableId || !state.schema) {
      dtRefs.empty.style.display = "flex";
      dtRefs.wrap.style.display = "none";
      renderSidebar();
      return;
    }
    dtRefs.empty.style.display = "none";
    dtRefs.wrap.style.display = "block";
    vtableCacheStart = -1;

    renderSidebar();

    const header = dtRefs.header;
    let hHtml = `<div class="vtable-cell rn">#</div>`;
    for (const c of state.schema.columns) {
      const mt = getModelingType(c);
      const disp = stripDisplayPrefix(c.name);
      const sp = c.spec;
      const specTxt = sp ? [
        sp.lsl != null ? `L:${formatNum(sp.lsl)}` : "",
        sp.usl != null ? `U:${formatNum(sp.usl)}` : ""
      ].filter(Boolean).join(" ") : "";
      hHtml +=
        `<div class="vtable-cell hdr-cell" title="${escapeHtml(disp)} (${escapeHtml(mt)})">` +
        `<div class="hdr-cell-top">${icons.modelingTypeIcon(mt, 11)}<span class="hdr-cell-name">${escapeHtml(disp)}</span></div>` +
        `<div class="spec-sub">${c.dtype === "numeric" ? "NUM" : "CAT"}${c.is_zero_copy ? " · ZC" : ""}${specTxt ? " · " + escapeHtml(specTxt) : ""}</div>` +
        `</div>`;
    }
    header.innerHTML = hHtml;
    const totalW = 68 + state.schema.columns.length * 124;
    header.style.minWidth = `${totalW}px`;
    dtRefs.spacer.style.minWidth = `${totalW}px`;

    if (resetScroll) dtRefs.wrap.scrollTop = 0;
    await renderVisibleRows();
  }

  async function renderVisibleRows() {
    if (!state.activeTableId || !state.schema || !dtRefs.wrap) return;
    const wrap = dtRefs.wrap;
    const firstRow = Math.max(0, Math.floor(wrap.scrollTop / ROW_HEIGHT) - 8);
    const needCount = Math.max(50, Math.ceil((wrap.clientHeight || 500) / ROW_HEIGHT) + 20);

    const cacheEnd = vtableCacheStart + vtableCacheRows.length;
    if (vtableCacheStart < 0 || firstRow < vtableCacheStart || firstRow + 30 > cacheEnd) {
      const { meta } = await window.AcoEngine.exec({
        op: "get_rows",
        table_id: state.activeTableId,
        start: firstRow,
        count: Math.max(needCount, 80),
        filters: state.filters.map((f) => f.kind === "range" ? { col: f.col, kind: "range", min: f.min, max: f.max } : { col: f.col, kind: "categorical", include: f.include || [] }),
        filter_combinator: state.filterCombinator || "AND",
        search_col: state.dtSearchCol || null,
        search_text: state.dtSearchText || "",
        fail_only: Boolean(state.dtFailOnly)
      });
      totalFiltered = meta.total_filtered || 0;
      vtableCacheStart = firstRow;
      vtableCacheRows = meta.rows || [];
      vtableCacheStates = meta.states || [];
      vtableCacheIndices = meta.row_indices || [];
      vtableCacheFailCells = meta.fail_cells || [];
    }

    dtRefs.spacer.style.height = `${Math.max(ROW_HEIGHT, totalFiltered * ROW_HEIGHT)}px`;
    dtRefs.rows.style.transform = `translateY(${vtableCacheStart * ROW_HEIGHT}px)`;

    const cols = state.schema.columns;
    const htmlParts = [];
    for (let i = 0; i < vtableCacheRows.length; i++) {
      const st = vtableCacheStates[i] || 0;
      const ri = vtableCacheIndices[i];
      const fails = vtableCacheFailCells[i] ? new Set(vtableCacheFailCells[i]) : null;
      const isSel = (st & 1) !== 0;
      const isExcl = (st & 2) !== 0;
      const isHid = (st & 4) !== 0;
      const isLbl = (st & 8) !== 0;
      const cls = [
        "vtable-grid-row",
        isSel ? "selected" : "",
        isExcl ? "excluded" : "",
        isHid ? "hidden-row" : ""
      ].filter(Boolean).join(" ");

      const flags =
        (isExcl ? `<span class="row-flag" title="Excluded">⊘</span>` : "") +
        (isHid ? `<span class="row-flag" title="Hidden" style="color:var(--muted);">◌</span>` : "") +
        (isLbl ? `<span class="row-flag" title="Labeled" style="color:var(--accent);">⚑</span>` : "");

      let rowHtml = `<div class="${cls}" data-ri="${ri}" data-row-idx="${i}"><div class="vtable-cell rn">${flags}<span>${ri + 1}</span></div>`;
      const cells = vtableCacheRows[i];
      for (let c = 0; c < cols.length; c++) {
        const isNum = cols[c].dtype === "numeric";
        const isFail = fails && fails.has(c);
        const cCls = "vtable-cell" + (isNum ? " num-cell" : "") + (isFail ? " fail-cell" : "");
        rowHtml += `<div class="${cCls}">${escapeHtml(cells[c] ?? "")}</div>`;
      }
      rowHtml += `</div>`;
      htmlParts.push(rowHtml);
    }
    dtRefs.rows.innerHTML = htmlParts.join("");
  }

  async function applyRowStateAction(action, indices) {
    if (!state.activeTableId) return;
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "update_row_state",
        table_id: state.activeTableId,
        action,
        indices: indices || []
      });
      await refreshActiveSchema("row-state-changed");
      if (meta.labeled_count != null && state.schema && state.schema.labeled_count !== meta.labeled_count) {
        state.schema.labeled_count = meta.labeled_count;
        renderSidebar();
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  // ---------------- Modals: Clean, Dedup, Formula & Transforms ----------------
  function showCleanModal() {
    if (!state.schema) return toast(t("msg_load_first", "Load a dataset first."), true);
    const body = document.createElement("div");
    body.className = "col-flex";
    body.innerHTML =
      `<p class="muted" style="margin:0;">Replaces unmistakable probe sentinels (99999, 123456789), scale-guarded codes (999/9999 when bounds/median &lt; 100), Inf, and error tokens with missing (NaN) without dropping rows.</p>` +
      `<div class="form-grid"><label class="form-label">Custom Sentinels</label><input id="m-extra-sent" class="ctrl" value="${escapeHtml(state.extraSentinels)}" placeholder="e.g. -1, -999, ERR_PROBE"></div>`;
    openModal({
      title: t("web_clean", "Clean Error & Sentinel Values"),
      bodyEl: body,
      width: 500,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_apply", "Clean Now"),
          primary: true,
          onClick: async (c) => {
            const extra = body.querySelector("#m-extra-sent").value;
            c();
            const t0 = performance.now();
            const { meta } = await window.AcoEngine.exec({
              op: "clean_sentinels", table_id: state.activeTableId, extra_sentinels: extra
            });
            state.schema = meta.schema;
            state.rawCleanedCount += Number(meta.total_cleaned || 0);
            TableBus.emit({ type: "schema-updated", tableId: state.activeTableId, schema: meta.schema });
            const msg = `Cleaned ${meta.total_cleaned.toLocaleString()} sentinel cell(s) in ${(performance.now() - t0).toFixed(1)} ms`;
            setStatus(msg, "ok");
            toast(msg);
          }
        }
      ]
    });
  }

  function showDedupModal() {
    if (!state.schema) return toast(t("msg_load_first", "Load a dataset first."), true);
    const cols = state.schema.columns.map((c) => c.name);
    const defKey = cols.find((n) => /sn|serial/i.test(n)) || cols[0];
    const body = document.createElement("div");
    body.className = "col-flex";
    body.innerHTML =
      `<div class="form-grid">` +
      `<label class="form-label">Unit Key Column</label>` +
      `<select id="m-dedup-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}"${c === defKey ? " selected" : ""}>${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
      `<label class="form-label">Duplicate Handling</label>` +
      `<select id="m-dedup-mode" class="ctrl"><option value="Keep last + NG" selected>Keep last + NG</option><option value="Keep last">Keep last</option><option value="Keep first">Keep first</option></select>` +
      `</div>` +
      `<p class="muted" style="margin:0;font-size:11px;">Blank keys are retained as independent rows. Comparison normalizes case, punctuation, and trailing .0.</p>`;
    openModal({
      title: t("web_dedup", "Deduplicate Repeated Units (SN)"),
      bodyEl: body,
      width: 500,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_apply", "Deduplicate"),
          primary: true,
          onClick: async (c) => {
            const key_col = body.querySelector("#m-dedup-col").value;
            const mode = body.querySelector("#m-dedup-mode").value;
            c();
            const { meta } = await window.AcoEngine.exec({
              op: "deduplicate", table_id: state.activeTableId, key_col, mode
            });
            registerTable(meta.table_id, meta.schema, { activate: true });
            const msg = `Kept ${meta.kept_rows.toLocaleString()} / ${meta.original_rows.toLocaleString()} rows (removed ${meta.removed_rows.toLocaleString()})`;
            setStatus(msg, "ok");
            toast(msg);
          }
        }
      ]
    });
  }

  function showFormulaModal() {
    if (!state.schema) return toast(t("msg_load_first", "Load a dataset first."), true);
    const cols = state.schema.columns.map((c) => c.name);
    const body = document.createElement("div");
    body.className = "col-flex";
    body.innerHTML =
      `<div class="form-grid">` +
      `<label class="form-label">New Column Name</label><input id="fm-name" class="ctrl" value="Formula_1">` +
      `<label class="form-label">Expression</label><textarea id="fm-expr" class="ctrl mono" rows="3" placeholder='e.g. col("Dim_A") * 2 + 1 or Dim_A * 2 + 1'></textarea>` +
      `</div>` +
      `<div class="muted" style="font-size:11px;">Click a column or function chip to insert:</div>` +
      `<div class="formula-chips" id="fm-col-chips">${cols.map((c) => `<button type="button" class="btn btn-sm" data-ins='col("${escapeHtml(c)}")'>${escapeHtml(stripDisplayPrefix(c))}</button>`).join("")}</div>` +
      `<div class="formula-chips">${["log(", "sqrt(", "abs(", "where(", "zscore(", "rank(", "round(", "fillna("].map((fn) => `<button type="button" class="btn btn-sm mono" data-ins="${fn}">${fn})</button>`).join("")}</div>`;

    const exprEl = body.querySelector("#fm-expr");
    body.querySelectorAll("[data-ins]").forEach((btn) => {
      btn.onclick = () => {
        const txt = btn.getAttribute("data-ins");
        exprEl.value += (exprEl.value && !exprEl.value.endsWith(" ") ? " " : "") + txt;
        exprEl.focus();
      };
    });

    openModal({
      title: t("dt_formula", "New Formula Column"),
      bodyEl: body,
      width: 600,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          id: "fm-btn-ok",
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (c) => {
            const col_name = body.querySelector("#fm-name").value.trim() || "Formula_1";
            const expr = exprEl.value.trim();
            if (!expr) return toast("Enter a formula expression.", true);
            try {
              const { meta } = await window.AcoEngine.exec({
                op: "eval_formula",
                table_id: state.activeTableId,
                col_name,
                name: col_name,
                expr,
                formula: expr
              });
              c();
              if (meta.schema) {
                state.schema = meta.schema;
                TableBus.emit({ type: "schema-updated", tableId: state.activeTableId, schema: meta.schema });
              } else {
                await refreshActiveSchema("schema-updated");
              }
              setStatus(`Created formula column '${col_name}'`, "ok");
              toast(`Created formula column '${col_name}'`);
            } catch (err) {
              toast(`Formula error: ${err.message}`, true);
            }
          }
        }
      ]
    });
  }

  function showBinModal() {
    if (!state.schema) return;
    const nums = state.schema.columns.filter((c) => c.dtype === "numeric").map((c) => c.name);
    if (!nums.length) return toast("No numeric columns available.", true);
    const body = document.createElement("div");
    body.className = "form-grid";
    body.innerHTML =
      `<label class="form-label">Column</label><select id="bin-col" class="ctrl">${nums.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
      `<label class="form-label">Method</label><select id="bin-method" class="ctrl"><option value="equal_width">Equal Width</option><option value="quantile">Quantile</option></select>` +
      `<label class="form-label">Bins</label><input id="bin-count" type="number" min="2" max="100" value="5" class="ctrl tabular-nums">` +
      `<label class="form-label">Output Name</label><input id="bin-out" class="ctrl" placeholder="Auto">`;
    openModal({
      title: "Make Binning Column",
      bodyEl: body,
      width: 480,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (c) => {
            const col = body.querySelector("#bin-col").value;
            const method = body.querySelector("#bin-method").value;
            const bins = Math.max(2, Number(body.querySelector("#bin-count").value) || 5);
            const new_col = body.querySelector("#bin-out").value.trim() || `${stripDisplayPrefix(col)}_Bin`;
            try {
              await window.AcoEngine.exec({
                op: "transform_col", table_id: state.activeTableId, action: "bin",
                col, method, bins, new_col
              });
              c();
              await refreshActiveSchema("schema-updated");
              toast(`Created binned column '${new_col}'`);
            } catch (err) {
              toast(err.message, true);
            }
          }
        }
      ]
    });
  }

  function showStandardizeModal() {
    if (!state.schema) return;
    const nums = state.schema.columns.filter((c) => c.dtype === "numeric").map((c) => c.name);
    if (!nums.length) return toast("No numeric columns available.", true);
    const body = document.createElement("div");
    body.className = "form-grid";
    body.innerHTML =
      `<label class="form-label">Column</label><select id="std-col" class="ctrl">${nums.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
      `<label class="form-label">Output Name</label><input id="std-out" class="ctrl" placeholder="Auto (col_Z)">`;
    openModal({
      title: "Standardize Column (Z-Score)",
      bodyEl: body,
      width: 460,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (c) => {
            const col = body.querySelector("#std-col").value;
            const new_col = body.querySelector("#std-out").value.trim() || `${stripDisplayPrefix(col)}_Z`;
            try {
              await window.AcoEngine.exec({
                op: "transform_col", table_id: state.activeTableId, action: "standardize", col, new_col
              });
              c();
              await refreshActiveSchema("schema-updated");
              toast(`Created standardized column '${new_col}'`);
            } catch (err) {
              toast(err.message, true);
            }
          }
        }
      ]
    });
  }

  function showSelectWhereModal() {
    if (!state.schema) return;
    const cols = state.schema.columns.map((c) => c.name);
    const body = document.createElement("div");
    body.className = "form-grid";
    body.innerHTML =
      `<label class="form-label">Column</label><select id="sw-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
      `<label class="form-label">Operator</label><select id="sw-op" class="ctrl"><option value="==">==</option><option value="!=">!=</option><option value=">">&gt;</option><option value=">=">&gt;=</option><option value="<">&lt;</option><option value="<=">&lt;=</option><option value="contains">contains</option></select>` +
      `<label class="form-label">Value</label><input id="sw-val" class="ctrl" placeholder="Value">` +
      `<label class="form-label">Mode</label><select id="sw-mode" class="ctrl"><option value="replace">Replace Selection</option><option value="add">Add to Selection</option><option value="subtract">Subtract from Selection</option></select>`;
    openModal({
      title: "Select Where",
      bodyEl: body,
      width: 480,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (c) => {
            const col = body.querySelector("#sw-col").value;
            const op = body.querySelector("#sw-op").value;
            const value = body.querySelector("#sw-val").value;
            const mode = body.querySelector("#sw-mode").value;
            try {
              const { meta } = await window.AcoEngine.exec({
                op: "select_where", table_id: state.activeTableId, col, operator: op, cmp: op, value, mode
              });
              c();
              await refreshActiveSchema("selection-changed");
              toast(`Matched ${meta.matched_count ?? meta.selected_count ?? 0} rows`);
            } catch (err) {
              toast(err.message, true);
            }
          }
        }
      ]
    });
  }

  function showTableOpModal(kind) {
    if (!state.schema) return;
    const cols = state.schema.columns.map((c) => c.name);
    const otherTables = state.tables.filter((tb) => tb.id !== state.activeTableId);
    const body = document.createElement("div");
    body.className = "form-grid";
    let title = kind;

    if (kind === "subset") {
      title = "Subset Table";
      body.innerHTML =
        `<label class="form-label">Rows</label><select id="to-scope" class="ctrl"><option value="selected">Selected Rows</option><option value="active">Active (Non-Excluded) Rows</option></select>` +
        `<label class="form-label">Output Name</label><input id="to-name" class="ctrl" value="${escapeHtml(state.schema.name)} (Subset)">`;
    } else if (kind === "sort") {
      title = "Sort Table";
      body.innerHTML =
        `<label class="form-label">Sort Column</label><select id="to-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
        `<label class="form-label">Order</label><select id="to-desc" class="ctrl"><option value="0">Ascending</option><option value="1">Descending</option></select>`;
    } else if (kind === "join" || kind === "concat") {
      title = kind === "join" ? "Join Table" : "Concatenate Tables";
      const opts = otherTables.length
        ? otherTables.map((tb) => `<option value="${tb.id}">${escapeHtml(tb.name)} (${tb.row_count.toLocaleString()})</option>`).join("")
        : `<option value="${state.activeTableId}">${escapeHtml(state.schema.name)} (self)</option>`;
      body.innerHTML =
        `<label class="form-label">Secondary Table</label><select id="to-other" class="ctrl">${opts}</select>` +
        (kind === "join"
          ? `<label class="form-label">Join Key</label><select id="to-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>`
          : ``);
    } else if (kind === "split") {
      title = "Split Table (Long -> Wide)";
      body.innerHTML =
        `<label class="form-label">Split By (Label)</label><select id="to-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
        `<label class="form-label">Values (Data)</label><select id="to-val-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
        `<label class="form-label">Group ID Column</label><select id="to-grp-col" class="ctrl"><option value="">(Row Index)</option>${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>`;
    } else if (kind === "transpose") {
      title = "Transpose Table";
      body.innerHTML =
        `<label class="form-label">Label Column</label><select id="to-col" class="ctrl"><option value="">(Row Index)</option>${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>`;
    } else if (kind === "summary") {
      title = "Summary Table";
      body.innerHTML =
        `<label class="form-label">Group By</label><select id="to-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>` +
        `<label class="form-label">Value Column</label><select id="to-val-col" class="ctrl">${cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(stripDisplayPrefix(c))}</option>`).join("")}</select>`;
    }

    openModal({
      title,
      bodyEl: body,
      width: 480,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (c) => c() },
        {
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (c) => {
            const payload = { op: "table_op", action: kind, kind, table_id: state.activeTableId };
            const q = (id) => body.querySelector(id);
            if (q("#to-scope")) payload.selected_only = q("#to-scope").value === "selected";
            if (q("#to-name")) payload.output_name = q("#to-name").value.trim();
            if (q("#to-col")) {
              const v = q("#to-col").value;
              payload.col = v;
              payload.key_col = v;
              payload.split_col = v;
              payload.group_cols = v ? [v] : [];
              payload.label_col = v || null;
            }
            if (q("#to-desc")) payload.descending = q("#to-desc").value === "1";
            if (q("#to-other")) payload.other_table_id = Number(q("#to-other").value);
            if (q("#to-val-col")) {
              payload.value_col = q("#to-val-col").value;
              payload.data_col = q("#to-val-col").value;
            }
            if (q("#to-grp-col")) {
              payload.id_col = q("#to-grp-col").value || null;
            }
            try {
              const { meta } = await window.AcoEngine.exec(payload);
              c();
              if (meta.table_id && meta.schema) {
                registerTable(meta.table_id, meta.schema, { activate: true });
                toast(`${title} created: ${meta.schema.row_count.toLocaleString()} rows`);
              } else {
                await refreshActiveSchema("schema-updated");
              }
            } catch (err) {
              toast(err.message, true);
            }
          }
        }
      ]
    });
  }

  function buildDataTableUI() {
    const view = $("view-data");
    if (!view) return;
    view.innerHTML = "";

    // Top JMP Data Table Toolbar
    const tb = document.createElement("div");
    tb.className = "toolbar";
    tb.innerHTML =
      `<button type="button" class="btn btn-primary" id="btn-stack">${icons.stack(12)} <span data-i18n="web_stack">Multi-Stack…</span></button>` +
      `<button type="button" class="btn" id="btn-specs">${icons.spec(12)} <span data-i18n="web_specs">Spec Limits…</span></button>` +
      `<button type="button" class="btn" id="btn-formula">${icons.formula(12)} <span data-i18n="dt_formula">Formula…</span></button>` +
      `<button type="button" class="btn" id="btn-transforms"><span data-i18n="dt_transforms">Transforms</span> ${icons.caret(10)}</button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn" id="btn-clean">${icons.clean(12)} <span data-i18n="web_clean">Clean</span></button>` +
      `<button type="button" class="btn" id="btn-dedup">${icons.dedup(12)} <span data-i18n="web_dedup">Dedup SN</span></button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm" id="btn-exclude-sel" title="Exclude Selected">${icons.exclude(12)} <span data-i18n="dt_exclude">Exclude</span></button>` +
      `<button type="button" class="btn btn-sm" id="btn-hide-sel" title="Hide Selected">${icons.hide(12)} <span data-i18n="dt_hide">Hide</span></button>` +
      `<button type="button" class="btn btn-sm" id="btn-label-sel" title="Label Selected">${icons.label(12)} <span data-i18n="dt_label">Label</span></button>` +
      `<button type="button" class="btn btn-sm" id="btn-clear-states" title="Reset Row States">${icons.reset(12)} <span data-i18n="dt_reset">Reset</span></button>` +
      `<span class="toolbar-sep"></span>` +
      `<button type="button" class="btn btn-sm" id="btn-dt-split">${icons.split(12)} <span data-i18n="dt_split">Split View</span></button>` +
      `<button type="button" class="btn btn-sm" id="btn-export-xlsx-dt" data-i18n="web_export_xlsx">Export XLSX</button>` +
      `<button type="button" class="btn btn-sm" id="btn-export-csv-dt" data-i18n="web_export_csv">Export CSV</button>`;
    view.appendChild(tb);

    // Body: Left Resizable Sidebar + Right Grid Area
    const body = document.createElement("div");
    body.className = "dt-body";

    const sidebar = document.createElement("aside");
    sidebar.className = "dt-sidebar";
    sidebar.id = "dt-sidebar";

    const infoContent = document.createElement("div");
    infoContent.style.fontSize = "11px";
    infoContent.textContent = "—";
    sidebar.appendChild(createDisclosureBox({
      title: t("dt_info", "Table"),
      titleKey: "dt_info",
      contentEl: infoContent
    }));

    const colsContent = document.createElement("div");
    colsContent.className = "col-flex flex-1";
    colsContent.style.minHeight = "0";
    colsContent.innerHTML =
      `<input type="text" class="ctrl" id="dt-col-search" placeholder="Search columns…">` +
      `<div class="col-sidebar-list" id="dt-col-list"></div>`;
    const colsDisc = createDisclosureBox({
      title: `${t("dt_cols", "Columns")} (0)`,
      className: "dt-cols-disc",
      contentEl: colsContent
    });
    sidebar.appendChild(colsDisc);

    const rowsContent = document.createElement("div");
    rowsContent.className = "col-flex";
    rowsContent.innerHTML =
      `<div class="rows-summary-list">` +
      `<div class="rows-summary-row"><span>All</span><strong id="rc-all">0</strong></div>` +
      `<div class="rows-summary-row"><span>Selected</span><strong id="rc-sel">0</strong></div>` +
      `<div class="rows-summary-row"><span>Excluded</span><strong id="rc-excl">0</strong></div>` +
      `<div class="rows-summary-row"><span>Hidden</span><strong id="rc-hid">0</strong></div>` +
      `<div class="rows-summary-row"><span>Labeled</span><strong id="rc-lbl">0</strong></div>` +
      `</div>` +
      `<div class="row-flex" style="flex-wrap:wrap;margin-top:4px;">` +
      `<button type="button" class="btn btn-sm" id="rc-btn-clear">Clear</button>` +
      `<button type="button" class="btn btn-sm" id="rc-btn-inv">Invert</button>` +
      `<button type="button" class="btn btn-sm" id="rc-btn-reset">Reset All</button>` +
      `</div>`;
    sidebar.appendChild(createDisclosureBox({
      title: t("dt_rows", "Rows"),
      titleKey: "dt_rows",
      contentEl: rowsContent
    }));

    const resizer = document.createElement("div");
    resizer.className = "dt-resizer";
    resizer.title = "Drag to resize sidebar";

    const main = document.createElement("div");
    main.className = "dt-main";

    // Filter Bar
    const filterBar = document.createElement("div");
    filterBar.className = "dt-filter-bar";
    filterBar.innerHTML =
      `<span class="muted" style="font-size:11px;font-weight:600;" data-i18n="dt_filter">Filter:</span>` +
      `<select id="dt-filter-col" class="ctrl" style="max-width:165px;"><option value="">All Columns</option></select>` +
      `<input type="text" id="dt-filter-text" class="ctrl flex-1" placeholder="Contains text / value…">` +
      `<label class="jmp-check"><input type="checkbox" id="dt-fail-only"> <span data-i18n="dt_fail_only">Fail Only</span></label>` +
      `<button type="button" class="btn btn-sm" id="dt-filter-clear" data-i18n="btn_clear">Clear</button>`;
    main.appendChild(filterBar);

    const empty = document.createElement("div");
    empty.id = "empty-welcome";
    empty.className = "col-flex";
    empty.style.cssText = "flex:1;align-items:center;justify-content:center;gap:8px;color:var(--muted);";
    empty.innerHTML =
      `<div style="font-size:13px;font-weight:600;">${escapeHtml(t("dt_empty", "No table loaded yet."))}</div>` +
      `<div class="row-flex"><button type="button" class="btn btn-primary" id="dt-empty-open">${escapeHtml(t("web_open_file", "Open File…"))}</button>` +
      `<button type="button" class="btn" id="dt-empty-demo">${escapeHtml(t("web_demo_50k", "Demo 50k"))}</button></div>`;
    main.appendChild(empty);

    const wrap = document.createElement("div");
    wrap.id = "vtable-wrap";
    wrap.className = "vtable-wrap";
    wrap.style.display = "none";
    wrap.innerHTML =
      `<div id="vtable-header" class="vtable-header-row"></div>` +
      `<div id="vtable-spacer" class="vtable-spacer"><div id="vtable-rows" class="vtable-rows-layer"></div></div>`;
    main.appendChild(wrap);

    body.appendChild(sidebar);
    body.appendChild(resizer);
    body.appendChild(main);
    view.appendChild(body);

    dtRefs = {
      sidebar,
      colsDisc,
      infoBox: infoContent,
      colSearch: colsContent.querySelector("#dt-col-search"),
      colList: colsContent.querySelector("#dt-col-list"),
      rowCounts: {
        all: rowsContent.querySelector("#rc-all"),
        sel: rowsContent.querySelector("#rc-sel"),
        excl: rowsContent.querySelector("#rc-excl"),
        hid: rowsContent.querySelector("#rc-hid"),
        lbl: rowsContent.querySelector("#rc-lbl")
      },
      filterCol: filterBar.querySelector("#dt-filter-col"),
      filterText: filterBar.querySelector("#dt-filter-text"),
      failOnly: filterBar.querySelector("#dt-fail-only"),
      empty,
      wrap,
      header: wrap.querySelector("#vtable-header"),
      spacer: wrap.querySelector("#vtable-spacer"),
      rows: wrap.querySelector("#vtable-rows")
    };

    // Resizable sidebar drag
    resizer.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const startX = e.clientX;
      const startW = sidebar.getBoundingClientRect().width;
      const onMove = (me) => {
        const w = Math.max(170, Math.min(440, startW + (me.clientX - startX)));
        sidebar.style.setProperty("--dt-sidebar-w", `${w}px`);
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    // Toolbar actions
    tb.querySelector("#btn-stack").onclick = openStackDialog;
    tb.querySelector("#btn-specs").onclick = openSpecLimitsDialog;
    tb.querySelector("#btn-formula").onclick = showFormulaModal;
    tb.querySelector("#btn-clean").onclick = showCleanModal;
    tb.querySelector("#btn-dedup").onclick = showDedupModal;
    tb.querySelector("#btn-exclude-sel").onclick = () => applyRowStateAction("exclude_selected");
    tb.querySelector("#btn-hide-sel").onclick = () => applyRowStateAction("hide_selected");
    tb.querySelector("#btn-label-sel").onclick = () => applyRowStateAction("label_selected");
    tb.querySelector("#btn-clear-states").onclick = () => applyRowStateAction("reset_all");
    tb.querySelector("#btn-dt-split").onclick = () => window.Aco.toggleSplitView();
    tb.querySelector("#btn-export-xlsx-dt").onclick = () => exportXlsx(false);
    tb.querySelector("#btn-export-csv-dt").onclick = exportCsv;

    tb.querySelector("#btn-transforms").onclick = (e) => {
      openDropdown(e.currentTarget, [
        { label: "Binning Column…", onClick: showBinModal },
        { label: "Standardize (Z-Score)…", onClick: showStandardizeModal },
        { sep: true },
        { label: "Select Where…", onClick: showSelectWhereModal },
        { label: "Invert Selection", onClick: () => applyRowStateAction("invert_selection") },
        { sep: true },
        { label: "Subset…", onClick: () => showTableOpModal("subset") },
        { label: "Sort…", onClick: () => showTableOpModal("sort") },
        { label: "Join…", onClick: () => showTableOpModal("join") },
        { label: "Concatenate…", onClick: () => showTableOpModal("concat") },
        { label: "Split (Long -> Wide)…", onClick: () => showTableOpModal("split") },
        { label: "Transpose…", onClick: () => showTableOpModal("transpose") },
        { label: "Summary…", onClick: () => showTableOpModal("summary") }
      ]);
    };

    rowsContent.querySelector("#rc-btn-clear").onclick = () => applyRowStateAction("clear_selection");
    rowsContent.querySelector("#rc-btn-inv").onclick = () => applyRowStateAction("invert_selection");
    rowsContent.querySelector("#rc-btn-reset").onclick = () => applyRowStateAction("reset_all");

    empty.querySelector("#dt-empty-open").onclick = () => $("file-input").click();
    empty.querySelector("#dt-empty-demo").onclick = () => window.Aco.loadDemo(50000);

    // Column search & Row filters
    dtRefs.colSearch.oninput = renderSidebar;
    const triggerFilter = () => {
      state.dtSearchCol = dtRefs.filterCol.value;
      state.dtSearchText = dtRefs.filterText.value;
      state.dtFailOnly = dtRefs.failOnly.checked;
      refreshDataTable(true);
    };
    dtRefs.filterCol.onchange = triggerFilter;
    dtRefs.failOnly.onchange = triggerFilter;
    dtRefs.filterText.oninput = () => {
      clearTimeout(filterDebounceTimer);
      filterDebounceTimer = setTimeout(triggerFilter, 150);
    };
    filterBar.querySelector("#dt-filter-clear").onclick = () => {
      dtRefs.filterCol.value = "";
      dtRefs.filterText.value = "";
      dtRefs.failOnly.checked = false;
      triggerFilter();
    };

    // Virtual table scroll & row select (clicking row-num OR clicking any cell selects row!)
    wrap.addEventListener("scroll", () => requestAnimationFrame(renderVisibleRows));
    dtRefs.rows.addEventListener("click", async (e) => {
      const rowEl = e.target.closest(".vtable-grid-row");
      if (!rowEl || !state.activeTableId) return;
      const ri = Number(rowEl.getAttribute("data-ri"));
      const action = (e.shiftKey || e.metaKey || e.ctrlKey) ? "select_add" : "select_replace";
      await applyRowStateAction(action, [ri]);
    });

    TableBus.on(() => refreshDataTable(false));
  }

  window.Aco.initDataTable = buildDataTableUI;
  window.Aco.refreshDataTable = refreshDataTable;
})();
