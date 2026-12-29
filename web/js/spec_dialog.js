/**
 * Spec Limits Editor Modal:
 * - Search + All / Missing Spec / Has Spec filter
 * - Apply to Filtered batch LSL / Nominal / USL bar
 * - Excel TSV Ctrl/Cmd+C copy & rectangular multi-cell Ctrl/Cmd+V paste (incl. `=0.56+0.44` formula eval)
 * - Collapsible "Parse Spec Text / COS # Range / Image Preview" sub-panel with 4x Lanczos canvas upscale
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, t, escapeHtml, stripDisplayPrefix, formatNum,
    openModal, createDisclosureBox, toast, setStatus, refreshActiveSchema
  } = window.Aco;

  /**
   * Safe recursive-descent arithmetic evaluator for spreadsheet formulas like `=0.56+0.44`.
   * Zero eval() / Function().
   */
  function evalSpecFormula(raw) {
    const s = String(raw ?? "").trim();
    if (!s) return null;
    const expr = s.startsWith("=") ? s.slice(1).trim() : s;
    if (!expr) return null;

    // Fast path: plain finite number
    if (/^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/.test(expr)) {
      const n = Number(expr);
      return Number.isFinite(n) ? Number(n.toFixed(6)) : NaN;
    }
    if (!s.startsWith("=")) {
      const n = Number(expr);
      return Number.isFinite(n) ? n : NaN;
    }

    // Tokenize arithmetic expression (+ - * / ( ) numbers)
    const tokens = expr.match(/(\d+\.?\d*|\.\d+|[+\-*/()])/g);
    if (!tokens || tokens.join("") !== expr.replace(/\s+/g, "")) {
      return NaN;
    }
    let pos = 0;
    const peek = () => tokens[pos];
    const eat = () => tokens[pos++];

    function parseFactor() {
      const tok = peek();
      if (tok === "+") { eat(); return parseFactor(); }
      if (tok === "-") { eat(); return -parseFactor(); }
      if (tok === "(") {
        eat();
        const v = parseExpr();
        if (eat() !== ")") return NaN;
        return v;
      }
      const n = Number(eat());
      return Number.isFinite(n) ? n : NaN;
    }

    function parseTerm() {
      let v = parseFactor();
      while (peek() === "*" || peek() === "/") {
        const op = eat();
        const r = parseFactor();
        v = op === "*" ? v * r : v / r;
      }
      return v;
    }

    function parseExpr() {
      let v = parseTerm();
      while (peek() === "+" || peek() === "-") {
        const op = eat();
        const r = parseTerm();
        v = op === "+" ? v + r : v - r;
      }
      return v;
    }

    const out = parseExpr();
    if (pos !== tokens.length || !Number.isFinite(out)) return NaN;
    return Number(out.toFixed(6));
  }

  function lanczosKernel(x, a) {
    if (x === 0) return 1;
    if (Math.abs(x) >= a) return 0;
    const px = Math.PI * x;
    return (a * Math.sin(px) * Math.sin(px / a)) / (px * px);
  }

  /**
   * 4x Lanczos-3 resampled canvas preview for CAD/spec drawings (offline, zero deps).
   */
  function drawLanczos4x(img, canvas) {
    const MAX_DIM = 1600;
    const scale = Math.min(4, MAX_DIM / Math.max(1, img.width, img.height));
    const sw = Math.min(img.width, 420);
    const sh = Math.min(img.height, 420);
    const srcC = document.createElement("canvas");
    srcC.width = sw;
    srcC.height = sh;
    const sctx = srcC.getContext("2d");
    sctx.drawImage(img, 0, 0, sw, sh);

    const dw = Math.max(1, Math.round(sw * Math.max(1, scale)));
    const dh = Math.max(1, Math.round(sh * Math.max(1, scale)));
    canvas.width = dw;
    canvas.height = dh;
    const dctx = canvas.getContext("2d");

    // Fast high-quality Lanczos-3 separable pass for <= 1.2M output pixels
    if (dw * dh <= 1_200_000 && sw * sh <= 180_000) {
      const src = sctx.getImageData(0, 0, sw, sh).data;
      const tmp = new Float32Array(dw * sh * 4);
      const a = 3;
      const xRatio = sw / dw;
      for (let x = 0; x < dw; x++) {
        const cx = (x + 0.5) * xRatio - 0.5;
        const x0 = Math.max(0, Math.floor(cx - a + 1));
        const x1 = Math.min(sw - 1, Math.floor(cx + a));
        const ws = [];
        let wSum = 0;
        for (let sx = x0; sx <= x1; sx++) {
          const w = lanczosKernel(sx - cx, a);
          ws.push(w);
          wSum += w;
        }
        for (let y = 0; y < sh; y++) {
          let r = 0, g = 0, b = 0, al = 0;
          for (let i = 0; i < ws.length; i++) {
            const w = ws[i] / (wSum || 1);
            const idx = (y * sw + (x0 + i)) * 4;
            r += src[idx] * w;
            g += src[idx + 1] * w;
            b += src[idx + 2] * w;
            al += src[idx + 3] * w;
          }
          const di = (y * dw + x) * 4;
          tmp[di] = r;
          tmp[di + 1] = g;
          tmp[di + 2] = b;
          tmp[di + 3] = al;
        }
      }
      const dstImg = dctx.createImageData(dw, dh);
      const dst = dstImg.data;
      const yRatio = sh / dh;
      for (let y = 0; y < dh; y++) {
        const cy = (y + 0.5) * yRatio - 0.5;
        const y0 = Math.max(0, Math.floor(cy - a + 1));
        const y1 = Math.min(sh - 1, Math.floor(cy + a));
        const ws = [];
        let wSum = 0;
        for (let sy = y0; sy <= y1; sy++) {
          const w = lanczosKernel(sy - cy, a);
          ws.push(w);
          wSum += w;
        }
        for (let x = 0; x < dw; x++) {
          let r = 0, g = 0, b = 0, al = 0;
          for (let i = 0; i < ws.length; i++) {
            const w = ws[i] / (wSum || 1);
            const idx = ((y0 + i) * dw + x) * 4;
            r += tmp[idx] * w;
            g += tmp[idx + 1] * w;
            b += tmp[idx + 2] * w;
            al += tmp[idx + 3] * w;
          }
          const di = (y * dw + x) * 4;
          dst[di] = Math.max(0, Math.min(255, Math.round(r)));
          dst[di + 1] = Math.max(0, Math.min(255, Math.round(g)));
          dst[di + 2] = Math.max(0, Math.min(255, Math.round(b)));
          dst[di + 3] = Math.max(0, Math.min(255, Math.round(al)));
        }
      }
      dctx.putImageData(dstImg, 0, 0);
    } else {
      dctx.imageSmoothingEnabled = true;
      dctx.imageSmoothingQuality = "high";
      dctx.drawImage(img, 0, 0, dw, dh);
    }
    return { dw, dh, scale };
  }

  function openSpecLimitsDialog() {
    if (!state.activeTableId || !state.schema) {
      toast(t("msg_load_first", "Load a dataset first."), true);
      return;
    }

    const schema = state.schema;
    // Include all numeric columns plus any column that already carries a spec
    const colEntries = [];
    const seen = new Set();
    for (const c of schema.columns) {
      if (c.dtype === "numeric" || c.spec) {
        seen.add(c.name);
        colEntries.push({
          col: c.name,
          display: stripDisplayPrefix(c.name),
          lsl: c.spec && c.spec.lsl != null ? formatNum(c.spec.lsl) : "",
          nominal: c.spec && c.spec.nominal != null ? formatNum(c.spec.nominal) : "",
          usl: c.spec && c.spec.usl != null ? formatNum(c.spec.usl) : "",
          fails: c.fail_count != null ? Number(c.fail_count) : 0
        });
      }
    }

    // Track known codes (column names + Label categories if present) for COS# expansion
    const knownCodes = schema.columns.map((c) => c.name);

    const root = document.createElement("div");
    root.className = "col-flex";

    const info = document.createElement("div");
    info.className = "muted";
    info.style.fontSize = "11.5px";
    info.textContent = t("spec_desc", "Edit LSL, Nominal, and USL limits. Supports Ctrl/Cmd+C copy, rectangular TSV paste, and =formula expressions (e.g. =0.56+0.44).");
    root.appendChild(info);

    // Filter bar
    const filterBar = document.createElement("div");
    filterBar.className = "row-flex";
    filterBar.innerHTML =
      `<input type="text" id="spec-search" class="ctrl flex-1" placeholder="${escapeHtml(t("spec_search", "Search columns…"))}">` +
      `<select id="spec-filter-mode" class="ctrl">` +
      `<option value="all">${escapeHtml(t("spec_flt_all", "All"))}</option>` +
      `<option value="missing">${escapeHtml(t("spec_flt_missing", "Missing Spec"))}</option>` +
      `<option value="has">${escapeHtml(t("spec_flt_has", "Has Spec"))}</option>` +
      `</select>`;
    root.appendChild(filterBar);

    // Quick Apply to Filtered bar
    const quickBar = document.createElement("div");
    quickBar.className = "row-flex";
    quickBar.style.flexWrap = "wrap";
    quickBar.innerHTML =
      `<input type="text" id="spec-quick-lsl" class="ctrl tabular-nums" style="width:88px;" placeholder="LSL">` +
      `<input type="text" id="spec-quick-nom" class="ctrl tabular-nums" style="width:88px;" placeholder="Nominal">` +
      `<input type="text" id="spec-quick-usl" class="ctrl tabular-nums" style="width:88px;" placeholder="USL">` +
      `<button type="button" class="btn" id="btn-spec-apply-filtered">${escapeHtml(t("spec_apply_filtered", "Apply to Filtered"))}</button>`;
    root.appendChild(quickBar);

    // Table wrapper (zero zebra striping)
    const tableWrap = document.createElement("div");
    tableWrap.className = "spec-table-wrap";
    const table = document.createElement("table");
    table.className = "flat-table";
    table.id = "spec-editor-table";
    table.innerHTML =
      `<thead><tr>` +
      `<th>${escapeHtml(t("spec_col", "Column"))}</th>` +
      `<th class="num" style="width:105px;">LSL</th>` +
      `<th class="num" style="width:105px;">Nominal</th>` +
      `<th class="num" style="width:105px;">USL</th>` +
      `<th class="num" style="width:86px;">${escapeHtml(t("spec_fail", "Current Fail"))}</th>` +
      `</tr></thead>` +
      `<tbody id="spec-editor-tbody"></tbody>`;
    tableWrap.appendChild(table);
    root.appendChild(tableWrap);

    const tbody = table.querySelector("#spec-editor-tbody");
    const searchEl = filterBar.querySelector("#spec-search");
    const modeEl = filterBar.querySelector("#spec-filter-mode");
    let focusedCell = { row: 0, field: "lsl" };
    let suppressBlur = false;
    const FIELD_ORDER = ["lsl", "nominal", "usl"];

    function rowHasSpec(r) {
      return Boolean(r.lsl.trim() || r.nominal.trim() || r.usl.trim());
    }

    function getVisibleEntries() {
      const q = searchEl.value.trim().toLowerCase();
      const mode = modeEl.value;
      return colEntries.filter((r) => {
        if (q && !r.col.toLowerCase().includes(q) && !r.display.toLowerCase().includes(q)) return false;
        if (mode === "missing" && rowHasSpec(r)) return false;
        if (mode === "has" && !rowHasSpec(r)) return false;
        return true;
      });
    }

    function renderRows() {
      const vis = getVisibleEntries();
      suppressBlur = true;
      try {
        tbody.innerHTML = "";
      } finally {
        suppressBlur = false;
      }
      if (!vis.length) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td colspan="5" class="muted" style="text-align:center;padding:12px;">${escapeHtml(t("spec_no_match", "No matching columns."))}</td>`;
        tbody.appendChild(tr);
        return;
      }
      vis.forEach((entry, vIdx) => {
        const tr = document.createElement("tr");
        tr.dataset.col = entry.col;
        const nameTd = document.createElement("td");
        nameTd.textContent = entry.display;
        nameTd.title = entry.col;
        tr.appendChild(nameTd);

        FIELD_ORDER.forEach((field) => {
          const td = document.createElement("td");
          td.style.padding = "1px 2px";
          const inp = document.createElement("input");
          inp.type = "text";
          inp.className = "spec-cell-input";
          inp.dataset.col = entry.col;
          inp.dataset.field = field;
          inp.dataset.vrow = String(vIdx);
          inp.value = entry[field];
          inp.onfocus = () => {
            focusedCell = { row: vIdx, field };
          };
          inp.oninput = () => {
            entry[field] = inp.value;
          };
          inp.onblur = () => {
            if (suppressBlur || !inp.isConnected) return;
            const v = evalSpecFormula(inp.value);
            if (v !== null && Number.isFinite(v)) {
              const formatted = formatNum(v);
              entry[field] = formatted;
              inp.value = formatted;
              inp.classList.remove("invalid");
            } else if (v === null) {
              entry[field] = "";
              inp.classList.remove("invalid");
            } else {
              inp.classList.add("invalid");
            }
          };
          td.appendChild(inp);
          tr.appendChild(td);
        });

        const failTd = document.createElement("td");
        failTd.className = "num";
        failTd.textContent = String(entry.fails);
        if (entry.fails > 0) failTd.style.color = "var(--fail-fg)";
        tr.appendChild(failTd);
        tbody.appendChild(tr);
      });
    }

    // Rectangular TSV Copy (Ctrl/Cmd+C on table)
    table.addEventListener("copy", (e) => {
      const target = e.target;
      if (target && target.classList && target.classList.contains("spec-cell-input")) {
        const start = target.selectionStart;
        const end = target.selectionEnd;
        if (start !== end) return; // let normal text copy work
      }
      const vis = getVisibleEntries();
      if (!vis.length) return;
      const lines = vis.map((r) => `${r.lsl}\t${r.nominal}\t${r.usl}`);
      if (e.clipboardData) {
        e.clipboardData.setData("text/plain", lines.join("\n"));
        e.preventDefault();
        toast(t("spec_copied", "Copied visible specs as TSV."));
      }
    });

    // Rectangular multi-cell TSV Paste (supports Excel paste & `=0.56+0.44`)
    table.addEventListener("paste", (e) => {
      const raw = e.clipboardData ? e.clipboardData.getData("text/plain") : "";
      if (!raw) return;
      const hasMulti = raw.includes("\t") || raw.includes("\n") || raw.trim().startsWith("=");
      if (!hasMulti) return; // allow ordinary single-value paste

      e.preventDefault();
      const vis = getVisibleEntries();
      const target = e.target;
      const startRow = target && target.dataset && target.dataset.vrow != null
        ? Number(target.dataset.vrow)
        : focusedCell.row;
      const startFieldIdx = target && target.dataset && target.dataset.field
        ? Math.max(0, FIELD_ORDER.indexOf(target.dataset.field))
        : Math.max(0, FIELD_ORDER.indexOf(focusedCell.field));

      const lines = raw.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n");
      if (lines.length && lines[lines.length - 1] === "") lines.pop();

      lines.forEach((line, ro) => {
        const entry = vis[startRow + ro];
        if (!entry) return;
        const cells = line.split("\t");
        cells.forEach((cellVal, co) => {
          const f = FIELD_ORDER[startFieldIdx + co];
          if (!f) return;
          const evaluated = evalSpecFormula(cellVal);
          if (evaluated === null) entry[f] = "";
          else if (Number.isFinite(evaluated)) entry[f] = formatNum(evaluated);
          else entry[f] = cellVal.trim();
        });
      });
      renderRows();
    });

    searchEl.oninput = renderRows;
    modeEl.onchange = renderRows;

    quickBar.querySelector("#btn-spec-apply-filtered").onclick = () => {
      const ql = quickBar.querySelector("#spec-quick-lsl").value.trim();
      const qn = quickBar.querySelector("#spec-quick-nom").value.trim();
      const qu = quickBar.querySelector("#spec-quick-usl").value.trim();
      const updates = {};
      for (const [k, raw] of [["lsl", ql], ["nominal", qn], ["usl", qu]]) {
        if (!raw) continue;
        const v = evalSpecFormula(raw);
        if (!Number.isFinite(v)) {
          toast(`Invalid value for ${k.toUpperCase()}: ${raw}`, true);
          return;
        }
        updates[k] = formatNum(v);
      }
      if (!Object.keys(updates).length) return;
      const vis = getVisibleEntries();
      for (const entry of vis) {
        Object.assign(entry, updates);
      }
      renderRows();
      toast(`Applied to ${vis.length} filtered rows.`);
    };

    // Sub-panel: Parse Spec Text / COS # Range / 4x Lanczos Image Preview
    const ocrInner = document.createElement("div");
    ocrInner.className = "col-flex";
    ocrInner.innerHTML =
      `<div class="row-flex" style="flex-wrap:wrap;">` +
      `<label class="btn btn-sm" style="cursor:pointer;">${escapeHtml(t("spec_upload_img", "Upload Drawing Image…"))}` +
      `<input type="file" id="spec-ocr-file" accept="image/*" style="display:none"></label>` +
      `<span id="spec-ocr-img-info" class="muted" style="font-size:11px;"></span>` +
      `<span class="spacer"></span>` +
      `<select id="spec-ocr-mode" class="ctrl">` +
      `<option value="auto">${escapeHtml(t("spec_mode_auto", "Auto Detect"))}</option>` +
      `<option value="nom_plus_minus">Nominal +/- Tol</option>` +
      `<option value="minus_nom_plus">-Tol / Nom / +Tol</option>` +
      `</select>` +
      `<button type="button" class="btn btn-sm" id="btn-spec-parse-text">${escapeHtml(t("spec_parse_btn", "Parse Text"))}</button>` +
      `<button type="button" class="btn btn-primary btn-sm" id="btn-spec-apply-parsed" disabled>${escapeHtml(t("spec_apply_parsed", "Apply to Table"))}</button>` +
      `</div>` +
      `<div id="spec-ocr-canvas-wrap" class="ocr-canvas-wrap hidden"><canvas id="spec-ocr-canvas"></canvas></div>` +
      `<textarea id="spec-ocr-text" class="ctrl mono" rows="3" placeholder="Example: |1BU | -ICG  1.00  0.15  0.15"></textarea>` +
      `<div id="spec-ocr-warnings" class="muted" style="font-size:11px;"></div>` +
      `<div id="spec-ocr-preview" style="max-height:140px;overflow:auto;"></div>`;

    const ocrDisc = createDisclosureBox({
      id: "spec-ocr-panel",
      title: t("spec_ocr_title", "Parse Spec Text / COS # Range / Image Preview"),
      contentEl: ocrInner,
      collapsed: true
    });
    root.appendChild(ocrDisc);

    let lastParsedRows = [];

    function normalizeParsedSpecRow(r) {
      const start = String(r["Start Point"] ?? r.start_point ?? r.start ?? "").trim();
      const end = String(r["End Point"] ?? r.end_point ?? r.end ?? "").trim();
      const rangeCode = start && end && start !== end
        ? `${start}-${end}`
        : (start || end || r.cos_range || r.label || r.code || r.col || "");
      const expanded = Array.isArray(r.expanded_cols) && r.expanded_cols.length
        ? r.expanded_cols
        : (Array.isArray(r.expanded) && r.expanded.length ? r.expanded : null);
      const rawLsl = r.LSL ?? r.lsl;
      const rawNom = r.Target ?? r.Nominal ?? r.nominal ?? r.target;
      const rawUsl = r.USL ?? r.usl;
      const fmtVal = (v) => {
        if (v === null || v === undefined || String(v).trim() === "") return "";
        const num = evalSpecFormula(String(v));
        return Number.isFinite(num) ? formatNum(num) : String(v).trim();
      };
      return {
        code: rangeCode,
        targets: expanded || [rangeCode].filter(Boolean),
        lsl: fmtVal(rawLsl),
        nominal: fmtVal(rawNom),
        usl: fmtVal(rawUsl)
      };
    }

    ocrInner.querySelector("#spec-ocr-file").onchange = (e) => {
      const f = e.target.files && e.target.files[0];
      if (!f) return;
      const url = URL.createObjectURL(f);
      const img = new Image();
      img.onload = () => {
        const canvas = ocrInner.querySelector("#spec-ocr-canvas");
        const { dw, dh, scale } = drawLanczos4x(img, canvas);
        ocrInner.querySelector("#spec-ocr-canvas-wrap").classList.remove("hidden");
        ocrInner.querySelector("#spec-ocr-img-info").textContent =
          `${img.width}×${img.height} -> ${dw}×${dh} (${scale.toFixed(1)}× Lanczos)`;
        URL.revokeObjectURL(url);
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        toast("Failed to load image preview.", true);
      };
      img.src = url;
    };

    ocrInner.querySelector("#btn-spec-parse-text").onclick = async () => {
      const text = ocrInner.querySelector("#spec-ocr-text").value;
      const mode = ocrInner.querySelector("#spec-ocr-mode").value;
      if (!text.trim()) return;
      try {
        const { meta } = await window.AcoEngine.exec({
          op: "parse_spec_text",
          text,
          mode,
          known_codes: knownCodes
        });
        const rows = meta.rows || [];
        const warnings = meta.warnings || [];
        lastParsedRows = rows.map(normalizeParsedSpecRow);

        ocrInner.querySelector("#spec-ocr-warnings").textContent = warnings.length
          ? `Warnings: ${warnings.join(" | ")}`
          : `${rows.length} spec row(s) parsed.`;

        const applyBtn = ocrInner.querySelector("#btn-spec-apply-parsed");
        applyBtn.disabled = !lastParsedRows.length;

        if (lastParsedRows.length) {
          const pHtml = [
            `<table class="flat-table"><thead><tr><th>Range / Code</th><th>Expanded</th><th class="num">LSL</th><th class="num">Nominal</th><th class="num">USL</th></tr></thead><tbody>`,
            ...lastParsedRows.map((nr) =>
              `<tr><td>${escapeHtml(nr.code)}</td><td>${escapeHtml(nr.targets.join(", "))}</td><td class="num">${escapeHtml(nr.lsl)}</td><td class="num">${escapeHtml(nr.nominal)}</td><td class="num">${escapeHtml(nr.usl)}</td></tr>`
            ),
            `</tbody></table>`
          ].join("");
          ocrInner.querySelector("#spec-ocr-preview").innerHTML = pHtml;
        } else {
          ocrInner.querySelector("#spec-ocr-preview").innerHTML = `<div class="muted" style="font-size:11px;">No spec rows recognized.</div>`;
        }
      } catch (err) {
        toast(`Parse error: ${err.message}`, true);
      }
    };

    ocrInner.querySelector("#btn-spec-apply-parsed").onclick = () => {
      if (!lastParsedRows.length) return;
      let applied = 0;
      for (const nr of lastParsedRows) {
        for (const colName of nr.targets) {
          let existing = colEntries.find((e) => e.col === colName);
          if (!existing) {
            existing = { col: colName, display: stripDisplayPrefix(colName), lsl: "", nominal: "", usl: "", fails: 0 };
            colEntries.push(existing);
          }
          if (nr.lsl !== "") existing.lsl = nr.lsl;
          if (nr.nominal !== "") existing.nominal = nr.nominal;
          if (nr.usl !== "") existing.usl = nr.usl;
          applied += 1;
        }
      }
      renderRows();
      toast(`Applied ${applied} parsed spec entries to editor table.`);
    };

    renderRows();

    openModal({
      title: t("spec_title", "Spec Limits Editor"),
      bodyEl: root,
      width: 780,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (close) => close() },
        {
          id: "spec-btn-ok",
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: async (close) => {
            const specs = {};
            for (const entry of colEntries) {
              const lsl = evalSpecFormula(entry.lsl);
              const nominal = evalSpecFormula(entry.nominal);
              const usl = evalSpecFormula(entry.usl);
              if (Number.isNaN(lsl) || Number.isNaN(nominal) || Number.isNaN(usl)) {
                toast(`Invalid numeric limit for '${entry.display}'.`, true);
                return;
              }
              if (lsl !== null && usl !== null && lsl >= usl) {
                toast(`Invalid spec for '${entry.display}': LSL (${lsl}) must be < USL (${usl}).`, true);
                return;
              }
              if (lsl !== null || nominal !== null || usl !== null) {
                specs[entry.col] = { lsl, nominal, usl };
              }
            }
            try {
              await window.AcoEngine.exec({
                op: "set_specs_batch",
                table_id: state.activeTableId,
                specs
              });
              await refreshActiveSchema("specs-updated");
              close();
              const msg = `Updated specs for ${Object.keys(specs).length} column(s).`;
              setStatus(msg, "ok");
              toast(msg);
            } catch (err) {
              toast(err.message, true);
            }
          }
        }
      ]
    });
  }

  window.Aco.evalSpecFormula = evalSpecFormula;
  window.Aco.openSpecLimitsDialog = openSpecLimitsDialog;
})();
