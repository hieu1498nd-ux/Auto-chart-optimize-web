/**
 * Pixel-perfect JMPStackDialog clone (AGENTS.md Multi-Stack Invariants).
 * Strictly defaults Non-stacked columns to `Keep All` regardless of `stack_depth`.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, t, escapeHtml, stripDisplayPrefix, getModelingType,
    icons, openModal, toast, setStatus, registerTable
  } = window.Aco;

  function nextUniqueName(base, usedSet) {
    if (!usedSet.has(base)) return base;
    let idx = 2;
    while (usedSet.has(`${base} ${idx}`)) idx += 1;
    return `${base} ${idx}`;
  }

  function openStackDialog() {
    if (!state.activeTableId || !state.schema) {
      toast(t("msg_load_first", "Load a dataset first."), true);
      return;
    }

    const schema = state.schema;
    const allCols = schema.columns.map((c) => ({
      name: c.name,
      display: stripDisplayPrefix(c.name),
      dtype: c.dtype,
      modeling_type: getModelingType(c)
    }));
    const colMap = new Map(allCols.map((c) => [c.name, c]));
    const existingSet = new Set(allCols.map((c) => c.name));

    let sourcePicked = new Set();
    let stackCols = [];
    let stackPicked = new Set();
    let nonStackedSaved = null; // Set<string> | null
    let nonStackedMode = "keep_all"; // HARD default regardless of schema.stack_depth!

    const root = document.createElement("div");
    root.className = "col-flex";

    const hint = document.createElement("div");
    hint.className = "muted";
    hint.style.fontSize = "11.5px";
    hint.innerHTML =
      `${escapeHtml(t("stk_hint", "Stack wide columns into long (Label, Data) format using zero-copy 1-hop views."))} ` +
      `<span class="chip">${escapeHtml(t("stk_depth_lbl", "Stack Depth"))}: ${schema.stack_depth || 0}</span>`;
    root.appendChild(hint);

    // Dual-pane layout
    const panes = document.createElement("div");
    panes.className = "stack-panes";

    // Left: Select Columns
    const leftPane = document.createElement("div");
    leftPane.className = "stack-pane";
    leftPane.innerHTML =
      `<div class="row-flex">` +
      `<strong style="font-size:11.5px;">${escapeHtml(t("stk_grp_select", "Select Columns"))}</strong>` +
      `<span class="spacer"></span>` +
      `<button type="button" class="btn btn-sm" id="stk-sel-all-num">${escapeHtml(t("stk_sel_all_num", "Select All Numeric"))}</button>` +
      `</div>` +
      `<input type="text" class="ctrl" id="stk-col-search" placeholder="${escapeHtml(t("stk_search_cols", "Search columns…"))}">` +
      `<div class="stack-listbox" id="stk-source-list" role="listbox" aria-multiselectable="true"></div>`;

    // Center: Action buttons
    const mid = document.createElement("div");
    mid.className = "stack-mid-btns";
    mid.innerHTML =
      `<button type="button" class="btn btn-primary btn-sm" id="stk-btn-add">${escapeHtml(t("stk_btn_add", "Stack →"))}</button>` +
      `<button type="button" class="btn btn-sm" id="stk-btn-rem">${escapeHtml(t("stk_btn_rem", "← Remove"))}</button>` +
      `<button type="button" class="btn btn-sm" id="stk-btn-clear">${escapeHtml(t("stk_btn_clear", "Clear"))}</button>`;

    // Right: Stack Columns
    const rightPane = document.createElement("div");
    rightPane.className = "stack-pane";
    rightPane.innerHTML =
      `<div class="row-flex">` +
      `<strong style="font-size:11.5px;">${escapeHtml(t("stk_grp_target", "Stack Columns"))}</strong>` +
      `<span class="spacer"></span>` +
      `<span class="muted tabular-nums" style="font-size:11px;" id="stk-target-count">0 cols</span>` +
      `</div>` +
      `<div class="stack-listbox" id="stk-target-list" role="listbox" aria-multiselectable="true"></div>`;

    panes.appendChild(leftPane);
    panes.appendChild(mid);
    panes.appendChild(rightPane);
    root.appendChild(panes);

    // Bottom options split
    const opts = document.createElement("div");
    opts.className = "stack-opts-grid";

    const defaultOutName = schema.name ? `${schema.name} (Stacked)` : "Stacked Data";
    const defaultDataName = nextUniqueName("Data", existingSet);
    const defaultLabelName = nextUniqueName("Label", existingSet);

    const outBox = document.createElement("div");
    outBox.className = "card";
    outBox.style.padding = "8px";
    outBox.innerHTML =
      `<div style="font-weight:700;font-size:11.5px;margin-bottom:6px;">${escapeHtml(t("stk_grp_out", "Output Table & Columns"))}</div>` +
      `<div class="form-grid" style="grid-template-columns:122px 1fr;">` +
      `<label class="form-label" for="stk-out-name">${escapeHtml(t("stk_out_name", "Output name"))}</label>` +
      `<input id="stk-out-name" class="ctrl" value="${escapeHtml(defaultOutName)}">` +
      `<label class="form-label" for="stk-data-col">${escapeHtml(t("stk_data_col", "Data column"))}</label>` +
      `<input id="stk-data-col" class="ctrl" value="${escapeHtml(defaultDataName)}">` +
      `<label class="form-label" for="stk-label-col">${escapeHtml(t("stk_label_col", "Label column"))}</label>` +
      `<input id="stk-label-col" class="ctrl" value="${escapeHtml(defaultLabelName)}">` +
      `<label class="form-label" for="stk-move-cols">${escapeHtml(t("stk_move_cols", "Move columns"))}</label>` +
      `<select id="stk-move-cols" class="ctrl">` +
      `<option value="last" selected>${escapeHtml(t("stk_to_last", "To Last"))}</option>` +
      `<option value="first">${escapeHtml(t("stk_to_first", "To First"))}</option>` +
      `</select>` +
      `</div>` +
      `<div class="row-flex" style="margin-top:8px;gap:12px;flex-wrap:wrap;">` +
      `<label class="jmp-check"><input type="checkbox" id="stk-by-row" checked> <span>${escapeHtml(t("stk_by_row", "Stack by row"))}</span></label>` +
      `<label class="jmp-check"><input type="checkbox" id="stk-elim-missing"> <span>${escapeHtml(t("stk_elim_missing", "Eliminate missing rows"))}</span></label>` +
      `</div>`;

    const nonBox = document.createElement("div");
    nonBox.className = "card";
    nonBox.style.padding = "8px";
    nonBox.innerHTML =
      `<div style="font-weight:700;font-size:11.5px;margin-bottom:6px;">${escapeHtml(t("stk_grp_non", "Non-stacked columns"))}</div>` +
      `<div class="non-stacked-radios">` +
      `<label class="jmp-radio"><input type="radio" name="stk-keep-mode" id="stk-keep-all" value="keep_all" checked> <span>${escapeHtml(t("stk_keep_all", "Keep All"))}</span></label>` +
      `<label class="jmp-radio"><input type="radio" name="stk-keep-mode" id="stk-drop-all" value="drop_all"> <span>${escapeHtml(t("stk_drop_all", "Drop All"))}</span></label>` +
      `<label class="jmp-radio"><input type="radio" name="stk-keep-mode" id="stk-keep-sel" value="keep_selected"> <span>${escapeHtml(t("stk_keep_sel", "Select"))}</span></label>` +
      `</div>` +
      `<div class="stack-listbox" id="stk-non-list" style="max-height:112px;opacity:0.55;"></div>`;

    opts.appendChild(outBox);
    opts.appendChild(nonBox);
    root.appendChild(opts);

    const previewEl = document.createElement("div");
    previewEl.className = "preview-box";
    previewEl.id = "stk-preview";
    root.appendChild(previewEl);

    // Pre-select first 2 numeric cols? No — keep JMP faithful: start empty or let user click/Select All Numeric,
    // actually let's render cleanly and allow double-click or Select All Numeric!
    const searchEl = root.querySelector("#stk-col-search");
    const srcList = root.querySelector("#stk-source-list");
    const tgtList = root.querySelector("#stk-target-list");
    const nonList = root.querySelector("#stk-non-list");
    const countEl = root.querySelector("#stk-target-count");
    const dataInput = root.querySelector("#stk-data-col");
    const labelInput = root.querySelector("#stk-label-col");
    const outInput = root.querySelector("#stk-out-name");
    const moveSel = root.querySelector("#stk-move-cols");
    const byRowChk = root.querySelector("#stk-by-row");
    const elimChk = root.querySelector("#stk-elim-missing");
    const rKeepAll = root.querySelector("#stk-keep-all");
    const rDropAll = root.querySelector("#stk-drop-all");
    const rKeepSel = root.querySelector("#stk-keep-sel");

    // Ensure HARD Keep All default on open regardless of stack_depth
    rKeepAll.checked = true;

    function renderSource() {
      const q = searchEl.value.trim().toLowerCase();
      srcList.innerHTML = "";
      for (const c of allCols) {
        if (q && !c.name.toLowerCase().includes(q) && !c.display.toLowerCase().includes(q)) continue;
        const item = document.createElement("div");
        item.className = "stack-list-item" + (sourcePicked.has(c.name) ? " picked" : "");
        item.dataset.col = c.name;
        item.innerHTML = `${icons.modelingTypeIcon(c.modeling_type, 12)}<span class="col-name-txt" title="${escapeHtml(c.name)}">${escapeHtml(c.display)}</span>`;
        item.onclick = (e) => {
          if (e.shiftKey || e.metaKey || e.ctrlKey) {
            if (sourcePicked.has(c.name)) sourcePicked.delete(c.name);
            else sourcePicked.add(c.name);
          } else {
            if (sourcePicked.size === 1 && sourcePicked.has(c.name)) sourcePicked.clear();
            else sourcePicked = new Set([c.name]);
          }
          renderSource();
        };
        item.ondblclick = () => {
          addCols([c.name]);
        };
        srcList.appendChild(item);
      }
    }

    function renderTarget() {
      tgtList.innerHTML = "";
      for (const name of stackCols) {
        const meta = colMap.get(name) || { display: stripDisplayPrefix(name), modeling_type: "Nominal" };
        const item = document.createElement("div");
        item.className = "stack-list-item" + (stackPicked.has(name) ? " picked" : "");
        item.dataset.col = name;
        item.innerHTML = `${icons.modelingTypeIcon(meta.modeling_type, 12)}<span class="col-name-txt">${escapeHtml(meta.display)}</span>`;
        item.onclick = (e) => {
          if (e.shiftKey || e.metaKey || e.ctrlKey) {
            if (stackPicked.has(name)) stackPicked.delete(name);
            else stackPicked.add(name);
          } else {
            stackPicked = new Set([name]);
          }
          renderTarget();
        };
        item.ondblclick = () => {
          stackCols = stackCols.filter((n) => n !== name);
          stackPicked.delete(name);
          refreshAll();
        };
        tgtList.appendChild(item);
      }
      countEl.textContent = `${stackCols.length} ${t("stk_cols_unit", "cols")}`;
    }

    function renderNonStacked() {
      const stackedSet = new Set(stackCols);
      const isSel = nonStackedMode === "keep_selected";
      nonList.style.opacity = isSel ? "1" : "0.55";
      nonList.style.pointerEvents = isSel ? "auto" : "none";
      nonList.innerHTML = "";
      for (const c of allCols) {
        if (stackedSet.has(c.name)) continue;
        const checked = isSel
          ? (nonStackedSaved === null || nonStackedSaved.has(c.name))
          : (nonStackedMode === "keep_all");
        const row = document.createElement("label");
        row.className = "stack-list-item jmp-check";
        row.style.gap = "6px";
        row.innerHTML =
          `<input type="checkbox" value="${escapeHtml(c.name)}"${checked ? " checked" : ""}${isSel ? "" : " disabled"}>` +
          `${icons.modelingTypeIcon(c.modeling_type, 12)}` +
          `<span class="col-name-txt">${escapeHtml(c.display)}</span>`;
        const chk = row.querySelector("input");
        chk.onchange = () => {
          if (!isSel) return;
          if (nonStackedSaved === null) {
            nonStackedSaved = new Set(allCols.filter((x) => !stackedSet.has(x.name)).map((x) => x.name));
          }
          if (chk.checked) nonStackedSaved.add(c.name);
          else nonStackedSaved.delete(c.name);
          updateEstimate();
        };
        nonList.appendChild(row);
      }
    }

    function updateEstimate() {
      const n = schema.row_count || 0;
      const k = stackCols.length;
      const est = n * k;
      const stackedSet = new Set(stackCols);
      const used = new Set();
      if (nonStackedMode === "keep_all") {
        allCols.forEach((c) => { if (!stackedSet.has(c.name)) used.add(c.name); });
      } else if (nonStackedMode === "keep_selected") {
        allCols.forEach((c) => {
          if (!stackedSet.has(c.name) && (nonStackedSaved === null || nonStackedSaved.has(c.name))) {
            used.add(c.name);
          }
        });
      }
      const lblOut = nextUniqueName(labelInput.value.trim() || "Label", used);
      used.add(lblOut);
      const datOut = nextUniqueName(dataInput.value.trim() || "Data", used);
      const preservedNote =
        nonStackedMode === "keep_all" && (existingSet.has("Label") || existingSet.has("Data"))
          ? ` · ${escapeHtml(t("stk_prior_preserved", "Prior stacked columns preserved"))}`
          : "";
      previewEl.innerHTML =
        `<strong>${n.toLocaleString()} × ${k} = ${est.toLocaleString()}</strong> ${escapeHtml(t("stk_rows_est", "rows"))} · ` +
        `${escapeHtml(t("stk_new_cols", "New columns"))}: <code>${escapeHtml(lblOut)}</code>, <code>${escapeHtml(datOut)}</code>${preservedNote}`;
    }

    function addCols(names) {
      const existing = new Set(stackCols);
      for (const nm of names) {
        if (!existing.has(nm) && colMap.has(nm)) {
          stackCols.push(nm);
          existing.add(nm);
        }
      }
      refreshAll();
    }

    function refreshAll() {
      renderSource();
      renderTarget();
      renderNonStacked();
      updateEstimate();
    }

    searchEl.oninput = () => renderSource();
    root.querySelector("#stk-sel-all-num").onclick = () => {
      const q = searchEl.value.trim().toLowerCase();
      sourcePicked = new Set(
        allCols
          .filter((c) => c.dtype === "numeric" && (!q || c.name.toLowerCase().includes(q) || c.display.toLowerCase().includes(q)))
          .map((c) => c.name)
      );
      renderSource();
    };
    root.querySelector("#stk-btn-add").onclick = () => addCols([...sourcePicked]);
    root.querySelector("#stk-btn-rem").onclick = () => {
      if (!stackPicked.size) return;
      stackCols = stackCols.filter((n) => !stackPicked.has(n));
      stackPicked.clear();
      refreshAll();
    };
    root.querySelector("#stk-btn-clear").onclick = () => {
      stackCols = [];
      stackPicked.clear();
      refreshAll();
    };

    const onModeChange = () => {
      const prev = nonStackedMode;
      if (prev === "keep_selected" && !rKeepSel.checked && nonStackedSaved === null) {
        const stackedSet = new Set(stackCols);
        nonStackedSaved = new Set(allCols.filter((x) => !stackedSet.has(x.name)).map((x) => x.name));
      }
      if (rDropAll.checked) nonStackedMode = "drop_all";
      else if (rKeepSel.checked) nonStackedMode = "keep_selected";
      else nonStackedMode = "keep_all";
      renderNonStacked();
      updateEstimate();
    };
    rKeepAll.onchange = onModeChange;
    rDropAll.onchange = onModeChange;
    rKeepSel.onchange = onModeChange;
    labelInput.oninput = updateEstimate;
    dataInput.oninput = updateEstimate;

    refreshAll();

    openModal({
      title: t("stk_title", "Stack Columns"),
      bodyEl: root,
      width: 780,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (close) => close() },
        {
          id: "stk-btn-ok",
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (close) => {
            if (!stackCols.length) {
              toast(t("stk_err_empty", "Add at least one column to Stack Columns."), true);
              return;
            }
            const dataCol = dataInput.value.trim() || "Data";
            const labelCol = labelInput.value.trim() || "Label";
            if (dataCol === labelCol) {
              toast(t("stk_err_same", "Data and Label columns must have different names."), true);
              return;
            }
            const stackedSet = new Set(stackCols);
            const keepCols = nonStackedMode === "keep_selected"
              ? allCols
                  .filter((c) => !stackedSet.has(c.name) && (nonStackedSaved === null || nonStackedSaved.has(c.name)))
                  .map((c) => c.name)
              : [];

            const payload = {
              op: "stack",
              table_id: state.activeTableId,
              stack_cols: stackCols,
              label_col: labelCol,
              data_col: dataCol,
              output_name: outInput.value.trim() || "Stacked Data",
              keep_mode: nonStackedMode,
              keep_cols: keepCols,
              stack_by_row: byRowChk.checked,
              eliminate_missing: elimChk.checked,
              move_cols: moveSel.value || "last"
            };
            close();
            try {
              const t0 = performance.now();
              const { meta } = await window.AcoEngine.exec(payload);
              registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
              const dt = (performance.now() - t0).toFixed(1);
              const msg = `Stacked -> ${meta.schema.row_count.toLocaleString()} rows (Stack ${meta.schema.stack_depth}) in ${dt} ms`;
              setStatus(msg, "ok");
              toast(msg);
            } catch (err) {
              setStatus(err.message, "error");
              toast(err.message, true);
            }
          }
        }
      ]
    });
  }

  window.Aco.openStackDialog = openStackDialog;
})();
